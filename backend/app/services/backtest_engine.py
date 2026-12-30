"""Backtesting & Simulation Engine (v2 — Gap-Aware, Multipliers, Margin, Partial Close).

EXECUTION & ANTI-LOOK-AHEAD POLICY:
-----------------------------------
1. Immutable dataset snapshots are frozen at session start.
2. Only candles at index <= current_bar_index are visible to the user & chart.
3. Market orders fill on the current bar's close adjusted by half-spread + slippage.
4. Pending Limit / Stop orders are evaluated strictly on future bars when advancing.
5. Gap-aware Stop-Loss execution:
   - Long SL: if bar opens at or below stop_loss, fill at bar.open (worst-case gap!).
   - Short SL: if bar opens at or above stop_loss, fill at bar.open (worst-case gap!).
6. Ambiguous same-bar SL/TP rule:
   - Default `conservative_sl_first`: Stop-Loss fills first (`sl_tp_ambiguous_sl`).
   - Optional `tp_first`: Take-Profit fills first (`sl_tp_ambiguous_tp`).
7. Margin / buying power check validates notional / leverage against available balance.
8. Contract multipliers scale notional, P&L, and margin accurately for futures/options/FX.
9. Simulated trades live exclusively in `simulated_trades` (never mixed with real trades).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from math import sin
import random
from typing import Optional

from app.services.math_engine import ZERO, q4, to_decimal

DEFAULT_MULTIPLIERS: dict[str, Decimal] = {
    "stocks": Decimal("1"),
    "crypto": Decimal("1"),
    "cfd": Decimal("1"),
    "indian_equity": Decimal("1"),
    "futures": Decimal("50"),
    "options": Decimal("100"),
    "forex": Decimal("10000"),
    "indian_fno": Decimal("25"),
}


def _d8(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def generate_synthetic_candles(
    symbol: str,
    timeframe: str = "1h",
    count: int = 240,
    base_price: float = 100.0,
    seed: int = 42,
    start_dt: Optional[datetime] = None,
) -> list[dict]:
    """Generate clearly-labeled synthetic OHLCV candles for offline simulation/testing only."""
    rng = random.Random(f"{symbol}-{timeframe}-{seed}")
    tf_minutes = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}.get(timeframe, 60)
    if start_dt is None:
        start_dt = datetime(2025, 6, 1, 9, 0, tzinfo=timezone.utc)
    vol_scale = {"1m": 0.0018, "5m": 0.0032, "15m": 0.0045, "1h": 0.0085, "4h": 0.015, "1d": 0.022}.get(timeframe, 0.0085)

    candles = []
    price = base_price
    for i in range(count):
        ts = start_dt + timedelta(minutes=tf_minutes * i)
        drift = sin(i / 18.0) * vol_scale * 0.35
        ret = rng.gauss(drift, vol_scale)
        open_p = price
        close_p = max(open_p * 0.25, open_p * (1.0 + ret))
        wick_up = abs(rng.gauss(0, vol_scale * 0.55)) * max(open_p, close_p)
        wick_dn = abs(rng.gauss(0, vol_scale * 0.55)) * min(open_p, close_p)
        high_p = max(open_p, close_p) + wick_up
        low_p = max(0.01, min(open_p, close_p) - wick_dn)
        volume = round(rng.uniform(800, 9500) * (1 + abs(ret) / vol_scale), 2)
        candles.append({
            "timestamp": ts,
            "open": Decimal(str(round(open_p, 4))),
            "high": Decimal(str(round(high_p, 4))),
            "low": Decimal(str(round(low_p, 4))),
            "close": Decimal(str(round(close_p, 4))),
            "volume": Decimal(str(volume)),
        })
        price = close_p
    return candles


def apply_fill_friction(
    reference_price: Decimal,
    side: str,
    spread_bps: Decimal,
    slippage_bps: Decimal,
) -> tuple[Decimal, Decimal]:
    bps_total = (to_decimal(spread_bps) / Decimal("2") + to_decimal(slippage_bps)) / Decimal("10000")
    cost_per_unit = reference_price * bps_total
    if side.lower() == "buy":
        return _d8(reference_price + cost_per_unit), cost_per_unit
    return _d8(max(Decimal("0.00000001"), reference_price - cost_per_unit)), cost_per_unit


def check_margin_available(
    available_balance: Decimal,
    price: Decimal,
    quantity: Decimal,
    multiplier: Decimal = Decimal("1"),
    leverage: Decimal = Decimal("10"),
    already_reserved_margin: Decimal = ZERO,
) -> tuple[bool, Decimal]:
    """Check whether required margin <= free buying power (available_balance - already_reserved_margin)."""
    lev = max(Decimal("1"), to_decimal(leverage, Decimal("10")))
    notional = to_decimal(price) * to_decimal(quantity) * to_decimal(multiplier, Decimal("1"))
    required_margin = q4(notional / lev)
    free_margin = max(ZERO, to_decimal(available_balance) - max(ZERO, to_decimal(already_reserved_margin)))
    return required_margin <= free_margin, required_margin


def compute_aggregate_reserved_margin(
    open_trades: list,
    pending_orders: list,
    multiplier: Decimal = Decimal("1"),
    exclude_order_id: Optional[str] = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Compute (open_position_margin, pending_order_margin, total_reserved_margin)."""
    open_margin = ZERO
    for t in open_trades:
        stored = to_decimal(getattr(t, "reserved_margin", ZERO))
        if stored > ZERO:
            open_margin += stored
        else:
            lev = max(Decimal("1"), to_decimal(getattr(t, "leverage", Decimal("10")), Decimal("10")))
            open_margin += q4(to_decimal(t.entry_price) * to_decimal(t.quantity) * multiplier / lev)

    pending_margin = ZERO
    for o in pending_orders:
        if exclude_order_id and getattr(o, "id", None) == exclude_order_id:
            continue
        stored = to_decimal(getattr(o, "reserved_margin", ZERO))
        if stored > ZERO:
            pending_margin += stored
        else:
            ref_px = to_decimal(getattr(o, "limit_price", None) or getattr(o, "stop_price", None) or ZERO)
            lev = max(Decimal("1"), to_decimal(getattr(o, "leverage", Decimal("10")), Decimal("10")))
            if ref_px > ZERO:
                pending_margin += q4(ref_px * to_decimal(o.quantity) * multiplier / lev)

    return q4(open_margin), q4(pending_margin), q4(open_margin + pending_margin)


def evaluate_sl_tp_on_bar(
    direction: str,
    stop_loss: Optional[Decimal],
    take_profit: Optional[Decimal],
    bar_high: Decimal,
    bar_low: Decimal,
    fill_policy: str = "conservative_sl_first",
    bar_open: Optional[Decimal] = None,
) -> tuple[Optional[Decimal], Optional[str]]:
    """Determine if SL or TP triggers inside a single bar, with gap-aware SL fill
    and explicit same-bar ambiguity resolution."""
    # Gap-aware Stop-Loss check when bar_open is provided
    if bar_open is not None and stop_loss is not None:
        if direction == "long" and bar_open <= stop_loss:
            return bar_open, "stop_loss_gap"
        if direction == "short" and bar_open >= stop_loss:
            return bar_open, "stop_loss_gap"

    if direction == "long":
        sl_hit = stop_loss is not None and bar_low <= stop_loss
        tp_hit = take_profit is not None and bar_high >= take_profit
    else:
        sl_hit = stop_loss is not None and bar_high >= stop_loss
        tp_hit = take_profit is not None and bar_low <= take_profit

    if sl_hit and tp_hit:
        if fill_policy == "tp_first":
            return take_profit, "sl_tp_ambiguous_tp"
        return stop_loss, "sl_tp_ambiguous_sl"
    if sl_hit:
        return stop_loss, "stop_loss"
    if tp_hit:
        return take_profit, "take_profit"
    return None, None


def evaluate_pending_order_on_bar(
    side: str,
    order_type: str,
    limit_price: Optional[Decimal],
    stop_price: Optional[Decimal],
    bar_high: Decimal,
    bar_low: Decimal,
    bar_open: Decimal,
) -> Optional[Decimal]:
    side = side.lower()
    ot = order_type.lower()
    if ot == "limit" and limit_price is not None:
        if side == "buy" and bar_low <= limit_price:
            return min(bar_open, limit_price)
        if side == "sell" and bar_high >= limit_price:
            return max(bar_open, limit_price)
    elif ot == "stop" and stop_price is not None:
        if side == "buy" and bar_high >= stop_price:
            return max(bar_open, stop_price)
        if side == "sell" and bar_low <= stop_price:
            return min(bar_open, stop_price)
    return None


def compute_simulated_pnl(
    direction: str,
    entry_price: Decimal,
    exit_price: Decimal,
    quantity: Decimal,
    commission_per_unit: Decimal,
    stop_loss: Optional[Decimal] = None,
    slippage_cost: Decimal = ZERO,
    contract_multiplier: Decimal = Decimal("1"),
) -> dict[str, Optional[Decimal]]:
    mult = to_decimal(contract_multiplier, Decimal("1"))
    if direction == "long":
        gross = (exit_price - entry_price) * quantity * mult
    else:
        gross = (entry_price - exit_price) * quantity * mult
    commission = commission_per_unit * quantity * Decimal("2")
    net = gross - commission
    r_mult: Optional[Decimal] = None
    if stop_loss is not None:
        risk = abs(entry_price - stop_loss) * quantity * mult
        if risk > ZERO:
            r_mult = q4(net / risk)
    return {
        "gross_pnl": q4(gross),
        "commission": q4(commission),
        "slippage_cost": q4(slippage_cost),
        "net_pnl": q4(net),
        "r_multiple": r_mult,
    }
