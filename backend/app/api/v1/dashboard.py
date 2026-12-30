"""Advanced Trading Dashboard API with customizable widget layouts and full DB calculations."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.api.v1.helpers import (
    build_filtered_trades_query,
    get_account_currency_summary,
    get_initial_balance_and_flows,
    serialize_trade,
    trades_to_records,
)
from app.core.cache import cache
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import (
    DashboardLayout,
    Strategy,
    Trade,
    TradeRuleResult,
    TradeTag,
    User,
)
from app.services.math_engine import (
    compute_portfolio_metrics,
    compute_radar_scores,
    to_decimal,
)

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

DEFAULT_WIDGETS = [
    {"id": "kpi_grid", "title": "Core KPI Summary", "visible": True, "order": 0, "size": "full"},
    {"id": "equity_curve", "title": "Account Equity Curve", "visible": True, "order": 1, "size": "lg"},
    {"id": "cumulative_pnl", "title": "Cumulative P&L", "visible": True, "order": 2, "size": "md"},
    {"id": "daily_pnl", "title": "Daily Net P&L", "visible": True, "order": 3, "size": "md"},
    {"id": "drawdown_chart", "title": "Account Drawdown", "visible": True, "order": 4, "size": "md"},
    {"id": "win_loss_dist", "title": "Win / Loss Distribution", "visible": True, "order": 5, "size": "md"},
    {"id": "radar_chart", "title": "Performance Radar", "visible": True, "order": 6, "size": "md"},
    {"id": "monthly_perf", "title": "Monthly Performance", "visible": True, "order": 7, "size": "md"},
    {"id": "calendar_mini", "title": "Performance Calendar", "visible": True, "order": 8, "size": "lg"},
    {"id": "strategy_perf", "title": "Strategy Performance", "visible": True, "order": 9, "size": "md"},
    {"id": "session_perf", "title": "Session Performance", "visible": True, "order": 10, "size": "md"},
    {"id": "recent_trades", "title": "Recent Trades", "visible": True, "order": 11, "size": "lg"},
    {"id": "open_positions", "title": "Open Positions", "visible": True, "order": 12, "size": "md"},
    {"id": "trade_targets", "title": "Trade Target & Progress", "visible": True, "order": 13, "size": "lg"},
]


class SaveLayoutRequest(BaseModel):
    name: str = "Default Layout"
    widgets: list[dict]


@router.get("/summary")
def dashboard_summary(
    account_id: Optional[str] = None,
    asset_class: Optional[str] = None,
    symbol: Optional[str] = None,
    strategy_id: Optional[str] = None,
    tag_id: Optional[str] = None,
    direction: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_demo: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cache_key = (
        f"dash:{user.id}:{account_id}:{asset_class}:{symbol}:{strategy_id}:"
        f"{tag_id}:{direction}:{date_from}:{date_to}:{include_demo}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    q = build_filtered_trades_query(
        db,
        user.id,
        account_id=account_id,
        asset_class=asset_class,
        symbol=symbol,
        strategy_id=strategy_id,
        direction=direction,
        tag_id=tag_id,
        date_from=date_from,
        date_to=date_to,
        include_demo=include_demo,
    )
    trades = q.options(joinedload(Trade.tag_links).joinedload(TradeTag.tag)).order_by(Trade.entry_time.desc()).all()
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy, account_id=account_id)
    reporting_ccy = ccy_info["reporting_currency"]
    acct_ccy_map = ccy_info["account_currency_map"]

    init_bal, flows = get_initial_balance_and_flows(db, user.id, account_id, base_currency=reporting_ccy)
    be_thresh = to_decimal(user.preferences.breakeven_threshold if user.preferences else Decimal("0.01"))
    display_tz = user.preferences.timezone if user.preferences else "UTC"
    metrics = compute_portfolio_metrics(
        trades_to_records(trades, account_currencies=acct_ccy_map, base_currency=reporting_ccy),
        init_bal,
        flows,
        breakeven_threshold=be_thresh,
        display_tz=display_tz,
    )

    # Rule adherence for radar
    trade_ids = [t.id for t in trades]
    adherence_pct = None
    if trade_ids:
        rr = db.query(TradeRuleResult).filter(TradeRuleResult.trade_id.in_(trade_ids)).all()
        if rr:
            adherence_pct = round(sum(1 for r in rr if r.followed) / len(rr) * 100, 1)

    strategies = {s.id: s for s in db.query(Strategy).filter(Strategy.user_id == user.id).all()}

    closed = [t for t in trades if t.status in ("closed", "partial")]
    strat_map: dict[str, dict] = defaultdict(lambda: {"name": "Unassigned", "color": "#64748B", "trades": 0, "wins": 0, "net_pnl": 0.0})
    sess_map: dict[str, dict] = defaultdict(lambda: {"session": "", "trades": 0, "wins": 0, "net_pnl": 0.0})
    for t in closed:
        pnl = float(t.net_pnl)
        win = 1 if pnl > float(be_thresh) else 0
        s = strategies.get(t.strategy_id or "")
        s_key = s.id if s else "unassigned"
        strat_map[s_key]["name"] = s.name if s else "Unassigned"
        strat_map[s_key]["color"] = s.color if s else "#64748B"
        strat_map[s_key]["trades"] += 1
        strat_map[s_key]["wins"] += win
        strat_map[s_key]["net_pnl"] += pnl

        sess = t.trading_session or "regular"
        sess_map[sess]["session"] = sess
        sess_map[sess]["trades"] += 1
        sess_map[sess]["wins"] += win
        sess_map[sess]["net_pnl"] += pnl

    strategy_perf = sorted(
        [
            {
                "strategy_id": k,
                "name": v["name"],
                "color": v["color"],
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for k, v in strat_map.items()
        ],
        key=lambda x: x["net_pnl"],
        reverse=True,
    )
    session_perf = sorted(
        [
            {
                "session": v["session"],
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for v in sess_map.values()
        ],
        key=lambda x: x["net_pnl"],
        reverse=True,
    )

    win_loss_distribution = [
        {"name": "Winning", "value": metrics["winning_trades"], "color": "#10B981"},
        {"name": "Losing", "value": metrics["losing_trades"], "color": "#EF4444"},
        {"name": "Breakeven", "value": metrics["breakeven_trades"], "color": "#94A3B8"},
    ]

    result = {
        "metrics": metrics,
        "currency_summary": {
            "reporting_currency": reporting_ccy,
            "account_currencies": ccy_info["account_currencies"],
            "mixed_currencies": ccy_info["mixed_currencies"],
            "fx_rates_source": ccy_info["fx_rates_source"],
        },
        "radar": compute_radar_scores(metrics, adherence_pct),
        "adherence_pct": adherence_pct,
        "win_loss_distribution": win_loss_distribution,
        "strategy_performance": strategy_perf,
        "session_performance": session_perf,
        "recent_trades": [serialize_trade(t) for t in trades[:10]],
        "open_positions": [serialize_trade(t) for t in trades if t.status == "open"],
        "has_synthetic_demo": any(t.is_synthetic_demo for t in trades),
    }
    cache.set(cache_key, result, ttl_seconds=30)
    return result


@router.get("/layout")
def get_layout(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    layout = (
        db.query(DashboardLayout)
        .filter(DashboardLayout.user_id == user.id, DashboardLayout.is_default.is_(True))
        .first()
    )
    if not layout:
        return {"id": None, "name": "Default Layout", "widgets": DEFAULT_WIDGETS}
    # Merge any newly introduced default widgets so existing users can toggle/reorder them
    saved = list(layout.widgets_json or [])
    known = {w.get("id") for w in saved}
    for dw in DEFAULT_WIDGETS:
        if dw["id"] not in known:
            saved.append(dw)
    return {"id": layout.id, "name": layout.name, "widgets": saved}


@router.put("/layout")
def save_layout(payload: SaveLayoutRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    layout = (
        db.query(DashboardLayout)
        .filter(DashboardLayout.user_id == user.id, DashboardLayout.is_default.is_(True))
        .first()
    )
    if layout:
        layout.name = payload.name
        layout.widgets_json = payload.widgets
    else:
        layout = DashboardLayout(
            user_id=user.id,
            name=payload.name,
            widgets_json=payload.widgets,
            is_default=True,
        )
        db.add(layout)
    db.commit()
    db.refresh(layout)
    return {"id": layout.id, "name": layout.name, "widgets": layout.widgets_json}


@router.post("/layout/reset")
def reset_layout(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(DashboardLayout).filter(DashboardLayout.user_id == user.id).delete()
    db.commit()
    return {"id": None, "name": "Default Layout", "widgets": DEFAULT_WIDGETS}
