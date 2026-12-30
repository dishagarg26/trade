"""FastAPI dependency injection: authenticated user, rate limiter, audit logger."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import decode_token

settings = get_settings()
bearer_scheme = HTTPBearer(auto_error=False)

# Sliding-window fallback when Redis is unavailable
_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def check_rate_limit(request: Request) -> None:
    if settings.ENVIRONMENT == "test":
        return
    client_ip = request.client.host if request.client else "unknown"
    limit = settings.RATE_LIMIT_PER_MINUTE
    if cache.mode == "redis":
        window_bucket = int(time.time() // 60)
        count = cache.incr_with_ttl(f"rl:{client_ip}:{window_bucket}", ttl_seconds=65)
        if count > limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait before retrying.",
            )
        return
    now = time.monotonic()
    window = 60.0
    with _rate_lock:
        bucket = _rate_buckets[client_ip]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait before retrying.",
            )
        bucket.append(now)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    request: Request = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
):
    from app.models.entities import User

    token: Optional[str] = None
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    elif request is not None:
        token = request.cookies.get("edgeledger_access")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(token, expected_type="access")
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == payload["sub"], User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    # Phase 13: immediate access-token revocation on password change/reset or logout-all
    tok_ver = int(payload.get("tv", 0))
    if tok_ver != int(getattr(user, "token_version", 0) or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    pwd_changed = getattr(user, "password_changed_at", None)
    if pwd_changed is not None and payload.get("iat") is not None:
        from datetime import timezone as _tz
        changed_ts = int((pwd_changed if pwd_changed.tzinfo else pwd_changed.replace(tzinfo=_tz.utc)).timestamp())
        if int(payload["iat"]) < changed_ts:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session invalidated by password update. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    return user


def is_sandbox_demo_user(user) -> bool:
    """Strictly identify public synthetic-only sandbox accounts blocked from real brokers."""
    if user is None:
        return False
    role = str(getattr(user, "role", "") or "").lower().strip()
    email = str(getattr(user, "email", "") or "").lower().strip()
    return role == "sandbox_demo" or email == "sandbox.demo@edgeledger.app"


def log_audit(
    db: Session,
    user_id: Optional[str],
    action: str,
    entity_type: str = "",
    entity_id: str = "",
    metadata: Optional[dict] = None,
    ip_address: str = "",
) -> None:
    from app.models.entities import AuditLog

    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata_json=metadata or {},
        ip_address=ip_address,
    )
    db.add(entry)
