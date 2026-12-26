"""Dedicated, decimal-safe Trading Mathematics & Quantitative Analytics Engine.

Metric Definitions:
-------------------
- Gross P&L (Long):  (Exit - Entry) * ClosedQty * ContractMultiplier * FxRate
- Gross P&L (Short): (Entry - Exit) * ClosedQty * ContractMultiplier * FxRate
- Trading Costs:     Commissions + Fees + Swap Charges
- Net P&L:           Gross P&L - Trading Costs
- Realized vs Unrealized: Only closed portion contributes to Gross/Net P&L and realized metrics.
- Breakeven:         |Net P&L| <= breakeven_threshold (default 0.01)
- Win Rate (%):      Winning Closed Trades / Total Closed Trades * 100
- Day Win Rate (%):  Winning Trading Days / Total Trading Days * 100
- Profit Factor:     Sum(Winning Trade Net P&L) / |Sum(Losing Trade Net P&L)|
                     Returns None (undefined / infinity sentinel) if Gross Loss == 0 and Gross Profit > 0.
- Win/Loss Ratio:    Avg Winning Trade / |Avg Losing Trade|
- Expectancy:        Sum(Net P&L of Closed Trades) / Total Closed Trades
                     Equivalently: (Win% * AvgWin) - (Loss% * |AvgLoss|) for closed trades (including BE in denom)
- Initial Risk:      |Entry - StopLoss| * Qty * ContractMultiplier * FxRate (if stop_loss provided)
- R-Multiple:        Realized Net P&L / Initial Risk (None if Initial Risk missing or zero)
- Planned R:R:       |ProfitTarget - Entry| / |Entry - StopLoss|
- ROI (%):           Net P&L / (Entry * Qty * ContractMultiplier * FxRate) * 100
- Equity Curve:      Starts at sum(initial_balance), applies cash flows (deposits/withdrawals) and realized Net P&L chronologically.
- Max Drawdown:      Maximum peak-to-trough decline in account equity (absolute & percent).
- Average Drawdown:  Mean of all underwater drawdown values (points where equity < running peak).
- Sharpe Ratio:      Annualized mean(daily_return) / std(daily_return, ddof=1) * sqrt(252) (Rf = 0 default).
- Sortino Ratio:     Annualized mean(daily_return) / downside_deviation * sqrt(252).
- MFE / MAE:         Optional excursion values computed from candles when available or stored per trade.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, date, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from math import sqrt
from typing import Iterable, Optional, Sequence

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")


def to_decimal(value: object, default: Decimal = ZERO) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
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
    gross_pnl: Decimal
    net_pnl: Decimal
    unrealized_pnl: Decimal
    roi_percent: Optional[Decimal]
    initial_risk: Optional[Decimal]
    planned_rr: Optional[Decimal]
    r_multiple: Optional[Decimal]
    holding_duration_seconds: Optional[int]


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
        net_pnl = gross_pnl - total_costs
        status = "closed" if open_q == ZERO else "partial"
    else:
        # Open trade: trading costs already incurred stay separated from unrealized P&L
        net_pnl = -total_costs if total_costs > ZERO else ZERO
        status = "open"

    if open_q > ZERO and mark_price is not None:
        mp = to_decimal(mark_price)
        if direction == "long":
            unrealized_pnl = (mp - ep) * open_q * mult * fx
        else:
            unrealized_pnl = (ep - mp) * open_q * mult * fx

    # Initial Risk & R-Multiple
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

    # ROI % on notional entry value
    roi_percent: Optional[Decimal] = None
    notional = ep * (closed_q if closed_q > ZERO else qty) * mult * fx
    if status in ("closed", "partial") and notional > ZERO:
        roi_percent = q4((net_pnl / notional) * HUNDRED)

    # Holding duration
    holding_duration_seconds: Optional[int] = None
    if entry_time is not None and exit_time is not None:
        et = entry_time if entry_time.tzinfo else entry_time.replace(tzinfo=timezone.utc)
        xt = exit_time if exit_time.tzinfo else exit_time.replace(tzinfo=timezone.utc)
        delta = int((xt - et).total_seconds())
        holding_duration_seconds = max(0, delta)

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
) -> ReconstructedTradeMetrics:
    """Reconstruct weighted-average entry/exit, partial closes, scaling in/out, and FIFO P&L."""
    if not executions:
        raise ValueError("At least one execution is required to reconstruct a trade")

    ordered = sorted(executions, key=lambda e: e.executed_at)
    first_side = ordered[0].side.lower().strip()
    if direction_hint and direction_hint.lower() in ("long", "short"):
        direction = direction_hint.lower()
    else:
        direction = "long" if first_side == "buy" else "short"

    entry_side = "buy" if direction == "long" else "sell"
    mult = to_decimal(contract_multiplier, ONE)
    fx = to_decimal(fx_rate, ONE)

    # FIFO lot tracking for exact realized P&L on partial closes & scaling
    open_lots: list[list[Decimal]] = []  # [remaining_qty, price]
    total_entry_qty = ZERO
    total_entry_notional = ZERO
    total_exit_qty = ZERO
    total_exit_notional = ZERO
    gross_pnl = ZERO
    commissions = ZERO
    fees = ZERO
    swap_charges = ZERO
    last_exit_time: Optional[datetime] = None

    for ex in ordered:
        side = ex.side.lower().strip()
        role = ex.execution_role.lower().strip() if ex.execution_role else ("entry" if side == entry_side else "exit")
        qty = to_decimal(ex.quantity)
        price = to_decimal(ex.price)
        commissions += to_decimal(ex.commission)
        fees += to_decimal(ex.fee)
        swap_charges += to_decimal(ex.swap)

        if qty <= ZERO:
            continue

        if role == "entry":
            open_lots.append([qty, price])
            total_entry_qty += qty
            total_entry_notional += qty * price
        else:
            # Close FIFO against open lots
            remaining_to_close = qty
            total_exit_qty += qty
            total_exit_notional += qty * price
            last_exit_time = ex.executed_at
            while remaining_to_close > ZERO and open_lots:
                lot_qty, lot_price = open_lots[0]
                matched = min(lot_qty, remaining_to_close)
                if direction == "long":
                    gross_pnl += (price - lot_price) * matched * mult * fx
                else:
                    gross_pnl += (lot_price - price) * matched * mult * fx
                lot_qty -= matched
                remaining_to_close -= matched
                if lot_qty <= ZERO:
                    open_lots.pop(0)
                else:
                    open_lots[0][0] = lot_qty

    avg_entry = (total_entry_notional / total_entry_qty) if total_entry_qty > ZERO else ordered[0].price
    avg_exit = (total_exit_notional / total_exit_qty) if total_exit_qty > ZERO else None
    open_qty = sum((lot[0] for lot in open_lots), ZERO)
    closed_qty = max(ZERO, total_entry_qty - open_qty)

    # Allocated trading costs for realized vs open
    total_costs = commissions + fees + swap_charges
    if closed_qty > ZERO:
        status = "closed" if open_qty == ZERO else "partial"
        net_pnl = gross_pnl - total_costs
    else:
        status = "open"
        net_pnl = -total_costs if total_costs > ZERO else ZERO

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
        denom = initial_risk if status == "closed" else initial_risk * (closed_qty / total_entry_qty)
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
        exit_time=last_exit_time if status == "closed" else last_exit_time,
        entry_price=avg_entry.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP),
        exit_price=avg_exit.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP) if avg_exit is not None else None,
        total_entry_qty=total_entry_qty,
        closed_qty=closed_qty,
        open_qty=open_qty,
        commissions=q4(commissions),
        fees=q4(fees),
        swap_charges=q4(swap_charges),
        gross_pnl=q4(gross_pnl),
        net_pnl=q4(net_pnl),
        unrealized_pnl=ZERO,
        roi_percent=roi_percent,
        initial_risk=q4(initial_risk) if initial_risk is not None else None,
        planned_rr=planned_rr,
        r_multiple=r_multiple,
        holding_duration_seconds=holding_duration_seconds,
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


def compute_portfolio_metrics(
    trades: Sequence[TradeRecord],
    initial_balance: Decimal = ZERO,
    cash_flows: Sequence[CashFlowRecord] = (),
    breakeven_threshold: Decimal = Decimal("0.01"),
) -> dict:
    """Calculate comprehensive portfolio, risk, streak, and equity-curve metrics."""
    be_thresh = abs(to_decimal(breakeven_threshold, Decimal("0.01")))
    init_bal = to_decimal(initial_balance)

    closed = [t for t in trades if t.status in ("closed", "partial")]
    open_trades = [t for t in trades if t.status == "open"]

    # Sort closed chronologically by exit_time (fallback entry_time)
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
        profit_factor = None  # infinite / no losses yet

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

    # Daily aggregation
    daily_map: dict[str, dict] = defaultdict(lambda: {"net_pnl": ZERO, "gross_pnl": ZERO, "trades": 0, "wins": 0, "losses": 0})
    for t in closed_sorted:
        dt = _sort_key(t)
        day_key = dt.date().isoformat()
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

    # Streaks (closed trades)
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

    current_streak_type = "none"
    current_streak_count = 0
    if cur_win > 0:
        current_streak_type = "win"
        current_streak_count = cur_win
    elif cur_loss > 0:
        current_streak_type = "loss"
        current_streak_count = cur_loss

    # Cash flow adjustment & Equity curve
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
    peak_equity = equity
    max_drawdown = ZERO
    max_drawdown_pct = ZERO
    drawdowns: list[Decimal] = []

    equity_curve: list[dict] = []
    daily_equity_end: dict[str, Decimal] = {}
    daily_cash_flow: dict[str, Decimal] = defaultdict(lambda: ZERO)

    for dt, _order, kind, amount, label in events:
        equity += amount
        if kind == "trade":
            cum_pnl += amount
        else:
            daily_cash_flow[dt.date().isoformat()] += amount

        if equity > peak_equity:
            peak_equity = equity
        dd = peak_equity - equity
        dd_pct = (dd / peak_equity * HUNDRED) if peak_equity > ZERO else ZERO
        if dd > max_drawdown:
            max_drawdown = dd
        if dd_pct > max_drawdown_pct:
            max_drawdown_pct = dd_pct
        if dd > ZERO:
            drawdowns.append(dd)

        day_str = dt.date().isoformat()
        daily_equity_end[day_str] = equity
        equity_curve.append({
            "timestamp": dt.isoformat(),
            "date": day_str,
            "equity": safe_float(equity, 2),
            "cumulative_pnl": safe_float(cum_pnl, 2),
            "drawdown": safe_float(-dd, 2),
            "drawdown_pct": safe_float(-dd_pct, 2),
            "event_type": kind,
            "label": label,
        })

    avg_drawdown = q2(sum(drawdowns, ZERO) / Decimal(len(drawdowns))) if drawdowns else ZERO

    # Daily equity returns for Sharpe & Sortino (excluding cash-flow distortion)
    sorted_days = sorted(daily_map.keys())
    daily_returns: list[float] = []
    running_eq = float(init_bal)
    for d in sorted_days:
        day_pnl = float(daily_map[d]["net_pnl"])
        cf = float(daily_cash_flow.get(d, ZERO))
        base = running_eq + cf * 0.5
        if base > 0:
            daily_returns.append(day_pnl / base)
        running_eq += day_pnl + cf

    sharpe_ratio: Optional[float] = None
    sortino_ratio: Optional[float] = None
    if len(daily_returns) >= 2:
        mean_r = sum(daily_returns) / len(daily_returns)
        var = sum((r - mean_r) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        std = sqrt(var)
        if std > 0:
            sharpe_ratio = round((mean_r / std) * sqrt(252), 2)
        downside = [r for r in daily_returns if r < 0]
        if downside:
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

    # Monthly performance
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

    # Largest win/loss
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
    }


def compute_radar_scores(metrics: dict, adherence_pct: Optional[float] = None) -> list[dict]:
    """Normalize key trading dimensions to 0-100 scores for the performance radar chart."""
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
