"""Server-side subscription entitlement enforcement (Phase 8)."""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.entities import Subscription, TradingAccount, User

PLAN_ENTITLEMENTS: dict[str, dict] = {
    "starter": {
        "max_live_accounts": 3,
        "max_backtest_sessions": 5,
        "broker_sync_enabled": True,
        "ai_assistant_enabled": True,
        "custom_llm_enabled": False,
        "export_enabled": True,
    },
    "pro": {
        "max_live_accounts": 50,
        "max_backtest_sessions": 100,
        "broker_sync_enabled": True,
        "ai_assistant_enabled": True,
        "custom_llm_enabled": True,
        "export_enabled": True,
    },
    "institutional": {
        "max_live_accounts": 500,
        "max_backtest_sessions": 1000,
        "broker_sync_enabled": True,
        "ai_assistant_enabled": True,
        "custom_llm_enabled": True,
        "export_enabled": True,
    },
}


def get_user_entitlements(db: Session, user_id: str) -> dict:
    sub = db.query(Subscription).filter(Subscription.user_id == user_id).first()
    plan = sub.plan_code if (sub and sub.status in ("active", "trialing")) else "starter"
    ent = dict(PLAN_ENTITLEMENTS.get(plan, PLAN_ENTITLEMENTS["starter"]))
    ent["plan_code"] = plan
    ent["status"] = sub.status if sub else "active"
    return ent


def enforce_account_limit(db: Session, user: User) -> None:
    ent = get_user_entitlements(db, user.id)
    live_count = (
        db.query(TradingAccount)
        .filter(TradingAccount.user_id == user.id, TradingAccount.is_synthetic_demo.is_(False))
        .count()
    )
    if live_count >= ent["max_live_accounts"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Plan limit reached: '{ent['plan_code']}' allows up to {ent['max_live_accounts']} live accounts. Upgrade in Subscription Management.",
        )


def enforce_backtest_limit(db: Session, user: User) -> None:
    from app.models.entities import BacktestingSession

    ent = get_user_entitlements(db, user.id)
    count = db.query(BacktestingSession).filter(BacktestingSession.user_id == user.id).count()
    if count >= ent["max_backtest_sessions"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Plan limit reached: '{ent['plan_code']}' allows up to {ent['max_backtest_sessions']} backtesting sessions. Upgrade in Subscription Management.",
        )


def enforce_custom_llm(db: Session, user: User) -> None:
    ent = get_user_entitlements(db, user.id)
    if not ent.get("custom_llm_enabled"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Custom LLM integration requires a Pro or Institutional plan (current: '{ent['plan_code']}').",
        )
