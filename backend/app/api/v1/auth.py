"""Authentication, OAuth status, email verification, password reset & onboarding."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_one_time_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.entities import AuthToken, Subscription, TradingAccount, User, UserPreference
from app.services.email_service import (
    is_smtp_configured,
    send_password_changed_notice,
    send_password_reset_email,
    send_verification_email,
)
from app.services.seed_service import create_default_templates_and_tags, seed_synthetic_demo_workspace

router = APIRouter(prefix="/auth", tags=["Authentication"])
settings = get_settings()


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=160)
    timezone: str = Field(default="UTC", max_length=64)
    base_currency: str = Field(default="USD", max_length=10)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: Optional[str] = None


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class OnboardingRequest(BaseModel):
    full_name: Optional[str] = None
    timezone: str = "UTC"
    base_currency: str = "USD"
    experience_level: str = "intermediate"
    trading_style: str = "day_trading"
    primary_markets: list[str] = []
    preferred_broker: str = "Manual"
    default_risk_percent: float = 1.0
    create_account: bool = True
    account_name: str = "Main Trading Account"
    account_type: str = "live"
    initial_balance: float = 25000.0
    load_synthetic_demo: bool = False


def _serialize_user(user: User) -> dict:
    prefs = user.preferences
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "avatar_url": user.avatar_url,
        "role": user.role,
        "is_email_verified": user.is_email_verified,
        "onboarding_completed": user.onboarding_completed,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "preferences": {
            "timezone": prefs.timezone if prefs else "UTC",
            "base_currency": prefs.base_currency if prefs else "USD",
            "theme": prefs.theme if prefs else "dark",
            "experience_level": prefs.experience_level if prefs else "intermediate",
            "trading_style": prefs.trading_style if prefs else "day_trading",
            "primary_markets": prefs.primary_markets if prefs else [],
            "default_risk_percent": float(prefs.default_risk_percent) if prefs else 1.0,
            "breakeven_threshold": float(prefs.breakeven_threshold) if prefs else 0.01,
            "preferred_broker": prefs.preferred_broker if prefs else "",
            "date_format": prefs.date_format if prefs else "YYYY-MM-DD",
            "notifications_enabled": prefs.notifications_enabled if prefs else True,
        },
    }


def _issue_session(db: Session, user: User, response: Response) -> dict:
    tv = int(getattr(user, "token_version", 0) or 0)
    access = create_access_token(user.id, extra={"tv": tv})
    refresh = create_refresh_token(user.id, extra={"tv": tv})
    db.add(AuthToken(
        user_id=user.id,
        token_hash=hash_token(refresh),
        token_type="refresh",
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    response.set_cookie(
        key="edgeledger_access",
        value=access,
        httponly=True,
        samesite="lax",
        secure=settings.ENVIRONMENT == "production",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="edgeledger_refresh",
        value=refresh,
        httponly=True,
        samesite="lax",
        secure=settings.ENVIRONMENT == "production",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    )
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "user": _serialize_user(user),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip() or email.split("@")[0],
        is_email_verified=False,
        onboarding_completed=False,
    )
    db.add(user)
    db.flush()

    db.add(UserPreference(
        user_id=user.id,
        timezone=payload.timezone,
        base_currency=payload.base_currency.upper(),
    ))
    db.add(Subscription(user_id=user.id, plan_code="starter", billing_cycle="monthly", status="active"))
    create_default_templates_and_tags(db, user.id)

    # Create verification token (in dev mode returned so user can verify locally without SMTP)
    raw_verify = generate_one_time_token()
    db.add(AuthToken(
        user_id=user.id,
        token_hash=hash_token(raw_verify),
        token_type="verify_email",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    ))
    ip = request.client.host if request.client else ""
    log_audit(db, user.id, "auth.register", "user", user.id, {"email": email}, ip)

    session = _issue_session(db, user, response)
    verify_url = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={raw_verify}"
    email_res = send_verification_email(email, user.full_name, verify_url)
    session["email_delivery"] = email_res
    if settings.ENVIRONMENT != "production" and not is_smtp_configured():
        session["dev_verification_token"] = raw_verify
    return session


@router.post("/login")
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email).first()
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated.")

    ip = request.client.host if request.client else ""
    log_audit(db, user.id, "auth.login", "user", user.id, {}, ip)
    return _issue_session(db, user, response)


@router.post("/logout")
def logout(response: Response, request: Request, db: Session = Depends(get_db)):
    refresh = request.cookies.get("edgeledger_refresh")
    if refresh:
        tok = db.query(AuthToken).filter(AuthToken.token_hash == hash_token(refresh)).first()
        if tok:
            tok.used_at = datetime.now(timezone.utc)
            db.commit()
    response.delete_cookie("edgeledger_access")
    response.delete_cookie("edgeledger_refresh")
    return {"ok": True}


@router.post("/refresh")
def refresh_token(payload: RefreshRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    raw = payload.refresh_token or request.cookies.get("edgeledger_refresh")
    if not raw:
        raise HTTPException(status_code=401, detail="Refresh token missing.")
    decoded = decode_token(raw, expected_type="refresh")
    if not decoded:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token.")
    record = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(raw),
            AuthToken.token_type == "refresh",
            AuthToken.used_at.is_(None),
        )
        .first()
    )
    if not record or record.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Refresh token revoked or expired.")
    record.used_at = datetime.now(timezone.utc)
    user = db.query(User).filter(User.id == decoded["sub"], User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found.")
    if int(decoded.get("tv", 0)) != int(getattr(user, "token_version", 0) or 0):
        raise HTTPException(status_code=401, detail="Refresh token invalidated by password change.")
    return _issue_session(db, user, response)


@router.get("/me")
def get_me(user: User = Depends(get_current_user)):
    return _serialize_user(user)


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    record = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(payload.token),
            AuthToken.token_type == "verify_email",
            AuthToken.used_at.is_(None),
        )
        .first()
    )
    if not record or record.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Invalid or expired verification token.")
    record.used_at = datetime.now(timezone.utc)
    user = db.query(User).filter(User.id == record.user_id).first()
    if user:
        user.is_email_verified = True
        log_audit(db, user.id, "auth.verify_email", "user", user.id)
    db.commit()
    return {"ok": True, "message": "Email verified successfully."}


@router.post("/resend-verification")
def resend_verification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.is_email_verified:
        return {"ok": True, "message": "Email is already verified."}
    # Invalidate older unused verification tokens
    now = datetime.now(timezone.utc)
    db.query(AuthToken).filter(
        AuthToken.user_id == user.id,
        AuthToken.token_type == "verify_email",
        AuthToken.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)
    raw = generate_one_time_token()
    db.add(AuthToken(
        user_id=user.id,
        token_hash=hash_token(raw),
        token_type="verify_email",
        expires_at=now + timedelta(hours=24),
    ))
    db.commit()
    verify_url = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={raw}"
    email_res = send_verification_email(user.email, user.full_name, verify_url)
    resp = {
        "ok": True,
        "message": "Verification email sent." if email_res["sent"] else "Verification token generated (SMTP not configured).",
        "email_delivery": email_res,
    }
    if settings.ENVIRONMENT != "production" and not is_smtp_configured():
        resp["dev_verification_token"] = raw
    return resp


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    resp: dict = {"ok": True, "message": "If an account exists for that email, a password reset link has been sent."}
    if user:
        now = datetime.now(timezone.utc)
        db.query(AuthToken).filter(
            AuthToken.user_id == user.id,
            AuthToken.token_type == "reset_password",
            AuthToken.used_at.is_(None),
        ).update({"used_at": now}, synchronize_session=False)
        raw = generate_one_time_token()
        db.add(AuthToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            token_type="reset_password",
            expires_at=now + timedelta(hours=2),
        ))
        log_audit(db, user.id, "auth.forgot_password", "user", user.id)
        db.commit()
        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={raw}"
        email_res = send_password_reset_email(user.email, user.full_name, reset_url)
        resp["email_delivery_status"] = email_res["status"]
        if settings.ENVIRONMENT != "production" and not is_smtp_configured():
            resp["dev_reset_token"] = raw
    return resp


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    record = (
        db.query(AuthToken)
        .filter(
            AuthToken.token_hash == hash_token(payload.token),
            AuthToken.token_type == "reset_password",
            AuthToken.used_at.is_(None),
        )
        .first()
    )
    if not record or record.expires_at.replace(tzinfo=timezone.utc) < now:
        raise HTTPException(status_code=400, detail="Invalid or expired password reset token.")
    user = db.query(User).filter(User.id == record.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    user.password_hash = hash_password(payload.new_password)
    user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
    user.password_changed_at = now
    record.used_at = now
    # Security: revoke ALL active refresh tokens AND invalidate existing JWT access tokens immediately!
    revoked = db.query(AuthToken).filter(
        AuthToken.user_id == user.id,
        AuthToken.token_type == "refresh",
        AuthToken.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)
    log_audit(db, user.id, "auth.reset_password", "user", user.id, {"revoked_sessions": revoked, "token_version": user.token_version})
    db.commit()
    email_res = send_password_changed_notice(user.email, user.full_name)
    return {
        "ok": True,
        "message": "Password updated successfully. All active access and refresh sessions have been invalidated.",
        "revoked_sessions": revoked,
        "email_delivery_status": email_res["status"],
    }


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not user.password_hash or not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(payload.new_password)
    user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
    user.password_changed_at = now
    revoked = db.query(AuthToken).filter(
        AuthToken.user_id == user.id,
        AuthToken.token_type == "refresh",
        AuthToken.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)
    log_audit(db, user.id, "auth.change_password", "user", user.id, {"revoked_sessions": revoked, "token_version": user.token_version})
    db.commit()
    send_password_changed_notice(user.email, user.full_name)
    return {
        "ok": True,
        "message": "Password changed and all active access and refresh sessions revoked.",
        "revoked_sessions": revoked,
    }


@router.post("/logout-all")
def logout_all_sessions(
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Immediately invalidate every active access & refresh token for this user."""
    now = datetime.now(timezone.utc)
    user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
    revoked = db.query(AuthToken).filter(
        AuthToken.user_id == user.id,
        AuthToken.token_type == "refresh",
        AuthToken.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)
    log_audit(db, user.id, "auth.logout_all", "user", user.id, {"revoked_sessions": revoked, "token_version": user.token_version})
    db.commit()
    response.delete_cookie("edgeledger_access")
    response.delete_cookie("edgeledger_refresh")
    return {"ok": True, "revoked_sessions": revoked}


@router.get("/oauth/google/status")
def google_oauth_status():
    configured = bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)
    auth_url = None
    if configured:
        from urllib.parse import urlencode
        params = urlencode({
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "offline",
        })
        auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{params}"
    return {
        "configured": configured,
        "auth_url": auth_url,
        "message": (
            "Google OAuth is ready."
            if configured
            else "Google OAuth requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in environment variables."
        ),
    }


@router.post("/onboarding")
def complete_onboarding(
    payload: OnboardingRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.full_name:
        user.full_name = payload.full_name.strip()
    prefs = user.preferences
    if not prefs:
        prefs = UserPreference(user_id=user.id)
        db.add(prefs)
    prefs.timezone = payload.timezone
    prefs.base_currency = payload.base_currency.upper()
    prefs.experience_level = payload.experience_level
    prefs.trading_style = payload.trading_style
    prefs.primary_markets = payload.primary_markets
    prefs.preferred_broker = payload.preferred_broker
    prefs.default_risk_percent = Decimal(str(payload.default_risk_percent))

    created_account_id = None
    if payload.create_account:
        existing_real = db.query(TradingAccount).filter(
            TradingAccount.user_id == user.id, TradingAccount.is_synthetic_demo.is_(False)
        ).first()
        if not existing_real:
            acct = TradingAccount(
                user_id=user.id,
                name=payload.account_name.strip() or "Main Trading Account",
                broker_name=payload.preferred_broker or "Manual",
                account_type=payload.account_type,
                currency=payload.base_currency.upper(),
                initial_balance=Decimal(str(payload.initial_balance)),
                current_balance=Decimal(str(payload.initial_balance)),
            )
            db.add(acct)
            db.flush()
            created_account_id = acct.id

    user.onboarding_completed = True
    log_audit(db, user.id, "auth.onboarding_completed", "user", user.id)
    db.commit()

    demo_result = None
    if payload.load_synthetic_demo:
        demo_result = seed_synthetic_demo_workspace(db, user.id)

    db.refresh(user)
    return {
        "user": _serialize_user(user),
        "created_account_id": created_account_id,
        "demo": demo_result,
    }
