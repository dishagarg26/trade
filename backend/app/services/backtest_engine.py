"""Backtesting & Simulation Engine.

EXECUTION & ANTI-LOOK-AHEAD POLICY:
-----------------------------------
1. Only candles at index <= current_bar_index are visible to the user & chart.
2. Market orders fill on the current bar's close adjusted by half-spread + slippage.
3. Pending Limit / Stop orders are evaluated strictly on *future* bars when advancing.
4. Ambiguous SL/TP rule (both Stop-Loss and Take-Profit touched inside the same candle):
   - Default policy `conservative_sl_first`: assumes Stop-Loss triggers first (worst-case).
   - Optional policy `tp_first`: assumes Take-Profit triggers first.
   Both outcomes are recorded transparently in `exit_reason` (`sl_tp_ambiguous_sl` / `sl_tp_ambiguous_tp`).
5. Execution costs (commission_per_unit, spread_bps, slippage_bps) are deducted from Net P&L.
6. Simulated trades are stored exclusively in `simulated_trades` and never mixed with real trades.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from math import sin
import random
from typing import Optional

from app.services.math_engine import ZERO, q4, to_decimal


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
        # Gentle regime wave + random walk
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
    """Return (filled_price, slippage_spread_cost_per_unit)."""
    bps_total = (to_decimal(spread_bps) / Decimal("2") + to_decimal(slippage_bps)) / Decimal("10000")
    cost_per_unit = reference_price * bps_total
    if side.lower() == "buy":
        return _d8(reference_price + cost_per_unit), cost_per_unit
    return _d8(max(Decimal("0.00000001"), reference_price - cost_per_unit)), cost_per_unit


def evaluate_sl_tp_on_bar(
    direction: str,
    stop_loss: Optional[Decimal],
    take_profit: Optional[Decimal],
    bar_high: Decimal,
    bar_low: Decimal,
    fill_policy: str = "conservative_sl_first",
) -> tuple[Optional[Decimal], Optional[str]]:
    """Determine if SL or TP triggers inside a single bar, handling ambiguity explicitly."""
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
    """Check if a limit or stop order triggers on a bar; return raw trigger fill price."""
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
) -> dict[str, Optional[Decimal]]:
    if direction == "long":
        gross = (exit_price - entry_price) * quantity
    else:
        gross = (entry_price - exit_price) * quantity
    # Entry + exit commission
    commission = commission_per_unit * quantity * Decimal("2")
    net = gross - commission
    r_mult: Optional[Decimal] = None
    if stop_loss is not None:
        risk = abs(entry_price - stop_loss) * quantity
        if risk > ZERO:
            r_mult = q4(net / risk)
    return {
        "gross_pnl": q4(gross),
        "commission": q4(commission),
        "slippage_cost": q4(slippage_cost),
        "net_pnl": q4(net),
        "r_multiple": r_mult,
    }
