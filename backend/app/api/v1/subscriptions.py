"""Subscription Management & Stripe Test/Live Billing API (Phases 8 & 9)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.entitlements import PLAN_ENTITLEMENTS
from app.models.entities import StripeWebhookEvent, Subscription, User
from app.services.stripe_service import (
    billing_status,
    create_checkout_session,
    create_portal_session,
    verify_stripe_signature,
)

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])
settings = get_settings()

PLANS = [
    {
        "code": "starter",
        "name": "Starter",
        "monthly_price": 0,
        "yearly_price": 0,
        "features": [
            "Up to 3 Live Trading Accounts",
            "Manual Trade Logging & CSV Import",
            "Core Dashboard & Calendar",
            "Up to 5 Backtesting Sessions",
        ],
    },
    {
        "code": "pro",
        "name": "Pro Trader",
        "monthly_price": 29,
        "yearly_price": 290,
        "features": [
            "Up to 50 Trading Accounts",
            "All 16 Analytics Reports & Heatmaps",
            "Up to 100 Backtesting & Replay Sessions",
            "Playbooks, Rule Adherence & Psychology",
            "AI Trading Assistant + Custom LLM Key",
        ],
    },
    {
        "code": "institutional",
        "name": "Desk / Funded",
        "monthly_price": 69,
        "yearly_price": 690,
        "features": [
            "Everything in Pro Trader (500 Accounts)",
            "Priority Broker API Sync Connectors",
            "Prop Firm Challenge Monitoring",
            "Dedicated Audit Logs & Export API",
            "Mentor Collaboration & Read-Only Sharing",
        ],
    },
]


class ChangePlanRequest(BaseModel):
    plan_code: str
    billing_cycle: str = "monthly"


def _get_or_create_sub(db: Session, user_id: str) -> Subscription:
    sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
    if not sub:
        sub = Subscription(user_id=user_id, plan_code="starter", billing_cycle="monthly", status="active")
        db.add(sub)
        db.commit()
        db.refresh(sub)
    return sub


@router.get("")
def get_subscription(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sub = _get_or_create_sub(db, user.id)
    bstat = billing_status()
    return {
        "current": {
            "plan_code": sub.plan_code,
            "billing_cycle": sub.billing_cycle,
            "status": sub.status,
            "current_period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
            "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "has_customer_portal": bool(sub.external_customer_id),
        },
        "entitlements": PLAN_ENTITLEMENTS.get(sub.plan_code, PLAN_ENTITLEMENTS["starter"]),
        "plans": PLANS,
        "billing_provider_configured": bstat["configured"],
        "billing_status": bstat,
        "notice": (
            f"Stripe billing active ({bstat['mode']})."
            if bstat["configured"]
            else "Stripe API keys are not configured in this environment. Set STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, and Price IDs to enable Checkout & Customer Portal."
        ),
    }


@router.post("/checkout-session")
def start_checkout(
    payload: ChangePlanRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.plan_code not in ("pro", "institutional"):
        raise HTTPException(status_code=400, detail="Checkout is only required for paid plans (pro / institutional).")
    if payload.billing_cycle not in ("monthly", "yearly"):
        raise HTTPException(status_code=400, detail="billing_cycle must be 'monthly' or 'yearly'.")
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is not configured on this server (missing STRIPE_SECRET_KEY).",
        )
    sub = _get_or_create_sub(db, user.id)
    frontend = settings.FRONTEND_URL.rstrip("/")
    try:
        session = create_checkout_session(
            user_id=user.id,
            user_email=user.email,
            plan_code=payload.plan_code,
            billing_cycle=payload.billing_cycle,
            success_url=f"{frontend}/subscriptions?checkout=success&session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{frontend}/subscriptions?checkout=cancelled",
            customer_id=sub.external_customer_id or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    log_audit(db, user.id, "subscription.checkout_created", "subscription", sub.id, {"plan": payload.plan_code, "cycle": payload.billing_cycle})
    db.commit()
    return session


@router.post("/portal-session")
def open_portal(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe is not configured on this server (missing STRIPE_SECRET_KEY).",
        )
    sub = _get_or_create_sub(db, user.id)
    if not sub.external_customer_id:
        raise HTTPException(status_code=400, detail="No Stripe billing customer exists for this account yet.")
    frontend = settings.FRONTEND_URL.rstrip("/")
    try:
        return create_portal_session(
            customer_id=sub.external_customer_id,
            return_url=f"{frontend}/subscriptions",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/change")
def change_plan(payload: ChangePlanRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    valid_codes = {p["code"] for p in PLANS}
    if payload.plan_code not in valid_codes:
        raise HTTPException(status_code=400, detail="Invalid plan code.")
    # Enforce server-side payment integrity when Stripe IS configured!
    if settings.STRIPE_SECRET_KEY and payload.plan_code != "starter":
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Paid plan changes must complete via Stripe Checkout (/api/v1/subscriptions/checkout-session).",
        )
    sub = _get_or_create_sub(db, user.id)
    sub.plan_code = payload.plan_code
    sub.billing_cycle = payload.billing_cycle
    sub.status = "active"
    now = datetime.now(timezone.utc)
    sub.current_period_start = now
    sub.current_period_end = now + timedelta(days=365 if payload.billing_cycle == "yearly" else 30)
    log_audit(db, user.id, "subscription.change_local", "subscription", sub.id, {"plan": payload.plan_code})
    db.commit()
    return {"ok": True, "plan_code": sub.plan_code, "billing_cycle": sub.billing_cycle, "status": sub.status}


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    stripe_signature: Optional[str] = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    """Verified, idempotent Stripe webhook handler."""
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="STRIPE_WEBHOOK_SECRET is not configured.")
    raw_body = await request.body()
    if not verify_stripe_signature(raw_body, stripe_signature or "", settings.STRIPE_WEBHOOK_SECRET):
        raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Malformed webhook JSON.")

    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "")
    if not event_id:
        raise HTTPException(status_code=400, detail="Missing Stripe event id.")

    # Idempotency guard: skip duplicate deliveries
    if db.query(StripeWebhookEvent.id).filter(StripeWebhookEvent.event_id == event_id).first():
        return {"received": True, "duplicate": True, "event_id": event_id}

    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}
    now = datetime.now(timezone.utc)

    if event_type == "checkout.session.completed":
        user_id = meta.get("user_id") or obj.get("client_reference_id")
        plan_code = meta.get("plan_code") or "pro"
        billing_cycle = meta.get("billing_cycle") or "monthly"
        if user_id and plan_code in ("starter", "pro", "institutional"):
            sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
            if not sub:
                sub = Subscription(user_id=user_id)
                db.add(sub)
            sub.plan_code = plan_code
            sub.billing_cycle = billing_cycle
            sub.status = "active"
            sub.external_customer_id = str(obj.get("customer") or sub.external_customer_id)
            sub.external_subscription_id = str(obj.get("subscription") or sub.external_subscription_id)
            sub.current_period_start = now
            sub.current_period_end = now + timedelta(days=365 if billing_cycle == "yearly" else 30)
            log_audit(db, user_id, "stripe.checkout_completed", "subscription", sub.id, {"event_id": event_id, "plan": plan_code})

    elif event_type in ("customer.subscription.updated", "customer.subscription.created"):
        ext_sub_id = str(obj.get("id") or "")
        ext_cust_id = str(obj.get("customer") or "")
        sub = (
            db.query(Subscription)
            .filter((Subscription.external_subscription_id == ext_sub_id) | (Subscription.external_customer_id == ext_cust_id))
            .first()
        )
        if sub:
            st = str(obj.get("status") or sub.status)
            sub.status = st if st in ("active", "trialing", "past_due", "cancelled", "canceled") else sub.status
            if sub.status == "canceled":
                sub.status = "cancelled"
            if meta.get("plan_code") in ("starter", "pro", "institutional"):
                sub.plan_code = meta["plan_code"]
            if obj.get("current_period_end"):
                sub.current_period_end = datetime.fromtimestamp(int(obj["current_period_end"]), tz=timezone.utc)
            log_audit(db, sub.user_id, f"stripe.{event_type}", "subscription", sub.id, {"event_id": event_id, "status": sub.status})

    elif event_type == "customer.subscription.deleted":
        ext_sub_id = str(obj.get("id") or "")
        sub = db.query(Subscription).filter(Subscription.external_subscription_id == ext_sub_id).first()
        if sub:
            sub.status = "cancelled"
            sub.plan_code = "starter"
            log_audit(db, sub.user_id, "stripe.subscription_deleted", "subscription", sub.id, {"event_id": event_id})

    elif event_type == "invoice.payment_failed":
        ext_cust_id = str(obj.get("customer") or "")
        sub = db.query(Subscription).filter(Subscription.external_customer_id == ext_cust_id).first()
        if sub:
            sub.status = "past_due"
            log_audit(db, sub.user_id, "stripe.payment_failed", "subscription", sub.id, {"event_id": event_id})

    db.add(StripeWebhookEvent(
        event_id=event_id,
        event_type=event_type,
        payload_summary_json={"customer": obj.get("customer"), "subscription": obj.get("subscription") or obj.get("id"), "status": obj.get("status")},
    ))
    db.commit()
    return {"received": True, "duplicate": False, "event_id": event_id, "event_type": event_type}
