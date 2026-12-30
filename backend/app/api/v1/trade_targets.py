"""Trade Target & Progress Planner API.

Design guarantees:
- Presets (100, 200, 300, 400, 500, 1000, 2000, 5000) + any custom positive integer.
- Supports monthly, quarterly, yearly, and custom date ranges.
- Counts DISTINCT canonical Trade rows (never individual execution fills, scale-ins,
  or partial-close legs) — preventing duplicate counting.
- Strictly separates live, demo (incl. synthetic demo), and backtesting (SimulatedTrade).
- Always recomputes live from PostgreSQL so newly synced MT5 trades update targets immediately.
- Honors user timezone, configured trading weekdays, and configured holiday dates.
- Reset/pause/archive/delete NEVER delete historical trading records.
- Tracking goals only — explicitly never encourages overtrading.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import math
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.helpers import local_day_bounds_utc, to_local_dt
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import (
    BacktestingSession,
    SimulatedTrade,
    Strategy,
    Trade,
    TradeTarget,
    TradingAccount,
    User,
)

router = APIRouter(prefix="/targets", tags=["Trade Target & Progress Planner"])

PRESET_COUNTS = [100, 200, 300, 400, 500, 1000, 2000, 5000]
DISCLAIMER = (
    "Trade targets are tracking goals only — never a mandatory trading requirement. "
    "Prioritize high-probability setups, risk limits, and discipline over reaching a trade count."
)

LIVE_ACCOUNT_TYPES = {"live", "funded", "prop_eval"}
DEMO_ACCOUNT_TYPES = {"demo", "paper"}


class TargetCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    target_count: int = Field(ge=1, le=1000000)
    period_type: str = Field(default="monthly", pattern="^(monthly|quarterly|yearly|custom)$")
    start_date: date
    end_date: date
    data_scope: str = Field(default="live", pattern="^(live|demo|backtest)$")
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    symbol: str = Field(default="", max_length=40)
    trading_days_json: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    holidays_json: list[str] = Field(default_factory=list)
    daily_plan_json: dict[str, int] = Field(default_factory=dict)
    milestones_json: list[int] = Field(default_factory=lambda: [25, 50, 75, 100])
    notes: str = Field(default="", max_length=2000)


class TargetUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    target_count: Optional[int] = Field(default=None, ge=1, le=1000000)
    period_type: Optional[str] = Field(default=None, pattern="^(monthly|quarterly|yearly|custom)$")
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    data_scope: Optional[str] = Field(default=None, pattern="^(live|demo|backtest)$")
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    symbol: Optional[str] = Field(default=None, max_length=40)
    trading_days_json: Optional[list[int]] = None
    holidays_json: Optional[list[str]] = None
    daily_plan_json: Optional[dict[str, int]] = None
    milestones_json: Optional[list[int]] = None
    status: Optional[str] = Field(default=None, pattern="^(active|paused|archived|completed)$")
    notes: Optional[str] = Field(default=None, max_length=2000)


class DailyPlanUpdate(BaseModel):
    entries: dict[str, int]  # {"YYYY-MM-DD": planned_count}


class TargetActionRequest(BaseModel):
    action: str = Field(pattern="^(pause|resume|archive|reset)$")


def _clean_trading_days(days: list[int]) -> list[int]:
    out = sorted({int(d) for d in days if 0 <= int(d) <= 6})
    return out if out else [0, 1, 2, 3, 4]


def _clean_holidays(holidays: list[str]) -> list[str]:
    valid: set[str] = set()
    for h in holidays:
        s = str(h).strip()
        try:
            date.fromisoformat(s)
            valid.add(s)
        except ValueError:
            continue
    return sorted(valid)


def _clean_milestones(ms: list[int]) -> list[int]:
    out = sorted({int(m) for m in ms if 1 <= int(m) <= 100})
    return out if out else [25, 50, 75, 100]


def _clean_daily_plan(plan: dict[str, int]) -> dict[str, int]:
    cleaned: dict[str, int] = {}
    for k, v in (plan or {}).items():
        s = str(k).strip()
        try:
            date.fromisoformat(s)
            iv = int(v)
            if iv >= 0:
                cleaned[s] = min(iv, 10000)
        except (ValueError, TypeError):
            continue
    return cleaned


def _verify_refs(db: Session, user_id: str, account_id: Optional[str], strategy_id: Optional[str]) -> None:
    if account_id:
        if not db.query(TradingAccount.id).filter(TradingAccount.id == account_id, TradingAccount.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Trading account not found.")
    if strategy_id:
        if not db.query(Strategy.id).filter(Strategy.id == strategy_id, Strategy.user_id == user_id).first():
            raise HTTPException(status_code=404, detail="Strategy not found.")


def _user_today(user: User) -> date:
    tz_name = user.preferences.timezone if user.preferences else "UTC"
    return to_local_dt(datetime.now(timezone.utc), tz_name).date()


def _is_trading_day(d: date, trading_days: set[int], holidays: set[str]) -> bool:
    return d.weekday() in trading_days and d.isoformat() not in holidays


def _estimate_completion(
    today: date,
    remaining: int,
    pace: float,
    trading_days: set[int],
    holidays: set[str],
) -> Optional[str]:
    if remaining <= 0:
        return today.isoformat()
    if pace <= 0 or not trading_days:
        return None
    days_needed = math.ceil(remaining / pace)
    # Guard against runaway loop on absurdly small historical pace
    if days_needed > 3650:
        return None
    cur = today
    counted = 0
    steps = 0
    while counted < days_needed and steps < 7500:
        if _is_trading_day(cur, trading_days, holidays):
            counted += 1
            if counted >= days_needed:
                return cur.isoformat()
        cur += timedelta(days=1)
        steps += 1
    return None


def _collect_distinct_trade_dates(
    db: Session,
    user: User,
    target: TradeTarget,
    override_account_id: Optional[str] = None,
    override_symbol: Optional[str] = None,
    override_strategy_id: Optional[str] = None,
    override_from: Optional[date] = None,
    override_to: Optional[date] = None,
) -> list[date]:
    """Return local calendar date per DISTINCT canonical trade (never execution fills)."""
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    eff_start = override_from or target.start_date
    eff_end = override_to or target.end_date
    eff_acct = override_account_id if override_account_id is not None else target.account_id
    eff_strat = override_strategy_id if override_strategy_id is not None else target.strategy_id
    eff_sym = (override_symbol if override_symbol is not None else (target.symbol or "")).strip().upper()

    start_utc, _ = local_day_bounds_utc(eff_start, user_tz)
    _, end_utc = local_day_bounds_utc(eff_end, user_tz)
    now_utc = datetime.now(timezone.utc)
    # Never count future-dated trades as already completed
    effective_end_utc = min(end_utc, now_utc)
    reset_utc = None
    if target.reset_at:
        reset_utc = target.reset_at if target.reset_at.tzinfo else target.reset_at.replace(tzinfo=timezone.utc)

    seen_ids: set[str] = set()
    event_dates: list[date] = []

    if target.data_scope == "backtest":
        sq = (
            db.query(SimulatedTrade)
            .join(BacktestingSession, BacktestingSession.id == SimulatedTrade.session_id)
            .filter(BacktestingSession.user_id == user.id)
        )
        if eff_sym:
            sq = sq.filter(SimulatedTrade.symbol.ilike(eff_sym))
        for st in sq.all():
            if st.id in seen_ids:
                continue
            ev = st.exit_time or st.entry_time
            if not ev:
                continue
            ev_u = ev if ev.tzinfo else ev.replace(tzinfo=timezone.utc)
            if ev_u > now_utc:
                continue
            if reset_utc and ev_u <= reset_utc:
                continue
            if start_utc <= ev_u <= effective_end_utc:
                seen_ids.add(st.id)
                event_dates.append(to_local_dt(ev_u, user_tz).date())
        return event_dates

    # Live vs Demo strict account-type + synthetic-flag separation
    tq = (
        db.query(Trade, TradingAccount.account_type)
        .join(TradingAccount, TradingAccount.id == Trade.account_id)
        .filter(Trade.user_id == user.id)
    )
    if eff_acct:
        tq = tq.filter(Trade.account_id == eff_acct)
    if eff_strat:
        tq = tq.filter(Trade.strategy_id == eff_strat)
    if eff_sym:
        tq = tq.filter(Trade.symbol.ilike(eff_sym))

    for t, acct_type in tq.all():
        if t.id in seen_ids:
            continue
        is_demo = bool(t.is_synthetic_demo) or (acct_type in DEMO_ACCOUNT_TYPES)
        if target.data_scope == "live" and (is_demo or acct_type not in LIVE_ACCOUNT_TYPES):
            continue
        if target.data_scope == "demo" and not is_demo:
            continue
        # Canonical event timestamp: exit_time for closed/partial, entry_time for open
        ev = (t.exit_time or t.entry_time) if t.status in ("closed", "partial") else t.entry_time
        if not ev:
            continue
        ev_u = ev if ev.tzinfo else ev.replace(tzinfo=timezone.utc)
        if ev_u > now_utc:
            continue
        if reset_utc and ev_u <= reset_utc:
            continue
        if start_utc <= ev_u <= effective_end_utc:
            seen_ids.add(t.id)
            event_dates.append(to_local_dt(ev_u, user_tz).date())

    return event_dates


def _compute_target_payload(
    db: Session,
    user: User,
    target: TradeTarget,
    include_series: bool = False,
    override_account_id: Optional[str] = None,
    override_symbol: Optional[str] = None,
    override_strategy_id: Optional[str] = None,
    override_from: Optional[date] = None,
    override_to: Optional[date] = None,
) -> dict:
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    today = _user_today(user)
    trading_days_list = _clean_trading_days(target.trading_days_json or [0, 1, 2, 3, 4])
    trading_days_set = set(trading_days_list)
    holidays_list = _clean_holidays(target.holidays_json or [])
    holidays_set = set(holidays_list)
    daily_plan = _clean_daily_plan(target.daily_plan_json or {})
    milestones_pcts = _clean_milestones(target.milestones_json or [25, 50, 75, 100])

    eff_start = override_from or target.start_date
    eff_end = override_to or target.end_date
    if eff_end < eff_start:
        eff_end = eff_start

    trade_dates = _collect_distinct_trade_dates(
        db, user, target,
        override_account_id=override_account_id,
        override_symbol=override_symbol,
        override_strategy_id=override_strategy_id,
        override_from=eff_start,
        override_to=eff_end,
    )

    by_day: dict[str, int] = defaultdict(int)
    for d in trade_dates:
        by_day[d.isoformat()] += 1

    completed = len(trade_dates)
    total_target = int(target.target_count)
    remaining = max(0, total_target - completed)
    raw_progress_pct = round((completed / total_target) * 100.0, 1) if total_target > 0 else 0.0
    progress_pct = round(min(100.0, raw_progress_pct), 1)
    is_exceeded = completed > total_target
    exceeded_by = max(0, completed - total_target)

    # Today / Weekly (ISO week Mon-Sun) / Monthly counts in user timezone
    today_iso = today.isoformat()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    month_start = today.replace(day=1)
    month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)

    today_trades = by_day.get(today_iso, 0)
    week_trades = sum(1 for d in trade_dates if week_start <= d <= week_end)
    month_trades = sum(1 for d in trade_dates if month_start <= d <= month_end)

    # Elapsed & remaining trading days (respecting reset_at if reset mid-period)
    pace_start = eff_start
    if target.reset_at:
        reset_d = to_local_dt(target.reset_at, user_tz).date()
        if reset_d > pace_start:
            pace_start = reset_d

    total_td = 0
    elapsed_td = 0
    remaining_td = 0
    d_iter = eff_start
    # Guard max span 10 years
    max_span = min((eff_end - eff_start).days + 1, 3660)
    for i in range(max_span):
        cur = eff_start + timedelta(days=i)
        if _is_trading_day(cur, trading_days_set, holidays_set):
            total_td += 1
            if pace_start <= cur <= today:
                elapsed_td += 1
            if cur >= today:
                remaining_td += 1

    required_pace = round(remaining / remaining_td, 2) if remaining > 0 and remaining_td > 0 else 0.0
    historical_pace = round(completed / max(1, elapsed_td), 2) if completed > 0 else 0.0
    est_completion = _estimate_completion(today, remaining, historical_pace, trading_days_set, holidays_set)

    # Status auto-display (never mutates DB on GET): active | completed | exceeded | expired | paused | archived
    eff_status = target.status
    if eff_status == "active":
        if is_exceeded:
            eff_status = "exceeded"
        elif completed >= total_target:
            eff_status = "completed"
        elif today > eff_end:
            eff_status = "expired"

    milestones = [
        {
            "percent": pct,
            "trade_threshold": math.ceil(total_target * pct / 100),
            "reached": progress_pct >= pct or completed >= math.ceil(total_target * pct / 100),
        }
        for pct in milestones_pcts
    ]

    out = {
        "id": target.id,
        "title": target.title,
        "target_count": total_target,
        "completed_trades": completed,
        "remaining_trades": remaining,
        "today_trades": today_trades,
        "week_trades": week_trades,
        "month_trades": month_trades,
        "progress_pct": progress_pct,
        "raw_progress_pct": raw_progress_pct,
        "is_exceeded": is_exceeded,
        "exceeded_by": exceeded_by,
        "period_type": target.period_type,
        "start_date": target.start_date.isoformat(),
        "end_date": target.end_date.isoformat(),
        "data_scope": target.data_scope,
        "account_id": target.account_id,
        "strategy_id": target.strategy_id,
        "symbol": target.symbol or "",
        "status": eff_status,
        "raw_status": target.status,
        "trading_days": trading_days_list,
        "holidays": holidays_list,
        "total_trading_days": total_td,
        "elapsed_trading_days": elapsed_td,
        "remaining_trading_days": remaining_td,
        "required_pace_per_day": required_pace,
        "historical_pace_per_day": historical_pace,
        "estimated_completion_date": est_completion,
        "milestones": milestones,
        "daily_plan": daily_plan,
        "notes": target.notes or "",
        "reset_at": target.reset_at.isoformat() if target.reset_at else None,
        "timezone": user_tz,
        "disclaimer": DISCLAIMER,
        "updated_at": target.updated_at.isoformat() if target.updated_at else None,
    }

    if include_series:
        # Build day-by-day cumulative series & calendar planner days (capped at 400 pts for charting)
        span_days = (eff_end - eff_start).days + 1
        step = 1 if span_days <= 400 else max(1, span_days // 400)
        cum_actual = 0
        cum_planned = 0
        default_daily_plan = round(total_target / total_td, 2) if total_td > 0 else 0.0
        cumulative_series = []
        daily_breakdown = []
        calendar_days = []
        td_idx = 0

        for i in range(min(span_days, 1830)):
            cur = eff_start + timedelta(days=i)
            iso = cur.isoformat()
            is_td = _is_trading_day(cur, trading_days_set, holidays_set)
            actual = by_day.get(iso, 0)
            explicit_plan = daily_plan.get(iso)
            planned = explicit_plan if explicit_plan is not None else (round(default_daily_plan) if is_td else 0)
            cum_actual += actual
            cum_planned += planned
            if is_td:
                td_idx += 1
            even_pace = round(min(total_target, td_idx * default_daily_plan), 1)

            if i % step == 0 or cur == today or cur == eff_end:
                cumulative_series.append({
                    "date": iso,
                    "actual_cumulative": cum_actual,
                    "planned_cumulative": cum_planned,
                    "pace_line": even_pace,
                })
            if actual > 0 or (cur <= today and is_td and len(daily_breakdown) < 120):
                daily_breakdown.append({
                    "date": iso,
                    "actual": actual,
                    "planned": planned,
                    "is_trading_day": is_td,
                })
            calendar_days.append({
                "date": iso,
                "is_trading_day": is_td,
                "is_holiday": iso in holidays_set,
                "is_today": cur == today,
                "is_future": cur > today,
                "planned": explicit_plan if explicit_plan is not None else 0,
                "suggested": round(default_daily_plan) if is_td else 0,
                "actual": actual,
            })

        out["cumulative_series"] = cumulative_series
        out["daily_breakdown"] = daily_breakdown[-90:]
        out["calendar_days"] = calendar_days

    return out


@router.get("/presets")
def get_target_presets():
    return {"presets": PRESET_COUNTS, "disclaimer": DISCLAIMER}


@router.get("/widget/summary")
def get_widget_summary(
    account_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(TradeTarget).filter(
        TradeTarget.user_id == user.id,
        TradeTarget.status.in_(["active", "paused"]),
    )
    if account_id:
        q = q.filter((TradeTarget.account_id == account_id) | (TradeTarget.account_id.is_(None)))
    rows = q.order_by(TradeTarget.created_at.desc()).limit(5).all()
    items = [_compute_target_payload(db, user, r, include_series=False) for r in rows]
    return {"targets": items, "disclaimer": DISCLAIMER}


@router.get("")
def list_targets(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    data_scope: Optional[str] = Query(default=None),
    account_id: Optional[str] = None,
    strategy_id: Optional[str] = None,
    symbol: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(TradeTarget).filter(TradeTarget.user_id == user.id)
    if status_filter and status_filter not in ("completed", "exceeded", "expired"):
        q = q.filter(TradeTarget.status == status_filter)
    if data_scope:
        q = q.filter(TradeTarget.data_scope == data_scope)
    if account_id:
        q = q.filter(TradeTarget.account_id == account_id)
    if strategy_id:
        q = q.filter(TradeTarget.strategy_id == strategy_id)
    if symbol:
        q = q.filter(TradeTarget.symbol.ilike(symbol.strip()))
    rows = q.order_by(TradeTarget.created_at.desc()).all()
    items = [
        _compute_target_payload(
            db, user, r, include_series=False,
            override_account_id=account_id,
            override_symbol=symbol,
            override_strategy_id=strategy_id,
            override_from=date_from,
            override_to=date_to,
        )
        for r in rows
    ]
    if status_filter in ("completed", "exceeded", "expired"):
        items = [it for it in items if it["status"] == status_filter]
    return {
        "presets": PRESET_COUNTS,
        "disclaimer": DISCLAIMER,
        "targets": items,
    }


@router.get("/{target_id}")
def get_target_detail(
    target_id: str,
    account_id: Optional[str] = None,
    strategy_id: Optional[str] = None,
    symbol: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(TradeTarget).filter(TradeTarget.id == target_id, TradeTarget.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Trade target not found.")
    return _compute_target_payload(
        db, user, row, include_series=True,
        override_account_id=account_id,
        override_symbol=symbol,
        override_strategy_id=strategy_id,
        override_from=date_from,
        override_to=date_to,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_target(
    payload: TargetCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.end_date < payload.start_date:
        raise HTTPException(status_code=400, detail="End date must be on or after start date.")
    _verify_refs(db, user.id, payload.account_id, payload.strategy_id)
    row = TradeTarget(
        user_id=user.id,
        account_id=payload.account_id,
        strategy_id=payload.strategy_id,
        symbol=payload.symbol.strip().upper(),
        title=payload.title.strip(),
        target_count=payload.target_count,
        period_type=payload.period_type,
        start_date=payload.start_date,
        end_date=payload.end_date,
        data_scope=payload.data_scope,
        trading_days_json=_clean_trading_days(payload.trading_days_json),
        holidays_json=_clean_holidays(payload.holidays_json),
        daily_plan_json=_clean_daily_plan(payload.daily_plan_json),
        milestones_json=_clean_milestones(payload.milestones_json),
        notes=payload.notes.strip(),
        status="active",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _compute_target_payload(db, user, row, include_series=True)


@router.patch("/{target_id}")
def update_target(
    target_id: str,
    payload: TargetUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(TradeTarget).filter(TradeTarget.id == target_id, TradeTarget.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Trade target not found.")
    data = payload.model_dump(exclude_unset=True)
    _verify_refs(db, user.id, data.get("account_id"), data.get("strategy_id"))

    new_start = data.get("start_date", row.start_date)
    new_end = data.get("end_date", row.end_date)
    if new_end < new_start:
        raise HTTPException(status_code=400, detail="End date must be on or after start date.")

    if "trading_days_json" in data and data["trading_days_json"] is not None:
        data["trading_days_json"] = _clean_trading_days(data["trading_days_json"])
    if "holidays_json" in data and data["holidays_json"] is not None:
        data["holidays_json"] = _clean_holidays(data["holidays_json"])
    if "daily_plan_json" in data and data["daily_plan_json"] is not None:
        data["daily_plan_json"] = _clean_daily_plan(data["daily_plan_json"])
    if "milestones_json" in data and data["milestones_json"] is not None:
        data["milestones_json"] = _clean_milestones(data["milestones_json"])
    if "symbol" in data and data["symbol"] is not None:
        data["symbol"] = data["symbol"].strip().upper()
    if "title" in data and data["title"] is not None:
        data["title"] = data["title"].strip()

    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    db.refresh(row)
    return _compute_target_payload(db, user, row, include_series=True)


@router.put("/{target_id}/plan")
def update_daily_plan(
    target_id: str,
    payload: DailyPlanUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(TradeTarget).filter(TradeTarget.id == target_id, TradeTarget.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Trade target not found.")
    merged = dict(row.daily_plan_json or {})
    cleaned = _clean_daily_plan(payload.entries)
    for k, v in cleaned.items():
        if v <= 0:
            merged.pop(k, None)
        else:
            merged[k] = v
    row.daily_plan_json = merged
    db.commit()
    db.refresh(row)
    return _compute_target_payload(db, user, row, include_series=True)


@router.post("/{target_id}/action")
def target_lifecycle_action(
    target_id: str,
    payload: TargetActionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Pause, resume, archive, or reset a target WITHOUT deleting any historical trading records."""
    row = db.query(TradeTarget).filter(TradeTarget.id == target_id, TradeTarget.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Trade target not found.")
    if payload.action == "pause":
        row.status = "paused"
    elif payload.action == "resume":
        row.status = "active"
    elif payload.action == "archive":
        row.status = "archived"
    elif payload.action == "reset":
        row.reset_at = datetime.now(timezone.utc)
        row.status = "active"
    db.commit()
    db.refresh(row)
    return _compute_target_payload(db, user, row, include_series=True)


@router.delete("/{target_id}")
def delete_target(
    target_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes only the target configuration — NEVER touches trades or executions."""
    row = db.query(TradeTarget).filter(TradeTarget.id == target_id, TradeTarget.user_id == user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Trade target not found.")
    db.delete(row)
    db.commit()
    return {"ok": True}
