"""Collaboration & Read-Only Mentor Sharing API (Phase 9).

SECURITY GUARANTEES:
- Invitation tokens are cryptographically random (256-bit) and ONLY stored as SHA-256 hashes.
- Raw invite token is returned exactly once upon creation.
- Owners can ONLY share resources they actually own (strict ID validation).
- Mentors receive STRICTLY read-only access scoped to `scope_type` & `resource_ids_json`.
- Revoking immediately terminates access on the next request.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.models.entities import JournalEntry, ShareInvitation, Trade, TradingAccount, User
from app.services.math_engine import TradeRecord, compute_portfolio_metrics

router = APIRouter(prefix="/sharing", tags=["Collaboration & Sharing"])


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _serialize_invite(inv: ShareInvitation, owner_email: str = "", invitee_email: str = "") -> dict:
    return {
        "id": inv.id,
        "owner_user_id": inv.owner_user_id,
        "owner_email": owner_email,
        "invitee_email": invitee_email or inv.invitee_email,
        "invitee_user_id": inv.invitee_user_id,
        "scope_type": inv.scope_type,
        "resource_ids": inv.resource_ids_json or [],
        "permissions": inv.permissions,
        "status": inv.status,
        "message": inv.message,
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
        "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
    }


class CreateInvitationRequest(BaseModel):
    invitee_email: EmailStr
    scope_type: str = Field(default="account", pattern="^(full_readonly|account|trades|journal)$")
    resource_ids: list[str] = []
    message: str = Field(default="", max_length=500)
    expires_in_days: int = Field(default=30, ge=1, le=365)


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


@router.get("/invitations")
def list_invitations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sent = (
        db.query(ShareInvitation)
        .filter(ShareInvitation.owner_user_id == user.id)
        .order_by(ShareInvitation.created_at.desc())
        .all()
    )
    received = (
        db.query(ShareInvitation)
        .filter(
            (ShareInvitation.invitee_user_id == user.id) | (ShareInvitation.invitee_email == user.email.lower()),
            ShareInvitation.status.in_(["pending", "accepted"]),
        )
        .order_by(ShareInvitation.created_at.desc())
        .all()
    )
    owner_ids = {r.owner_user_id for r in received}
    owners = {u.id: u.email for u in db.query(User).filter(User.id.in_(owner_ids)).all()} if owner_ids else {}
    return {
        "sent": [_serialize_invite(s, owner_email=user.email) for s in sent],
        "received": [_serialize_invite(r, owner_email=owners.get(r.owner_user_id, "")) for r in received],
    }


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def create_invitation(
    payload: CreateInvitationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invitee = payload.invitee_email.lower().strip()
    if invitee == user.email.lower():
        raise HTTPException(status_code=400, detail="You cannot invite yourself.")

    # Verify strict ownership of every referenced resource ID
    resource_ids = list(dict.fromkeys([rid.strip() for rid in payload.resource_ids if rid.strip()]))
    if payload.scope_type == "account":
        if not resource_ids:
            raise HTTPException(status_code=400, detail="Select at least one trading account to share.")
        owned = db.query(TradingAccount.id).filter(
            TradingAccount.user_id == user.id, TradingAccount.id.in_(resource_ids)
        ).count()
        if owned != len(resource_ids):
            raise HTTPException(status_code=403, detail="One or more selected accounts do not belong to you.")
    elif payload.scope_type == "trades":
        if not resource_ids:
            raise HTTPException(status_code=400, detail="Select at least one trade to share.")
        owned = db.query(Trade.id).filter(Trade.user_id == user.id, Trade.id.in_(resource_ids)).count()
        if owned != len(resource_ids):
            raise HTTPException(status_code=403, detail="One or more selected trades do not belong to you.")
    elif payload.scope_type == "journal":
        if not resource_ids:
            raise HTTPException(status_code=400, detail="Select at least one journal entry to share.")
        owned = db.query(JournalEntry.id).filter(
            JournalEntry.user_id == user.id, JournalEntry.id.in_(resource_ids)
        ).count()
        if owned != len(resource_ids):
            raise HTTPException(status_code=403, detail="One or more selected journal entries do not belong to you.")

    raw_token = f"el_sh_{secrets.token_urlsafe(32)}"
    inv = ShareInvitation(
        owner_user_id=user.id,
        invitee_email=invitee,
        token_hash=_hash_token(raw_token),
        scope_type=payload.scope_type,
        resource_ids_json=resource_ids,
        permissions="read_only",
        status="pending",
        message=payload.message.strip(),
        expires_at=datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days),
    )
    db.add(inv)
    db.flush()
    log_audit(db, user.id, "sharing.invite_created", "share_invitation", inv.id, {"scope": inv.scope_type, "invitee": invitee})
    db.commit()
    db.refresh(inv)
    out = _serialize_invite(inv, owner_email=user.email)
    out["invite_token"] = raw_token  # returned exactly once
    return out


@router.post("/invitations/accept")
def accept_invitation(
    payload: AcceptInvitationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    th = _hash_token(payload.token.strip())
    inv = db.query(ShareInvitation).filter(ShareInvitation.token_hash == th).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation token not found.")
    if inv.status == "revoked":
        raise HTTPException(status_code=403, detail="This invitation has been revoked.")
    now = datetime.now(timezone.utc)
    exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        inv.status = "expired"
        db.commit()
        raise HTTPException(status_code=410, detail="This invitation has expired.")
    if inv.invitee_email.lower() != user.email.lower():
        raise HTTPException(status_code=403, detail="This invitation was issued to a different email address.")
    inv.invitee_user_id = user.id
    inv.status = "accepted"
    inv.accepted_at = now
    log_audit(db, user.id, "sharing.invite_accepted", "share_invitation", inv.id)
    db.commit()
    db.refresh(inv)
    return _serialize_invite(inv)


@router.delete("/invitations/{inv_id}")
def revoke_invitation(inv_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    inv = db.query(ShareInvitation).filter(
        ShareInvitation.id == inv_id, ShareInvitation.owner_user_id == user.id
    ).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    inv.status = "revoked"
    inv.revoked_at = datetime.now(timezone.utc)
    log_audit(db, user.id, "sharing.invite_revoked", "share_invitation", inv.id)
    db.commit()
    return {"ok": True, "status": "revoked"}


def _get_active_share(db: Session, inv_id: str, viewer: User) -> ShareInvitation:
    inv = db.query(ShareInvitation).filter(
        ShareInvitation.id == inv_id,
        ShareInvitation.invitee_user_id == viewer.id,
        ShareInvitation.status == "accepted",
    ).first()
    if not inv:
        raise HTTPException(status_code=403, detail="Access denied or share has been revoked.")
    exp = inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="This share has expired.")
    return inv


@router.get("/shared-with-me")
def list_shared_with_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(ShareInvitation)
        .filter(ShareInvitation.invitee_user_id == user.id, ShareInvitation.status == "accepted")
        .order_by(ShareInvitation.accepted_at.desc())
        .all()
    )
    owner_ids = {r.owner_user_id for r in rows}
    owners = {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()} if owner_ids else {}
    return [
        {
            **_serialize_invite(r, owner_email=owners[r.owner_user_id].email if r.owner_user_id in owners else ""),
            "owner_name": owners[r.owner_user_id].full_name if r.owner_user_id in owners else "",
        }
        for r in rows
    ]


@router.get("/view/{inv_id}/summary")
def view_shared_summary(inv_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    inv = _get_active_share(db, inv_id, user)
    if inv.scope_type == "journal":
        return {"scope_type": "journal", "message": "This share grants read-only access to selected journal entries only."}
    tq = db.query(Trade).filter(Trade.user_id == inv.owner_user_id)
    if inv.scope_type == "account":
        tq = tq.filter(Trade.account_id.in_(inv.resource_ids_json or []))
    elif inv.scope_type == "trades":
        tq = tq.filter(Trade.id.in_(inv.resource_ids_json or []))
    trades = tq.all()
    records = [
        TradeRecord(
            id=t.id, symbol=t.symbol, direction=t.direction, status=t.status,
            entry_time=t.entry_time, exit_time=t.exit_time,
            gross_pnl=float(t.gross_pnl), net_pnl=float(t.net_pnl),
            commissions=float(t.commissions), fees=float(t.fees),
            swap_charges=float(t.swap_charges),
            r_multiple=float(t.r_multiple) if t.r_multiple is not None else None,
            planned_rr=float(t.planned_rr) if t.planned_rr is not None else None,
            holding_duration_seconds=t.holding_duration_seconds,
            strategy_id=t.strategy_id, trading_session=t.trading_session,
            asset_class=t.asset_class,
        )
        for t in trades
    ]
    metrics = compute_portfolio_metrics(records, initial_balance=0.0)
    return {
        "scope_type": inv.scope_type,
        "permissions": "read_only",
        "metrics": {
            "total_trades": metrics["total_trades"],
            "closed_trades": metrics["closed_trades"],
            "net_pnl": metrics["net_pnl"],
            "win_rate": metrics["win_rate"],
            "profit_factor": metrics["profit_factor"],
            "expectancy": metrics["expectancy"],
            "max_drawdown": metrics["max_drawdown"],
        },
    }


@router.get("/view/{inv_id}/trades")
def view_shared_trades(inv_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    inv = _get_active_share(db, inv_id, user)
    if inv.scope_type == "journal":
        raise HTTPException(status_code=403, detail="This share does not include trade records.")
    tq = db.query(Trade).filter(Trade.user_id == inv.owner_user_id)
    if inv.scope_type == "account":
        tq = tq.filter(Trade.account_id.in_(inv.resource_ids_json or []))
    elif inv.scope_type == "trades":
        tq = tq.filter(Trade.id.in_(inv.resource_ids_json or []))
    rows = tq.order_by(Trade.entry_time.desc()).limit(200).all()
    return [
        {
            "id": t.id,
            "symbol": t.symbol,
            "asset_class": t.asset_class,
            "direction": t.direction,
            "status": t.status,
            "entry_time": t.entry_time.isoformat() if t.entry_time else None,
            "exit_time": t.exit_time.isoformat() if t.exit_time else None,
            "entry_price": float(t.entry_price),
            "exit_price": float(t.exit_price) if t.exit_price is not None else None,
            "quantity": float(t.quantity),
            "net_pnl": float(t.net_pnl),
            "r_multiple": float(t.r_multiple) if t.r_multiple is not None else None,
            "notes": t.notes,
        }
        for t in rows
    ]


@router.get("/view/{inv_id}/journal")
def view_shared_journal(inv_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    inv = _get_active_share(db, inv_id, user)
    if inv.scope_type not in ("journal", "full_readonly"):
        raise HTTPException(status_code=403, detail="This share does not include journal entries.")
    jq = db.query(JournalEntry).filter(
        JournalEntry.user_id == inv.owner_user_id,
        JournalEntry.entry_type != "auto_tag_rule",
    )
    if inv.scope_type == "journal":
        jq = jq.filter(JournalEntry.id.in_(inv.resource_ids_json or []))
    rows = jq.order_by(JournalEntry.created_at.desc()).limit(100).all()
    return [
        {
            "id": j.id,
            "entry_type": j.entry_type,
            "entry_date": j.entry_date.isoformat() if j.entry_date else None,
            "title": j.title,
            "content": j.content,
            "mood": j.mood,
            "lessons_learned": j.lessons_learned,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }
        for j in rows
    ]
