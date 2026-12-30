"""Phase 15 — Start My Day, Auto-Populated Daily Report Cards & End-of-Day Review API.

Financial metrics (P&L, trade count, win rate, commissions, duration, best/worst trade,
rule adherence %) are ALWAYS computed directly from real persisted database records,
respecting user timezone and optional `account_id` filter.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.helpers import (
    convert_to_base_currency,
    get_account_currency_summary,
    local_day_bounds_utc,
    serialize_trade,
)
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import DailyRoutine, JournalTemplate, Trade, TradeRuleResult, User
from app.services.math_engine import to_decimal

router = APIRouter(prefix="/routines", tags=["Daily Routines & Report Cards"])


class StartMyDayPayload(BaseModel):
    market_outlook: str = ""
    watchlist_json: list[str] = []
    trading_plan: str = ""
    max_daily_loss: Optional[float] = None
    max_trades_limit: Optional[int] = Field(default=None, ge=1, le=500)
    risk_per_trade_pct: Optional[float] = Field(default=None, ge=0, le=100)
    emotional_readiness: Optional[int] = Field(default=None, ge=1, le=10)
    readiness_mood: str = ""
    pre_market_checklist_json: list[dict[str, Any]] = []
    mark_completed: bool = True


class ReportCardPayload(BaseModel):
    report_template_id: Optional[str] = None
    discipline_score: Optional[int] = Field(default=None, ge=0, le=100)
    best_trade_id: Optional[str] = None
    worst_trade_id: Optional[str] = None
    lessons_learned: str = ""
    improvement_goals: str = ""
    report_card_json: dict[str, Any] = {}
    mark_completed: bool = True


class EodReviewPayload(BaseModel):
    planned_vs_actual: str = ""
    eod_mistakes_json: list[str] = []
    eod_emotions_json: list[str] = []
    playbook_adherence_notes: str = ""
    self_assessment_rating: Optional[int] = Field(default=None, ge=1, le=5)
    next_session_prep: str = ""
    mark_completed: bool = True


class TemplateVersionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    template_type: str = Field(default="report_card", pattern="^(daily|pre_market|report_card|eod|weekly|monthly|trade|backtest|note)$")
    content_markdown: str = ""
    sections_json: list[dict[str, Any]] = []
    is_default: bool = False


def _parse_date(day_str: str) -> date:
    try:
        return date.fromisoformat(day_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")


def _get_or_create_routine(db: Session, user_id: str, target_date: date) -> DailyRoutine:
    row = (
        db.query(DailyRoutine)
        .filter(DailyRoutine.user_id == user_id, DailyRoutine.routine_date == target_date)
        .first()
    )
    if not row:
        row = DailyRoutine(user_id=user_id, routine_date=target_date)
        db.add(row)
        db.flush()
    return row


def _serialize_routine(r: Optional[DailyRoutine], day_str: str) -> dict:
    if not r:
        return {
            "date": day_str,
            "start_my_day": {
                "market_outlook": "", "watchlist_json": [], "trading_plan": "",
                "max_daily_loss": None, "max_trades_limit": None, "risk_per_trade_pct": None,
                "emotional_readiness": None, "readiness_mood": "", "pre_market_checklist_json": [],
                "completed_at": None,
            },
            "report_card": {
                "report_template_id": None, "discipline_score": None,
                "best_trade_id": None, "worst_trade_id": None,
                "lessons_learned": "", "improvement_goals": "", "report_card_json": {},
                "completed_at": None,
            },
            "eod_review": {
                "planned_vs_actual": "", "eod_mistakes_json": [], "eod_emotions_json": [],
                "playbook_adherence_notes": "", "self_assessment_rating": None,
                "next_session_prep": "", "completed_at": None,
            },
        }
    return {
        "id": r.id,
        "date": day_str,
        "start_my_day": {
            "market_outlook": r.market_outlook,
            "watchlist_json": r.watchlist_json or [],
            "trading_plan": r.trading_plan,
            "max_daily_loss": float(r.max_daily_loss) if r.max_daily_loss is not None else None,
            "max_trades_limit": r.max_trades_limit,
            "risk_per_trade_pct": float(r.risk_per_trade_pct) if r.risk_per_trade_pct is not None else None,
            "emotional_readiness": r.emotional_readiness,
            "readiness_mood": r.readiness_mood,
            "pre_market_checklist_json": r.pre_market_checklist_json or [],
            "completed_at": r.start_completed_at.isoformat() if r.start_completed_at else None,
        },
        "report_card": {
            "report_template_id": r.report_template_id,
            "discipline_score": r.discipline_score,
            "best_trade_id": r.best_trade_id,
            "worst_trade_id": r.worst_trade_id,
            "lessons_learned": r.lessons_learned,
            "improvement_goals": r.improvement_goals,
            "report_card_json": r.report_card_json or {},
            "completed_at": r.report_completed_at.isoformat() if r.report_completed_at else None,
        },
        "eod_review": {
            "planned_vs_actual": r.planned_vs_actual,
            "eod_mistakes_json": r.eod_mistakes_json or [],
            "eod_emotions_json": r.eod_emotions_json or [],
            "playbook_adherence_notes": r.playbook_adherence_notes,
            "self_assessment_rating": r.self_assessment_rating,
            "next_session_prep": r.next_session_prep,
            "completed_at": r.eod_completed_at.isoformat() if r.eod_completed_at else None,
        },
    }


@router.get("/daily/{day_str}")
def get_daily_routine(
    day_str: str,
    account_id: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_date = _parse_date(day_str)
    user_tz = user.preferences.timezone if user.preferences else "UTC"
    base_ccy = (user.preferences.base_currency if user.preferences else "USD").upper()
    ccy_info = get_account_currency_summary(db, user.id, base_ccy, account_id=account_id)
    reporting_ccy = ccy_info["reporting_currency"]
    acct_ccy_map = ccy_info["account_currency_map"]

    start_utc, end_utc = local_day_bounds_utc(target_date, user_tz)
    tq = db.query(Trade).filter(Trade.user_id == user.id)
    if account_id:
        tq = tq.filter(Trade.account_id == account_id)
    all_trades = tq.order_by(Trade.entry_time.asc()).all()
    day_trades = []
    for t in all_trades:
        ev = (t.exit_time or t.entry_time) if t.status in ("closed", "partial") else t.entry_time
        ev_u = ev if ev.tzinfo else ev.replace(tzinfo=timezone.utc)
        if start_utc <= ev_u <= end_utc:
            day_trades.append(t)

    closed = [t for t in day_trades if t.status in ("closed", "partial")]
    partial_count = sum(1 for t in closed if t.status == "partial")
    converted_pnls = [
        (t, float(convert_to_base_currency(to_decimal(t.net_pnl), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy)))
        for t in closed
    ]
    net_pnl = round(sum(p for _, p in converted_pnls), 2)
    gross_pnl = round(
        sum(float(convert_to_base_currency(to_decimal(t.gross_pnl), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy)) for t in closed),
        2,
    )
    comm_only = round(
        sum(float(convert_to_base_currency(abs(to_decimal(t.commissions)), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy)) for t in closed),
        2,
    )
    fees_only = round(
        sum(float(convert_to_base_currency(abs(to_decimal(t.fees)), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy)) for t in closed),
        2,
    )
    # MT5 sign convention: negative swap = paid cost, positive swap = credit
    swap_total = round(
        sum(float(convert_to_base_currency(to_decimal(t.swap_charges), acct_ccy_map.get(t.account_id, reporting_ccy), reporting_ccy)) for t in closed),
        2,
    )
    commissions = round(comm_only + fees_only, 2)
    # Exact per-trade reconciliation handles BOTH MT5 canonical (gross - comm - fee + swap)
    # and manual/CSV trades (gross - (comm + fee + swap) * closed_ratio for partial closes).
    expected_net_dec = Decimal("0")
    for t in closed:
        src_ccy = acct_ccy_map.get(t.account_id, reporting_ccy)
        g = to_decimal(t.gross_pnl)
        c_raw = to_decimal(t.commissions)
        f_raw = to_decimal(t.fees)
        s_raw = to_decimal(t.swap_charges)
        is_mt5_canon = bool(t.external_id and "-pos-" in t.external_id)
        if is_mt5_canon:
            exp_t = g - abs(c_raw) - abs(f_raw) + s_raw
        else:
            qty = to_decimal(t.quantity)
            open_q = to_decimal(t.open_quantity) if t.open_quantity is not None else Decimal("0")
            if t.status == "partial" and qty > Decimal("0") and open_q > Decimal("0"):
                exp_t = g - (c_raw + f_raw + s_raw) * ((qty - open_q) / qty)
            else:
                exp_t = g - (c_raw + f_raw + s_raw)
        expected_net_dec += convert_to_base_currency(exp_t, src_ccy, reporting_ccy)
    expected_net = round(float(expected_net_dec), 2)
    total_trading_costs = round(gross_pnl - net_pnl, 2)
    recon_diff = round(net_pnl - expected_net, 2)
    wins = sum(1 for _, p in converted_pnls if p > 0.01)
    losses = sum(1 for _, p in converted_pnls if p < -0.01)
    durations = [int(t.holding_duration_seconds) for t in closed if t.holding_duration_seconds is not None]
    total_dur = sum(durations)
    avg_dur = int(round(total_dur / len(durations))) if durations else 0

    best_pair = max(converted_pnls, key=lambda x: x[1], default=None)
    worst_pair = min(converted_pnls, key=lambda x: x[1], default=None)

    # Real rule adherence % across this day's trades
    tids = [t.id for t in day_trades]
    adherence_pct = None
    rule_followed = 0
    rule_total = 0
    if tids:
        rrs = db.query(TradeRuleResult).filter(TradeRuleResult.user_id == user.id, TradeRuleResult.trade_id.in_(tids)).all()
        if rrs:
            rule_total = len(rrs)
            rule_followed = sum(1 for x in rrs if x.followed)
            adherence_pct = round(rule_followed / rule_total * 100, 1)

    routine = (
        db.query(DailyRoutine)
        .filter(DailyRoutine.user_id == user.id, DailyRoutine.routine_date == target_date)
        .first()
    )

    # Risk-limit compliance check (planned vs actual!)
    max_loss_breached = False
    max_trades_breached = False
    if routine:
        if routine.max_daily_loss is not None and net_pnl < -abs(float(routine.max_daily_loss)):
            max_loss_breached = True
        if routine.max_trades_limit is not None and len(day_trades) > int(routine.max_trades_limit):
            max_trades_breached = True

    return {
        "date": day_str,
        "timezone": user_tz,
        "reporting_currency": reporting_ccy,
        "routine": _serialize_routine(routine, day_str),
        "auto_metrics": {
            "trade_count": len(day_trades),
            "closed_trades": len(closed),
            "partial_trades": partial_count,
            "wins": wins,
            "losses": losses,
            "win_rate": round(wins / len(closed) * 100, 1) if closed else 0.0,
            "gross_pnl": gross_pnl,
            "net_pnl": net_pnl,
            "commissions": comm_only,
            "fees": fees_only,
            "swap_charges": swap_total,
            "commissions_and_fees": commissions,
            "total_trading_costs": total_trading_costs,
            "pnl_reconciliation_diff": recon_diff,
            "pnl_reconciled": abs(recon_diff) <= 0.02,
            "total_duration_seconds": total_dur,
            "avg_duration_seconds": avg_dur,
            "rule_adherence_pct": adherence_pct,
            "rules_followed": rule_followed,
            "rules_total": rule_total,
            "max_daily_loss_breached": max_loss_breached,
            "max_trades_limit_breached": max_trades_breached,
            "best_trade": serialize_trade(best_pair[0]) if best_pair else None,
            "worst_trade": serialize_trade(worst_pair[0]) if worst_pair else None,
        },
        "trades": [serialize_trade(t) for t in day_trades],
    }


@router.put("/daily/{day_str}/start")
def save_start_my_day(
    day_str: str,
    payload: StartMyDayPayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = _get_or_create_routine(db, user.id, _parse_date(day_str))
    r.market_outlook = payload.market_outlook
    r.watchlist_json = [s.strip() for s in payload.watchlist_json if str(s).strip()][:50]
    r.trading_plan = payload.trading_plan
    r.max_daily_loss = Decimal(str(payload.max_daily_loss)) if payload.max_daily_loss is not None else None
    r.max_trades_limit = payload.max_trades_limit
    r.risk_per_trade_pct = Decimal(str(payload.risk_per_trade_pct)) if payload.risk_per_trade_pct is not None else None
    r.emotional_readiness = payload.emotional_readiness
    r.readiness_mood = payload.readiness_mood[:32]
    r.pre_market_checklist_json = payload.pre_market_checklist_json
    if payload.mark_completed:
        r.start_completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(r)
    return _serialize_routine(r, day_str)


@router.put("/daily/{day_str}/report-card")
def save_report_card(
    day_str: str,
    payload: ReportCardPayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = _get_or_create_routine(db, user.id, _parse_date(day_str))
    # Verify optional trade ownership
    for tid in (payload.best_trade_id, payload.worst_trade_id):
        if tid:
            owns = db.query(Trade.id).filter(Trade.id == tid, Trade.user_id == user.id).first()
            if not owns:
                raise HTTPException(status_code=404, detail="Referenced trade not found.")
    if payload.report_template_id:
        t_ok = db.query(JournalTemplate.id).filter(JournalTemplate.id == payload.report_template_id, JournalTemplate.user_id == user.id).first()
        if not t_ok:
            raise HTTPException(status_code=404, detail="Referenced template not found.")
    r.report_template_id = payload.report_template_id
    r.discipline_score = payload.discipline_score
    r.best_trade_id = payload.best_trade_id
    r.worst_trade_id = payload.worst_trade_id
    r.lessons_learned = payload.lessons_learned
    r.improvement_goals = payload.improvement_goals
    r.report_card_json = payload.report_card_json
    if payload.mark_completed:
        r.report_completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(r)
    return _serialize_routine(r, day_str)


@router.put("/daily/{day_str}/eod")
def save_eod_review(
    day_str: str,
    payload: EodReviewPayload,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = _get_or_create_routine(db, user.id, _parse_date(day_str))
    r.planned_vs_actual = payload.planned_vs_actual
    r.eod_mistakes_json = [m.strip() for m in payload.eod_mistakes_json if str(m).strip()][:30]
    r.eod_emotions_json = [e.strip() for e in payload.eod_emotions_json if str(e).strip()][:30]
    r.playbook_adherence_notes = payload.playbook_adherence_notes
    r.self_assessment_rating = payload.self_assessment_rating
    r.next_session_prep = payload.next_session_prep
    if payload.mark_completed:
        r.eod_completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(r)
    return _serialize_routine(r, day_str)


@router.get("/templates")
def list_versioned_templates(
    template_type: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(JournalTemplate).filter(JournalTemplate.user_id == user.id)
    if template_type:
        q = q.filter(JournalTemplate.template_type == template_type)
    rows = q.order_by(JournalTemplate.name.asc(), JournalTemplate.version.desc()).all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "template_type": t.template_type,
            "content_markdown": t.content_markdown,
            "sections_json": t.sections_json or [],
            "is_default": t.is_default,
            "version": int(getattr(t, "version", 1) or 1),
            "parent_template_id": getattr(t, "parent_template_id", None),
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        }
        for t in rows
    ]


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(payload: TemplateVersionCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = JournalTemplate(user_id=user.id, version=1, **payload.model_dump())
    db.add(t)
    db.commit()
    db.refresh(t)
    return {
        "id": t.id, "name": t.name, "template_type": t.template_type,
        "content_markdown": t.content_markdown, "sections_json": t.sections_json or [],
        "is_default": t.is_default, "version": t.version,
    }


@router.put("/templates/{template_id}")
def create_template_version(
    template_id: str,
    payload: TemplateVersionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new versioned snapshot while keeping historical template versions intact."""
    old = db.query(JournalTemplate).filter(JournalTemplate.id == template_id, JournalTemplate.user_id == user.id).first()
    if not old:
        raise HTTPException(status_code=404, detail="Template not found.")
    new_ver = int(getattr(old, "version", 1) or 1) + 1
    root_id = getattr(old, "parent_template_id", None) or old.id
    nv = JournalTemplate(
        user_id=user.id,
        name=payload.name,
        template_type=payload.template_type,
        content_markdown=payload.content_markdown,
        sections_json=payload.sections_json,
        is_default=payload.is_default,
        version=new_ver,
        parent_template_id=root_id,
    )
    db.add(nv)
    db.commit()
    db.refresh(nv)
    return {
        "id": nv.id, "name": nv.name, "template_type": nv.template_type,
        "content_markdown": nv.content_markdown, "sections_json": nv.sections_json or [],
        "is_default": nv.is_default, "version": nv.version, "parent_template_id": nv.parent_template_id,
    }
