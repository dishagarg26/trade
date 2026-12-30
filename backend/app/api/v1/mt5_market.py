"""Phase 14 — Isolated MT5 Multi-Asset Market Data API.

Security & Architectural Guarantees:
- Completely decoupled from Phase 13 trade sync & financial reconciliation:
  NO endpoint here writes to `trades`, `trade_executions`, `broker_deals`,
  `account_transactions`, or `trading_accounts.current_balance`.
- Bridge ingest endpoints require valid `X-Bridge-Key` AND strict Phase 13 MT5
  `login` + `server` identity validation (`422` missing, `409` mismatch).
- User read/control endpoints enforce strict `user.id` data isolation.
- Public synthetic sandbox accounts receive HTTP `403` on mutation/request endpoints.
- Preserves exact broker symbol names, suffixes, contract sizes, currencies, and digits.
- Never substitutes synthetic prices; explicitly labels `live`, `stale`, `disconnected`,
  `partial`, or `unavailable`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.v1.brokers import _find_connection_by_bridge_key, _validate_mt5_account_identity
from app.core.cache import cache
from app.core.database import get_db
from app.core.deps import get_current_user, is_sandbox_demo_user
from app.models.entities import BrokerConnection, MarketCandle, Mt5Instrument, Mt5Tick, User
from app.services.market_data import detect_missing_candles, validate_ohlcv_bar
from app.services.mt5_market_service import (
    MARKET_DATA_USAGE_NOTICE,
    MT5_TIMEFRAMES,
    classify_mt5_asset_class,
    is_market_likely_open,
    is_quote_stale,
    normalize_mt5_timeframe,
    parse_utc_timestamp,
    safe_pos_decimal,
)

router = APIRouter(prefix="/mt5-market", tags=["MT5 Market Data"])

MAX_SYMBOLS_PER_BATCH = 500
MAX_QUOTES_PER_BATCH = 100
MAX_RATES_PER_BATCH = 2000
MAX_TICKS_PER_BATCH = 2000
MAX_PENDING_COMMANDS = 20


class Mt5IdentityBlock(BaseModel):
    login: str
    server: str
    balance: Optional[float] = None
    equity: Optional[float] = None
    margin: Optional[float] = None
    free_margin: Optional[float] = None
    margin_level: Optional[float] = None
    profit: Optional[float] = None
    currency: Optional[str] = None
    leverage: Optional[int] = None


class Mt5SymbolIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    description: str = ""
    path: str = ""
    asset_class: Optional[str] = None
    base_currency: str = ""
    profit_currency: str = ""
    margin_currency: str = ""
    digits: int = Field(default=5, ge=0, le=10)
    point: float = 0.00001
    tick_size: float = 0.00001
    tick_value: float = 0.0
    contract_size: float = 1.0
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01
    spread_points: int = 0
    trade_mode: int = 4
    is_selected: bool = False
    bid: Optional[float] = None
    ask: Optional[float] = None
    last: Optional[float] = None
    volume: float = 0.0
    quote_time: Optional[Any] = None


class Mt5SymbolsIngestPayload(BaseModel):
    account_metrics: Mt5IdentityBlock
    agent_version: Optional[str] = None
    symbols: list[Mt5SymbolIn] = Field(default_factory=list, max_length=MAX_SYMBOLS_PER_BATCH)


class Mt5QuoteIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    bid: Optional[float] = None
    ask: Optional[float] = None
    last: Optional[float] = None
    volume: float = 0.0
    spread_points: Optional[int] = None
    quote_time: Optional[Any] = None
    market_open: Optional[bool] = None


class Mt5QuotesIngestPayload(BaseModel):
    account_metrics: Mt5IdentityBlock
    agent_version: Optional[str] = None
    quotes: list[Mt5QuoteIn] = Field(default_factory=list, max_length=MAX_QUOTES_PER_BATCH)
    open_positions: Optional[list[dict[str, Any]]] = None


class Mt5RateIn(BaseModel):
    time: Any
    open: float
    high: float
    low: float
    close: float
    tick_volume: float = 0.0
    real_volume: float = 0.0
    spread: int = 0


class Mt5RatesIngestPayload(BaseModel):
    account_metrics: Mt5IdentityBlock
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str
    rates: list[Mt5RateIn] = Field(default_factory=list, max_length=MAX_RATES_PER_BATCH)
    request_id: Optional[str] = None


class Mt5TickIn(BaseModel):
    time_msc: int
    bid: float
    ask: float
    last: float = 0.0
    volume: float = 0.0
    flags: int = 0


class Mt5TicksIngestPayload(BaseModel):
    account_metrics: Mt5IdentityBlock
    symbol: str = Field(min_length=1, max_length=64)
    ticks: list[Mt5TickIn] = Field(default_factory=list, max_length=MAX_TICKS_PER_BATCH)
    request_id: Optional[str] = None


class Mt5HistoryRequestIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=64)
    timeframe: str = "15m"
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    count: int = Field(default=300, ge=10, le=2000)
    include_ticks: bool = False


class Mt5WatchlistRequestIn(BaseModel):
    symbols: list[str] = Field(default_factory=list, max_length=40)


def _forbid_sandbox_demo(user: User) -> None:
    if is_sandbox_demo_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public synthetic sandbox accounts cannot access live MT5 broker market data.",
        )


def _user_mt5_source(user_id: str) -> str:
    return f"mt5:{user_id[:8]}"


def _find_user_mt5_conn(db: Session, user_id: str, connection_id: Optional[str] = None) -> Optional[BrokerConnection]:
    q = db.query(BrokerConnection).filter(
        BrokerConnection.user_id == user_id,
        BrokerConnection.broker_code == "mt5",
    )
    if connection_id:
        q = q.filter(BrokerConnection.id == connection_id)
    return q.order_by(BrokerConnection.updated_at.desc()).first()


def _serialize_instrument(row: Mt5Instrument, now: datetime) -> dict[str, Any]:
    feed_state, age_sec = is_quote_stale(row.quote_time, now=now)
    bid_f = float(row.bid) if row.bid is not None else None
    ask_f = float(row.ask) if row.ask is not None else None
    spread_price = round(ask_f - bid_f, max(row.digits, 2)) if (bid_f is not None and ask_f is not None and ask_f >= bid_f) else None
    return {
        "id": row.id,
        "symbol": row.symbol,  # Exact broker symbol name + suffix preserved
        "description": row.description,
        "path": row.path,
        "asset_class": row.asset_class,
        "broker_server": row.broker_server,
        "base_currency": row.base_currency,
        "profit_currency": row.profit_currency,
        "margin_currency": row.margin_currency,
        "digits": row.digits,
        "point": float(row.point),
        "tick_size": float(row.tick_size),
        "tick_value": float(row.tick_value),
        "contract_size": float(row.contract_size),
        "volume_min": float(row.volume_min),
        "volume_max": float(row.volume_max),
        "volume_step": float(row.volume_step),
        "spread_points": row.spread_points,
        "spread_price": spread_price,
        "trade_mode": row.trade_mode,
        "is_selected": row.is_selected,
        "market_open": row.market_open and is_market_likely_open(row.asset_class, row.trade_mode, row.quote_time),
        "bid": bid_f,
        "ask": ask_f,
        "last": float(row.last) if row.last is not None else None,
        "volume": float(row.volume),
        "quote_time": row.quote_time.isoformat() if row.quote_time else None,
        "feed_state": feed_state,
        "quote_age_seconds": age_sec,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _rate_limit_bridge(conn_id: str, bucket: str, max_per_min: int) -> None:
    window = int(datetime.now(timezone.utc).timestamp() // 60)
    cnt = cache.incr_with_ttl(f"rl:mt5mkt:{conn_id}:{bucket}:{window}", ttl_seconds=65)
    if cnt > max_per_min:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Market-data rate limit exceeded for {bucket}. Back off briefly.",
        )


def _verify_bridge_mt5(db: Session, x_bridge_key: Optional[str], metrics_dict: dict[str, Any]) -> BrokerConnection:
    conn = _find_connection_by_bridge_key(db, x_bridge_key)
    ok, code, err = _validate_mt5_account_identity(conn, metrics_dict, require_identity=True)
    if not ok:
        raise HTTPException(status_code=code, detail=err)
    return conn


# ---------------------------------------------------------------------------
# Bridge-Authenticated Ingestion (Decoupled from Phase 13 Trade Sync)
# ---------------------------------------------------------------------------
@router.post("/ingest/symbols")
def ingest_mt5_symbols(
    payload: Mt5SymbolsIngestPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store, private"
    conn = _verify_bridge_mt5(db, x_bridge_key, payload.account_metrics.model_dump())
    _rate_limit_bridge(conn.id, "symbols", max_per_min=30)

    server = payload.account_metrics.server.strip()
    existing_map = {
        r.symbol: r
        for r in db.query(Mt5Instrument)
        .filter(Mt5Instrument.user_id == conn.user_id, Mt5Instrument.broker_server == server)
        .all()
    }
    now = datetime.now(timezone.utc)
    inserted = 0
    updated = 0

    for item in payload.symbols:
        sym = item.symbol.strip()  # NEVER strip suffixes or uppercase blindly
        if not sym:
            continue
        ac = (item.asset_class or "").lower().strip() or classify_mt5_asset_class(sym, item.path, item.description)
        qdt = parse_utc_timestamp(item.quote_time)
        bid_d = safe_pos_decimal(item.bid) if (item.bid is not None and item.bid > 0) else None
        ask_d = safe_pos_decimal(item.ask) if (item.ask is not None and item.ask > 0) else None
        last_d = safe_pos_decimal(item.last) if (item.last is not None and item.last > 0) else None
        mkt_open = is_market_likely_open(ac, item.trade_mode, qdt)

        row = existing_map.get(sym)
        if row is None:
            row = Mt5Instrument(
                user_id=conn.user_id,
                connection_id=conn.id,
                broker_server=server,
                symbol=sym,
                description=item.description[:255],
                path=item.path[:255],
                asset_class=ac[:32],
                base_currency=item.base_currency[:16],
                profit_currency=item.profit_currency[:16],
                margin_currency=item.margin_currency[:16],
                digits=item.digits,
                point=safe_pos_decimal(item.point, Decimal("0.00001")) or Decimal("0.00001"),
                tick_size=safe_pos_decimal(item.tick_size, Decimal("0.00001")) or Decimal("0.00001"),
                tick_value=safe_pos_decimal(item.tick_value, Decimal("0")) or Decimal("0"),
                contract_size=safe_pos_decimal(item.contract_size, Decimal("1")) or Decimal("1"),
                volume_min=safe_pos_decimal(item.volume_min, Decimal("0.01")) or Decimal("0.01"),
                volume_max=safe_pos_decimal(item.volume_max, Decimal("100")) or Decimal("100"),
                volume_step=safe_pos_decimal(item.volume_step, Decimal("0.01")) or Decimal("0.01"),
                spread_points=max(0, int(item.spread_points)),
                trade_mode=int(item.trade_mode),
                is_selected=bool(item.is_selected),
                market_open=mkt_open,
                bid=bid_d,
                ask=ask_d,
                last=last_d,
                volume=safe_pos_decimal(item.volume, Decimal("0")) or Decimal("0"),
                quote_time=qdt,
                updated_at=now,
            )
            db.add(row)
            existing_map[sym] = row
            inserted += 1
        else:
            row.description = item.description[:255]
            row.path = item.path[:255]
            row.asset_class = ac[:32]
            row.base_currency = item.base_currency[:16]
            row.profit_currency = item.profit_currency[:16]
            row.margin_currency = item.margin_currency[:16]
            row.digits = item.digits
            row.point = safe_pos_decimal(item.point, row.point) or row.point
            row.tick_size = safe_pos_decimal(item.tick_size, row.tick_size) or row.tick_size
            row.tick_value = safe_pos_decimal(item.tick_value, row.tick_value) or row.tick_value
            row.contract_size = safe_pos_decimal(item.contract_size, row.contract_size) or row.contract_size
            row.volume_min = safe_pos_decimal(item.volume_min, row.volume_min) or row.volume_min
            row.volume_max = safe_pos_decimal(item.volume_max, row.volume_max) or row.volume_max
            row.volume_step = safe_pos_decimal(item.volume_step, row.volume_step) or row.volume_step
            row.spread_points = max(0, int(item.spread_points))
            row.trade_mode = int(item.trade_mode)
            row.is_selected = bool(item.is_selected)
            row.market_open = mkt_open
            if bid_d is not None:
                row.bid = bid_d
            if ask_d is not None:
                row.ask = ask_d
            if last_d is not None:
                row.last = last_d
            if qdt is not None:
                row.quote_time = qdt
            row.updated_at = now
            updated += 1

    # Store discovery telemetry separately from Phase 13 trade sync status
    merged = dict(conn.settings_json or {})
    merged["market_symbols_updated_at"] = now.isoformat()
    merged["market_broker_server"] = server
    if payload.agent_version:
        merged["market_agent_version"] = payload.agent_version[:32]
    conn.settings_json = merged
    db.commit()
    cache.delete_prefix(f"mt5mkt:syms:{conn.user_id}:")
    return {"ok": True, "inserted": inserted, "updated": updated, "total": len(existing_map)}


@router.post("/ingest/quotes")
def ingest_mt5_quotes(
    payload: Mt5QuotesIngestPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store, private"
    conn = _verify_bridge_mt5(db, x_bridge_key, payload.account_metrics.model_dump())
    _rate_limit_bridge(conn.id, "quotes", max_per_min=90)

    server = payload.account_metrics.server.strip()
    now = datetime.now(timezone.utc)
    sym_names = [q.symbol.strip() for q in payload.quotes if q.symbol.strip()]
    existing = {
        r.symbol: r
        for r in db.query(Mt5Instrument)
        .filter(
            Mt5Instrument.user_id == conn.user_id,
            Mt5Instrument.broker_server == server,
            Mt5Instrument.symbol.in_(sym_names),
        )
        .all()
    } if sym_names else {}

    updated = 0
    for q in payload.quotes:
        sym = q.symbol.strip()
        if not sym:
            continue
        qdt = parse_utc_timestamp(q.quote_time) or now
        bid_d = safe_pos_decimal(q.bid) if (q.bid is not None and q.bid > 0) else None
        ask_d = safe_pos_decimal(q.ask) if (q.ask is not None and q.ask > 0) else None
        last_d = safe_pos_decimal(q.last) if (q.last is not None and q.last > 0) else None
        row = existing.get(sym)
        if row is None:
            row = Mt5Instrument(
                user_id=conn.user_id,
                connection_id=conn.id,
                broker_server=server,
                symbol=sym,
                asset_class=classify_mt5_asset_class(sym),
                is_selected=True,
                bid=bid_d,
                ask=ask_d,
                last=last_d,
                volume=safe_pos_decimal(q.volume, Decimal("0")) or Decimal("0"),
                spread_points=max(0, int(q.spread_points or 0)),
                market_open=bool(q.market_open) if q.market_open is not None else True,
                quote_time=qdt,
                updated_at=now,
            )
            db.add(row)
            existing[sym] = row
        else:
            if bid_d is not None:
                row.bid = bid_d
            if ask_d is not None:
                row.ask = ask_d
            if last_d is not None:
                row.last = last_d
            if q.spread_points is not None:
                row.spread_points = max(0, int(q.spread_points))
            if q.market_open is not None:
                row.market_open = bool(q.market_open)
            row.volume = safe_pos_decimal(q.volume, row.volume) or row.volume
            row.quote_time = qdt
            row.updated_at = now
        updated += 1

    # Store live broker-reported account snapshot strictly in market telemetry (NEVER modifies trading_accounts!)
    acct_snap = {
        "login": payload.account_metrics.login,
        "server": server,
        "balance": payload.account_metrics.balance,
        "equity": payload.account_metrics.equity,
        "margin": payload.account_metrics.margin,
        "free_margin": payload.account_metrics.free_margin,
        "margin_level": payload.account_metrics.margin_level,
        "profit": payload.account_metrics.profit,
        "currency": payload.account_metrics.currency,
        "leverage": payload.account_metrics.leverage,
        "open_positions": (payload.open_positions or [])[:50],
        "updated_at": now.isoformat(),
    }
    merged = dict(conn.settings_json or {})
    merged["market_last_quote_at"] = now.isoformat()
    merged["market_broker_server"] = server
    merged["market_account_snapshot"] = acct_snap
    if payload.agent_version:
        merged["market_agent_version"] = payload.agent_version[:32]
    conn.settings_json = merged
    db.commit()
    cache.set(f"mt5mkt:acct:{conn.user_id}", acct_snap, ttl_seconds=60)
    return {"ok": True, "updated": updated, "quote_server_time": now.isoformat()}


@router.post("/ingest/rates")
def ingest_mt5_rates(
    payload: Mt5RatesIngestPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store, private"
    conn = _verify_bridge_mt5(db, x_bridge_key, payload.account_metrics.model_dump())
    _rate_limit_bridge(conn.id, "rates", max_per_min=60)

    try:
        canon_tf = normalize_mt5_timeframe(payload.timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sym = payload.symbol.strip()  # preserve exact broker symbol name & suffix
    data_source = _user_mt5_source(conn.user_id)
    now = datetime.now(timezone.utc)
    inserted = 0
    updated = 0
    rejected = 0

    existing_ts = {
        (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)): c
        for c in db.query(MarketCandle)
        .filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == canon_tf,
            MarketCandle.data_source == data_source,
            MarketCandle.owner_user_id == conn.user_id,
        )
        .all()
    }

    for r in payload.rates:
        ts = parse_utc_timestamp(r.time)
        if ts is None:
            rejected += 1
            continue
        vol = max(0.0, float(r.real_volume if r.real_volume > 0 else r.tick_volume))
        ok, _ = validate_ohlcv_bar(ts, r.open, r.high, r.low, r.close, vol)
        if not ok:
            rejected += 1
            continue
        cur = existing_ts.get(ts)
        if cur is None:
            obj = MarketCandle(
                symbol=sym,
                timeframe=canon_tf,
                timestamp=ts,
                open=Decimal(str(r.open)),
                high=Decimal(str(r.high)),
                low=Decimal(str(r.low)),
                close=Decimal(str(r.close)),
                volume=Decimal(str(vol)),
                data_source=data_source,
                owner_user_id=conn.user_id,
            )
            db.add(obj)
            existing_ts[ts] = obj
            inserted += 1
        else:
            cur.open = Decimal(str(r.open))
            cur.high = Decimal(str(r.high))
            cur.low = Decimal(str(r.low))
            cur.close = Decimal(str(r.close))
            cur.volume = Decimal(str(vol))
            updated += 1

    # Mark matching pending command fulfilled if provided
    if payload.request_id:
        merged = dict(conn.settings_json or {})
        reqs = list(merged.get("market_data_requests") or [])
        merged["market_data_requests"] = [q for q in reqs if q.get("id") != payload.request_id]
        merged["market_last_rates_at"] = now.isoformat()
        conn.settings_json = merged

    db.commit()
    return {
        "ok": True,
        "symbol": sym,
        "timeframe": canon_tf,
        "data_source": data_source,
        "inserted": inserted,
        "updated": updated,
        "rejected": rejected,
    }


@router.post("/ingest/ticks")
def ingest_mt5_ticks(
    payload: Mt5TicksIngestPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store, private"
    conn = _verify_bridge_mt5(db, x_bridge_key, payload.account_metrics.model_dump())
    _rate_limit_bridge(conn.id, "ticks", max_per_min=30)

    sym = payload.symbol.strip()
    server = payload.account_metrics.server.strip()
    existing_msc = {
        row[0]
        for row in db.query(Mt5Tick.tick_time_msc)
        .filter(
            Mt5Tick.user_id == conn.user_id,
            Mt5Tick.broker_server == server,
            Mt5Tick.symbol == sym,
        )
        .all()
    }
    inserted = 0
    skipped = 0
    for t in payload.ticks:
        msc = int(t.time_msc)
        if msc <= 0 or t.bid <= 0 or t.ask <= 0:
            skipped += 1
            continue
        if msc in existing_msc:
            skipped += 1
            continue
        existing_msc.add(msc)
        ts = datetime.fromtimestamp(msc / 1000.0, tz=timezone.utc)
        db.add(Mt5Tick(
            user_id=conn.user_id,
            broker_server=server,
            symbol=sym,
            tick_time_msc=msc,
            timestamp=ts,
            bid=Decimal(str(t.bid)),
            ask=Decimal(str(t.ask)),
            last=Decimal(str(t.last or 0)),
            volume=Decimal(str(max(0.0, float(t.volume or 0)))),
            flags=int(t.flags or 0),
        ))
        inserted += 1

    if payload.request_id:
        merged = dict(conn.settings_json or {})
        reqs = list(merged.get("market_data_requests") or [])
        merged["market_data_requests"] = [q for q in reqs if q.get("id") != payload.request_id]
        conn.settings_json = merged

    db.commit()
    return {"ok": True, "symbol": sym, "inserted": inserted, "skipped": skipped}


@router.get("/commands")
def poll_mt5_market_commands(
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    """Bridge Agent v4.0 polls pending watchlist subscriptions & on-demand history requests."""
    response.headers["Cache-Control"] = "no-store, private"
    conn = _find_connection_by_bridge_key(db, x_bridge_key)
    s = conn.settings_json or {}
    return {
        "ok": True,
        "watchlist": s.get("market_watchlist") or [],
        "requests": (s.get("market_data_requests") or [])[:MAX_PENDING_COMMANDS],
        "supported_timeframes": list(MT5_TIMEFRAMES.keys()),
    }


# ---------------------------------------------------------------------------
# User-Authenticated Read & Control Endpoints (Strictly User-Isolated)
# ---------------------------------------------------------------------------
@router.get("/status")
def get_mt5_market_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_sandbox_demo_user(user):
        return {
            "connected": False,
            "feed_state": "unavailable",
            "broker_name": None,
            "broker_server": None,
            "instrument_count": 0,
            "watchlist": [],
            "supported_timeframes": list(MT5_TIMEFRAMES.keys()),
            "is_synthetic": False,
            "usage_notice": MARKET_DATA_USAGE_NOTICE,
            "message": "Public synthetic sandbox accounts cannot connect to real MT5 broker feeds.",
        }
    conn = _find_user_mt5_conn(db, user.id)
    if not conn:
        return {
            "connected": False,
            "feed_state": "unavailable",
            "broker_name": None,
            "broker_server": None,
            "instrument_count": 0,
            "watchlist": [],
            "supported_timeframes": list(MT5_TIMEFRAMES.keys()),
            "is_synthetic": False,
            "usage_notice": MARKET_DATA_USAGE_NOTICE,
            "message": "No MetaTrader 5 connection configured. Configure MT5 in Broker Integrations and run Bridge Agent v4.0.",
        }
    s = conn.settings_json or {}
    last_q = parse_utc_timestamp(s.get("market_last_quote_at"))
    feed_state, age_sec = is_quote_stale(last_q)
    inst_count = db.query(Mt5Instrument.id).filter(Mt5Instrument.user_id == user.id).count()
    return {
        "connected": feed_state == "live",
        "feed_state": feed_state,
        "quote_age_seconds": age_sec,
        "connection_id": conn.id,
        "broker_name": conn.display_name,
        "broker_server": s.get("market_broker_server") or None,
        "market_agent_version": s.get("market_agent_version") or None,
        "last_quote_at": s.get("market_last_quote_at") or None,
        "last_symbols_at": s.get("market_symbols_updated_at") or None,
        "last_rates_at": s.get("market_last_rates_at") or None,
        "instrument_count": inst_count,
        "watchlist": s.get("market_watchlist") or [],
        "pending_requests": len(s.get("market_data_requests") or []),
        "supported_timeframes": list(MT5_TIMEFRAMES.keys()),
        "is_synthetic": False,
        "usage_notice": MARKET_DATA_USAGE_NOTICE,
        "message": (
            "Live MT5 broker quotes active (read-only)."
            if feed_state == "live"
            else "MT5 quote feed is stale or waiting for Bridge Agent v4.0."
            if inst_count > 0
            else "Run MT5 Bridge Agent v4.0 to discover broker instruments and stream live quotes."
        ),
    }


@router.get("/symbols")
def list_mt5_symbols(
    q: str = Query(default="", max_length=64),
    asset_class: Optional[str] = Query(default=None),
    selected_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_sandbox_demo_user(user):
        return {"items": [], "total": 0, "is_synthetic": False, "feed_state": "unavailable"}
    qry = db.query(Mt5Instrument).filter(Mt5Instrument.user_id == user.id)
    if asset_class and asset_class != "all":
        qry = qry.filter(Mt5Instrument.asset_class == asset_class.lower().strip())
    if selected_only:
        qry = qry.filter(Mt5Instrument.is_selected.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        qry = qry.filter(or_(Mt5Instrument.symbol.ilike(like), Mt5Instrument.description.ilike(like), Mt5Instrument.path.ilike(like)))
    total = qry.count()
    rows = qry.order_by(Mt5Instrument.is_selected.desc(), Mt5Instrument.symbol.asc()).limit(limit).all()
    now = datetime.now(timezone.utc)
    return {
        "items": [_serialize_instrument(r, now) for r in rows],
        "total": total,
        "is_synthetic": False,
    }


@router.get("/quotes")
def get_mt5_quotes(
    symbols: Optional[str] = Query(default=None, description="Comma-separated exact broker symbols"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_sandbox_demo_user(user):
        return {"feed_state": "unavailable", "quotes": [], "account_snapshot": None, "is_synthetic": False}
    conn = _find_user_mt5_conn(db, user.id)
    s = (conn.settings_json or {}) if conn else {}
    req_syms = [x.strip() for x in (symbols or "").split(",") if x.strip()]
    qry = db.query(Mt5Instrument).filter(Mt5Instrument.user_id == user.id)
    if req_syms:
        qry = qry.filter(Mt5Instrument.symbol.in_(req_syms))
    else:
        wl = s.get("market_watchlist") or []
        if wl:
            qry = qry.filter(Mt5Instrument.symbol.in_(wl))
        else:
            qry = qry.filter(Mt5Instrument.is_selected.is_(True)).limit(30)
    rows = qry.order_by(Mt5Instrument.symbol.asc()).all()
    now = datetime.now(timezone.utc)
    acct_snap = cache.get(f"mt5mkt:acct:{user.id}") or s.get("market_account_snapshot") or None
    last_q = parse_utc_timestamp(s.get("market_last_quote_at"))
    feed_state, age_sec = is_quote_stale(last_q, now=now)
    return {
        "provider": "mt5_bridge",
        "broker_name": conn.display_name if conn else None,
        "broker_server": s.get("market_broker_server") or None,
        "feed_state": feed_state,
        "quote_age_seconds": age_sec,
        "is_synthetic": False,
        "quotes": [_serialize_instrument(r, now) for r in rows],
        "account_snapshot": acct_snap,
        "updated_at": now.isoformat(),
    }


@router.get("/candles")
def get_mt5_candles(
    symbol: str = Query(min_length=1, max_length=64),
    timeframe: str = Query(default="15m"),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = Query(default=300, ge=10, le=2000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_sandbox_demo_user(user):
        return {"symbol": symbol, "timeframe": timeframe, "status": "unavailable", "is_synthetic": False, "candles": []}
    try:
        canon_tf = normalize_mt5_timeframe(timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    sym = symbol.strip()
    data_source = _user_mt5_source(user.id)
    qry = db.query(MarketCandle).filter(
        MarketCandle.symbol == sym,
        MarketCandle.timeframe == canon_tf,
        MarketCandle.data_source == data_source,
        MarketCandle.owner_user_id == user.id,
    )
    if date_from:
        df = parse_utc_timestamp(date_from)
        if df:
            qry = qry.filter(MarketCandle.timestamp >= df)
    if date_to:
        dt_str = f"{date_to}T23:59:59+00:00" if len(date_to) == 10 else date_to
        dt = parse_utc_timestamp(dt_str)
        if dt:
            qry = qry.filter(MarketCandle.timestamp <= dt)

    rows = qry.order_by(MarketCandle.timestamp.asc()).all()
    rows = rows[-limit:]
    chart = [
        {
            "time": int((c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)).timestamp()),
            "iso": (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)).isoformat(),
            "open": float(c.open),
            "high": float(c.high),
            "low": float(c.low),
            "close": float(c.close),
            "volume": float(c.volume),
            "data_source": "mt5_broker",
        }
        for c in rows
    ]
    gaps = detect_missing_candles(chart, canon_tf) if canon_tf in ("1m", "5m", "15m", "1h", "4h", "1d") else []
    inst = db.query(Mt5Instrument).filter(Mt5Instrument.user_id == user.id, Mt5Instrument.symbol == sym).first()
    return {
        "provider": "mt5_bridge",
        "symbol": sym,
        "timeframe": canon_tf,
        "digits": inst.digits if inst else None,
        "broker_server": inst.broker_server if inst else None,
        "data_source": "mt5_broker",
        "is_synthetic": False,
        "status": "available" if chart else "unavailable",
        "candles": chart,
        "missing_candle_gaps": len(gaps),
        "message": (
            f"Loaded {len(chart)} verified MT5 candle(s) for {sym} ({canon_tf})."
            if chart
            else f"No cached MT5 candles yet for {sym} ({canon_tf}). Click 'Fetch History' to request from Bridge Agent v4.0."
        ),
    }


@router.get("/ticks")
def get_mt5_ticks(
    symbol: str = Query(min_length=1, max_length=64),
    limit: int = Query(default=500, ge=10, le=2000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_sandbox_demo_user(user):
        return {"symbol": symbol, "ticks": [], "status": "unavailable", "is_synthetic": False}
    sym = symbol.strip()
    rows = (
        db.query(Mt5Tick)
        .filter(Mt5Tick.user_id == user.id, Mt5Tick.symbol == sym)
        .order_by(Mt5Tick.tick_time_msc.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    return {
        "provider": "mt5_bridge",
        "symbol": sym,
        "status": "available" if rows else "unavailable",
        "is_synthetic": False,
        "ticks": [
            {
                "time_msc": r.tick_time_msc,
                "iso": (r.timestamp if r.timestamp.tzinfo else r.timestamp.replace(tzinfo=timezone.utc)).isoformat(),
                "bid": float(r.bid),
                "ask": float(r.ask),
                "last": float(r.last),
                "volume": float(r.volume),
                "flags": r.flags,
            }
            for r in rows
        ],
    }


@router.post("/request-history")
def request_mt5_history(
    payload: Mt5HistoryRequestIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _forbid_sandbox_demo(user)
    conn = _find_user_mt5_conn(db, user.id)
    if not conn:
        raise HTTPException(status_code=404, detail="No MetaTrader 5 connection found.")
    try:
        canon_tf = normalize_mt5_timeframe(payload.timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    req_id = f"mreq_{secrets.token_hex(6)}"
    cmd = {
        "id": req_id,
        "symbol": payload.symbol.strip(),
        "timeframe": canon_tf,
        "start_date": payload.start_date.isoformat() if payload.start_date else None,
        "end_date": payload.end_date.isoformat() if payload.end_date else None,
        "count": payload.count,
        "include_ticks": payload.include_ticks,
        "requested_at": datetime.now(timezone.utc).isoformat(),
    }
    merged = dict(conn.settings_json or {})
    reqs = list(merged.get("market_data_requests") or [])
    # Deduplicate identical pending symbol+timeframe requests
    reqs = [q for q in reqs if not (q.get("symbol") == cmd["symbol"] and q.get("timeframe") == cmd["timeframe"])]
    reqs.append(cmd)
    merged["market_data_requests"] = reqs[-MAX_PENDING_COMMANDS:]
    conn.settings_json = merged
    db.commit()
    return {
        "ok": True,
        "request_id": req_id,
        "queued": cmd,
        "message": f"Queued {cmd['symbol']} ({canon_tf}) history request for MT5 Bridge Agent v4.0.",
    }


@router.post("/watchlist")
def save_mt5_watchlist(
    payload: Mt5WatchlistRequestIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _forbid_sandbox_demo(user)
    conn = _find_user_mt5_conn(db, user.id)
    if not conn:
        raise HTTPException(status_code=404, detail="No MetaTrader 5 connection found.")
    cleaned = list(dict.fromkeys(s.strip() for s in payload.symbols if s.strip()))[:40]
    merged = dict(conn.settings_json or {})
    merged["market_watchlist"] = cleaned
    conn.settings_json = merged
    db.commit()
    return {"ok": True, "watchlist": cleaned}
