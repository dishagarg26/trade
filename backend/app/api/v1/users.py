"""User profile, preferences, synthetic demo loader, and audit log endpoints."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.auth import _serialize_user
from app.api.v1.helpers import invalidate_user_cache
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.security import hash_password, verify_password
from app.models.entities import AuditLog, TradingAccount, User, UserPreference
from app.services.seed_service import seed_synthetic_demo_workspace

router = APIRouter(prefix="/users", tags=["Users & Preferences"])


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None


class UpdatePreferencesRequest(BaseModel):
    timezone: Optional[str] = None
    base_currency: Optional[str] = None
    theme: Optional[str] = None
    experience_level: Optional[str] = None
    trading_style: Optional[str] = None
    primary_markets: Optional[list[str]] = None
    default_risk_percent: Optional[float] = None
    breakeven_threshold: Optional[float] = None
    preferred_broker: Optional[str] = None
    date_format: Optional[str] = None
    notifications_enabled: Optional[bool] = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.get("/profile")
def get_profile(user: User = Depends(get_current_user)):
    return _serialize_user(user)


@router.patch("/profile")
def update_profile(payload: UpdateProfileRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.avatar_url is not None:
        user.avatar_url = payload.avatar_url.strip()
    log_audit(db, user.id, "user.update_profile", "user", user.id)
    db.commit()
    db.refresh(user)
    return _serialize_user(user)


@router.patch("/preferences")
def update_preferences(
    payload: UpdatePreferencesRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    prefs = user.preferences
    if not prefs:
        prefs = UserPreference(user_id=user.id)
        db.add(prefs)
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        if k in ("default_risk_percent", "breakeven_threshold") and v is not None:
            setattr(prefs, k, Decimal(str(v)))
        elif k == "base_currency" and v:
            setattr(prefs, k, v.upper())
        else:
            setattr(prefs, k, v)
    invalidate_user_cache(user.id)
    db.commit()
    db.refresh(user)
    return _serialize_user(user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters.")
    if not user.password_hash or not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    user.password_hash = hash_password(payload.new_password)
    log_audit(db, user.id, "user.change_password", "user", user.id)
    db.commit()
    return {"ok": True, "message": "Password changed."}


@router.post("/demo-data/load")
def load_demo_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    result = seed_synthetic_demo_workspace(db, user.id)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "demo.load", "workspace", user.id, result)
    db.commit()
    return result


@router.delete("/demo-data/clear")
def clear_demo_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    demo_accounts = (
        db.query(TradingAccount)
        .filter(TradingAccount.user_id == user.id, TradingAccount.is_synthetic_demo.is_(True))
        .all()
    )
    count = len(demo_accounts)
    for acct in demo_accounts:
        db.delete(acct)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "demo.clear", "workspace", user.id, {"removed_accounts": count})
    db.commit()
    return {"ok": True, "removed_demo_accounts": count}


@router.get("/audit-logs")
def get_audit_logs(limit: int = 50, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(min(limit, 200))
        .all()
    )
    return [
        {
            "id": l.id,
            "action": l.action,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "metadata": l.metadata_json,
            "ip_address": l.ip_address,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in logs
    ]
