"""Strategies & Playbooks API with rules checklist, strategy KPIs, and equity curves."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.api.v1.helpers import trades_to_records
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import Strategy, StrategyRule, Trade, TradeRuleResult, User
from app.services.math_engine import compute_portfolio_metrics

router = APIRouter(prefix="/strategies", tags=["Strategies & Playbooks"])


class RuleInput(BaseModel):
    category: str = "entry"
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    is_required: bool = True
    sort_order: int = 0


class StrategyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    market_conditions: str = ""
    entry_criteria: str = ""
    exit_criteria: str = ""
    stop_loss_rules: str = ""
    target_rules: str = ""
    risk_management_rules: str = ""
    reference_images: list[str] = []
    custom_tags: list[str] = []
    color: str = "#6366F1"
    rules: list[RuleInput] = []


class StrategyUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    market_conditions: Optional[str] = None
    entry_criteria: Optional[str] = None
    exit_criteria: Optional[str] = None
    stop_loss_rules: Optional[str] = None
    target_rules: Optional[str] = None
    risk_management_rules: Optional[str] = None
    reference_images: Optional[list[str]] = None
    custom_tags: Optional[list[str]] = None
    color: Optional[str] = None
    is_active: Optional[bool] = None
    rules: Optional[list[RuleInput]] = None


def _serialize_strategy(db: Session, s: Strategy, user_id: str) -> dict:
    trades = db.query(Trade).filter(Trade.strategy_id == s.id, Trade.user_id == user_id).all()
    metrics = compute_portfolio_metrics(trades_to_records(trades))
    rule_ids = [r.id for r in (s.rules or [])]
    adherence_pct = None
    violations = 0
    per_rule_stats: dict[str, dict] = {r.id: {"followed": 0, "violated": 0} for r in (s.rules or [])}
    if rule_ids:
        results = db.query(TradeRuleResult).filter(TradeRuleResult.rule_id.in_(rule_ids), TradeRuleResult.user_id == user_id).all()
        if results:
            followed_total = sum(1 for x in results if x.followed)
            violations = len(results) - followed_total
            adherence_pct = round(followed_total / len(results) * 100, 1)
            for x in results:
                if x.rule_id in per_rule_stats:
                    if x.followed:
                        per_rule_stats[x.rule_id]["followed"] += 1
                    else:
                        per_rule_stats[x.rule_id]["violated"] += 1

    return {
        "id": s.id,
        "name": s.name,
        "description": s.description,
        "market_conditions": s.market_conditions,
        "entry_criteria": s.entry_criteria,
        "exit_criteria": s.exit_criteria,
        "stop_loss_rules": s.stop_loss_rules,
        "target_rules": s.target_rules,
        "risk_management_rules": s.risk_management_rules,
        "reference_images": s.reference_images or [],
        "custom_tags": s.custom_tags or [],
        "color": s.color,
        "is_active": s.is_active,
        "rules": [
            {
                "id": r.id,
                "category": r.category,
                "title": r.title,
                "description": r.description,
                "is_required": r.is_required,
                "sort_order": r.sort_order,
                "followed_count": per_rule_stats[r.id]["followed"],
                "violated_count": per_rule_stats[r.id]["violated"],
            }
            for r in (s.rules or [])
        ],
        "stats": {
            "total_trades": metrics["total_trades"],
            "closed_trades": metrics["closed_trades"],
            "win_rate": metrics["win_rate"],
            "net_pnl": metrics["net_pnl"],
            "profit_factor": metrics["profit_factor"],
            "expectancy": metrics["expectancy"],
            "avg_r_multiple": metrics["avg_r_multiple"],
            "max_drawdown": metrics["max_drawdown"],
            "adherence_pct": adherence_pct,
            "rule_violations": violations,
            "equity_curve": metrics["equity_curve"],
        },
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.get("/comparison")
def compare_strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Side-by-side playbook performance & rule adherence comparison across all user strategies."""
    rows = (
        db.query(Strategy)
        .options(joinedload(Strategy.rules))
        .filter(Strategy.user_id == user.id)
        .order_by(Strategy.created_at.asc())
        .all()
    )
    items = []
    for s in rows:
        data = _serialize_strategy(db, s, user.id)
        st = data["stats"]
        items.append({
            "id": s.id,
            "name": s.name,
            "color": s.color,
            "is_active": s.is_active,
            "rules_count": len(s.rules or []),
            "total_trades": st["total_trades"],
            "closed_trades": st["closed_trades"],
            "win_rate": st["win_rate"],
            "net_pnl": st["net_pnl"],
            "profit_factor": st["profit_factor"],
            "expectancy": st["expectancy"],
            "avg_r_multiple": st["avg_r_multiple"],
            "adherence_pct": st["adherence_pct"],
            "rule_violations": st["rule_violations"],
        })
    items.sort(key=lambda x: x["net_pnl"], reverse=True)
    return {"strategies": items}


@router.get("")
def list_strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Strategy)
        .options(joinedload(Strategy.rules))
        .filter(Strategy.user_id == user.id)
        .order_by(Strategy.created_at.asc())
        .all()
    )
    return [_serialize_strategy(db, s, user.id) for s in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_strategy(payload: StrategyCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = Strategy(
        user_id=user.id,
        name=payload.name.strip(),
        description=payload.description,
        market_conditions=payload.market_conditions,
        entry_criteria=payload.entry_criteria,
        exit_criteria=payload.exit_criteria,
        stop_loss_rules=payload.stop_loss_rules,
        target_rules=payload.target_rules,
        risk_management_rules=payload.risk_management_rules,
        reference_images=payload.reference_images,
        custom_tags=payload.custom_tags,
        color=payload.color,
    )
    db.add(s)
    db.flush()
    for idx, r in enumerate(payload.rules):
        db.add(StrategyRule(
            strategy_id=s.id,
            category=r.category,
            title=r.title,
            description=r.description,
            is_required=r.is_required,
            sort_order=r.sort_order or idx,
        ))
    db.commit()
    db.refresh(s)
    return _serialize_strategy(db, s, user.id)


@router.patch("/{strategy_id}")
def update_strategy(
    strategy_id: str,
    payload: StrategyUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = db.query(Strategy).filter(Strategy.id == strategy_id, Strategy.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    data = payload.model_dump(exclude_unset=True)
    rules = data.pop("rules", None)
    for k, v in data.items():
        setattr(s, k, v)
    if rules is not None:
        db.query(StrategyRule).filter(StrategyRule.strategy_id == s.id).delete()
        for idx, r in enumerate(rules):
            db.add(StrategyRule(
                strategy_id=s.id,
                category=r["category"],
                title=r["title"],
                description=r.get("description", ""),
                is_required=r.get("is_required", True),
                sort_order=r.get("sort_order", idx),
            ))
    db.commit()
    db.refresh(s)
    return _serialize_strategy(db, s, user.id)


@router.delete("/{strategy_id}")
def delete_strategy(strategy_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(Strategy).filter(Strategy.id == strategy_id, Strategy.user_id == user.id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Strategy not found.")
    db.delete(s)
    db.commit()
    return {"ok": True}
