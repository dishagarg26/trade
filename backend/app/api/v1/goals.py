"""Trading Goals & Prop Firm Challenges API with live DB progress calculation."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.helpers import get_initial_balance_and_flows, trades_to_records
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import Trade, TradeRuleResult, TradingAccount, TradingChallenge, TradingGoal, User
from app.services.math_engine import compute_portfolio_metrics, safe_float, to_decimal

router = APIRouter(prefix="/goals", tags=["Goals & Challenges"])


class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    metric: str = "net_pnl"  # net_pnl | win_rate | profit_factor | trade_count | avg_r | adherence
    target_value: float
    account_id: Optional[str] = None
    period: str = "monthly"
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    notes: str = ""


class ChallengeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    challenge_type: str = "prop_eval"
    account_id: Optional[str] = None
    starting_balance: float = Field(default=100000.0, gt=0)
    profit_target: float = Field(default=8000.0, gt=0)
    max_total_drawdown: float = Field(default=10000.0, gt=0)
    max_daily_loss: float = Field(default=5000.0, gt=0)
    min_trading_days: int = Field(default=5, ge=0)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    rules_notes: str = ""


def _compute_goal_progress(db: Session, user_id: str, g: TradingGoal) -> float:
    tq = db.query(Trade).filter(Trade.user_id == user_id)
    if g.account_id:
        tq = tq.filter(Trade.account_id == g.account_id)
    trades = tq.all()
    m = compute_portfolio_metrics(trades_to_records(trades))
    if g.metric == "net_pnl":
        return float(m["net_pnl"])
    if g.metric == "win_rate":
        return float(m["win_rate"])
    if g.metric == "profit_factor":
        return float(m["profit_factor"] or 0.0)
    if g.metric == "trade_count":
        return float(m["closed_trades"])
    if g.metric == "avg_r":
        return float(m["avg_r_multiple"] or 0.0)
    if g.metric == "adherence":
        tids = [t.id for t in trades]
        if not tids:
            return 0.0
        rr = db.query(TradeRuleResult).filter(TradeRuleResult.trade_id.in_(tids)).all()
        return round(sum(1 for r in rr if r.followed) / len(rr) * 100, 1) if rr else 0.0
    return float(g.current_value)


@router.get("")
def list_goals_and_challenges(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    goals = db.query(TradingGoal).filter(TradingGoal.user_id == user.id).order_by(TradingGoal.created_at.desc()).all()
    challenges = db.query(TradingChallenge).filter(TradingChallenge.user_id == user.id).order_by(TradingChallenge.created_at.desc()).all()

    goals_out = []
    for g in goals:
        cur = _compute_goal_progress(db, user.id, g)
        target = float(g.target_value)
        pct = round(max(0.0, min(100.0, (cur / target) * 100)), 1) if target > 0 else 0.0
        goals_out.append({
            "id": g.id,
            "title": g.title,
            "metric": g.metric,
            "target_value": target,
            "current_value": round(cur, 2),
            "progress_pct": pct,
            "period": g.period,
            "account_id": g.account_id,
            "start_date": g.start_date.isoformat() if g.start_date else None,
            "end_date": g.end_date.isoformat() if g.end_date else None,
            "status": "achieved" if cur >= target and target > 0 else g.status,
            "notes": g.notes,
        })

    challenges_out = []
    for ch in challenges:
        tq = db.query(Trade).filter(Trade.user_id == user.id)
        if ch.account_id:
            tq = tq.filter(Trade.account_id == ch.account_id)
        trades = tq.all()
        m = compute_portfolio_metrics(trades_to_records(trades), initial_balance=to_decimal(ch.starting_balance))
        net_pnl = float(m["net_pnl"])
        max_dd = float(m["max_drawdown"])
        worst_day_loss = abs(min(0.0, float(m["worst_day"]["net_pnl"]))) if m["worst_day"] else 0.0
        dd_breached = max_dd >= float(ch.max_total_drawdown)
        daily_breached = worst_day_loss >= float(ch.max_daily_loss)
        target_hit = net_pnl >= float(ch.profit_target) and m["trading_days"] >= ch.min_trading_days
        computed_status = "failed" if (dd_breached or daily_breached) else ("passed" if target_hit else "in_progress")

        challenges_out.append({
            "id": ch.id,
            "name": ch.name,
            "challenge_type": ch.challenge_type,
            "account_id": ch.account_id,
            "starting_balance": safe_float(ch.starting_balance, 2),
            "profit_target": safe_float(ch.profit_target, 2),
            "max_total_drawdown": safe_float(ch.max_total_drawdown, 2),
            "max_daily_loss": safe_float(ch.max_daily_loss, 2),
            "min_trading_days": ch.min_trading_days,
            "current_pnl": round(net_pnl, 2),
            "current_drawdown": round(max_dd, 2),
            "worst_day_loss": round(worst_day_loss, 2),
            "trading_days_completed": m["trading_days"],
            "profit_progress_pct": round(max(0.0, min(100.0, net_pnl / float(ch.profit_target) * 100)), 1) if float(ch.profit_target) > 0 else 0.0,
            "drawdown_used_pct": round(max(0.0, min(100.0, max_dd / float(ch.max_total_drawdown) * 100)), 1) if float(ch.max_total_drawdown) > 0 else 0.0,
            "daily_loss_used_pct": round(max(0.0, min(100.0, worst_day_loss / float(ch.max_daily_loss) * 100)), 1) if float(ch.max_daily_loss) > 0 else 0.0,
            "dd_breached": dd_breached,
            "daily_breached": daily_breached,
            "status": computed_status,
            "rules_notes": ch.rules_notes,
        })

    return {"goals": goals_out, "challenges": challenges_out}


@router.post("/items", status_code=status.HTTP_201_CREATED)
def create_goal(payload: GoalCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    g = TradingGoal(
        user_id=user.id,
        account_id=payload.account_id,
        title=payload.title.strip(),
        metric=payload.metric,
        target_value=Decimal(str(payload.target_value)),
        period=payload.period,
        start_date=payload.start_date,
        end_date=payload.end_date,
        notes=payload.notes,
    )
    db.add(g)
    db.commit()
    db.refresh(g)
    return {"id": g.id, "title": g.title}


@router.delete("/items/{goal_id}")
def delete_goal(goal_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    g = db.query(TradingGoal).filter(TradingGoal.id == goal_id, TradingGoal.user_id == user.id).first()
    if not g:
        raise HTTPException(status_code=404, detail="Goal not found.")
    db.delete(g)
    db.commit()
    return {"ok": True}


@router.post("/challenges", status_code=status.HTTP_201_CREATED)
def create_challenge(payload: ChallengeCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ch = TradingChallenge(
        user_id=user.id,
        account_id=payload.account_id,
        name=payload.name.strip(),
        challenge_type=payload.challenge_type,
        starting_balance=Decimal(str(payload.starting_balance)),
        profit_target=Decimal(str(payload.profit_target)),
        max_total_drawdown=Decimal(str(payload.max_total_drawdown)),
        max_daily_loss=Decimal(str(payload.max_daily_loss)),
        min_trading_days=payload.min_trading_days,
        start_date=payload.start_date,
        end_date=payload.end_date,
        rules_notes=payload.rules_notes,
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return {"id": ch.id, "name": ch.name}


@router.delete("/challenges/{ch_id}")
def delete_challenge(ch_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ch = db.query(TradingChallenge).filter(TradingChallenge.id == ch_id, TradingChallenge.user_id == user.id).first()
    if not ch:
        raise HTTPException(status_code=404, detail="Challenge not found.")
    db.delete(ch)
    db.commit()
    return {"ok": True}
