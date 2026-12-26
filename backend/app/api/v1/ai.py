"""AI Trading Assistant, Performance Insights & Automated Reviews API."""
from __future__ import annotations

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
    Strategy,
    Trade,
    TradeRuleResult,
    TradingAccount,
    User,
)
from app.services.ai_service import build_verified_analytics_snapshot, generate_ai_response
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
    db.add(AIMessage(conversation_id=conv.id, role="user", content=payload.message))
    reply_md, engine_used = await generate_ai_response(payload.message, snapshot)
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
