"""Broker Integrations API: modular adapters with Fernet-encrypted credentials & honest status."""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.models.entities import BrokerConnection, User
from app.services.broker_adapters import get_broker_adapter, list_broker_specs

router = APIRouter(prefix="/brokers", tags=["Broker Integrations"])


class BrokerConnectRequest(BaseModel):
    broker_code: str
    display_name: str
    account_id: Optional[str] = None
    credentials: dict[str, Any] = {}
    read_only_confirmed: bool = True


def _serialize_connection(c: BrokerConnection) -> dict:
    masked_fields = {}
    if c.encrypted_credentials:
        try:
            raw = json.loads(decrypt_secret(c.encrypted_credentials) or "{}")
            masked_fields = {k: mask_secret(str(v)) for k, v in raw.items()}
        except Exception:
            masked_fields = {}
    return {
        "id": c.id,
        "broker_code": c.broker_code,
        "display_name": c.display_name,
        "account_id": c.account_id,
        "status": c.status,
        "read_only_confirmed": c.read_only_confirmed,
        "masked_credentials": masked_fields,
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_error": c.last_error,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("/catalog")
def broker_catalog():
    return list_broker_specs()


@router.get("/connections")
def list_connections(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(BrokerConnection).filter(BrokerConnection.user_id == user.id).order_by(BrokerConnection.created_at.desc()).all()
    return [_serialize_connection(c) for c in rows]


@router.post("/connections", status_code=status.HTTP_201_CREATED)
def create_connection(payload: BrokerConnectRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        adapter = get_broker_adapter(payload.broker_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    ok, msg = adapter.validate_credentials(payload.credentials)
    conn = BrokerConnection(
        user_id=user.id,
        account_id=payload.account_id,
        broker_code=adapter.spec.code,
        display_name=payload.display_name.strip() or adapter.spec.name,
        status="configured" if ok else "pending_credentials",
        encrypted_credentials=encrypt_secret(json.dumps(payload.credentials)) if payload.credentials else "",
        read_only_confirmed=payload.read_only_confirmed,
        last_error="" if ok else msg,
    )
    db.add(conn)
    db.flush()
    log_audit(db, user.id, "broker.connect", "broker_connection", conn.id, {"broker": conn.broker_code})
    db.commit()
    db.refresh(conn)
    return _serialize_connection(conn)


@router.post("/connections/{conn_id}/test")
def test_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    res = adapter.test_connection(creds)
    conn.status = res["status"]
    conn.last_error = "" if res["ok"] else res["message"]
    db.commit()
    return res


@router.post("/connections/{conn_id}/sync")
def sync_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    res = adapter.sync_trades(creds)
    conn.last_error = "" if res["ok"] else res["message"]
    db.commit()
    return res


@router.delete("/connections/{conn_id}")
def delete_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    db.delete(conn)
    log_audit(db, user.id, "broker.disconnect", "broker_connection", conn_id)
    db.commit()
    return {"ok": True}
