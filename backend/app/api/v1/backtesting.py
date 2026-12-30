"""Advanced Backtesting & Historical Simulation Engine API (Phase 5).

Upgrades:
- Immutable candle dataset snapshot per session (stored under `data_source='bt_snap:<id>'`,
  strictly owned by `user.id`, deleted when session is deleted).
- Contract multipliers per asset class & margin / buying-power check.
- Pending order cancellation (`DELETE /sessions/{id}/orders/{order_id}`).
- Partial position closing (`close_quantity` on `/close`).
- Gap-aware Stop-Loss execution (`bar_open` passed to `evaluate_sl_tp_on_bar`).
- Strictly separated from real trading records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.replay import _candle_to_chart_dict, ensure_candles
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import BacktestingSession, MarketCandle, Mt5Candle, SimulatedOrder, SimulatedTrade, User
from app.services.backtest_engine import (
    DEFAULT_MULTIPLIERS,
    apply_fill_friction,
    check_margin_available,
    compute_aggregate_reserved_margin,
    compute_simulated_pnl,
    evaluate_pending_order_on_bar,
    evaluate_sl_tp_on_bar,
)
from app.services.indicators import bollinger_bands, ema, rsi, sma, vwap
from app.services.math_engine import TradeRecord, compute_portfolio_metrics, safe_float, to_decimal

router = APIRouter(prefix="/backtesting", tags=["Backtesting & Simulation"])


class SessionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    symbol: str = "DEMO_NVDA"
    asset_class: str = "stocks"
    timeframe: str = "1h"
    data_source: str = "synthetic_demo"
    initial_balance: float = Field(default=10000.0, gt=0)
    base_price: float = Field(default=130.0, gt=0)
    total_bars: int = Field(default=200, ge=60, le=600)
    commission_per_unit: float = 0.01
    spread_bps: float = 1.0
    slippage_bps: float = 0.5
    fill_policy: str = Field(default="conservative_sl_first", pattern="^(conservative_sl_first|tp_first)$")
    strategy_id: Optional[str] = None
    notes: str = ""


class SimOrderCreate(BaseModel):
    side: str = Field(pattern="^(buy|sell)$")
    order_type: str = Field(default="market", pattern="^(market|limit|stop)$")
    quantity: float = Field(gt=0)
    limit_price: Optional[float] = None
    stop_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    leverage: float = Field(default=10.0, ge=1.0, le=100.0)


class StepRequest(BaseModel):
    bars: int = Field(default=1, ge=1, le=50)


class CloseSimTradeRequest(BaseModel):
    close_quantity: Optional[float] = Field(default=None, gt=0)


class ModifySimTradeRequest(BaseModel):
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    notes: Optional[str] = None


def _snap_source(session_id: str) -> str:
    return f"bt_snap:{session_id[:12]}"


def _get_session_candles(db: Session, s: BacktestingSession, user_id: str) -> list[MarketCandle]:
    snap_src = _snap_source(s.id)
    snaps = (
        db.query(MarketCandle)
        .filter(
            MarketCandle.symbol == s.symbol,
            MarketCandle.timeframe == s.timeframe,
            MarketCandle.data_source == snap_src,
            MarketCandle.owner_user_id == user_id,
        )
        .order_by(MarketCandle.timestamp.asc())
        .all()
    )
    if snaps:
        return snaps
    # Legacy fallback for sessions created before snapshot upgrade
    if s.data_source == "csv_upload":
        eff_source = f"csv_upload:{user_id[:8]}"
    elif s.data_source == "mt5_broker":
        eff_source = f"mt5:{user_id[:8]}"
    else:
        eff_source = s.data_source
    return ensure_candles(db, s.symbol, s.timeframe, eff_source, count=max(s.total_bars, 200), owner_user_id=user_id)


def _freeze_snapshot(db: Session, session_id: str, user_id: str, source_candles: list[MarketCandle]) -> None:
    snap_src = _snap_source(session_id)
    objs = [
        MarketCandle(
            symbol=c.symbol,
            timeframe=c.timeframe,
            timestamp=c.timestamp,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
            data_source=snap_src,
            owner_user_id=user_id,
        )
        for c in source_candles
    ]
    db.add_all(objs)
    db.flush()


def _multiplier_for(s: BacktestingSession) -> Decimal:
    return DEFAULT_MULTIPLIERS.get(s.asset_class, Decimal("1"))


def _session_state(db: Session, s: BacktestingSession, user_id: str) -> dict:
    candles = _get_session_candles(db, s, user_id)
    if candles and s.total_bars != len(candles):
        s.total_bars = len(candles)
        db.flush()

    mult = _multiplier_for(s)
    visible_idx = min(max(1, s.current_bar_index), len(candles)) if candles else 0
    # ANTI-LOOK-AHEAD: strictly slice to <= visible_idx
    visible_candles = [_candle_to_chart_dict(c) for c in candles[:visible_idx]]
    last_bar = candles[visible_idx - 1] if visible_idx > 0 else None

    orders = (
        db.query(SimulatedOrder)
        .filter(SimulatedOrder.session_id == s.id, SimulatedOrder.user_id == user_id)
        .order_by(SimulatedOrder.created_at.desc())
        .all()
    )
    sim_trades = (
        db.query(SimulatedTrade)
        .filter(SimulatedTrade.session_id == s.id, SimulatedTrade.user_id == user_id)
        .order_by(SimulatedTrade.entry_time.desc())
        .all()
    )
    closed_records = [
        TradeRecord(
            id=t.id,
            symbol=t.symbol,
            direction=t.direction,
            status=t.status,
            entry_time=t.entry_time,
            exit_time=t.exit_time,
            gross_pnl=to_decimal(t.gross_pnl),
            net_pnl=to_decimal(t.net_pnl),
            commissions=to_decimal(t.commission),
            r_multiple=t.r_multiple,
        )
        for t in sim_trades
    ]
    metrics = compute_portfolio_metrics(closed_records, initial_balance=to_decimal(s.initial_balance))

    unrealized = Decimal("0")
    cur_close = to_decimal(last_bar.close) if last_bar else Decimal("0")
    serialized_trades = []
    for t in sim_trades:
        upnl = Decimal("0")
        if t.status == "open" and last_bar:
            diff = (cur_close - to_decimal(t.entry_price)) if t.direction == "long" else (to_decimal(t.entry_price) - cur_close)
            upnl = diff * to_decimal(t.quantity) * mult
            unrealized += upnl
        serialized_trades.append({
            "id": t.id,
            "symbol": t.symbol,
            "direction": t.direction,
            "quantity": safe_float(t.quantity, 4),
            "entry_price": safe_float(t.entry_price, 4),
            "exit_price": safe_float(t.exit_price, 4),
            "stop_loss": safe_float(t.stop_loss, 4),
            "take_profit": safe_float(t.take_profit, 4),
            "entry_time": t.entry_time.isoformat() if t.entry_time else None,
            "exit_time": t.exit_time.isoformat() if t.exit_time else None,
            "commission": safe_float(t.commission, 2),
            "slippage_cost": safe_float(t.slippage_cost, 2),
            "gross_pnl": safe_float(t.gross_pnl, 2),
            "net_pnl": safe_float(t.net_pnl, 2),
            "unrealized_pnl": safe_float(upnl, 2),
            "r_multiple": safe_float(t.r_multiple, 2),
            "exit_reason": t.exit_reason,
            "status": t.status,
            "notes": t.notes,
        })

    open_trades_only = [t for t in sim_trades if t.status == "open"]
    pending_orders_only = [o for o in orders if o.status == "pending"]
    used_margin, pending_margin, total_reserved = compute_aggregate_reserved_margin(
        open_trades_only, pending_orders_only, mult
    )
    equity_with_upnl = to_decimal(s.current_balance) + unrealized
    free_margin = max(Decimal("0"), to_decimal(s.current_balance) - total_reserved)
    margin_level_pct = (
        round(float(equity_with_upnl / used_margin * Decimal("100")), 1)
        if used_margin > Decimal("0")
        else None
    )

    return {
        "session": {
            "id": s.id,
            "name": s.name,
            "symbol": s.symbol,
            "asset_class": s.asset_class,
            "contract_multiplier": float(mult),
            "timeframe": s.timeframe,
            "data_source": s.data_source,
            "is_synthetic": s.data_source == "synthetic_demo",
            "dataset_immutable": True,
            "initial_balance": safe_float(s.initial_balance, 2),
            "current_balance": safe_float(s.current_balance, 2),
            "equity_with_unrealized": safe_float(equity_with_upnl, 2),
            "unrealized_pnl": safe_float(unrealized, 2),
            "used_margin": safe_float(used_margin, 2),
            "pending_order_margin": safe_float(pending_margin, 2),
            "free_margin": safe_float(free_margin, 2),
            "margin_level_pct": margin_level_pct,
            "current_bar_index": visible_idx,
            "total_bars": len(candles),
            "commission_per_unit": safe_float(s.commission_per_unit, 4),
            "spread_bps": safe_float(s.spread_bps, 2),
            "slippage_bps": safe_float(s.slippage_bps, 2),
            "fill_policy": s.fill_policy,
            "status": s.status,
            "notes": s.notes,
            "current_price": float(cur_close) if last_bar else None,
        },
        "candles": visible_candles,
        "indicators": {
            "ema20": ema(visible_candles, 20),
            "sma50": sma(visible_candles, 50),
            "vwap": vwap(visible_candles),
            "rsi14": rsi(visible_candles, 14),
            "bollinger": bollinger_bands(visible_candles, 20, 2.0),
        } if visible_candles else {},
        "orders": [
            {
                "id": o.id,
                "side": o.side,
                "order_type": o.order_type,
                "quantity": safe_float(o.quantity, 4),
                "limit_price": safe_float(o.limit_price, 4),
                "stop_price": safe_float(o.stop_price, 4),
                "stop_loss": safe_float(o.stop_loss, 4),
                "take_profit": safe_float(o.take_profit, 4),
                "status": o.status,
                "filled_price": safe_float(o.filled_price, 4),
                "created_bar_index": o.created_bar_index,
            }
            for o in orders
        ],
        "trades": serialized_trades,
        "metrics": metrics,
        "simulation_policy": (
            "Anti-look-ahead enforced on immutable session snapshot. Gap-aware SL active. "
            f"Multiplier: {float(mult)}x. Ambiguous same-bar SL/TP policy: {s.fill_policy}."
        ),
    }


@router.get("/sessions")
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(BacktestingSession).filter(BacktestingSession.user_id == user.id).order_by(BacktestingSession.updated_at.desc()).all()
    out = []
    for s in rows:
        trades = db.query(SimulatedTrade).filter(SimulatedTrade.session_id == s.id, SimulatedTrade.user_id == user.id).all()
        closed = [t for t in trades if t.status == "closed"]
        wins = sum(1 for t in closed if to_decimal(t.net_pnl) > 0)
        net = sum((to_decimal(t.net_pnl) for t in closed), Decimal("0"))
        out.append({
            "id": s.id,
            "name": s.name,
            "symbol": s.symbol,
            "asset_class": s.asset_class,
            "timeframe": s.timeframe,
            "data_source": s.data_source,
            "initial_balance": safe_float(s.initial_balance, 2),
            "current_balance": safe_float(s.current_balance, 2),
            "net_pnl": safe_float(net, 2),
            "trades_count": len(closed),
            "win_rate": round(wins / len(closed) * 100, 1) if closed else 0.0,
            "current_bar_index": s.current_bar_index,
            "total_bars": s.total_bars,
            "status": s.status,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })
    return out


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_session(payload: SessionCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.core.entitlements import enforce_backtest_limit

    enforce_backtest_limit(db, user)
    sym = payload.symbol.strip() if payload.data_source == "mt5_broker" else payload.symbol.upper().strip()
    if payload.data_source == "mt5_broker":
        candles = (
            db.query(Mt5Candle)
            .filter(
                Mt5Candle.user_id == user.id,
                Mt5Candle.symbol == sym,
                Mt5Candle.timeframe == payload.timeframe,
            )
            .order_by(Mt5Candle.timestamp.asc())
            .all()
        )
    else:
        eff_source = f"csv_upload:{user.id[:8]}" if payload.data_source == "csv_upload" else payload.data_source
        candles = ensure_candles(
            db, sym, payload.timeframe, eff_source,
            count=payload.total_bars, base_price=payload.base_price, owner_user_id=user.id,
        )
    if not candles:
        raise HTTPException(
            status_code=400,
            detail=f"No candles found for {sym} ({payload.timeframe}, source={payload.data_source}). Upload OHLCV CSV, fetch market data, or choose synthetic_demo.",
        )
    s = BacktestingSession(
        user_id=user.id,
        strategy_id=payload.strategy_id,
        name=payload.name.strip(),
        symbol=sym,
        asset_class=payload.asset_class,
        timeframe=payload.timeframe,
        data_source=payload.data_source,
        initial_balance=to_decimal(payload.initial_balance),
        current_balance=to_decimal(payload.initial_balance),
        current_bar_index=min(40, len(candles)),
        total_bars=len(candles),
        commission_per_unit=to_decimal(payload.commission_per_unit),
        spread_bps=to_decimal(payload.spread_bps),
        slippage_bps=to_decimal(payload.slippage_bps),
        fill_policy=payload.fill_policy,
        status="active",
        notes=payload.notes,
    )
    db.add(s)
    db.flush()
    _freeze_snapshot(db, s.id, user.id, candles)
    db.commit()
    db.refresh(s)
    return _session_state(db, s, user.id)


@router.get("/sessions/{session_id}")
def get_session(session_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Backtesting session not found.")
    return _session_state(db, s, user.id)


@router.post("/sessions/{session_id}/orders", status_code=status.HTTP_201_CREATED)
def place_order(
    session_id: str,
    payload: SimOrderCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    candles = _get_session_candles(db, s, user.id)
    if not candles or s.current_bar_index < 1:
        raise HTTPException(status_code=400, detail="No active candle available.")
    bar = candles[min(s.current_bar_index - 1, len(candles) - 1)]

    mult = _multiplier_for(s)
    open_trades = (
        db.query(SimulatedTrade)
        .filter(SimulatedTrade.session_id == s.id, SimulatedTrade.user_id == user.id, SimulatedTrade.status == "open")
        .all()
    )
    pending_orders = (
        db.query(SimulatedOrder)
        .filter(SimulatedOrder.session_id == s.id, SimulatedOrder.user_id == user.id, SimulatedOrder.status == "pending")
        .all()
    )
    _, _, already_reserved = compute_aggregate_reserved_margin(open_trades, pending_orders, mult)
    ref_px = to_decimal(payload.limit_price or payload.stop_price or bar.close)
    ok_margin, req_margin = check_margin_available(
        available_balance=to_decimal(s.current_balance),
        price=ref_px,
        quantity=to_decimal(payload.quantity),
        multiplier=mult,
        leverage=to_decimal(payload.leverage),
        already_reserved_margin=already_reserved,
    )
    if not ok_margin:
        free_now = max(Decimal("0"), to_decimal(s.current_balance) - already_reserved)
        raise HTTPException(
            status_code=400,
            detail=(
                f"Insufficient aggregate buying power: required ${float(req_margin):,.2f}, "
                f"free margin ${float(free_now):,.2f} (reserved ${float(already_reserved):,.2f}, leverage {payload.leverage}x)."
            ),
        )

    order = SimulatedOrder(
        user_id=user.id,
        session_id=s.id,
        symbol=s.symbol,
        side=payload.side,
        order_type=payload.order_type,
        quantity=to_decimal(payload.quantity),
        limit_price=to_decimal(payload.limit_price) if payload.limit_price else None,
        stop_price=to_decimal(payload.stop_price) if payload.stop_price else None,
        stop_loss=to_decimal(payload.stop_loss) if payload.stop_loss else None,
        take_profit=to_decimal(payload.take_profit) if payload.take_profit else None,
        leverage=to_decimal(payload.leverage),
        reserved_margin=req_margin,
        created_bar_index=s.current_bar_index - 1,
        status="pending",
    )
    db.add(order)

    if payload.order_type == "market":
        fill_p, slip_unit = apply_fill_friction(to_decimal(bar.close), payload.side, s.spread_bps, s.slippage_bps)
        order.status = "filled"
        order.filled_price = fill_p
        order.filled_bar_index = s.current_bar_index - 1
        order.filled_at = bar.timestamp

        sim_t = SimulatedTrade(
            user_id=user.id,
            session_id=s.id,
            symbol=s.symbol,
            direction="long" if payload.side == "buy" else "short",
            quantity=to_decimal(payload.quantity),
            entry_price=fill_p,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            entry_time=bar.timestamp,
            entry_bar_index=s.current_bar_index - 1,
            slippage_cost=slip_unit * to_decimal(payload.quantity) * mult,
            leverage=to_decimal(payload.leverage),
            reserved_margin=req_margin,
            status="open",
        )
        db.add(sim_t)

    db.commit()
    return _session_state(db, s, user.id)


@router.delete("/sessions/{session_id}/orders/{order_id}")
def cancel_pending_order(
    session_id: str,
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = (
        db.query(SimulatedOrder)
        .filter(SimulatedOrder.id == order_id, SimulatedOrder.session_id == session_id, SimulatedOrder.user_id == user.id)
        .first()
    )
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status != "pending":
        raise HTTPException(status_code=400, detail=f"Cannot cancel order with status '{order.status}'.")
    order.status = "cancelled"
    db.commit()
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    return _session_state(db, s, user.id)  # type: ignore[arg-type]


@router.post("/sessions/{session_id}/step")
def step_session(
    session_id: str,
    payload: StepRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    candles = _get_session_candles(db, s, user.id)
    mult = _multiplier_for(s)

    for _ in range(payload.bars):
        if s.current_bar_index >= len(candles):
            s.status = "completed"
            break
        bar = candles[s.current_bar_index]
        s.current_bar_index += 1

        pending = (
            db.query(SimulatedOrder)
            .filter(SimulatedOrder.session_id == s.id, SimulatedOrder.user_id == user.id, SimulatedOrder.status == "pending")
            .all()
        )
        for o in pending:
            trigger = evaluate_pending_order_on_bar(
                o.side, o.order_type, o.limit_price, o.stop_price,
                to_decimal(bar.high), to_decimal(bar.low), to_decimal(bar.open),
            )
            if trigger is not None:
                cur_open = (
                    db.query(SimulatedTrade)
                    .filter(SimulatedTrade.session_id == s.id, SimulatedTrade.user_id == user.id, SimulatedTrade.status == "open")
                    .all()
                )
                cur_pend = (
                    db.query(SimulatedOrder)
                    .filter(SimulatedOrder.session_id == s.id, SimulatedOrder.user_id == user.id, SimulatedOrder.status == "pending")
                    .all()
                )
                _, _, other_reserved = compute_aggregate_reserved_margin(cur_open, cur_pend, mult, exclude_order_id=o.id)
                fill_p, slip_unit = apply_fill_friction(trigger, o.side, s.spread_bps, s.slippage_bps)
                ok_fill_margin, fill_req_margin = check_margin_available(
                    available_balance=to_decimal(s.current_balance),
                    price=fill_p,
                    quantity=to_decimal(o.quantity),
                    multiplier=mult,
                    leverage=to_decimal(getattr(o, "leverage", Decimal("10")), Decimal("10")),
                    already_reserved_margin=other_reserved,
                )
                if not ok_fill_margin:
                    o.status = "rejected_margin"
                    o.reserved_margin = Decimal("0")
                    db.flush()
                    continue
                o.status = "filled"
                o.filled_price = fill_p
                o.filled_bar_index = s.current_bar_index - 1
                o.filled_at = bar.timestamp
                o.reserved_margin = fill_req_margin
                db.add(SimulatedTrade(
                    user_id=user.id,
                    session_id=s.id,
                    symbol=s.symbol,
                    direction="long" if o.side == "buy" else "short",
                    quantity=to_decimal(o.quantity),
                    entry_price=fill_p,
                    stop_loss=o.stop_loss,
                    take_profit=o.take_profit,
                    entry_time=bar.timestamp,
                    entry_bar_index=s.current_bar_index - 1,
                    slippage_cost=slip_unit * to_decimal(o.quantity) * mult,
                    leverage=to_decimal(getattr(o, "leverage", Decimal("10")), Decimal("10")),
                    reserved_margin=fill_req_margin,
                    status="open",
                ))
        db.flush()

        open_trades = (
            db.query(SimulatedTrade)
            .filter(SimulatedTrade.session_id == s.id, SimulatedTrade.user_id == user.id, SimulatedTrade.status == "open")
            .all()
        )
        for t in open_trades:
            exit_p, reason = evaluate_sl_tp_on_bar(
                t.direction, t.stop_loss, t.take_profit,
                to_decimal(bar.high), to_decimal(bar.low), s.fill_policy,
                bar_open=to_decimal(bar.open),
            )
            if exit_p is not None and reason:
                close_side = "sell" if t.direction == "long" else "buy"
                adj_exit, slip_unit = apply_fill_friction(exit_p, close_side, s.spread_bps, s.slippage_bps)
                pnl = compute_simulated_pnl(
                    t.direction, to_decimal(t.entry_price), adj_exit, to_decimal(t.quantity),
                    to_decimal(s.commission_per_unit), t.stop_loss,
                    slippage_cost=to_decimal(t.slippage_cost) + slip_unit * to_decimal(t.quantity) * mult,
                    contract_multiplier=mult,
                )
                t.exit_price = adj_exit
                t.exit_time = bar.timestamp
                t.exit_bar_index = s.current_bar_index - 1
                t.commission = pnl["commission"]  # type: ignore[assignment]
                t.slippage_cost = pnl["slippage_cost"]  # type: ignore[assignment]
                t.gross_pnl = pnl["gross_pnl"]  # type: ignore[assignment]
                t.net_pnl = pnl["net_pnl"]  # type: ignore[assignment]
                t.r_multiple = pnl["r_multiple"]
                t.exit_reason = reason
                t.status = "closed"
                s.current_balance = to_decimal(s.current_balance) + to_decimal(pnl["net_pnl"])

    db.commit()
    return _session_state(db, s, user.id)


@router.post("/sessions/{session_id}/trades/{trade_id}/close")
def close_simulated_trade(
    session_id: str,
    trade_id: str,
    payload: Optional[CloseSimTradeRequest] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    t = db.query(SimulatedTrade).filter(SimulatedTrade.id == trade_id, SimulatedTrade.session_id == session_id, SimulatedTrade.user_id == user.id).first()
    if not s or not t:
        raise HTTPException(status_code=404, detail="Session or simulated trade not found.")
    if t.status != "open":
        raise HTTPException(status_code=400, detail="Trade is already closed.")

    candles = _get_session_candles(db, s, user.id)
    bar = candles[min(s.current_bar_index - 1, len(candles) - 1)]
    mult = _multiplier_for(s)
    orig_qty = to_decimal(t.quantity)
    close_qty = to_decimal(payload.close_quantity) if (payload and payload.close_quantity) else orig_qty
    if close_qty > orig_qty:
        raise HTTPException(status_code=400, detail="close_quantity exceeds open position quantity.")

    close_side = "sell" if t.direction == "long" else "buy"
    adj_exit, slip_unit = apply_fill_friction(to_decimal(bar.close), close_side, s.spread_bps, s.slippage_bps)

    if close_qty < orig_qty:
        # Partial close: spawn closed slice & keep remainder open
        ratio = close_qty / orig_qty
        pnl = compute_simulated_pnl(
            t.direction, to_decimal(t.entry_price), adj_exit, close_qty,
            to_decimal(s.commission_per_unit), t.stop_loss,
            slippage_cost=to_decimal(t.slippage_cost) * ratio + slip_unit * close_qty * mult,
            contract_multiplier=mult,
        )
        closed_slice = SimulatedTrade(
            user_id=user.id,
            session_id=s.id,
            symbol=t.symbol,
            direction=t.direction,
            quantity=close_qty,
            entry_price=t.entry_price,
            exit_price=adj_exit,
            stop_loss=t.stop_loss,
            take_profit=t.take_profit,
            entry_time=t.entry_time,
            exit_time=bar.timestamp,
            entry_bar_index=t.entry_bar_index,
            exit_bar_index=s.current_bar_index - 1,
            commission=pnl["commission"],  # type: ignore[arg-type]
            slippage_cost=pnl["slippage_cost"],  # type: ignore[arg-type]
            gross_pnl=pnl["gross_pnl"],  # type: ignore[arg-type]
            net_pnl=pnl["net_pnl"],  # type: ignore[arg-type]
            r_multiple=pnl["r_multiple"],
            exit_reason="partial_close",
            status="closed",
            notes=t.notes,
        )
        t.quantity = orig_qty - close_qty
        t.slippage_cost = to_decimal(t.slippage_cost) * (Decimal("1") - ratio)
        t.reserved_margin = to_decimal(t.reserved_margin) * (Decimal("1") - ratio)
        db.add(closed_slice)
        s.current_balance = to_decimal(s.current_balance) + to_decimal(pnl["net_pnl"])
    else:
        pnl = compute_simulated_pnl(
            t.direction, to_decimal(t.entry_price), adj_exit, orig_qty,
            to_decimal(s.commission_per_unit), t.stop_loss,
            slippage_cost=to_decimal(t.slippage_cost) + slip_unit * orig_qty * mult,
            contract_multiplier=mult,
        )
        t.exit_price = adj_exit
        t.exit_time = bar.timestamp
        t.exit_bar_index = s.current_bar_index - 1
        t.commission = pnl["commission"]  # type: ignore[assignment]
        t.slippage_cost = pnl["slippage_cost"]  # type: ignore[assignment]
        t.gross_pnl = pnl["gross_pnl"]  # type: ignore[assignment]
        t.net_pnl = pnl["net_pnl"]  # type: ignore[assignment]
        t.r_multiple = pnl["r_multiple"]
        t.exit_reason = "manual"
        t.status = "closed"
        s.current_balance = to_decimal(s.current_balance) + to_decimal(pnl["net_pnl"])

    db.commit()
    return _session_state(db, s, user.id)


@router.patch("/sessions/{session_id}/trades/{trade_id}")
def modify_simulated_trade(
    session_id: str,
    trade_id: str,
    payload: ModifySimTradeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    t = db.query(SimulatedTrade).filter(SimulatedTrade.id == trade_id, SimulatedTrade.session_id == session_id, SimulatedTrade.user_id == user.id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Simulated trade not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if k in ("stop_loss", "take_profit"):
            setattr(t, k, to_decimal(v) if v is not None else None)
        else:
            setattr(t, k, v)
    db.commit()
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    return _session_state(db, s, user.id)  # type: ignore[arg-type]


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(BacktestingSession).filter(BacktestingSession.id == session_id, BacktestingSession.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    # Clean up immutable snapshot candles owned by this user
    db.query(MarketCandle).filter(
        MarketCandle.data_source == _snap_source(s.id),
        MarketCandle.owner_user_id == user.id,
    ).delete(synchronize_session=False)
    db.delete(s)
    db.commit()
    return {"ok": True}


@router.get("/analytics")
def backtesting_analytics(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sessions = db.query(BacktestingSession).filter(BacktestingSession.user_id == user.id).all()
    trades = db.query(SimulatedTrade).filter(SimulatedTrade.user_id == user.id).all()
    records = [
        TradeRecord(
            id=t.id,
            symbol=t.symbol,
            direction=t.direction,
            status=t.status,
            entry_time=t.entry_time,
            exit_time=t.exit_time,
            gross_pnl=to_decimal(t.gross_pnl),
            net_pnl=to_decimal(t.net_pnl),
            commissions=to_decimal(t.commission),
            r_multiple=t.r_multiple,
        )
        for t in trades
    ]
    init_total = sum((to_decimal(s.initial_balance) for s in sessions), Decimal("0"))
    metrics = compute_portfolio_metrics(records, initial_balance=init_total)
    return {
        "session_count": len(sessions),
        "metrics": metrics,
        "sessions_summary": [
            {
                "id": s.id,
                "name": s.name,
                "symbol": s.symbol,
                "asset_class": s.asset_class,
                "timeframe": s.timeframe,
                "data_source": s.data_source,
                "initial_balance": safe_float(s.initial_balance, 2),
                "current_balance": safe_float(s.current_balance, 2),
                "return_pct": round((float(s.current_balance) - float(s.initial_balance)) / float(s.initial_balance) * 100, 2) if float(s.initial_balance) > 0 else 0.0,
            }
            for s in sessions
        ],
    }
