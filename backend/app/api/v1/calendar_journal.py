"""Trading Calendar & Daily Journal API."""
from __future__ import annotations

import calendar as py_cal
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.helpers import (
    convert_to_base_currency,
    get_account_currency_summary,
    local_day_bounds_utc,
    serialize_trade,
    to_local_dt,
)
from app.services.math_engine import to_decimal
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import DailyRoutine, HabitLog, JournalEntry, JournalTemplate, Trade, TradingHabit, User

router = APIRouter(tags=["Calendar & Daily Journal"])


class DailyJournalUpsert(BaseModel):
    title: Optional[str] = None
    content: str = ""
    pre_market_plan: str = ""
    daily_goals: str = ""
    post_market_review: str = ""
    mood: str = ""
    emotions: list[str] = []
    mistakes: list[str] = []
    lessons_learned: str = ""
    adherence_score: Optional[int] = None
    checklist_json: list = []
    tags_json: list = []
    template_id: Optional[str] = None


class TemplateCreate(BaseModel):
    name: str
    template_type: str = "daily"
    content_markdown: str = ""
    sections_json: list = []
    is_default: bool = False


@router.get("/calendar")
def get_calendar_month(
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    account_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    first_day = date(year, month, 1)
    last_dom = py_cal.monthrange(year, month)[1]
    last_day = date(year, month, last_dom)
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy, account_id=account_id)
    reporting_ccy = ccy_info["reporting_currency"]
    acct_ccy_map = ccy_info["account_currency_map"]

    start_dt, _ = local_day_bounds_utc(first_day, user_tz)
    _, end_dt = local_day_bounds_utc(last_day, user_tz)

    q = db.query(Trade).filter(Trade.user_id == user.id)
    if account_id:
        q = q.filter(Trade.account_id == account_id)
    # Match trades whose realized close date (or entry date if open) falls within local month bounds
    candidates = q.all()
    trades = []
    for t in candidates:
        event_dt = (t.exit_time or t.entry_time) if t.status in ("closed", "partial") else t.entry_time
        event_utc = event_dt if event_dt.tzinfo else event_dt.replace(tzinfo=timezone.utc)
        if start_dt <= event_utc <= end_dt:
            trades.append(t)

    journals = (
        db.query(JournalEntry)
        .filter(
            JournalEntry.user_id == user.id,
            JournalEntry.entry_type == "daily",
            JournalEntry.entry_date >= first_day,
            JournalEntry.entry_date <= last_day,
        )
        .all()
    )
    journal_dates = {j.entry_date.isoformat() for j in journals if j.entry_date}

    # Unified Calendar enrichment: habits + Start My Day + Report Card + EOD Review
    total_habits = db.query(TradingHabit.id).filter(TradingHabit.user_id == user.id, TradingHabit.is_active.is_(True)).count()
    habit_done_map: dict[str, int] = defaultdict(int)
    for hl in db.query(HabitLog).filter(
        HabitLog.user_id == user.id, HabitLog.log_date >= first_day, HabitLog.log_date <= last_day, HabitLog.completed.is_(True)
    ).all():
        habit_done_map[hl.log_date.isoformat()] += 1
    routine_map: dict[str, DailyRoutine] = {
        r.routine_date.isoformat(): r
        for r in db.query(DailyRoutine).filter(
            DailyRoutine.user_id == user.id, DailyRoutine.routine_date >= first_day, DailyRoutine.routine_date <= last_day
        ).all()
    }

    day_map: dict[str, dict] = defaultdict(lambda: {"net_pnl": 0.0, "gross_pnl": 0.0, "trades": 0, "wins": 0, "losses": 0})
    for t in trades:
        event_dt = (t.exit_time or t.entry_time) if t.status in ("closed", "partial") else t.entry_time
        key = to_local_dt(event_dt, user_tz).date().isoformat()
        src_ccy = acct_ccy_map.get(t.account_id, reporting_ccy)
        pnl = float(convert_to_base_currency(to_decimal(t.net_pnl), src_ccy, reporting_ccy))
        gp = float(convert_to_base_currency(to_decimal(t.gross_pnl), src_ccy, reporting_ccy))
        day_map[key]["net_pnl"] += pnl
        day_map[key]["gross_pnl"] += gp
        day_map[key]["trades"] += 1
        if t.status in ("closed", "partial"):
            if pnl > 0.01:
                day_map[key]["wins"] += 1
            elif pnl < -0.01:
                day_map[key]["losses"] += 1

    days_list = []
    weekly_map: dict[int, dict] = defaultdict(lambda: {"net_pnl": 0.0, "trades": 0, "trading_days": 0})
    win_days = 0
    loss_days = 0
    total_pnl = 0.0
    total_trades = 0

    for d_num in range(1, last_dom + 1):
        cur = date(year, month, d_num)
        key = cur.isoformat()
        info = day_map.get(key)
        week_num = cur.isocalendar()[1]
        if info:
            np = round(info["net_pnl"], 2)
            wr = round(info["wins"] / info["trades"] * 100, 1) if info["trades"] else 0.0
            total_pnl += np
            total_trades += info["trades"]
            if np > 0.01:
                win_days += 1
            elif np < -0.01:
                loss_days += 1
            weekly_map[week_num]["net_pnl"] += np
            weekly_map[week_num]["trades"] += info["trades"]
            weekly_map[week_num]["trading_days"] += 1
            r_obj = routine_map.get(key)
            days_list.append({
                "date": key,
                "net_pnl": np,
                "gross_pnl": round(info["gross_pnl"], 2),
                "trades": info["trades"],
                "wins": info["wins"],
                "losses": info["losses"],
                "win_rate": wr,
                "has_journal": key in journal_dates,
                "habit_completed": habit_done_map.get(key, 0),
                "habit_total": total_habits,
                "has_start_routine": bool(r_obj and r_obj.start_completed_at),
                "has_report_card": bool(r_obj and r_obj.report_completed_at),
                "has_eod_review": bool(r_obj and r_obj.eod_completed_at),
                "discipline_score": r_obj.discipline_score if r_obj else None,
            })
        else:
            r_obj = routine_map.get(key)
            days_list.append({
                "date": key,
                "net_pnl": 0.0,
                "gross_pnl": 0.0,
                "trades": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0.0,
                "has_journal": key in journal_dates,
                "habit_completed": habit_done_map.get(key, 0),
                "habit_total": total_habits,
                "has_start_routine": bool(r_obj and r_obj.start_completed_at),
                "has_report_card": bool(r_obj and r_obj.report_completed_at),
                "has_eod_review": bool(r_obj and r_obj.eod_completed_at),
                "discipline_score": r_obj.discipline_score if r_obj else None,
            })

    trading_days = win_days + loss_days
    return {
        "year": year,
        "month": month,
        "timezone": user_tz,
        "reporting_currency": reporting_ccy,
        "mixed_currencies": ccy_info["mixed_currencies"],
        "days": days_list,
        "summary": {
            "net_pnl": round(total_pnl, 2),
            "total_trades": total_trades,
            "trading_days": len(day_map),
            "winning_days": win_days,
            "losing_days": loss_days,
            "day_win_rate": round(win_days / trading_days * 100, 1) if trading_days > 0 else 0.0,
        },
        "weekly_summaries": [
            {"week": w, "net_pnl": round(v["net_pnl"], 2), "trades": v["trades"], "trading_days": v["trading_days"]}
            for w, v in sorted(weekly_map.items())
        ],
    }


@router.get("/journal/daily/{day_str}")
def get_daily_journal(day_str: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        target_date = date.fromisoformat(day_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    user_tz = user.preferences.timezone if user.preferences else "UTC"
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy)
    acct_ccy_map = ccy_info["account_currency_map"]

    start_dt, end_dt = local_day_bounds_utc(target_date, user_tz)
    candidates = db.query(Trade).filter(Trade.user_id == user.id).order_by(Trade.entry_time.asc()).all()
    trades = []
    for t in candidates:
        event_dt = (t.exit_time or t.entry_time) if t.status in ("closed", "partial") else t.entry_time
        event_utc = event_dt if event_dt.tzinfo else event_dt.replace(tzinfo=timezone.utc)
        if start_dt <= event_utc <= end_dt:
            trades.append(t)

    entry = (
        db.query(JournalEntry)
        .filter(
            JournalEntry.user_id == user.id,
            JournalEntry.entry_type == "daily",
            JournalEntry.entry_date == target_date,
        )
        .first()
    )
    closed = [t for t in trades if t.status in ("closed", "partial")]
    net_pnl = round(
        sum(float(convert_to_base_currency(to_decimal(t.net_pnl), acct_ccy_map.get(t.account_id, base_ccy), base_ccy)) for t in closed),
        2,
    )
    gross_pnl = round(
        sum(float(convert_to_base_currency(to_decimal(t.gross_pnl), acct_ccy_map.get(t.account_id, base_ccy), base_ccy)) for t in closed),
        2,
    )
    wins = sum(1 for t in closed if float(t.net_pnl) > 0.01)

    return {
        "date": day_str,
        "timezone": user_tz,
        "reporting_currency": base_ccy,
        "summary": {
            "total_trades": len(trades),
            "closed_trades": len(closed),
            "wins": wins,
            "losses": sum(1 for t in closed if float(t.net_pnl) < -0.01),
            "win_rate": round(wins / len(closed) * 100, 1) if closed else 0.0,
            "net_pnl": net_pnl,
            "gross_pnl": gross_pnl,
            "total_costs": round(
                sum(float(abs(to_decimal(t.commissions)) + abs(to_decimal(t.fees)) - to_decimal(t.swap_charges)) for t in closed),
                2,
            ),
        },
        "trades": [serialize_trade(t) for t in trades],
        "entry": {
            "id": entry.id,
            "title": entry.title,
            "content": entry.content,
            "pre_market_plan": entry.pre_market_plan,
            "daily_goals": entry.daily_goals,
            "post_market_review": entry.post_market_review,
            "mood": entry.mood,
            "emotions": entry.emotions or [],
            "mistakes": entry.mistakes or [],
            "lessons_learned": entry.lessons_learned,
            "adherence_score": entry.adherence_score,
            "checklist_json": entry.checklist_json or [],
            "tags_json": entry.tags_json or [],
            "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
        } if entry else None,
    }


@router.put("/journal/daily/{day_str}")
def upsert_daily_journal(
    day_str: str,
    payload: DailyJournalUpsert,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        target_date = date.fromisoformat(day_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    entry = (
        db.query(JournalEntry)
        .filter(
            JournalEntry.user_id == user.id,
            JournalEntry.entry_type == "daily",
            JournalEntry.entry_date == target_date,
        )
        .first()
    )
    if not entry:
        entry = JournalEntry(
            user_id=user.id,
            entry_type="daily",
            entry_date=target_date,
            title=payload.title or f"Daily Journal — {day_str}",
        )
        db.add(entry)
    elif payload.title:
        entry.title = payload.title

    entry.content = payload.content
    entry.pre_market_plan = payload.pre_market_plan
    entry.daily_goals = payload.daily_goals
    entry.post_market_review = payload.post_market_review
    entry.mood = payload.mood
    entry.emotions = payload.emotions
    entry.mistakes = payload.mistakes
    entry.lessons_learned = payload.lessons_learned
    entry.adherence_score = payload.adherence_score
    entry.checklist_json = payload.checklist_json
    entry.tags_json = payload.tags_json
    entry.template_id = payload.template_id
    db.commit()
    db.refresh(entry)
    return {
        "id": entry.id,
        "date": day_str,
        "title": entry.title,
        "updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
    }


@router.get("/journal/templates")
def list_templates(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(JournalTemplate).filter(JournalTemplate.user_id == user.id).order_by(JournalTemplate.created_at.asc()).all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "template_type": t.template_type,
            "content_markdown": t.content_markdown,
            "sections_json": t.sections_json,
            "is_default": t.is_default,
        }
        for t in rows
    ]


@router.post("/journal/templates")
def create_template(payload: TemplateCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tpl = JournalTemplate(
        user_id=user.id,
        name=payload.name.strip(),
        template_type=payload.template_type,
        content_markdown=payload.content_markdown,
        sections_json=payload.sections_json,
        is_default=payload.is_default,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return {"id": tpl.id, "name": tpl.name, "template_type": tpl.template_type, "content_markdown": tpl.content_markdown}


@router.delete("/journal/templates/{tpl_id}")
def delete_template(tpl_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tpl = db.query(JournalTemplate).filter(JournalTemplate.id == tpl_id, JournalTemplate.user_id == user.id).first()
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found.")
    db.delete(tpl)
    db.commit()
    return {"ok": True}
