"""Dedicated, decimal-safe Trading Mathematics & Quantitative Analytics Engine.

Metric Definitions (v2 — Audited & Cash-Flow-Neutral):
------------------------------------------------------
- Gross P&L (Long):          (Exit - Entry) * ClosedQty * ContractMultiplier * FxRate
- Gross P&L (Short):         (Entry - Exit) * ClosedQty * ContractMultiplier * FxRate
- Commission Allocation:     On partial closes, entry commissions/fees are allocated
                             proportionally by (closed_qty / total_entry_qty); exit
                             commissions/fees are charged in full as realized.
- Position Reversal:         When exit quantity exceeds open FIFO lots, the excess
                             quantity is flagged (`over_exit_detected=True`,
                             `reversal_qty`, `reversal_side`) rather than dropped.
- Net P&L:                   Gross P&L - Allocated Trading Costs
- Realized vs Unrealized:    Only closed portion contributes to Gross/Net P&L and realized metrics.
- Breakeven:                 |Net P&L| <= breakeven_threshold (default 0.01)
- Win Rate (%):              Winning Closed Trades / Total Closed Trades * 100
- Day Win Rate (%):          Winning Trading Days / Total Trading Days * 100 (timezone-aware)
- Profit Factor:             Sum(Winning Trade Net P&L) / |Sum(Losing Trade Net P&L)|
                             Returns None when Gross Loss == 0 and Gross Profit > 0.
- Win/Loss Ratio:            Avg Winning Trade / |Avg Losing Trade|
- Expectancy:                Sum(Net P&L of Closed Trades) / Total Closed Trades
- Initial Risk:              |Entry - StopLoss| * Qty * ContractMultiplier * FxRate
- R-Multiple:                Realized Net P&L / Allocated Initial Risk
- Planned R:R:               |ProfitTarget - Entry| / |Entry - StopLoss|
- ROI (%):                   Net P&L / (Entry * ClosedQty * ContractMultiplier * FxRate) * 100
- Unitized NAV (TWR):        Starts at 1.0000; deposits/withdrawals add/redeem units at
                             current NAV so cash flows NEVER distort drawdown or returns!
- Max Drawdown ($):          Maximum peak-to-trough decline in cumulative realized trade P&L
                             (strictly cash-flow-neutral).
- Max Drawdown (%):          Maximum peak-to-trough percentage decline in the unitized NAV index
                             (strictly cash-flow-neutral; withdrawals never inflate DD%).
- Average Drawdown ($):      Mean of underwater cumulative-P&L drawdown observations.
- Sharpe Ratio:              Annualized mean(Modified Dietz daily return) / sample std * sqrt(252).
- Sortino Ratio:             Annualized mean(Modified Dietz daily return) / downside dev (MAR=0) * sqrt(252).
- MFE / MAE:                 Calculated accurately from OHLCV candles inside trade window.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from math import sqrt
from typing import Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")


def to_decimal(value: object, default: Decimal = ZERO) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value if value.is_finite() else default
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else default
    except (InvalidOperation, ValueError, TypeError):
        return default


def q4(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def safe_float(value: Optional[Decimal], ndigits: int = 4) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), ndigits)


def _to_tz(dt: datetime, tz_name: str = "UTC") -> datetime:
    utc_dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    try:
        return utc_dt.astimezone(ZoneInfo(tz_name))
    except Exception:
        return utc_dt.astimezone(timezone.utc)


def convert_currency(
    amount: Decimal | float | int | str,
    from_currency: str,
    to_currency: str,
    fx_rates_to_usd: Mapping[str, Decimal | float | str],
) -> Decimal:
    """Decimal-safe currency conversion using a map of currency -> USD value per 1 unit.

    Example: fx_rates_to_usd = {"USD": 1, "EUR": 1.08, "INR": 0.0119}
    """
    amt = to_decimal(amount)
    src = from_currency.upper().strip()
    dst = to_currency.upper().strip()
    if src == dst:
        return q4(amt)
    if src not in fx_rates_to_usd:
        raise ValueError(f"Missing FX rate for source currency: {src}")
    if dst not in fx_rates_to_usd:
        raise ValueError(f"Missing FX rate for target currency: {dst}")
    src_usd = to_decimal(fx_rates_to_usd[src])
    dst_usd = to_decimal(fx_rates_to_usd[dst])
    if src_usd <= ZERO or dst_usd <= ZERO:
        raise ValueError("FX rates must be strictly positive.")
    amount_in_usd = amt * src_usd
    return q4(amount_in_usd / dst_usd)


def compute_mfe_mae(
    direction: str,
    entry_price: Decimal,
    entry_time: datetime,
    exit_time: Optional[datetime],
    candles: Sequence[dict],
    quantity: Decimal = ONE,
    contract_multiplier: Decimal = ONE,
    fx_rate: Decimal = ONE,
    allow_closest_fallback: bool = False,
) -> dict[str, Optional[Decimal | str | int | bool]]:
    """Calculate Maximum Favorable Excursion (MFE) and Maximum Adverse Excursion (MAE)
    in account currency from OHLCV candles strictly overlapping [entry_time, exit_time].

    Never fabricates MFE/MAE from unrelated bars outside the trade window when
    `allow_closest_fallback=False` (default).
    """
    if not candles:
        return {
            "mfe": None, "mae": None, "mfe_price": None, "mae_price": None,
            "coverage_status": "no_candles", "overlap_bars": 0, "is_estimated": True,
        }

    et = int((entry_time if entry_time.tzinfo else entry_time.replace(tzinfo=timezone.utc)).timestamp())
    xt = int((exit_time if exit_time.tzinfo else exit_time.replace(tzinfo=timezone.utc)).timestamp()) if exit_time else None

    window = [c for c in candles if c["time"] >= et and (xt is None or c["time"] <= xt)]
    is_estimated = False
    coverage_status = "full"
    if not window:
        if not allow_closest_fallback:
            return {
                "mfe": None, "mae": None, "mfe_price": None, "mae_price": None,
                "coverage_status": "no_coverage", "overlap_bars": 0, "is_estimated": True,
            }
        closest = min(candles, key=lambda c: abs(c["time"] - et))
        window = [closest]
        is_estimated = True
        coverage_status = "fallback_closest_bar"
    elif xt is not None:
        first_bar = min(c["time"] for c in window)
        last_bar = max(c["time"] for c in window)
        if first_bar > et + 3600 or last_bar < xt - 3600:
            coverage_status = "partial"
            is_estimated = True

    ep = to_decimal(entry_price)
    qty = to_decimal(quantity, ONE)
    mult = to_decimal(contract_multiplier, ONE)
    fx = to_decimal(fx_rate, ONE)

    max_high = max(to_decimal(c["high"]) for c in window)
    min_low = min(to_decimal(c["low"]) for c in window)

    if direction.lower() == "long":
        mfe_per_unit = max(ZERO, max_high - ep)
        mae_per_unit = max(ZERO, ep - min_low)
        mfe_price = max_high
        mae_price = min_low
    else:
        mfe_per_unit = max(ZERO, ep - min_low)
        mae_per_unit = max(ZERO, max_high - ep)
        mfe_price = min_low
        mae_price = max_high

    return {
        "mfe": q4(mfe_per_unit * qty * mult * fx),
        "mae": q4(-(mae_per_unit * qty * mult * fx)),
        "mfe_price": q4(mfe_price),
        "mae_price": q4(mae_price),
        "coverage_status": coverage_status,
        "overlap_bars": len(window),
        "is_estimated": is_estimated,
    }


@dataclass
class ExecutionInput:
    side: str  # buy | sell
    executed_at: datetime
    price: Decimal
    quantity: Decimal
    commission: Decimal = ZERO
    fee: Decimal = ZERO
    swap: Decimal = ZERO
    execution_role: str = ""  # optional override: entry | exit


@dataclass
class ReconstructedTradeMetrics:
    direction: str
    status: str  # open | closed | partial
    entry_time: datetime
    exit_time: Optional[datetime]
    entry_price: Decimal
    exit_price: Optional[Decimal]
    total_entry_qty: Decimal
    closed_qty: Decimal
    open_qty: Decimal
    commissions: Decimal
    fees: Decimal
    swap_charges: Decimal
    allocated_commissions: Decimal
    allocated_fees: Decimal
    allocated_swap: Decimal
    unallocated_costs: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal
    unrealized_pnl: Decimal
    roi_percent: Optional[Decimal]
    initial_risk: Optional[Decimal]
    planned_rr: Optional[Decimal]
    r_multiple: Optional[Decimal]
    holding_duration_seconds: Optional[int]
    over_exit_detected: bool = False
    reversal_qty: Decimal = ZERO
    reversal_side: Optional[str] = None
    reversal_avg_price: Optional[Decimal] = None


def compute_single_trade_metrics(
    direction: str,
    entry_price: Decimal,
    exit_price: Optional[Decimal],
    quantity: Decimal,
    contract_multiplier: Decimal = ONE,
    fx_rate: Decimal = ONE,
    stop_loss: Optional[Decimal] = None,
    profit_target: Optional[Decimal] = None,
    commissions: Decimal = ZERO,
    fees: Decimal = ZERO,
    swap_charges: Decimal = ZERO,
    entry_time: Optional[datetime] = None,
    exit_time: Optional[datetime] = None,
    open_quantity: Optional[Decimal] = None,
    explicit_initial_risk: Optional[Decimal] = None,
    mark_price: Optional[Decimal] = None,
) -> dict[str, Optional[Decimal] | Optional[int] | str]:
    """Compute exact decimal-safe metrics for a single trade."""
    direction = direction.lower().strip()
    if direction not in ("long", "short"):
        raise ValueError(f"Invalid direction: {direction}")

    qty = to_decimal(quantity)
    mult = to_decimal(contract_multiplier, ONE)
    fx = to_decimal(fx_rate, ONE)
    ep = to_decimal(entry_price)
    xp = to_decimal(exit_price) if exit_price is not None else None
    comm = to_decimal(commissions)
    fee = to_decimal(fees)
    swap = to_decimal(swap_charges)
    open_q = to_decimal(open_quantity) if open_quantity is not None else (ZERO if xp is not None else qty)
    if open_q < ZERO:
        open_q = ZERO
    if open_q > qty:
        open_q = qty
    closed_q = qty - open_q

    total_costs = comm + fee + swap
    gross_pnl = ZERO
    net_pnl = ZERO
    unrealized_pnl = ZERO
    status = "open"

    if closed_q > ZERO and xp is not None:
        if direction == "long":
            gross_pnl = (xp - ep) * closed_q * mult * fx
        else:
            gross_pnl = (ep - xp) * closed_q * mult * fx
        alloc_ratio = (closed_q / qty) if qty > ZERO else ONE
        allocated_costs = total_costs * alloc_ratio if open_q > ZERO else total_costs
        net_pnl = gross_pnl - allocated_costs
        status = "closed" if open_q == ZERO else "partial"
    else:
        net_pnl = -total_costs if total_costs > ZERO else ZERO
        status = "open"

    if open_q > ZERO and mark_price is not None:
        mp = to_decimal(mark_price)
        if direction == "long":
            unrealized_pnl = (mp - ep) * open_q * mult * fx
        else:
            unrealized_pnl = (ep - mp) * open_q * mult * fx

    initial_risk: Optional[Decimal] = None
    if explicit_initial_risk is not None and to_decimal(explicit_initial_risk) > ZERO:
        initial_risk = to_decimal(explicit_initial_risk)
    elif stop_loss is not None:
        sl = to_decimal(stop_loss)
        risk_per_unit = abs(ep - sl)
        if risk_per_unit > ZERO and qty > ZERO:
            initial_risk = risk_per_unit * qty * mult * fx

    planned_rr: Optional[Decimal] = None
    if stop_loss is not None and profit_target is not None:
        sl = to_decimal(stop_loss)
        pt = to_decimal(profit_target)
        risk_dist = abs(ep - sl)
        reward_dist = abs(pt - ep)
        if risk_dist > ZERO:
            planned_rr = q4(reward_dist / risk_dist)

    r_multiple: Optional[Decimal] = None
    if status == "closed" and initial_risk is not None and initial_risk > ZERO:
        r_multiple = q4(net_pnl / initial_risk)
    elif status == "partial" and initial_risk is not None and initial_risk > ZERO and qty > ZERO:
        scaled_risk = initial_risk * (closed_q / qty)
        if scaled_risk > ZERO:
            r_multiple = q4(net_pnl / scaled_risk)

    roi_percent: Optional[Decimal] = None
    notional = ep * (closed_q if closed_q > ZERO else qty) * mult * fx
    if status in ("closed", "partial") and notional > ZERO:
        roi_percent = q4((net_pnl / notional) * HUNDRED)

    holding_duration_seconds: Optional[int] = None
    if entry_time is not None and exit_time is not None:
        et = entry_time if entry_time.tzinfo else entry_time.replace(tzinfo=timezone.utc)
        xt = exit_time if exit_time.tzinfo else exit_time.replace(tzinfo=timezone.utc)
        holding_duration_seconds = max(0, int((xt - et).total_seconds()))

    return {
        "status": status,
        "gross_pnl": q4(gross_pnl),
        "net_pnl": q4(net_pnl),
        "unrealized_pnl": q4(unrealized_pnl),
        "roi_percent": roi_percent,
        "initial_risk": q4(initial_risk) if initial_risk is not None else None,
        "planned_rr": planned_rr,
        "r_multiple": r_multiple,
        "holding_duration_seconds": holding_duration_seconds,
        "open_quantity": open_q,
    }


def reconstruct_trade_from_executions(
    executions: Sequence[ExecutionInput],
    contract_multiplier: Decimal = ONE,
    fx_rate: Decimal = ONE,
    stop_loss: Optional[Decimal] = None,
    profit_target: Optional[Decimal] = None,
    direction_hint: Optional[str] = None,
    mark_price: Optional[Decimal] = None,
) -> ReconstructedTradeMetrics:
    """Reconstruct weighted-average entry/exit, proportional partial-close commission
    allocation, unrealized P&L on remaining open lots, FIFO realized P&L, and
    position-reversal / oversized-exit detection."""
    if not executions:
        raise ValueError("At least one execution is required to reconstruct a trade")

    ordered = sorted(executions, key=lambda e: e.executed_at)
    first_side = ordered[0].side.lower().strip()
    if direction_hint and direction_hint.lower() in ("long", "short"):
        direction = direction_hint.lower()
    else:
        direction = "long" if first_side == "buy" else "short"

    entry_side = "buy" if direction == "long" else "sell"
    reversal_side_label = "short" if direction == "long" else "long"
    mult = to_decimal(contract_multiplier, ONE)
    fx = to_decimal(fx_rate, ONE)

    open_lots: list[list[Decimal]] = []  # [remaining_qty, price]
    total_entry_qty = ZERO
    total_entry_notional = ZERO
    matched_exit_qty = ZERO
    matched_exit_notional = ZERO
    gross_pnl = ZERO

    entry_comm = ZERO
    entry_fee = ZERO
    entry_swap = ZERO
    exit_comm = ZERO
    exit_fee = ZERO
    exit_swap = ZERO

    reversal_qty = ZERO
    reversal_notional = ZERO
    over_exit_detected = False
    last_exit_time: Optional[datetime] = None

    for ex in ordered:
        side = ex.side.lower().strip()
        role = ex.execution_role.lower().strip() if ex.execution_role else ("entry" if side == entry_side else "exit")
        qty = to_decimal(ex.quantity)
        price = to_decimal(ex.price)
        comm = to_decimal(ex.commission)
        fee = to_decimal(ex.fee)
        swap = to_decimal(ex.swap)

        if qty <= ZERO:
            continue

        if role == "entry":
            open_lots.append([qty, price])
            total_entry_qty += qty
            total_entry_notional += qty * price
            entry_comm += comm
            entry_fee += fee
            entry_swap += swap
        else:
            remaining_to_close = qty
            last_exit_time = ex.executed_at
            qty_matched_here = ZERO

            while remaining_to_close > ZERO and open_lots:
                lot_qty, lot_price = open_lots[0]
                matched = min(lot_qty, remaining_to_close)
                if direction == "long":
                    gross_pnl += (price - lot_price) * matched * mult * fx
                else:
                    gross_pnl += (lot_price - price) * matched * mult * fx
                lot_qty -= matched
                remaining_to_close -= matched
                qty_matched_here += matched
                matched_exit_qty += matched
                matched_exit_notional += matched * price
                if lot_qty <= ZERO:
                    open_lots.pop(0)
                else:
                    open_lots[0][0] = lot_qty

            # Split exit commission proportionally if this fill reverses the position
            match_ratio = (qty_matched_here / qty) if qty > ZERO else ZERO
            exit_comm += comm * match_ratio
            exit_fee += fee * match_ratio
            exit_swap += swap * match_ratio

            if remaining_to_close > ZERO:
                over_exit_detected = True
                reversal_qty += remaining_to_close
                reversal_notional += remaining_to_close * price

    avg_entry = (total_entry_notional / total_entry_qty) if total_entry_qty > ZERO else ordered[0].price
    avg_exit = (matched_exit_notional / matched_exit_qty) if matched_exit_qty > ZERO else None
    open_qty = sum((lot[0] for lot in open_lots), ZERO)
    closed_qty = max(ZERO, total_entry_qty - open_qty)

    # Exact proportional entry cost allocation for partial closes
    entry_alloc_ratio = (closed_qty / total_entry_qty) if total_entry_qty > ZERO else ZERO
    allocated_comm = entry_comm * entry_alloc_ratio + exit_comm
    allocated_fee = entry_fee * entry_alloc_ratio + exit_fee
    allocated_swap = entry_swap * entry_alloc_ratio + exit_swap

    total_comm = entry_comm + exit_comm
    total_fee = entry_fee + exit_fee
    total_swap = entry_swap + exit_swap
    total_costs = total_comm + total_fee + total_swap
    allocated_costs = allocated_comm + allocated_fee + allocated_swap
    unallocated_costs = max(ZERO, total_costs - allocated_costs)

    unrealized_pnl = ZERO
    if open_qty > ZERO and mark_price is not None:
        mp = to_decimal(mark_price)
        for lot_qty, lot_price in open_lots:
            if direction == "long":
                unrealized_pnl += (mp - lot_price) * lot_qty * mult * fx
            else:
                unrealized_pnl += (lot_price - mp) * lot_qty * mult * fx

    if closed_qty > ZERO:
        status = "closed" if open_qty == ZERO else "partial"
        net_pnl = gross_pnl - (total_costs if status == "closed" else allocated_costs)
    else:
        status = "open"
        net_pnl = ZERO  # Keep entry costs separated until realized on close

    initial_risk: Optional[Decimal] = None
    if stop_loss is not None and total_entry_qty > ZERO:
        risk_per_unit = abs(avg_entry - to_decimal(stop_loss))
        if risk_per_unit > ZERO:
            initial_risk = risk_per_unit * total_entry_qty * mult * fx

    planned_rr: Optional[Decimal] = None
    if stop_loss is not None and profit_target is not None:
        r_dist = abs(avg_entry - to_decimal(stop_loss))
        if r_dist > ZERO:
            planned_rr = q4(abs(to_decimal(profit_target) - avg_entry) / r_dist)

    r_multiple: Optional[Decimal] = None
    if initial_risk is not None and initial_risk > ZERO and closed_qty > ZERO:
        denom = initial_risk if status == "closed" else initial_risk * entry_alloc_ratio
        if denom > ZERO:
            r_multiple = q4(net_pnl / denom)

    roi_percent: Optional[Decimal] = None
    notional = avg_entry * closed_qty * mult * fx
    if closed_qty > ZERO and notional > ZERO:
        roi_percent = q4((net_pnl / notional) * HUNDRED)

    holding_duration_seconds: Optional[int] = None
    if last_exit_time is not None:
        et = ordered[0].executed_at
        xt = last_exit_time
        et = et if et.tzinfo else et.replace(tzinfo=timezone.utc)
        xt = xt if xt.tzinfo else xt.replace(tzinfo=timezone.utc)
        holding_duration_seconds = max(0, int((xt - et).total_seconds()))

    return ReconstructedTradeMetrics(
        direction=direction,
        status=status,
        entry_time=ordered[0].executed_at,
        exit_time=last_exit_time,
        entry_price=avg_entry.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP),
        exit_price=avg_exit.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP) if avg_exit is not None else None,
        total_entry_qty=total_entry_qty,
        closed_qty=closed_qty,
        open_qty=open_qty,
        commissions=q4(total_comm),
        fees=q4(total_fee),
        swap_charges=q4(total_swap),
        allocated_commissions=q4(allocated_comm),
        allocated_fees=q4(allocated_fee),
        allocated_swap=q4(allocated_swap),
        unallocated_costs=q4(unallocated_costs),
        gross_pnl=q4(gross_pnl),
        net_pnl=q4(net_pnl),
        unrealized_pnl=q4(unrealized_pnl),
        roi_percent=roi_percent,
        initial_risk=q4(initial_risk) if initial_risk is not None else None,
        planned_rr=planned_rr,
        r_multiple=r_multiple,
        holding_duration_seconds=holding_duration_seconds,
        over_exit_detected=over_exit_detected,
        reversal_qty=reversal_qty,
        reversal_side=reversal_side_label if over_exit_detected else None,
        reversal_avg_price=(reversal_notional / reversal_qty).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP) if reversal_qty > ZERO else None,
    )


@dataclass
class TradeRecord:
    id: str
    symbol: str
    direction: str
    status: str
    entry_time: datetime
    exit_time: Optional[datetime]
    gross_pnl: Decimal
    net_pnl: Decimal
    commissions: Decimal = ZERO
    fees: Decimal = ZERO
    swap_charges: Decimal = ZERO
    r_multiple: Optional[Decimal] = None
    planned_rr: Optional[Decimal] = None
    holding_duration_seconds: Optional[int] = None
    strategy_id: Optional[str] = None
    trading_session: str = "regular"
    asset_class: str = "stocks"
    unrealized_pnl: Decimal = ZERO


@dataclass
class CashFlowRecord:
    occurred_at: datetime
    tx_type: str  # deposit | withdrawal | adjustment | fee
    amount: Decimal


def reconcile_account_balance(
    initial_balance: Decimal,
    recorded_balance: Decimal,
    trades: Sequence[TradeRecord],
    cash_flows: Sequence[CashFlowRecord] = (),
) -> dict:
    """Verify exact mathematical reconciliation between initial balance, cash flows,
    realized P&L, unrealized P&L, and recorded current balance."""
    init = to_decimal(initial_balance)
    rec = to_decimal(recorded_balance)
    net_cf = ZERO
    for cf in cash_flows:
        amt = to_decimal(cf.amount)
        if cf.tx_type in ("withdrawal", "fee") and amt > ZERO:
            amt = -amt
        net_cf += amt
    realized_net = sum((to_decimal(t.net_pnl) for t in trades if t.status in ("closed", "partial")), ZERO)
    unrealized = sum((to_decimal(t.unrealized_pnl) for t in trades if t.status in ("open", "partial")), ZERO)
    expected = q2(init + net_cf + realized_net)
    delta = q2(rec - expected)
    return {
        "initial_balance": safe_float(q2(init), 2),
        "net_cash_flows": safe_float(q2(net_cf), 2),
        "realized_net_pnl": safe_float(q2(realized_net), 2),
        "unrealized_pnl": safe_float(q2(unrealized), 2),
        "expected_balance": safe_float(expected, 2),
        "recorded_balance": safe_float(q2(rec), 2),
        "equity_with_unrealized": safe_float(q2(expected + unrealized), 2),
        "discrepancy": safe_float(delta, 2),
        "is_reconciled": abs(delta) <= Decimal("0.01"),
    }


def compute_portfolio_metrics(
    trades: Sequence[TradeRecord],
    initial_balance: Decimal = ZERO,
    cash_flows: Sequence[CashFlowRecord] = (),
    breakeven_threshold: Decimal = Decimal("0.01"),
    display_tz: str = "UTC",
) -> dict:
    """Calculate comprehensive, cash-flow-neutral portfolio, risk, streak, and equity metrics."""
    be_thresh = abs(to_decimal(breakeven_threshold, Decimal("0.01")))
    init_bal = to_decimal(initial_balance)

    closed = [t for t in trades if t.status in ("closed", "partial")]
    open_trades = [t for t in trades if t.status == "open"]

    def _sort_key(t: TradeRecord) -> datetime:
        dt = t.exit_time or t.entry_time
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    closed_sorted = sorted(closed, key=_sort_key)

    winners: list[TradeRecord] = []
    losers: list[TradeRecord] = []
    breakevens: list[TradeRecord] = []

    gross_pnl_total = ZERO
    net_pnl_total = ZERO
    gross_profit = ZERO
    gross_loss_abs = ZERO
    commissions_total = ZERO
    fees_total = ZERO
    swap_total = ZERO
    r_values: list[Decimal] = []
    rr_values: list[Decimal] = []
    durations: list[int] = []

    for t in trades:
        commissions_total += to_decimal(t.commissions)
        fees_total += to_decimal(t.fees)
        swap_total += to_decimal(t.swap_charges)

    for t in closed_sorted:
        gp = to_decimal(t.gross_pnl)
        np = to_decimal(t.net_pnl)
        gross_pnl_total += gp
        net_pnl_total += np

        if np > be_thresh:
            winners.append(t)
            gross_profit += np
        elif np < -be_thresh:
            losers.append(t)
            gross_loss_abs += abs(np)
        else:
            breakevens.append(t)

        if t.r_multiple is not None:
            r_values.append(to_decimal(t.r_multiple))
        if t.planned_rr is not None:
            rr_values.append(to_decimal(t.planned_rr))
        if t.holding_duration_seconds is not None and t.holding_duration_seconds >= 0:
            durations.append(t.holding_duration_seconds)

    total_closed = len(closed_sorted)
    win_count = len(winners)
    loss_count = len(losers)
    be_count = len(breakevens)

    win_rate = q2((Decimal(win_count) / Decimal(total_closed)) * HUNDRED) if total_closed > 0 else ZERO
    profit_factor: Optional[Decimal] = None
    if gross_loss_abs > ZERO:
        profit_factor = q2(gross_profit / gross_loss_abs)
    elif gross_profit > ZERO:
        profit_factor = None

    avg_win = q2(gross_profit / Decimal(win_count)) if win_count > 0 else ZERO
    avg_loss = q2(-(gross_loss_abs / Decimal(loss_count))) if loss_count > 0 else ZERO
    win_loss_ratio: Optional[Decimal] = (
        q2(avg_win / abs(avg_loss)) if loss_count > 0 and avg_loss != ZERO else None
    )
    expectancy = q2(net_pnl_total / Decimal(total_closed)) if total_closed > 0 else ZERO
    avg_r = q2(sum(r_values, ZERO) / Decimal(len(r_values))) if r_values else None
    avg_rr = q2(sum(rr_values, ZERO) / Decimal(len(rr_values))) if rr_values else None
    total_r = q2(sum(r_values, ZERO)) if r_values else None
    avg_duration_sec = int(sum(durations) / len(durations)) if durations else 0

    # Timezone-aware daily aggregation
    daily_map: dict[str, dict] = defaultdict(lambda: {"net_pnl": ZERO, "gross_pnl": ZERO, "trades": 0, "wins": 0, "losses": 0})
    for t in closed_sorted:
        dt_local = _to_tz(_sort_key(t), display_tz)
        day_key = dt_local.date().isoformat()
        daily_map[day_key]["net_pnl"] += to_decimal(t.net_pnl)
        daily_map[day_key]["gross_pnl"] += to_decimal(t.gross_pnl)
        daily_map[day_key]["trades"] += 1
        if to_decimal(t.net_pnl) > be_thresh:
            daily_map[day_key]["wins"] += 1
        elif to_decimal(t.net_pnl) < -be_thresh:
            daily_map[day_key]["losses"] += 1

    trading_days = len(daily_map)
    win_days = sum(1 for d in daily_map.values() if d["net_pnl"] > be_thresh)
    loss_days = sum(1 for d in daily_map.values() if d["net_pnl"] < -be_thresh)
    day_win_rate = q2((Decimal(win_days) / Decimal(trading_days)) * HUNDRED) if trading_days > 0 else ZERO

    best_day = None
    worst_day = None
    if daily_map:
        best_k, best_v = max(daily_map.items(), key=lambda kv: kv[1]["net_pnl"])
        worst_k, worst_v = min(daily_map.items(), key=lambda kv: kv[1]["net_pnl"])
        best_day = {"date": best_k, "net_pnl": safe_float(best_v["net_pnl"], 2), "trades": best_v["trades"]}
        worst_day = {"date": worst_k, "net_pnl": safe_float(worst_v["net_pnl"], 2), "trades": worst_v["trades"]}

    # Streaks
    max_win_streak = 0
    max_loss_streak = 0
    cur_win = 0
    cur_loss = 0
    for t in closed_sorted:
        np = to_decimal(t.net_pnl)
        if np > be_thresh:
            cur_win += 1
            cur_loss = 0
            max_win_streak = max(max_win_streak, cur_win)
        elif np < -be_thresh:
            cur_loss += 1
            cur_win = 0
            max_loss_streak = max(max_loss_streak, cur_loss)
        else:
            cur_win = 0
            cur_loss = 0

    current_streak_type = "win" if cur_win > 0 else ("loss" if cur_loss > 0 else "none")
    current_streak_count = cur_win if cur_win > 0 else (cur_loss if cur_loss > 0 else 0)

    # Cash-flow-neutral equity & unitized NAV (Time-Weighted Return)
    events: list[tuple[datetime, int, str, Decimal, str]] = []
    for cf in cash_flows:
        dt = cf.occurred_at if cf.occurred_at.tzinfo else cf.occurred_at.replace(tzinfo=timezone.utc)
        signed = to_decimal(cf.amount)
        if cf.tx_type in ("withdrawal", "fee") and signed > ZERO:
            signed = -signed
        events.append((dt, 0, "cash_flow", signed, cf.tx_type))
    for t in closed_sorted:
        dt = _sort_key(t)
        events.append((dt, 1, "trade", to_decimal(t.net_pnl), t.symbol))
    events.sort(key=lambda e: (e[0], e[1]))

    equity = init_bal
    cum_pnl = ZERO
    peak_cum_pnl = ZERO
    max_drawdown = ZERO
    drawdowns: list[Decimal] = []

    # Unitized NAV: avoids withdrawals ever looking like trading drawdowns!
    units = init_bal if init_bal > ZERO else ZERO
    nav = ONE
    peak_nav = ONE
    max_drawdown_pct = ZERO

    equity_curve: list[dict] = []
    daily_cash_flow: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for dt, _order, kind, amount, label in events:
        local_day = _to_tz(dt, display_tz).date().isoformat()
        if kind == "cash_flow":
            equity += amount
            daily_cash_flow[local_day] += amount
            if nav > ZERO:
                units += amount / nav
                if units < ZERO:
                    units = ZERO
        else:
            equity += amount
            cum_pnl += amount
            if units > ZERO:
                nav = max(ZERO, equity / units)
            elif init_bal == ZERO:
                # Account with 0 initial balance fallback
                nav = ONE

        # Cash-flow-neutral dollar drawdown measured on cumulative trading P&L
        if cum_pnl > peak_cum_pnl:
            peak_cum_pnl = cum_pnl
        dd = peak_cum_pnl - cum_pnl
        if dd > max_drawdown:
            max_drawdown = dd
        if dd > ZERO:
            drawdowns.append(dd)

        # Cash-flow-neutral % drawdown measured on unitized NAV
        if nav > peak_nav:
            peak_nav = nav
        if units > ZERO and peak_nav > ZERO:
            dd_pct = ((peak_nav - nav) / peak_nav) * HUNDRED
        else:
            # Fallback if no capital base exists
            dd_pct = ZERO
        if dd_pct > max_drawdown_pct:
            max_drawdown_pct = dd_pct

        equity_curve.append({
            "timestamp": dt.isoformat(),
            "date": local_day,
            "equity": safe_float(equity, 2),
            "cumulative_pnl": safe_float(cum_pnl, 2),
            "nav_index": safe_float(nav, 4),
            "drawdown": safe_float(-dd, 2),
            "drawdown_pct": safe_float(-dd_pct, 2),
            "event_type": kind,
            "label": label,
        })

    avg_drawdown = q2(sum(drawdowns, ZERO) / Decimal(len(drawdowns))) if drawdowns else ZERO
    twr_return_pct = safe_float((nav - ONE) * HUNDRED, 2) if units > ZERO else None

    # Modified Dietz daily returns for cash-flow-adjusted Sharpe & Sortino
    sorted_days = sorted(daily_map.keys())
    daily_returns: list[float] = []
    running_eq = float(init_bal)
    for d in sorted_days:
        day_pnl = float(daily_map[d]["net_pnl"])
        cf = float(daily_cash_flow.get(d, ZERO))
        denom = running_eq + (cf * 0.5)
        if denom > 0:
            daily_returns.append(day_pnl / denom)
        running_eq += day_pnl + cf

    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    if len(daily_returns) >= 2:
        mean_r = sum(daily_returns) / len(daily_returns)
        var = sum((r - mean_r) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        std = sqrt(var)
        if std > 0:
            sharpe_ratio = round((mean_r / std) * sqrt(252), 2)
        downside = [min(0.0, r) for r in daily_returns]
        down_var = sum(r ** 2 for r in downside) / len(daily_returns)
        down_std = sqrt(down_var)
        if down_std > 0:
            sortino_ratio = round((mean_r / down_std) * sqrt(252), 2)

    daily_pnl_series = [
        {
            "date": d,
            "net_pnl": safe_float(daily_map[d]["net_pnl"], 2),
            "gross_pnl": safe_float(daily_map[d]["gross_pnl"], 2),
            "trades": daily_map[d]["trades"],
            "wins": daily_map[d]["wins"],
            "losses": daily_map[d]["losses"],
        }
        for d in sorted_days
    ]

    monthly_map: dict[str, dict] = defaultdict(lambda: {"net_pnl": ZERO, "trades": 0, "wins": 0})
    for d in sorted_days:
        m = d[:7]
        monthly_map[m]["net_pnl"] += daily_map[d]["net_pnl"]
        monthly_map[m]["trades"] += daily_map[d]["trades"]
        monthly_map[m]["wins"] += daily_map[d]["wins"]
    monthly_series = [
        {
            "month": m,
            "net_pnl": safe_float(v["net_pnl"], 2),
            "trades": v["trades"],
            "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] > 0 else 0.0,
        }
        for m, v in sorted(monthly_map.items())
    ]

    largest_win = max((to_decimal(t.net_pnl) for t in winners), default=ZERO)
    largest_loss = min((to_decimal(t.net_pnl) for t in losers), default=ZERO)
    total_unrealized = sum((to_decimal(t.unrealized_pnl) for t in open_trades), ZERO)

    return {
        "total_trades": len(trades),
        "closed_trades": total_closed,
        "open_trades": len(open_trades),
        "winning_trades": win_count,
        "losing_trades": loss_count,
        "breakeven_trades": be_count,
        "win_rate": safe_float(win_rate, 2) or 0.0,
        "trading_days": trading_days,
        "winning_days": win_days,
        "losing_days": loss_days,
        "day_win_rate": safe_float(day_win_rate, 2) or 0.0,
        "gross_pnl": safe_float(gross_pnl_total, 2) or 0.0,
        "net_pnl": safe_float(net_pnl_total, 2) or 0.0,
        "unrealized_pnl": safe_float(total_unrealized, 2) or 0.0,
        "gross_profit": safe_float(gross_profit, 2) or 0.0,
        "gross_loss": safe_float(-gross_loss_abs, 2) or 0.0,
        "profit_factor": safe_float(profit_factor, 2),
        "profit_factor_infinite": gross_loss_abs == ZERO and gross_profit > ZERO,
        "avg_win": safe_float(avg_win, 2) or 0.0,
        "avg_loss": safe_float(avg_loss, 2) or 0.0,
        "largest_win": safe_float(largest_win, 2) or 0.0,
        "largest_loss": safe_float(largest_loss, 2) or 0.0,
        "win_loss_ratio": safe_float(win_loss_ratio, 2),
        "expectancy": safe_float(expectancy, 2) or 0.0,
        "avg_r_multiple": safe_float(avg_r, 2),
        "total_r_multiple": safe_float(total_r, 2),
        "avg_planned_rr": safe_float(avg_rr, 2),
        "total_commissions": safe_float(commissions_total, 2) or 0.0,
        "total_fees": safe_float(fees_total, 2) or 0.0,
        "total_swap": safe_float(swap_total, 2) or 0.0,
        "total_costs": safe_float(commissions_total + fees_total + swap_total, 2) or 0.0,
        "initial_balance": safe_float(init_bal, 2) or 0.0,
        "current_balance": safe_float(equity, 2) or 0.0,
        "twr_return_pct": twr_return_pct,
        "max_drawdown": safe_float(max_drawdown, 2) or 0.0,
        "max_drawdown_pct": safe_float(max_drawdown_pct, 2) or 0.0,
        "avg_drawdown": safe_float(avg_drawdown, 2) or 0.0,
        "sharpe_ratio": sharpe_ratio,
        "sortino_ratio": sortino_ratio,
        "max_win_streak": max_win_streak,
        "max_loss_streak": max_loss_streak,
        "current_streak_type": current_streak_type,
        "current_streak_count": current_streak_count,
        "avg_holding_duration_seconds": avg_duration_sec,
        "best_day": best_day,
        "worst_day": worst_day,
        "equity_curve": equity_curve,
        "daily_pnl": daily_pnl_series,
        "monthly_performance": monthly_series,
        "display_timezone": display_tz,
    }


def compute_radar_scores(metrics: dict, adherence_pct: Optional[float] = None) -> list[dict]:
    win_rate = float(metrics.get("win_rate") or 0)
    pf = metrics.get("profit_factor")
    pf_score = 100.0 if metrics.get("profit_factor_infinite") else min(100.0, max(0.0, float(pf or 0) / 3.0 * 100.0))
    wl = float(metrics.get("win_loss_ratio") or 0)
    wl_score = min(100.0, max(0.0, wl / 3.0 * 100.0))
    dd_pct = float(metrics.get("max_drawdown_pct") or 0)
    risk_score = max(0.0, min(100.0, 100.0 - dd_pct * 3.0))
    day_wr = float(metrics.get("day_win_rate") or 0)
    consistency_score = max(0.0, min(100.0, day_wr))
    discipline_score = float(adherence_pct) if adherence_pct is not None else min(100.0, max(30.0, risk_score * 0.6 + consistency_score * 0.4))

    return [
        {"metric": "Win Rate", "score": round(win_rate, 1), "fullMark": 100},
        {"metric": "Profit Factor", "score": round(pf_score, 1), "fullMark": 100},
        {"metric": "Avg Win/Loss", "score": round(wl_score, 1), "fullMark": 100},
        {"metric": "Recovery", "score": round(risk_score, 1), "fullMark": 100},
        {"metric": "Consistency", "score": round(consistency_score, 1), "fullMark": 100},
        {"metric": "Discipline", "score": round(discipline_score, 1), "fullMark": 100},
    ]
