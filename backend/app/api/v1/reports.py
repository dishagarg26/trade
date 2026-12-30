"""Advanced Reports & Analytics API covering all 16 requested breakdown dimensions."""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, joinedload

from app.api.v1.helpers import (
    build_filtered_trades_query,
    convert_to_base_currency,
    get_account_currency_summary,
    get_initial_balance_and_flows,
    to_local_dt,
    trades_to_records,
)
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import Strategy, Trade, TradeTag, TradingAccount, User
from app.services.math_engine import compute_portfolio_metrics, to_decimal

router = APIRouter(prefix="/reports", tags=["Reports & Analytics"])

DOW_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _agg_bucket(
    items: list[Trade],
    key_fn,
    acct_ccy_map: Optional[dict[str, str]] = None,
    reporting_ccy: Optional[str] = None,
) -> list[dict]:
    buckets: dict[str, dict] = defaultdict(lambda: {
        "trades": 0, "wins": 0, "losses": 0, "gross_pnl": 0.0, "net_pnl": 0.0,
        "costs": 0.0, "gross_profit": 0.0, "gross_loss": 0.0, "r_list": [], "durations": [],
    })
    for t in items:
        if t.status not in ("closed", "partial"):
            continue
        keys = key_fn(t)
        if not isinstance(keys, list):
            keys = [keys]
        src_ccy = (acct_ccy_map or {}).get(t.account_id, reporting_ccy or "USD")
        dst_ccy = reporting_ccy or src_ccy
        pnl = float(convert_to_base_currency(to_decimal(t.net_pnl), src_ccy, dst_ccy))
        gp = float(convert_to_base_currency(to_decimal(t.gross_pnl), src_ccy, dst_ccy))
        cost_native = abs(to_decimal(t.commissions)) + abs(to_decimal(t.fees)) - to_decimal(t.swap_charges)
        cost = float(convert_to_base_currency(cost_native, src_ccy, dst_ccy))
        for k in keys:
            b = buckets[str(k)]
            b["trades"] += 1
            b["gross_pnl"] += gp
            b["net_pnl"] += pnl
            b["costs"] += cost
            if pnl > 0.01:
                b["wins"] += 1
                b["gross_profit"] += pnl
            elif pnl < -0.01:
                b["losses"] += 1
                b["gross_loss"] += abs(pnl)
            if t.r_multiple is not None:
                b["r_list"].append(float(t.r_multiple))
            if t.holding_duration_seconds is not None:
                b["durations"].append(t.holding_duration_seconds)

    out = []
    for k, b in buckets.items():
        pf = round(b["gross_profit"] / b["gross_loss"], 2) if b["gross_loss"] > 0 else (None if b["gross_profit"] > 0 else 0.0)
        out.append({
            "label": k,
            "trades": b["trades"],
            "wins": b["wins"],
            "losses": b["losses"],
            "win_rate": round(b["wins"] / b["trades"] * 100, 1) if b["trades"] else 0.0,
            "gross_pnl": round(b["gross_pnl"], 2),
            "net_pnl": round(b["net_pnl"], 2),
            "costs": round(b["costs"], 2),
            "profit_factor": pf,
            "expectancy": round(b["net_pnl"] / b["trades"], 2) if b["trades"] else 0.0,
            "avg_r": round(sum(b["r_list"]) / len(b["r_list"]), 2) if b["r_list"] else None,
            "avg_duration_minutes": round(sum(b["durations"]) / len(b["durations"]) / 60, 1) if b["durations"] else 0.0,
        })
    return sorted(out, key=lambda x: x["net_pnl"], reverse=True)


@router.get("/overview")
def get_reports_overview(
    account_id: Optional[str] = None,
    asset_class: Optional[str] = None,
    strategy_id: Optional[str] = None,
    direction: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_demo: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = build_filtered_trades_query(
        db, user.id,
        account_id=account_id, asset_class=asset_class, strategy_id=strategy_id,
        direction=direction, date_from=date_from, date_to=date_to, include_demo=include_demo,
    )
    trades = q.options(joinedload(Trade.tag_links).joinedload(TradeTag.tag)).all()
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy, account_id=account_id)
    reporting_ccy = ccy_info["reporting_currency"]
    acct_ccy_map = ccy_info["account_currency_map"]

    init_bal, flows = get_initial_balance_and_flows(db, user.id, account_id, base_currency=reporting_ccy)
    overall = compute_portfolio_metrics(
        trades_to_records(trades, account_currencies=acct_ccy_map, base_currency=reporting_ccy),
        init_bal,
        flows,
        display_tz=user_tz,
    )

    strategies = {s.id: s.name for s in db.query(Strategy).filter(Strategy.user_id == user.id).all()}
    accounts = {a.id: a.name for a in db.query(TradingAccount).filter(TradingAccount.user_id == user.id).all()}

    def _dur_bucket(t: Trade) -> str:
        s = t.holding_duration_seconds or 0
        if s < 900:
            return "< 15m"
        if s < 3600:
            return "15m - 1h"
        if s < 14400:
            return "1h - 4h"
        if s < 86400:
            return "4h - 1d"
        return "> 1d"

    def _size_bucket(t: Trade) -> str:
        notional = float(t.entry_price) * float(t.quantity) * float(t.contract_multiplier)
        if notional < 5000:
            return "< $5K"
        if notional < 20000:
            return "$5K - $20K"
        if notional < 50000:
            return "$20K - $50K"
        return "$50K+"

    def _rr_bucket(t: Trade) -> str:
        r = float(t.r_multiple) if t.r_multiple is not None else None
        if r is None:
            return "No Stop Loss"
        if r < -1:
            return "< -1R"
        if r < 0:
            return "-1R to 0R"
        if r < 1:
            return "0R to 1R"
        if r < 2:
            return "1R to 2R"
        return "2R+"

    # Scatter plot points (duration vs P&L and R-multiple)
    scatter = [
        {
            "id": t.id,
            "symbol": t.symbol,
            "duration_min": round((t.holding_duration_seconds or 0) / 60, 1),
            "net_pnl": round(float(t.net_pnl), 2),
            "r_multiple": round(float(t.r_multiple), 2) if t.r_multiple is not None else None,
            "direction": t.direction,
        }
        for t in trades if t.status in ("closed", "partial")
    ]

    # Heatmap: day of week × hour of day (strictly in user's preferred timezone)
    heat_map: dict[tuple[int, int], float] = defaultdict(float)
    for t in trades:
        if t.status in ("closed", "partial"):
            local_et = to_local_dt(t.entry_time, user_tz)
            src_ccy = acct_ccy_map.get(t.account_id, reporting_ccy)
            pnl_conv = float(convert_to_base_currency(to_decimal(t.net_pnl), src_ccy, reporting_ccy))
            heat_map[(local_et.weekday(), local_et.hour)] += pnl_conv
    heatmap = [
        {"day": DOW_NAMES[d][:3], "hour": h, "net_pnl": round(v, 2)}
        for (d, h), v in sorted(heat_map.items())
    ]

    return {
        "timezone": user_tz,
        "currency_summary": {
            "reporting_currency": reporting_ccy,
            "account_currencies": ccy_info["account_currencies"],
            "mixed_currencies": ccy_info["mixed_currencies"],
            "fx_rates_source": ccy_info["fx_rates_source"],
        },
        "overall": overall,
        "by_symbol": _agg_bucket(trades, lambda t: t.symbol, acct_ccy_map, reporting_ccy),
        "by_strategy": _agg_bucket(trades, lambda t: strategies.get(t.strategy_id or "", "Unassigned"), acct_ccy_map, reporting_ccy),
        "by_time_of_day": sorted(_agg_bucket(trades, lambda t: f"{to_local_dt(t.entry_time, user_tz).hour:02d}:00", acct_ccy_map, reporting_ccy), key=lambda x: x["label"]),
        "by_day_of_week": _agg_bucket(trades, lambda t: DOW_NAMES[to_local_dt(t.entry_time, user_tz).weekday()], acct_ccy_map, reporting_ccy),
        "by_month": sorted(_agg_bucket(trades, lambda t: to_local_dt(t.exit_time or t.entry_time, user_tz).strftime("%Y-%m"), acct_ccy_map, reporting_ccy), key=lambda x: x["label"]),
        "by_session": _agg_bucket(trades, lambda t: t.trading_session or "regular", acct_ccy_map, reporting_ccy),
        "by_direction": _agg_bucket(trades, lambda t: t.direction.title(), acct_ccy_map, reporting_ccy),
        "by_asset_class": _agg_bucket(trades, lambda t: t.asset_class, acct_ccy_map, reporting_ccy),
        "by_duration": _agg_bucket(trades, _dur_bucket, acct_ccy_map, reporting_ccy),
        "by_size": _agg_bucket(trades, _size_bucket, acct_ccy_map, reporting_ccy),
        "by_r_multiple": _agg_bucket(trades, _rr_bucket, acct_ccy_map, reporting_ccy),
        "by_mistake": _agg_bucket(trades, lambda t: t.mistakes if t.mistakes else ["No Mistake"], acct_ccy_map, reporting_ccy),
        "by_emotion": _agg_bucket(trades, lambda t: t.emotions if t.emotions else ([t.emotional_state] if t.emotional_state else ["Untagged"]), acct_ccy_map, reporting_ccy),
        "by_tag": _agg_bucket(trades, lambda t: [tl.tag.name for tl in t.tag_links if tl.tag] or ["Untagged"], acct_ccy_map, reporting_ccy),
        "by_account": _agg_bucket(trades, lambda t: accounts.get(t.account_id, "Unknown"), acct_ccy_map, reporting_ccy),
        "costs_breakdown": {
            "commissions": overall["total_commissions"],
            "fees": overall["total_fees"],
            "swap": overall["total_swap"],
            "total": overall["total_costs"],
            "gross_pnl": overall["gross_pnl"],
            "net_pnl": overall["net_pnl"],
        },
        "scatter": scatter,
        "heatmap": heatmap,
    }
