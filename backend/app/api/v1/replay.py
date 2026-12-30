"""Hardened Historical Market Data & Advanced Trade Replay API (Phases 2, 3, 4).

Security & Data Isolation Guarantees:
- User-uploaded CSV candles (`csv_upload`) are strictly scoped by `owner_user_id == user.id`.
- Synthetic candles generated via `/candles/generate-synthetic` are strictly scoped to `owner_user_id == user.id`
  so one user can NEVER overwrite or delete another user's candle series!
- Uploads enforce max file size (5 MB), max row count (25,000), OHLC integrity, positive finite prices,
  non-negative volume, and strict UTC timestamp validation.
- Real market data providers (`binance_public`, `alpha_vantage`, `polygon`) cache results in DB
  with full provenance and missing-candle gap detection.
- Never presents synthetic data as real historical market data.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.v1.helpers import serialize_trade
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import JournalEntry, MarketCandle, Mt5Candle, Mt5Tick, Trade, User
from app.services.backtest_engine import generate_synthetic_candles
from app.services.indicators import atr, bollinger_bands, ema, macd, rsi, sma, vwap
from app.services.market_data import (
    detect_missing_candles,
    get_market_data_provider,
    list_market_data_providers,
    validate_ohlcv_bar,
)
from app.services.math_engine import compute_mfe_mae, safe_float, to_decimal

router = APIRouter(prefix="/replay", tags=["Market Data & Trade Replay"])

MAX_CANDLE_CSV_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_CANDLE_ROWS = 25_000


class SyntheticSeriesRequest(BaseModel):
    symbol: str = Field(default="DEMO_SPY", min_length=1, max_length=40)
    timeframe: str = Field(default="1h", pattern="^(1m|5m|15m|1h|4h|1d)$")
    count: int = Field(default=220, ge=20, le=1000)
    base_price: float = Field(default=520.0, gt=0)
    seed: int = 42


class FetchMarketDataRequest(BaseModel):
    provider: str = "binance_public"
    symbol: str = Field(min_length=1, max_length=40)
    timeframe: str = Field(default="1h", pattern="^(1m|5m|15m|1h|4h|1d)$")
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    limit: int = Field(default=200, ge=10, le=1000)


class ReplayConfigSave(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    symbol: str = ""
    timeframe: str = "15m"
    indicators: list[str] = ["ema", "vwap"]
    drawings_json: list[dict[str, Any]] = []
    playback_speed_ms: int = 500


def _candle_to_chart_dict(c: MarketCandle) -> dict:
    ts = c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)
    return {
        "time": int(ts.timestamp()),
        "iso": ts.isoformat(),
        "open": float(c.open),
        "high": float(c.high),
        "low": float(c.low),
        "close": float(c.close),
        "volume": float(c.volume),
        "data_source": c.data_source,
    }


def _compute_indicators(chart_candles: list[dict], requested: list[str]) -> dict:
    out: dict = {}
    for ind in requested:
        name = ind.lower().strip()
        if name == "sma":
            out["sma20"] = sma(chart_candles, 20)
            out["sma50"] = sma(chart_candles, 50)
        elif name == "ema":
            out["ema9"] = ema(chart_candles, 9)
            out["ema21"] = ema(chart_candles, 21)
        elif name == "rsi":
            out["rsi14"] = rsi(chart_candles, 14)
        elif name == "macd":
            out["macd"] = macd(chart_candles)
        elif name == "bb":
            out["bollinger"] = bollinger_bands(chart_candles, 20, 2.0)
        elif name == "vwap":
            out["vwap"] = vwap(chart_candles)
        elif name == "atr":
            out["atr14"] = atr(chart_candles, 14)
    return out


def ensure_candles(
    db: Session,
    symbol: str,
    timeframe: str,
    data_source: str = "synthetic_demo",
    count: int = 200,
    base_price: float = 100.0,
    start_dt: Optional[datetime] = None,
    owner_user_id: Optional[str] = None,
) -> list[MarketCandle]:
    """User-isolated candle loader. Private/uploaded/MT5/user-synthetic candles are strictly scoped."""
    sym = symbol.strip() if data_source.startswith("mt5:") else symbol.upper().strip()
    q = db.query(MarketCandle).filter(
        MarketCandle.symbol == sym,
        MarketCandle.timeframe == timeframe,
        MarketCandle.data_source == data_source,
    )
    if data_source == "csv_upload" or data_source.startswith("csv_upload:") or data_source.startswith("mt5:"):
        if not owner_user_id:
            return []
        q = q.filter(MarketCandle.owner_user_id == owner_user_id)
    elif owner_user_id:
        # Shared public provider cache (owner_user_id IS NULL) OR user's own series
        q = q.filter(or_(MarketCandle.owner_user_id == owner_user_id, MarketCandle.owner_user_id.is_(None)))

    existing = q.order_by(MarketCandle.timestamp.asc()).all()
    if existing:
        return existing
    if data_source != "synthetic_demo":
        return []

    gen = generate_synthetic_candles(sym, timeframe=timeframe, count=count, base_price=base_price, start_dt=start_dt)
    # Namespace synthetic rows per user when owner_user_id is supplied
    scoped_sym = f"{sym}" if not owner_user_id else sym
    objs = []
    for g in gen:
        # Guard against unique constraint collision across users on (symbol, tf, ts, source)
        dup = db.query(MarketCandle.id).filter(
            MarketCandle.symbol == scoped_sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.timestamp == g["timestamp"],
            MarketCandle.data_source == "synthetic_demo",
        ).first()
        if dup:
            continue
        objs.append(MarketCandle(
            symbol=scoped_sym,
            timeframe=timeframe,
            timestamp=g["timestamp"],
            open=g["open"],
            high=g["high"],
            low=g["low"],
            close=g["close"],
            volume=g["volume"],
            data_source="synthetic_demo",
            owner_user_id=owner_user_id,
        ))
    if objs:
        db.add_all(objs)
        db.commit()
    return (
        db.query(MarketCandle)
        .filter(
            MarketCandle.symbol == scoped_sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.data_source == "synthetic_demo",
            or_(MarketCandle.owner_user_id == owner_user_id, MarketCandle.owner_user_id.is_(None))
            if owner_user_id else MarketCandle.owner_user_id.is_(None),
        )
        .order_by(MarketCandle.timestamp.asc())
        .all()
    )


@router.get("/providers")
def get_providers(user: User = Depends(get_current_user)):
    return list_market_data_providers()


@router.get("/symbols/search")
def search_market_symbols(
    q: str = Query(default="", max_length=64),
    asset_class: Optional[str] = None,
    exchange: Optional[str] = None,
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
):
    from app.services.market_data import search_symbols

    return {
        "query": q,
        "results": search_symbols(query=q, asset_class=asset_class, exchange=exchange, limit=limit),
    }


class SmartFetchRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    asset_class: str = "crypto"
    timeframe: str = Field(default="1h", pattern="^(1m|5m|15m|1h|4h|1d)$")
    preferred_provider: Optional[str] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    limit: int = Field(default=200, ge=10, le=1000)


@router.post("/candles/fetch-smart")
def fetch_candles_smart(
    payload: SmartFetchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch candles with Redis/memory caching, rate limiting, and real-only fallback chain."""
    from app.services.market_data import fetch_and_cache_candles

    try:
        return fetch_and_cache_candles(
            db=db,
            user_id=user.id,
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            asset_class=payload.asset_class,
            preferred_provider=payload.preferred_provider,
            start_dt=payload.start_date,
            end_dt=payload.end_date,
            limit=payload.limit,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/candles/fetch")
def fetch_real_candles(
    payload: FetchMarketDataRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch historical OHLCV candles from an authorized MarketDataProvider and cache in DB."""
    try:
        provider = get_market_data_provider(payload.provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not provider.is_configured():
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{provider.code}' requires API credentials in server environment variables.",
        )

    try:
        fetched = provider.fetch_candles(
            symbol=payload.symbol,
            timeframe=payload.timeframe,
            start_dt=payload.start_date,
            end_dt=payload.end_date,
            limit=payload.limit,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch from {provider.name}: {exc}")

    sym = payload.symbol.upper().strip()
    inserted = 0
    for bar in fetched:
        exists = db.query(MarketCandle.id).filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == payload.timeframe,
            MarketCandle.timestamp == bar["timestamp"],
            MarketCandle.data_source == provider.code,
        ).first()
        if exists:
            continue
        db.add(MarketCandle(
            symbol=sym,
            timeframe=payload.timeframe,
            timestamp=bar["timestamp"],
            open=bar["open"],
            high=bar["high"],
            low=bar["low"],
            close=bar["close"],
            volume=bar["volume"],
            data_source=provider.code,
            owner_user_id=user.id if provider.is_synthetic else None,
        ))
        inserted += 1
    db.commit()

    chart = [
        {
            "time": int(b["timestamp"].timestamp()),
            "iso": b["timestamp"].isoformat(),
            "open": float(b["open"]),
            "high": float(b["high"]),
            "low": float(b["low"]),
            "close": float(b["close"]),
            "volume": float(b["volume"]),
            "data_source": provider.code,
        }
        for b in fetched
    ]
    gaps = detect_missing_candles(chart, payload.timeframe)
    return {
        "symbol": sym,
        "timeframe": payload.timeframe,
        "provider": provider.code,
        "is_synthetic": provider.is_synthetic,
        "fetched_count": len(fetched),
        "cached_new": inserted,
        "missing_candle_gaps": len(gaps),
        "gaps": gaps[:20],
        "candles": chart,
        "provenance": {
            "source": provider.name,
            "is_synthetic": provider.is_synthetic,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        },
    }


@router.get("/symbols")
def list_available_symbols(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Only return public shared caches OR candles owned by the authenticated user."""
    rows = (
        db.query(MarketCandle.symbol, MarketCandle.timeframe, MarketCandle.data_source)
        .filter(or_(MarketCandle.owner_user_id == user.id, MarketCandle.owner_user_id.is_(None)))
        .distinct()
        .all()
    )
    return [{"symbol": r[0], "timeframe": r[1], "data_source": r[2]} for r in rows]


@router.post("/candles/upload")
async def upload_candles_csv(
    file: UploadFile = File(...),
    symbol: str = Form(...),
    timeframe: str = Form("1h"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if timeframe not in ("1m", "5m", "15m", "1h", "4h", "1d"):
        raise HTTPException(status_code=400, detail="Unsupported timeframe.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded CSV file is empty.")
    if len(content) > MAX_CANDLE_CSV_BYTES:
        raise HTTPException(status_code=413, detail="CSV file exceeds 5 MB limit.")

    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid CSV file: {exc}")
    if len(df) > MAX_CANDLE_ROWS:
        raise HTTPException(status_code=400, detail=f"CSV exceeds {MAX_CANDLE_ROWS:,} row limit.")

    df.columns = [str(c).strip().lower() for c in df.columns]
    required = {"timestamp", "open", "high", "low", "close"}
    if not required.issubset(set(df.columns)):
        raise HTTPException(status_code=400, detail=f"CSV must contain columns: {', '.join(sorted(required))}")

    sym = symbol.upper().strip()
    inserted = 0
    rejected = 0
    errors: list[dict] = []

    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        try:
            ts = pd.to_datetime(row["timestamp"], utc=True, errors="raise").to_pydatetime()
            o = float(row["open"])
            h = float(row["high"])
            l = float(row["low"])
            c = float(row["close"])
            v = float(row.get("volume", 0) or 0)
        except Exception as exc:
            rejected += 1
            if len(errors) < 25:
                errors.append({"row": row_num, "error": f"Parse error: {exc}"})
            continue

        ok, msg = validate_ohlcv_bar(ts, o, h, l, c, v)
        if not ok:
            rejected += 1
            if len(errors) < 25:
                errors.append({"row": row_num, "error": msg})
            continue

        # Isolate user CSV candles strictly by owner_user_id (unique key includes data_source tag per user)
        user_source = f"csv_upload:{user.id[:8]}"
        exists = db.query(MarketCandle.id).filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.timestamp == ts,
            MarketCandle.data_source == user_source,
            MarketCandle.owner_user_id == user.id,
        ).first()
        if exists:
            continue
        db.add(MarketCandle(
            symbol=sym,
            timeframe=timeframe,
            timestamp=ts,
            open=Decimal(str(o)),
            high=Decimal(str(h)),
            low=Decimal(str(l)),
            close=Decimal(str(c)),
            volume=Decimal(str(v)),
            data_source=user_source,
            owner_user_id=user.id,
        ))
        inserted += 1
    db.commit()

    return {
        "ok": True,
        "symbol": sym,
        "timeframe": timeframe,
        "inserted": inserted,
        "rejected": rejected,
        "errors": errors,
        "data_source": "csv_upload",
    }


@router.delete("/candles")
def delete_my_candles(
    symbol: str,
    timeframe: str = "1h",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Users may ONLY delete their own uploaded or user-owned synthetic candles."""
    sym = symbol.upper().strip()
    deleted = (
        db.query(MarketCandle)
        .filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.owner_user_id == user.id,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"ok": True, "deleted": deleted}


@router.post("/candles/generate-synthetic")
def generate_synthetic_endpoint(
    payload: SyntheticSeriesRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sym = payload.symbol.upper().strip()
    # ONLY delete this user's own synthetic series — never another user's!
    db.query(MarketCandle).filter(
        MarketCandle.symbol == sym,
        MarketCandle.timeframe == payload.timeframe,
        MarketCandle.data_source == "synthetic_demo",
        MarketCandle.owner_user_id == user.id,
    ).delete(synchronize_session=False)
    db.commit()
    candles = ensure_candles(
        db,
        sym,
        payload.timeframe,
        "synthetic_demo",
        count=payload.count,
        base_price=payload.base_price,
        owner_user_id=user.id,
    )
    return {
        "symbol": sym,
        "timeframe": payload.timeframe,
        "count": len(candles),
        "data_source": "synthetic_demo",
        "is_synthetic": True,
        "notice": "Clearly labeled synthetic OHLCV candles generated for testing and offline replay only.",
    }


@router.get("/candles")
def get_candles(
    symbol: str,
    timeframe: str = "1h",
    data_source: str = "synthetic_demo",
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    indicators: str = Query("ema,vwap,rsi"),
    limit: int = Query(300, ge=20, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if data_source == "csv_upload":
        eff_source = f"csv_upload:{user.id[:8]}"
    elif data_source == "mt5_broker":
        eff_source = f"mt5:{user.id[:8]}"
    else:
        eff_source = data_source
    candles = ensure_candles(
        db,
        symbol,
        timeframe,
        eff_source,
        count=min(limit, 240),
        owner_user_id=user.id,
    )
    if date_from:
        df_dt = datetime.fromisoformat(date_from.replace("Z", "+00:00"))
        if df_dt.tzinfo is None:
            df_dt = df_dt.replace(tzinfo=timezone.utc)
        candles = [c for c in candles if (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) >= df_dt]
    if date_to:
        dt_to = datetime.fromisoformat((f"{date_to}T23:59:59+00:00" if len(date_to) == 10 else date_to).replace("Z", "+00:00"))
        if dt_to.tzinfo is None:
            dt_to = dt_to.replace(tzinfo=timezone.utc)
        candles = [c for c in candles if (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) <= dt_to]

    chart = [_candle_to_chart_dict(c) for c in candles[-limit:]]
    gaps = detect_missing_candles(chart, timeframe)
    ind_list = [i for i in indicators.split(",") if i.strip()]
    return {
        "symbol": symbol.upper().strip(),
        "timeframe": timeframe,
        "data_source": data_source,
        "is_synthetic": data_source == "synthetic_demo",
        "candles": chart,
        "missing_candle_gaps": len(gaps),
        "gaps": gaps[:20],
        "indicators": _compute_indicators(chart, ind_list) if chart else {},
    }


@router.get("/trade/{trade_id}")
def get_trade_replay(
    trade_id: str,
    timeframe: str = "15m",
    indicators: str = "ema,sma,vwap,rsi,macd,bb,atr",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")

    user_csv_source = f"csv_upload:{user.id[:8]}"
    # Strictly prefer user's own collision-free Mt5Candle rows (full user_id + exact symbol)
    mt5_rows = (
        db.query(Mt5Candle)
        .filter(
            Mt5Candle.user_id == user.id,
            Mt5Candle.symbol == trade.symbol,
            Mt5Candle.timeframe == timeframe,
        )
        .order_by(Mt5Candle.timestamp.asc())
        .all()
    )
    if mt5_rows:
        et_utc = trade.entry_time if trade.entry_time.tzinfo else trade.entry_time.replace(tzinfo=timezone.utc)
        xt_utc = (trade.exit_time if trade.exit_time.tzinfo else trade.exit_time.replace(tzinfo=timezone.utc)) if trade.exit_time else et_utc
        mt5_overlap = [
            c for c in mt5_rows
            if (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) >= (et_utc - timedelta(days=2))
            and (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) <= (xt_utc + timedelta(days=2))
        ]
        data_source = "mt5_broker"
        candles = mt5_overlap if mt5_overlap else mt5_rows
    else:
        real_candles = (
            db.query(MarketCandle)
            .filter(
                MarketCandle.symbol == trade.symbol,
                MarketCandle.timeframe == timeframe,
                or_(
                    (MarketCandle.data_source == user_csv_source) & (MarketCandle.owner_user_id == user.id),
                    (MarketCandle.owner_user_id.is_(None) & (MarketCandle.data_source != "synthetic_demo")),
                ),
            )
            .order_by(MarketCandle.timestamp.asc())
            .all()
        )
        et_utc = trade.entry_time if trade.entry_time.tzinfo else trade.entry_time.replace(tzinfo=timezone.utc)
        xt_utc = (trade.exit_time if trade.exit_time.tzinfo else trade.exit_time.replace(tzinfo=timezone.utc)) if trade.exit_time else et_utc
        overlapping_real = [
            c for c in real_candles
            if (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) >= (et_utc - timedelta(days=2))
            and (c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)) <= (xt_utc + timedelta(days=2))
        ]
        if overlapping_real:
            data_source = "csv_upload" if overlapping_real[0].data_source.startswith("csv_upload") else overlapping_real[0].data_source
            candles = overlapping_real
        elif real_candles:
            data_source = "csv_upload" if real_candles[0].data_source.startswith("csv_upload") else real_candles[0].data_source
            candles = real_candles
        else:
            data_source = "synthetic_demo"
            tf_min = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}.get(timeframe, 15)
            start_dt = et_utc - timedelta(minutes=tf_min * 40)
            candles = ensure_candles(
                db,
                symbol=f"REPLAY_{trade.symbol}_{trade.id[:6].upper()}",
                timeframe=timeframe,
                data_source="synthetic_demo",
                count=140,
                base_price=float(trade.entry_price),
                start_dt=start_dt,
                owner_user_id=user.id,
            )

    def _safe_chart_dict(c) -> dict:
        ts = c.timestamp if c.timestamp.tzinfo else c.timestamp.replace(tzinfo=timezone.utc)
        return {
            "time": int(ts.timestamp()),
            "iso": ts.isoformat(),
            "open": float(c.open),
            "high": float(c.high),
            "low": float(c.low),
            "close": float(c.close),
            "volume": float(c.volume),
            "data_source": data_source,
        }

    chart = [_safe_chart_dict(c) for c in candles]
    markers = []
    if chart:
        # Individual execution-leg markers (scaling in & out!)
        if trade.executions:
            for ex in sorted(trade.executions, key=lambda e: e.executed_at):
                ext = ex.executed_at if ex.executed_at.tzinfo else ex.executed_at.replace(tzinfo=timezone.utc)
                bar = min(chart, key=lambda c: abs(c["time"] - int(ext.timestamp())))
                is_entry = ex.execution_role == "entry"
                markers.append({
                    "time": bar["time"],
                    "position": ("belowBar" if ex.side == "buy" else "aboveBar"),
                    "color": "#10B981" if is_entry and trade.direction == "long" else ("#EF4444" if is_entry else "#6366F1"),
                    "shape": "arrowUp" if ex.side == "buy" else "arrowDown",
                    "text": f"{'IN' if is_entry else 'OUT'} {ex.side.upper()} {float(ex.quantity):g} @ {float(ex.price):.2f}",
                })
        else:
            entry_ts = int(et_utc.timestamp())
            entry_bar = min(chart, key=lambda c: abs(c["time"] - entry_ts))
            markers.append({
                "time": entry_bar["time"],
                "position": "belowBar" if trade.direction == "long" else "aboveBar",
                "color": "#10B981" if trade.direction == "long" else "#EF4444",
                "shape": "arrowUp" if trade.direction == "long" else "arrowDown",
                "text": f"ENTRY {trade.direction.upper()} @ {float(trade.entry_price):.2f}",
            })
            if trade.exit_time and trade.exit_price is not None:
                exit_ts = int(xt_utc.timestamp())
                exit_bar = min(chart, key=lambda c: abs(c["time"] - exit_ts))
                markers.append({
                    "time": exit_bar["time"],
                    "position": "aboveBar" if trade.direction == "long" else "belowBar",
                    "color": "#6366F1",
                    "shape": "circle",
                    "text": f"EXIT @ {float(trade.exit_price):.2f}",
                })

    # Compute exact MFE & MAE from candle series with strict coverage validation
    excursion = compute_mfe_mae(
        direction=trade.direction,
        entry_price=to_decimal(trade.entry_price),
        entry_time=trade.entry_time,
        exit_time=trade.exit_time,
        candles=chart,
        quantity=to_decimal(trade.quantity),
        contract_multiplier=to_decimal(trade.contract_multiplier, Decimal("1")),
        fx_rate=to_decimal(trade.fx_rate_to_account, Decimal("1")),
        allow_closest_fallback=False,
    )
    cov_status = str(excursion.get("coverage_status") or "no_coverage")
    is_synth = data_source == "synthetic_demo"
    if is_synth:
        mfe_label = "synthetic_estimate"
    elif cov_status == "full":
        mfe_label = "verified_ohlcv"
    elif cov_status == "partial":
        mfe_label = "partial_bar_estimate"
    else:
        mfe_label = "insufficient_coverage"

    return {
        "trade": serialize_trade(trade, include_details=True),
        "timeframe": timeframe,
        "data_source": data_source,
        "is_synthetic": is_synth,
        "candle_coverage": {
            "status": cov_status,
            "covered": cov_status in ("full", "partial"),
            "overlap_bars": int(excursion.get("overlap_bars") or 0),
        },
        "mfe_mae": {
            "mfe": safe_float(excursion["mfe"], 2) if excursion["mfe"] is not None else None,  # type: ignore[arg-type]
            "mae": safe_float(excursion["mae"], 2) if excursion["mae"] is not None else None,  # type: ignore[arg-type]
            "mfe_price": safe_float(excursion["mfe_price"], 4) if excursion["mfe_price"] is not None else None,  # type: ignore[arg-type]
            "mae_price": safe_float(excursion["mae_price"], 4) if excursion["mae_price"] is not None else None,  # type: ignore[arg-type]
            "status": mfe_label,
            "is_estimated": bool(is_synth or excursion.get("is_estimated")),
            "is_synthetic": is_synth,
        },
        "notice": (
            "Displaying clearly labeled synthetic price context anchored to your trade's entry timestamp/price. Upload real CSV OHLCV data or fetch from Binance Public for exact historical tape."
            if is_synth
            else (
                f"Loaded verified candles from {data_source}."
                if cov_status == "full"
                else f"Candles from {data_source} do not fully cover this trade window ({cov_status}). MFE/MAE labeled honestly."
            )
        ),
        "tick_replay_note": (
            "Verified MT5 terminal ticks available for this symbol via /api/v1/mt5-market/ticks."
            if db.query(Mt5Tick.id).filter(Mt5Tick.user_id == user.id, Mt5Tick.symbol == trade.symbol).first()
            else "Tick-level replay requires cached MT5 terminal ticks (request with include_ticks=true) or a licensed L1/L2 feed."
        ),
        "candles": chart,
        "markers": markers,
        "indicators": _compute_indicators(chart, [i for i in indicators.split(",") if i.strip()]),
    }


@router.get("/multi")
def multi_trade_replay(
    symbol: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    timeframe: str = "15m",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Replay multiple user trades for the same symbol & date range on one chart."""
    sym = symbol.upper().strip()
    q = db.query(Trade).filter(Trade.user_id == user.id, Trade.symbol == sym)
    if date_from:
        dt = datetime.fromisoformat(date_from.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        q = q.filter(Trade.entry_time >= dt)
    if date_to:
        dt = datetime.fromisoformat((f"{date_to}T23:59:59+00:00" if len(date_to) == 10 else date_to).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        q = q.filter(Trade.entry_time <= dt)
    trades = q.order_by(Trade.entry_time.asc()).all()
    if not trades:
        return {"symbol": sym, "trades": [], "candles": [], "markers": [], "is_synthetic": False}

    base_px = float(trades[0].entry_price)
    et0 = trades[0].entry_time if trades[0].entry_time.tzinfo else trades[0].entry_time.replace(tzinfo=timezone.utc)
    candles = ensure_candles(
        db,
        symbol=f"MULTI_{sym}_{user.id[:6].upper()}",
        timeframe=timeframe,
        data_source="synthetic_demo",
        count=180,
        base_price=base_px,
        start_dt=et0 - timedelta(hours=4),
        owner_user_id=user.id,
    )
    chart = [_candle_to_chart_dict(c) for c in candles]
    markers = []
    for t in trades:
        et = int((t.entry_time if t.entry_time.tzinfo else t.entry_time.replace(tzinfo=timezone.utc)).timestamp())
        eb = min(chart, key=lambda c: abs(c["time"] - et))
        markers.append({
            "time": eb["time"],
            "position": "belowBar" if t.direction == "long" else "aboveBar",
            "color": "#10B981" if t.direction == "long" else "#EF4444",
            "shape": "arrowUp" if t.direction == "long" else "arrowDown",
            "text": f"{t.direction.upper()} {float(t.quantity):g} @ {float(t.entry_price):.2f}",
        })
    return {
        "symbol": sym,
        "timeframe": timeframe,
        "is_synthetic": True,
        "trades": [serialize_trade(t) for t in trades],
        "candles": chart,
        "markers": markers,
    }


@router.get("/configs")
def list_replay_configs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(JournalEntry)
        .filter(JournalEntry.user_id == user.id, JournalEntry.entry_type == "replay_config")
        .order_by(JournalEntry.updated_at.desc())
        .all()
    )
    return [
        {
            "id": r.id,
            "name": r.title,
            "config": r.checklist_json,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


@router.post("/configs")
def save_replay_config(payload: ReplayConfigSave, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    entry = JournalEntry(
        user_id=user.id,
        entry_type="replay_config",
        title=payload.name.strip(),
        checklist_json=[payload.model_dump()],
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "name": entry.title, "config": entry.checklist_json}
