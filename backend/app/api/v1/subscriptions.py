"""Subscription Management API (billing provider integration ready)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.models.entities import Subscription, User

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])

PLANS = [
    {
        "code": "starter",
        "name": "Starter",
        "monthly_price": 0,
        "yearly_price": 0,
        "features": [
            "1 Live Trading Account",
            "Manual Trade Logging & CSV Import",
            "Core Dashboard & Calendar",
            "Basic Journal & Tags",
        ],
    },
    {
        "code": "pro",
        "name": "Pro Trader",
        "monthly_price": 29,
        "yearly_price": 290,
        "features": [
            "Unlimited Trading Accounts",
            "All 16 Analytics Reports & Heatmaps",
            "Trade Replay & Historical Backtesting",
            "Playbooks, Rule Adherence & Psychology",
            "AI Trading Assistant (Grounded Analytics)",
        ],
    },
    {
        "code": "institutional",
        "name": "Desk / Funded",
        "monthly_price": 69,
        "yearly_price": 690,
        "features": [
            "Everything in Pro Trader",
            "Priority Broker API Sync Connectors",
            "Prop Firm Challenge Monitoring",
            "Dedicated Audit Logs & Export API",
            "Custom LLM Provider Bring-Your-Own-Key",
        ],
    },
]


class ChangePlanRequest(BaseModel):
    plan_code: str
    billing_cycle: str = "monthly"


@router.get("")
def get_subscription(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id, plan_code="starter", billing_cycle="monthly", status="active")
        db.add(sub)
        db.commit()
        db.refresh(sub)
    return {
        "current": {
            "plan_code": sub.plan_code,
            "billing_cycle": sub.billing_cycle,
            "status": sub.status,
            "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
        },
        "plans": PLANS,
        "billing_provider_configured": False,
        "notice": "External payment processing (e.g. Stripe) requires live API keys in production. Plan changes in this environment update your workspace tier locally.",
    }


@router.post("/change")
def change_plan(payload: ChangePlanRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    valid_codes = {p["code"] for p in PLANS}
    if payload.plan_code not in valid_codes:
        raise HTTPException(status_code=400, detail="Invalid plan code.")
    sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
    if not sub:
        sub = Subscription(user_id=user.id)
        db.add(sub)
    sub.plan_code = payload.plan_code
    sub.billing_cycle = payload.billing_cycle
    sub.status = "active"
    now = datetime.now(timezone.utc)
    sub.current_period_start = now
    sub.current_period_end = now + timedelta(days=365 if payload.billing_cycle == "yearly" else 30)
    log_audit(db, user.id, "subscription.change", "subscription", sub.id, {"plan": payload.plan_code})
    db.commit()
    return {"ok": True, "plan_code": sub.plan_code, "billing_cycle": sub.billing_cycle, "status": sub.status}
