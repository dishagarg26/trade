"""AI Trading Assistant, Performance Insights & Automated Reviews API."""
from __future__ import annotations

from datetime import timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import (
    AIConversation,
    AIMessage,
    JournalEntry,
    Strategy,
    Tag,
    Trade,
    TradeRuleResult,
    TradeTag,
    TradingAccount,
    User,
)
from app.services.ai_service import (
    build_verified_analytics_snapshot,
    extract_query_filters,
    generate_ai_response,
    generate_report_markdown,
)
from app.services.math_engine import to_decimal

router = APIRouter(prefix="/ai", tags=["AI Trading Assistant"])
settings = get_settings()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: Optional[str] = None
    account_id: Optional[str] = None


def _load_snapshot(db: Session, user_id: str, account_id: Optional[str] = None) -> dict:
    tq = db.query(Trade).filter(Trade.user_id == user_id)
    aq = db.query(TradingAccount).filter(TradingAccount.user_id == user_id)
    if account_id:
        tq = tq.filter(Trade.account_id == account_id)
        aq = aq.filter(TradingAccount.id == account_id)
    trades = tq.all()
    init_bal = float(sum((to_decimal(a.initial_balance) for a in aq.all()), to_decimal(0)))
    strategies_by_id = {s.id: s.name for s in db.query(Strategy).filter(Strategy.user_id == user_id).all()}
    trade_ids = [t.id for t in trades]
    rule_results = (
        [{"followed": r.followed, "rule_id": r.rule_id} for r in db.query(TradeRuleResult).filter(TradeRuleResult.trade_id.in_(trade_ids)).all()]
        if trade_ids else []
    )
    trade_dicts = [
        {
            "id": t.id,
            "symbol": t.symbol,
            "direction": t.direction,
            "status": t.status,
            "entry_time": t.entry_time,
            "exit_time": t.exit_time,
            "gross_pnl": float(t.gross_pnl),
            "net_pnl": float(t.net_pnl),
            "commissions": float(t.commissions),
            "fees": float(t.fees),
            "swap_charges": float(t.swap_charges),
            "r_multiple": float(t.r_multiple) if t.r_multiple is not None else None,
            "planned_rr": float(t.planned_rr) if t.planned_rr is not None else None,
            "holding_duration_seconds": t.holding_duration_seconds,
            "strategy_id": t.strategy_id,
            "trading_session": t.trading_session,
            "asset_class": t.asset_class,
            "emotional_state": t.emotional_state,
            "emotions": t.emotions or [],
            "mistakes": t.mistakes or [],
        }
        for t in trades
    ]
    return build_verified_analytics_snapshot(trade_dicts, strategies_by_id, rule_results, initial_balance=init_bal)


@router.get("/status")
def ai_status():
    configured = settings.LLM_PROVIDER.lower() not in ("none", "", "disabled") and bool(settings.LLM_API_KEY)
    return {
        "llm_configured": configured,
        "provider": settings.LLM_PROVIDER if configured else "statistical_engine",
        "model": settings.LLM_MODEL if configured else "EdgeLedger Verified Analytics Engine",
        "grounding_mode": "verified_db_snapshot",
    }


@router.get("/conversations")
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(AIConversation)
        .filter(AIConversation.user_id == user.id)
        .order_by(AIConversation.updated_at.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "title": c.title,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            "message_count": len(c.messages),
        }
        for c in rows
    ]


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = db.query(AIConversation).filter(AIConversation.id == conv_id, AIConversation.user_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {
        "id": c.id,
        "title": c.title,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "evidence": m.evidence_json,
                "llm_used": m.llm_used,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in c.messages
        ],
    }


@router.post("/chat")
async def chat_with_assistant(payload: ChatRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = None
    if payload.conversation_id:
        conv = db.query(AIConversation).filter(
            AIConversation.id == payload.conversation_id, AIConversation.user_id == user.id
        ).first()
    if not conv:
        conv = AIConversation(
            user_id=user.id,
            title=payload.message[:60].strip() or "Trading Review",
        )
        db.add(conv)
        db.flush()

    snapshot = _load_snapshot(db, user.id, payload.account_id)
    user_trades_q = db.query(Trade).filter(Trade.user_id == user.id)
    if payload.account_id:
        user_trades_q = user_trades_q.filter(Trade.account_id == payload.account_id)
    all_user_trades = user_trades_q.order_by(Trade.entry_time.desc()).limit(250).all()
    available_syms = list({t.symbol for t in all_user_trades})
    parsed_filters = extract_query_filters(payload.message, available_syms)

    # Filter matching trade-level evidence rows (strictly owned by user, redacted of account numbers)
    matched = []
    for t in all_user_trades:
        if parsed_filters.get("direction") and t.direction != parsed_filters["direction"]:
            continue
        if parsed_filters.get("symbol") and t.symbol.upper() != parsed_filters["symbol"]:
            continue
        if parsed_filters.get("start_dt"):
            et = t.entry_time.replace(tzinfo=timezone.utc) if t.entry_time and not t.entry_time.tzinfo else t.entry_time
            if et and et < parsed_filters["start_dt"]:
                continue
        matched.append(t)
    evidence_trades = [
        {
            "id": t.id,
            "symbol": t.symbol,
            "direction": t.direction,
            "status": t.status,
            "entry_time": t.entry_time.isoformat() if t.entry_time else None,
            "net_pnl": float(t.net_pnl),
            "r_multiple": float(t.r_multiple) if t.r_multiple is not None else None,
        }
        for t in matched[:8]
    ]
    enriched_snapshot = {**snapshot, "recent_evidence_trades": evidence_trades}

    db.add(AIMessage(conversation_id=conv.id, role="user", content=payload.message))
    reply_md, engine_used = await generate_ai_response(payload.message, enriched_snapshot)
    assistant_msg = AIMessage(
        conversation_id=conv.id,
        role="assistant",
        content=reply_md,
        evidence_json={
            "closed_trades": snapshot["closed_trades"],
            "net_pnl": snapshot["net_pnl"],
            "win_rate": snapshot["win_rate"],
            "profit_factor": snapshot["profit_factor"],
            "sample_trade_ids": snapshot["sample_trade_ids"],
            "evidence_trades": evidence_trades,
            "applied_filters": {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in parsed_filters.items()},
        },
        llm_used=engine_used,
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)
    return {
        "conversation_id": conv.id,
        "message": {
            "id": assistant_msg.id,
            "role": "assistant",
            "content": assistant_msg.content,
            "evidence": assistant_msg.evidence_json,
            "llm_used": engine_used,
            "created_at": assistant_msg.created_at.isoformat(),
        },
    }


class ReviewGenerateRequest(BaseModel):
    period: str = Field(default="weekly", pattern="^(daily|weekly|monthly)$")
    account_id: Optional[str] = None
    save_to_journal: bool = True


@router.post("/review/generate")
def generate_review(
    payload: ReviewGenerateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timezone as _tz

    snap = _load_snapshot(db, user.id, payload.account_id)
    jrows = (
        db.query(JournalEntry)
        .filter(JournalEntry.user_id == user.id, JournalEntry.entry_type.in_(["daily", "note", "pre_market"]))
        .order_by(JournalEntry.created_at.desc())
        .limit(6)
        .all()
    )
    journal_notes = [
        {
            "date": j.entry_date.isoformat() if j.entry_date else None,
            "mood": j.mood,
            "lessons_learned": j.lessons_learned,
            "content": j.content,
        }
        for j in jrows
    ]
    md = generate_report_markdown(period=payload.period, snapshot=snap, journal_notes=journal_notes)
    entry_id = None
    if payload.save_to_journal:
        entry = JournalEntry(
            user_id=user.id,
            account_id=payload.account_id,
            entry_type=payload.period,
            entry_date=datetime.now(_tz.utc).date(),
            title=f"{payload.period.title()} AI Review ({datetime.now(_tz.utc).strftime('%Y-%m-%d')})",
            content=md,
            tags_json=["ai_review", payload.period],
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        entry_id = entry.id
    return {
        "period": payload.period,
        "journal_entry_id": entry_id,
        "markdown": md,
        "closed_trades": snap["closed_trades"],
        "net_pnl": snap["net_pnl"],
        "disclaimer": "Strictly grounded in verified DB records and journal entries. Not financial advice.",
    }


@router.get("/insights")
def get_performance_insights(
    account_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    snap = _load_snapshot(db, user.id, account_id)
    insights = []

    if snap["closed_trades"] == 0:
        return {"snapshot": snap, "insights": []}

    # Best strategy edge
    if snap["strategies_ranked"]:
        best = snap["strategies_ranked"][0]
        worst = snap["strategies_ranked"][-1]
        if best["net_pnl"] > 0:
            insights.append({
                "severity": "positive",
                "category": "Strategy Edge",
                "title": f"{best['strategy']} leads performance",
                "detail": f"Generated ${best['net_pnl']:,.2f} net P&L across {best['trades']} trades ({best['win_rate']}% win rate).",
            })
        if len(snap["strategies_ranked"]) > 1 and worst["net_pnl"] < 0:
            insights.append({
                "severity": "warning",
                "category": "Performance Drag",
                "title": f"{worst['strategy']} is net negative",
                "detail": f"Lost ${abs(worst['net_pnl']):,.2f} across {worst['trades']} trades ({worst['win_rate']}% win rate). Review setup filters.",
            })

    # Session insight
    if len(snap["sessions_ranked"]) >= 2:
        low_s = snap["sessions_ranked"][0]
        if low_s["win_rate"] < 45 and low_s["trades"] >= 3:
            insights.append({
                "severity": "warning",
                "category": "Session Timing",
                "title": f"Lower win rate during {low_s['session'].replace('_', ' ').title()}",
                "detail": f"Win rate dropped to {low_s['win_rate']}% across {low_s['trades']} trades (${low_s['net_pnl']:,.2f} net).",
            })

    # Mistakes impact
    if snap["top_mistakes"]:
        top_m = snap["top_mistakes"][0]
        insights.append({
            "severity": "critical" if top_m["net_pnl_impact"] < 0 else "info",
            "category": "Behavioral Leak",
            "title": f"Most frequent mistake: {top_m['mistake']}",
            "detail": f"Occurred {top_m['count']} times with ${top_m['net_pnl_impact']:,.2f} cumulative net P&L impact.",
        })

    # Rule adherence
    ra = snap["rule_adherence"]
    if ra["adherence_pct"] is not None:
        sev = "positive" if ra["adherence_pct"] >= 80 else "warning"
        insights.append({
            "severity": sev,
            "category": "Discipline",
            "title": f"Playbook adherence at {ra['adherence_pct']}%",
            "detail": f"{ra['followed']} of {ra['total_checks']} rule checks followed; {ra['violated']} violations logged.",
        })

    # Expectancy check
    if snap["expectancy"] > 0:
        insights.append({
            "severity": "positive",
            "category": "Statistical Edge",
            "title": f"Positive expectancy: ${snap['expectancy']:,.2f} / trade",
            "detail": f"Profit factor {snap['profit_factor'] or '∞'} across {snap['closed_trades']} closed trades.",
        })

    return {"snapshot": snap, "insights": insights}


class AutoTagRuleCreate(BaseModel):
    tag_name: str = Field(min_length=1, max_length=64)
    field: str = Field(pattern="^(net_pnl|r_multiple|holding_duration_seconds|symbol|direction|asset_class)$")
    operator: str = Field(pattern="^(>=|<=|>|<|==|contains)$")
    value: str = Field(min_length=1, max_length=64)


def _match_rule(t: Trade, rule: dict) -> bool:
    field_name = rule.get("field")
    op = rule.get("operator")
    target = rule.get("value", "")
    actual = getattr(t, str(field_name), None)
    if actual is None:
        return False
    if field_name in ("net_pnl", "r_multiple", "holding_duration_seconds"):
        try:
            a, b = float(actual), float(target)
        except (TypeError, ValueError):
            return False
        return (
            (op == ">=" and a >= b) or (op == "<=" and a <= b)
            or (op == ">" and a > b) or (op == "<" and a < b)
            or (op == "==" and a == b)
        )
    s_act = str(actual).lower()
    s_tgt = str(target).lower()
    if op == "contains":
        return s_tgt in s_act
    return s_act == s_tgt


@router.get("/auto-tag-rules")
def list_auto_tag_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(JournalEntry)
        .filter(JournalEntry.user_id == user.id, JournalEntry.entry_type == "auto_tag_rule")
        .order_by(JournalEntry.created_at.desc())
        .all()
    )
    return [{"id": r.id, "rule": r.checklist_json[0] if r.checklist_json else {}} for r in rows]


@router.post("/auto-tag-rules", status_code=status.HTTP_201_CREATED)
def create_auto_tag_rule(payload: AutoTagRuleCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    entry = JournalEntry(
        user_id=user.id,
        entry_type="auto_tag_rule",
        title=f"Auto-Tag: {payload.tag_name}",
        checklist_json=[payload.model_dump()],
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {"id": entry.id, "rule": entry.checklist_json[0]}


@router.delete("/auto-tag-rules/{rule_id}")
def delete_auto_tag_rule(rule_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = (
        db.query(JournalEntry)
        .filter(JournalEntry.id == rule_id, JournalEntry.user_id == user.id, JournalEntry.entry_type == "auto_tag_rule")
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auto-tag rule not found.")
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/auto-tag-rules/apply")
def apply_auto_tag_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rules_rows = (
        db.query(JournalEntry)
        .filter(JournalEntry.user_id == user.id, JournalEntry.entry_type == "auto_tag_rule")
        .all()
    )
    rules = [r.checklist_json[0] for r in rules_rows if r.checklist_json]
    if not rules:
        return {"ok": True, "tagged": 0, "rules_evaluated": 0}
    trades = db.query(Trade).filter(Trade.user_id == user.id).all()
    tagged = 0
    for rule in rules:
        tag_name = str(rule["tag_name"]).strip()
        tag = db.query(Tag).filter(Tag.user_id == user.id, Tag.name == tag_name).first()
        if not tag:
            tag = Tag(user_id=user.id, name=tag_name, category="auto", color="#6366F1")
            db.add(tag)
            db.flush()
        for t in trades:
            if _match_rule(t, rule):
                exists = db.query(TradeTag).filter(TradeTag.trade_id == t.id, TradeTag.tag_id == tag.id).first()
                if not exists:
                    db.add(TradeTag(trade_id=t.id, tag_id=tag.id, assigned_by="auto_rule"))
                    tagged += 1
    db.commit()
    return {"ok": True, "tagged": tagged, "rules_evaluated": len(rules)}


@router.get("/pre-market-plan")
def generate_pre_market_plan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Generate a grounded pre-market checklist from the user's own playbooks & recent leaks."""
    snap = _load_snapshot(db, user.id)
    strategies = db.query(Strategy).filter(Strategy.user_id == user.id, Strategy.is_active.is_(True)).all()
    items = [
        {"section": "Risk Parameters", "item": f"Default risk cap: {float(user.preferences.default_risk_percent) if user.preferences else 1.0}% per trade"},
    ]
    if snap["strategies_ranked"]:
        top = snap["strategies_ranked"][0]
        items.append({
            "section": "Primary Edge",
            "item": f"Prioritize '{top['strategy']}' (historical net P&L ${top['net_pnl']:,.2f}, {top['win_rate']}% WR across {top['trades']} trades).",
        })
    if snap["top_mistakes"]:
        m = snap["top_mistakes"][0]
        items.append({
            "section": "Behavioral Guardrail",
            "item": f"Watch for '{m['mistake']}' (logged {m['count']}x, P&L impact ${m['net_pnl_impact']:,.2f}).",
        })
    for s in strategies[:3]:
        for r in (s.rules or [])[:2]:
            items.append({"section": f"Playbook: {s.name}", "item": r.title})
    return {
        "checklist": items,
        "based_on_closed_trades": snap["closed_trades"],
        "disclaimer": "Generated strictly from your own playbooks and historical records. Not financial advice.",
    }
