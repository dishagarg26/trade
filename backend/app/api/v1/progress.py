"""Phase 15 — Progress Tracker, Custom Habits, Consistency Streaks & Progress Analytics API.

Strictly user-isolated, timezone-aware, and backed exclusively by real persisted records.
Zero modifications to MT5 synchronization or Phase 13 reconciliation logic.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.helpers import convert_to_base_currency, get_account_currency_summary, local_day_bounds_utc, to_local_dt
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import DailyRoutine, HabitLog, JournalEntry, Trade, TradeRuleResult, TradingHabit, User
from app.services.math_engine import to_decimal

router = APIRouter(prefix="/progress", tags=["Progress Tracker"])


class HabitCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=500)
    category: str = Field(default="discipline", pattern="^(pre_market|execution|risk|review|mindset|discipline)$")
    frequency: str = Field(default="daily", pattern="^(daily|weekdays|weekly)$")
    target_count: int = Field(default=1, ge=1, le=20)
    weight: int = Field(default=10, ge=1, le=100)
    color: str = Field(default="#6366F1", max_length=16)


class HabitUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    description: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = Field(default=None, pattern="^(pre_market|execution|risk|review|mindset|discipline)$")
    frequency: Optional[str] = Field(default=None, pattern="^(daily|weekdays|weekly)$")
    target_count: Optional[int] = Field(default=None, ge=1, le=20)
    weight: Optional[int] = Field(default=None, ge=1, le=100)
    color: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class HabitToggle(BaseModel):
    log_date: date
    completed: bool = True
    notes: str = Field(default="", max_length=255)


def _user_today(user: User) -> date:
    tz_name = user.preferences.timezone if user.preferences else "UTC"
    return to_local_dt(datetime.now(timezone.utc), tz_name).date()


def _serialize_habit(h: TradingHabit) -> dict:
    return {
        "id": h.id,
        "title": h.title,
        "description": h.description,
        "category": h.category,
        "frequency": h.frequency,
        "target_count": h.target_count,
        "weight": h.weight,
        "color": h.color,
        "sort_order": h.sort_order,
        "is_active": h.is_active,
        "created_at": h.created_at.isoformat() if h.created_at else None,
    }


def _compute_streak(completed_dates: set[date], anchor: date, frequency: str = "daily") -> tuple[int, int]:
    """Return `(current_streak, best_streak)` honoring daily, weekdays, or weekly frequency."""
    if not completed_dates:
        return 0, 0

    if frequency == "weekly":
        weeks = sorted({d.isocalendar()[:2] for d in completed_dates})
        # Convert (iso_year, iso_week) to Monday date for exact week-delta math
        week_mondays = [date.fromisocalendar(y, w, 1) for y, w in weeks]
        week_set = set(week_mondays)
        cur_mon = date.fromisocalendar(anchor.isocalendar()[0], anchor.isocalendar()[1], 1)
        if cur_mon not in week_set and (cur_mon - timedelta(days=7)) in week_set:
            cur_mon -= timedelta(days=7)
        cur = 0
        while cur_mon in week_set:
            cur += 1
            cur_mon -= timedelta(days=7)
        best = 1
        run = 1
        for i in range(1, len(week_mondays)):
            if (week_mondays[i] - week_mondays[i - 1]).days == 7:
                run += 1
                if run > best:
                    best = run
            else:
                run = 1
        return cur, best

    if frequency == "weekdays":
        def _prev_weekday(d: date) -> date:
            nd = d - timedelta(days=1)
            while nd.weekday() >= 5:
                nd -= timedelta(days=1)
            return nd

        wd_dates = sorted({d for d in completed_dates if d.weekday() < 5})
        if not wd_dates:
            return 0, 0
        wd_set = set(wd_dates)
        d = anchor
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        if d not in wd_set and _prev_weekday(d) in wd_set:
            d = _prev_weekday(d)
        cur = 0
        while d in wd_set:
            cur += 1
            d = _prev_weekday(d)
        best = 1
        run = 1
        for i in range(1, len(wd_dates)):
            if _prev_weekday(wd_dates[i]) == wd_dates[i - 1]:
                run += 1
                if run > best:
                    best = run
            else:
                run = 1
        return cur, best

    cur = 0
    d = anchor
    if d not in completed_dates and (d - timedelta(days=1)) in completed_dates:
        d = d - timedelta(days=1)
    while d in completed_dates:
        cur += 1
        d -= timedelta(days=1)

    ordered = sorted(completed_dates)
    best = 1
    run = 1
    for i in range(1, len(ordered)):
        if (ordered[i] - ordered[i - 1]).days == 1:
            run += 1
            if run > best:
                best = run
        else:
            run = 1
    return cur, best


def _expected_occurrences(period_days: list[date], frequency: str) -> int:
    if not period_days:
        return 1
    if frequency == "weekly":
        return max(1, len({d.isocalendar()[:2] for d in period_days}))
    if frequency == "weekdays":
        return max(1, sum(1 for d in period_days if d.weekday() < 5))
    return len(period_days)


def _compute_day_discipline(
    d: date,
    habits: list[TradingHabit],
    done_ids: set[str],
    routine: Optional[DailyRoutine],
) -> Optional[int]:
    """Unified discipline score (manual override OR 50% weighted habits + 20% Start + 15% Report + 15% EOD)."""
    if routine and routine.discipline_score is not None:
        return int(routine.discipline_score)
    total_habits = len(habits)
    if not total_habits and not routine:
        return None
    score = 0.0
    if total_habits > 0:
        total_w = sum(h.weight for h in habits) or total_habits
        done_w = sum(h.weight for h in habits if h.id in done_ids)
        score += (done_w / total_w) * 50.0
    elif routine and (routine.start_completed_at or routine.eod_completed_at):
        score += 50.0
    if routine:
        if routine.start_completed_at:
            score += 20.0
        if routine.report_completed_at:
            score += 15.0
        if routine.eod_completed_at:
            score += 15.0
    return int(round(min(100.0, score)))


@router.get("/habits")
def list_habits(include_inactive: bool = False, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(TradingHabit).filter(TradingHabit.user_id == user.id)
    if not include_inactive:
        q = q.filter(TradingHabit.is_active.is_(True))
    rows = q.order_by(TradingHabit.sort_order.asc(), TradingHabit.created_at.asc()).all()
    return [_serialize_habit(h) for h in rows]


@router.post("/habits", status_code=status.HTTP_201_CREATED)
def create_habit(payload: HabitCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    h = TradingHabit(user_id=user.id, **payload.model_dump())
    db.add(h)
    db.commit()
    db.refresh(h)
    return _serialize_habit(h)


@router.patch("/habits/{habit_id}")
def update_habit(habit_id: str, payload: HabitUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    h = db.query(TradingHabit).filter(TradingHabit.id == habit_id, TradingHabit.user_id == user.id).first()
    if not h:
        raise HTTPException(status_code=404, detail="Habit not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(h, k, v)
    db.commit()
    db.refresh(h)
    return _serialize_habit(h)


@router.delete("/habits/{habit_id}")
def delete_habit(habit_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    h = db.query(TradingHabit).filter(TradingHabit.id == habit_id, TradingHabit.user_id == user.id).first()
    if not h:
        raise HTTPException(status_code=404, detail="Habit not found.")
    db.delete(h)
    db.commit()
    return {"ok": True}


@router.post("/habits/{habit_id}/toggle")
def toggle_habit(habit_id: str, payload: HabitToggle, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    h = db.query(TradingHabit).filter(TradingHabit.id == habit_id, TradingHabit.user_id == user.id).first()
    if not h:
        raise HTTPException(status_code=404, detail="Habit not found.")
    row = (
        db.query(HabitLog)
        .filter(HabitLog.habit_id == h.id, HabitLog.user_id == user.id, HabitLog.log_date == payload.log_date)
        .first()
    )
    if not row:
        row = HabitLog(
            user_id=user.id,
            habit_id=h.id,
            log_date=payload.log_date,
            completed=payload.completed,
            notes=payload.notes,
        )
        db.add(row)
    else:
        row.completed = payload.completed
        row.notes = payload.notes
    db.commit()
    return {"ok": True, "habit_id": h.id, "log_date": payload.log_date.isoformat(), "completed": row.completed}


@router.get("/tracker")
def get_progress_tracker(
    period: str = Query(default="daily", pattern="^(daily|weekly|monthly)$"),
    target_date: Optional[str] = Query(default=None, alias="date"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    anchor = _user_today(user)
    if target_date:
        try:
            anchor = date.fromisoformat(target_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    if period == "daily":
        start_d, end_d = anchor, anchor
    elif period == "weekly":
        start_d = anchor - timedelta(days=anchor.weekday())
        end_d = start_d + timedelta(days=6)
    else:
        start_d = anchor.replace(day=1)
        nxt = (start_d.replace(day=28) + timedelta(days=4)).replace(day=1)
        end_d = nxt - timedelta(days=1)

    habits = (
        db.query(TradingHabit)
        .filter(TradingHabit.user_id == user.id, TradingHabit.is_active.is_(True))
        .order_by(TradingHabit.sort_order.asc(), TradingHabit.created_at.asc())
        .all()
    )
    # Load last 90 days (+ end of ISO week for weekly habits!) for streaks + heatmap
    hist_start = min(start_d, anchor - timedelta(days=89))
    iso_week_end = anchor + timedelta(days=(6 - anchor.weekday()))
    hist_end = max(end_d, anchor, iso_week_end)
    logs = (
        db.query(HabitLog)
        .filter(HabitLog.user_id == user.id, HabitLog.log_date >= hist_start, HabitLog.log_date <= hist_end)
        .all()
    )
    by_habit_dates: dict[str, set[date]] = defaultdict(set)
    by_day_done: dict[date, set[str]] = defaultdict(set)
    for lg in logs:
        if lg.completed:
            by_habit_dates[lg.habit_id].add(lg.log_date)
            by_day_done[lg.log_date].add(lg.habit_id)

    total_habits = len(habits)
    routines = (
        db.query(DailyRoutine)
        .filter(DailyRoutine.user_id == user.id, DailyRoutine.routine_date >= hist_start, DailyRoutine.routine_date <= max(end_d, anchor))
        .all()
    )
    routine_map = {r.routine_date: r for r in routines}

    # Build period items + per-habit streak (respecting daily/weekdays/weekly frequency!)
    habit_items = []
    period_days = [start_d + timedelta(days=i) for i in range((end_d - start_d).days + 1)]
    total_done_period = 0
    total_expected_period = 0
    for h in habits:
        cur_s, best_s = _compute_streak(by_habit_dates[h.id], anchor, h.frequency)
        if h.frequency == "weekly":
            done_weeks = len({d.isocalendar()[:2] for d in period_days if d in by_habit_dates[h.id]})
            expected_in_period = _expected_occurrences(period_days, "weekly")
            done_in_period = done_weeks
        else:
            done_in_period = sum(
                1 for d in period_days if d in by_habit_dates[h.id] and (h.frequency != "weekdays" or d.weekday() < 5)
            )
            expected_in_period = _expected_occurrences(period_days, h.frequency)
        if period == "daily" and h.frequency == "weekly":
            expected_in_period = 1
        total_done_period += min(done_in_period, expected_in_period)
        total_expected_period += expected_in_period
        habit_items.append({
            **_serialize_habit(h),
            "completed_today": anchor in by_habit_dates[h.id],
            "completed_in_period": done_in_period,
            "expected_in_period": expected_in_period,
            "completion_rate": round(min(100.0, done_in_period / max(1, expected_in_period) * 100), 1),
            "current_streak": cur_s,
            "best_streak": best_s,
            "streak_unit": "w" if h.frequency == "weekly" else "d",
        })

    # Compute discipline score for any day via unified helper
    def _day_discipline(d: date) -> Optional[int]:
        return _compute_day_discipline(d, habits, by_day_done.get(d, set()), routine_map.get(d))

    # Overall consistency streak (days with >=50% habits done OR any routine completed)
    consistent_days: set[date] = set()
    for i in range(90):
        d = anchor - timedelta(days=i)
        done_c = len(by_day_done.get(d, set()))
        r = routine_map.get(d)
        if (total_habits > 0 and done_c >= max(1, (total_habits + 1) // 2)) or (
            r and (r.start_completed_at or r.report_completed_at or r.eod_completed_at)
        ):
            consistent_days.add(d)
    consistency_streak, best_consistency = _compute_streak(consistent_days, anchor)

    # 35-day heatmap calendar
    heatmap = []
    for i in range(34, -1, -1):
        d = anchor - timedelta(days=i)
        done_c = len(by_day_done.get(d, set()))
        r = routine_map.get(d)
        pct = round((done_c / total_habits) * 100, 1) if total_habits else 0.0
        heatmap.append({
            "date": d.isoformat(),
            "completed": done_c,
            "total": total_habits,
            "completion_pct": pct,
            "discipline_score": _day_discipline(d),
            "has_start": bool(r and r.start_completed_at),
            "has_report": bool(r and r.report_completed_at),
            "has_eod": bool(r and r.eod_completed_at),
        })

    done_today = len(by_day_done.get(anchor, set()))
    daily_pct = round((done_today / total_habits) * 100, 1) if total_habits else 0.0
    period_pct = round(min(100.0, (total_done_period / total_expected_period) * 100), 1) if total_expected_period else 0.0
    return {
        "period": period,
        "date": anchor.isoformat(),
        "range_start": start_d.isoformat(),
        "range_end": end_d.isoformat(),
        "total_habits": total_habits,
        "completed_today": done_today,
        "daily_completion_pct": daily_pct,
        "period_completion_pct": period_pct,
        "completed_in_period": total_done_period,
        "expected_in_period": total_expected_period,
        "discipline_score": _day_discipline(anchor),
        "consistency_streak": consistency_streak,
        "best_consistency_streak": best_consistency,
        "habits": habit_items,
        "heatmap": heatmap,
    }


@router.get("/analytics")
def get_progress_analytics(
    days: int = Query(default=90, ge=7, le=365),
    account_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Real discipline trends, mistake frequency, adherence vs profitability & weekly/monthly summaries."""
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy, account_id=account_id)
    reporting_ccy = ccy_info["reporting_currency"]
    acct_ccy_map = ccy_info["account_currency_map"]

    anchor = _user_today(user)
    start_d = anchor - timedelta(days=days - 1)
    start_utc, _ = local_day_bounds_utc(start_d, user_tz)
    _, end_utc = local_day_bounds_utc(anchor, user_tz)

    tq = db.query(Trade).filter(Trade.user_id == user.id)
    if account_id:
        tq = tq.filter(Trade.account_id == account_id)
    all_trades = tq.all()
    trades = []
    for t in all_trades:
        if t.status not in ("closed", "partial"):
            continue
        ev = t.exit_time or t.entry_time
        ev_u = ev if ev.tzinfo else ev.replace(tzinfo=timezone.utc)
        if start_utc <= ev_u <= end_utc:
            trades.append(t)

    # Load rule results for real adherence vs profitability buckets
    trade_ids = [t.id for t in trades]
    rule_by_trade: dict[str, list[bool]] = defaultdict(list)
    if trade_ids:
        for rr in db.query(TradeRuleResult).filter(TradeRuleResult.user_id == user.id, TradeRuleResult.trade_id.in_(trade_ids)).all():
            rule_by_trade[rr.trade_id].append(bool(rr.followed))

    # Mistake frequency from trades + journals + EOD reviews
    mistake_counts: dict[str, int] = defaultdict(int)
    for t in trades:
        for m in (t.mistakes or []):
            if str(m).strip():
                mistake_counts[str(m).strip()] += 1
    for j in db.query(JournalEntry).filter(JournalEntry.user_id == user.id, JournalEntry.entry_date >= start_d, JournalEntry.entry_date <= anchor).all():
        for m in (j.mistakes or []):
            if str(m).strip():
                mistake_counts[str(m).strip()] += 1
    routines = db.query(DailyRoutine).filter(DailyRoutine.user_id == user.id, DailyRoutine.routine_date >= start_d, DailyRoutine.routine_date <= anchor).all()
    for r in routines:
        for m in (r.eod_mistakes_json or []):
            if str(m).strip():
                mistake_counts[str(m).strip()] += 1

    # Habit consistency (frequency-aware expected occurrences)
    habits = db.query(TradingHabit).filter(TradingHabit.user_id == user.id, TradingHabit.is_active.is_(True)).all()
    logs = db.query(HabitLog).filter(HabitLog.user_id == user.id, HabitLog.log_date >= start_d, HabitLog.log_date <= anchor, HabitLog.completed.is_(True)).all()
    habit_done_by_day: dict[date, set[str]] = defaultdict(set)
    by_habit_logs: dict[str, set[date]] = defaultdict(set)
    for lg in logs:
        habit_done_by_day[lg.log_date].add(lg.habit_id)
        by_habit_logs[lg.habit_id].add(lg.log_date)
    all_window_days = [start_d + timedelta(days=i) for i in range(days)]
    exp_total = 0
    done_total = 0
    for h in habits:
        exp_h = _expected_occurrences(all_window_days, h.frequency)
        exp_total += exp_h
        if h.frequency == "weekly":
            done_total += min(exp_h, len({d.isocalendar()[:2] for d in all_window_days if d in by_habit_logs[h.id]}))
        else:
            done_total += min(
                exp_h,
                sum(1 for d in all_window_days if d in by_habit_logs[h.id] and (h.frequency != "weekdays" or d.weekday() < 5)),
            )

    # Rule adherence vs profitability buckets
    buckets = {
        "High Adherence (80-100%)": {"trades": 0, "wins": 0, "net_pnl": 0.0},
        "Partial (50-79%)": {"trades": 0, "wins": 0, "net_pnl": 0.0},
        "Low (<50%)": {"trades": 0, "wins": 0, "net_pnl": 0.0},
        "Unscored": {"trades": 0, "wins": 0, "net_pnl": 0.0},
    }
    weekly: dict[str, dict] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0, "discipline_scores": [], "habit_pcts": []})
    monthly: dict[str, dict] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0, "discipline_scores": [], "habit_pcts": []})

    for t in trades:
        ev = t.exit_time or t.entry_time
        ld = to_local_dt(ev, user_tz).date()
        pnl = float(convert_to_base_currency(to_decimal(t.net_pnl), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy))
        is_win = pnl > 0.01
        rrs = rule_by_trade.get(t.id)
        if rrs:
            pct = sum(1 for x in rrs if x) / len(rrs) * 100
            bkey = "High Adherence (80-100%)" if pct >= 80 else "Partial (50-79%)" if pct >= 50 else "Low (<50%)"
        else:
            bkey = "Unscored"
        buckets[bkey]["trades"] += 1
        if is_win:
            buckets[bkey]["wins"] += 1
        buckets[bkey]["net_pnl"] += pnl

        iso_y, iso_w, _ = ld.isocalendar()
        wk = f"{iso_y}-W{iso_w:02d}"
        mk = ld.strftime("%Y-%m")
        weekly[wk]["trades"] += 1
        weekly[wk]["net_pnl"] += pnl
        if is_win:
            weekly[wk]["wins"] += 1
        monthly[mk]["trades"] += 1
        monthly[mk]["net_pnl"] += pnl
        if is_win:
            monthly[mk]["wins"] += 1

    # Discipline trend series (unified scoring matching /tracker!)
    routine_map = {r.routine_date: r for r in routines}
    discipline_trend = []
    for i in range(days):
        d = start_d + timedelta(days=i)
        r = routine_map.get(d)
        done_ids = habit_done_by_day.get(d, set())
        h_pct = round(len(done_ids) / len(habits) * 100, 1) if habits else None
        disc = _compute_day_discipline(d, habits, done_ids, r)
        if disc is not None or r is not None:
            iso_y, iso_w, _ = d.isocalendar()
            wk = f"{iso_y}-W{iso_w:02d}"
            mk = d.strftime("%Y-%m")
            if disc is not None:
                weekly[wk]["discipline_scores"].append(disc)
                monthly[mk]["discipline_scores"].append(disc)
            if h_pct is not None:
                weekly[wk]["habit_pcts"].append(h_pct)
                monthly[mk]["habit_pcts"].append(h_pct)
            discipline_trend.append({
                "date": d.isoformat(),
                "discipline_score": disc,
                "habit_pct": h_pct,
                "emotional_readiness": r.emotional_readiness if r else None,
                "self_rating": r.self_assessment_rating if r else None,
            })

    def _summarize(mp: dict) -> list[dict]:
        out = []
        for k, v in sorted(mp.items()):
            ds = v["discipline_scores"]
            hp = v["habit_pcts"]
            out.append({
                "period": k,
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
                "avg_discipline": round(sum(ds) / len(ds), 1) if ds else None,
                "avg_habit_consistency": round(sum(hp) / len(hp), 1) if hp else None,
            })
        return out

    return {
        "days": days,
        "timezone": user_tz,
        "reporting_currency": reporting_ccy,
        "discipline_trend": discipline_trend[-60:],
        "mistake_frequency": [
            {"mistake": m, "count": c}
            for m, c in sorted(mistake_counts.items(), key=lambda kv: -kv[1])[:12]
        ],
        "adherence_vs_profitability": [
            {
                "bucket": name,
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for name, v in buckets.items()
        ],
        "habit_consistency_pct": (
            round(min(100.0, done_total / exp_total * 100), 1) if exp_total else 0.0
        ),
        "weekly_summaries": _summarize(weekly)[-12:],
        "monthly_summaries": _summarize(monthly)[-12:],
    }
