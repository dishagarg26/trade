"""Broker Integrations API: encrypted credentials, persistent execution sync, logs & async jobs."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.helpers import invalidate_user_cache, recalculate_account_balance
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.models.entities import (
    BrokerConnection,
    BrokerSyncLog,
    Trade,
    TradeExecution,
    TradingAccount,
    User,
)
from app.services.broker_adapters import get_broker_adapter, list_broker_specs
from app.services.math_engine import to_decimal

router = APIRouter(prefix="/brokers", tags=["Broker Integrations"])


class BrokerConnectRequest(BaseModel):
    broker_code: str
    display_name: str
    account_id: Optional[str] = None
    credentials: dict[str, Any] = {}
    read_only_confirmed: bool = True
    settings: dict[str, Any] = {}


class BrokerUpdateSettingsRequest(BaseModel):
    display_name: Optional[str] = None
    account_id: Optional[str] = None
    settings: Optional[dict[str, Any]] = None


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
        "settings": c.settings_json or {},
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_error": c.last_error,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def _dedup_hash(broker_code: str, external_id: str, account_id: str) -> str:
    raw = f"broker:{broker_code}:{account_id}:{external_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:48]


def run_broker_sync_for_connection(
    db: Session,
    conn: BrokerConnection,
    symbol: Optional[str] = None,
) -> dict[str, Any]:
    """Execute read-only broker sync, persist deduplicated trades, and log outcome."""
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    sym = symbol or (conn.settings_json or {}).get("default_symbol") or None
    since_iso = conn.last_sync_at.isoformat() if conn.last_sync_at else None

    started = datetime.now(timezone.utc)
    res = adapter.sync_trades(creds, since_iso=since_iso, symbol=sym)
    fetched = res.get("trades") or []
    imported = 0
    skipped = 0

    if res.get("ok") and fetched and conn.account_id:
        acct = db.query(TradingAccount).filter(
            TradingAccount.id == conn.account_id, TradingAccount.user_id == conn.user_id
        ).first()
        if acct:
            existing_hashes = {
                h[0]
                for h in db.query(Trade.dedup_hash)
                .filter(Trade.account_id == acct.id, Trade.dedup_hash.isnot(None))
                .all()
            }
            for item in fetched:
                ext_id = str(item.get("external_id") or "")
                if not ext_id:
                    continue
                dh = _dedup_hash(conn.broker_code, ext_id, acct.id)
                if dh in existing_hashes:
                    skipped += 1
                    continue
                existing_hashes.add(dh)
                entry_dt = datetime.fromisoformat(str(item["entry_time"]).replace("Z", "+00:00"))
                if not entry_dt.tzinfo:
                    entry_dt = entry_dt.replace(tzinfo=timezone.utc)
                qty = to_decimal(item.get("quantity", 0))
                price = to_decimal(item.get("entry_price", 0))
                comm = to_decimal(item.get("commissions", 0))
                mult = to_decimal(item.get("contract_multiplier", 1))
                direction = "short" if str(item.get("direction", "long")).lower() == "short" else "long"
                t = Trade(
                    user_id=conn.user_id,
                    account_id=acct.id,
                    symbol=str(item.get("symbol", "")).upper(),
                    exchange=str(item.get("exchange") or conn.broker_code.upper()),
                    asset_class=str(item.get("asset_class") or "stocks"),
                    direction=direction,
                    status="open",
                    entry_time=entry_dt,
                    entry_price=price,
                    quantity=qty,
                    open_quantity=qty,
                    contract_multiplier=mult,
                    commissions=comm,
                    gross_pnl=Decimal("0"),
                    net_pnl=-comm,
                    external_id=ext_id,
                    dedup_hash=dh,
                    is_synthetic_demo=acct.is_synthetic_demo,
                )
                db.add(t)
                db.flush()
                db.add(TradeExecution(
                    user_id=conn.user_id,
                    trade_id=t.id,
                    side="buy" if direction == "long" else "sell",
                    execution_role="entry",
                    executed_at=entry_dt,
                    price=price,
                    quantity=qty,
                    commission=comm,
                    external_exec_id=ext_id,
                ))
                imported += 1
            if imported > 0:
                recalculate_account_balance(db, acct.id, conn.user_id)
                invalidate_user_cache(conn.user_id)

    completed = datetime.now(timezone.utc)
    if res.get("ok"):
        conn.last_sync_at = completed
        conn.status = "verified"
        conn.last_error = ""
        log_status = "completed"
    else:
        conn.last_error = res.get("message", "")
        log_status = "not_configured" if res.get("sync_mode") == "not_configured" else "failed"

    sync_log = BrokerSyncLog(
        user_id=conn.user_id,
        connection_id=conn.id,
        broker_code=conn.broker_code,
        status=log_status,
        symbol=(sym or ""),
        sync_mode=str(res.get("sync_mode") or "live_api"),
        fetched_count=len(fetched),
        imported_count=imported,
        skipped_duplicates=skipped,
        error_message="" if res.get("ok") else str(res.get("message") or ""),
        started_at=started,
        completed_at=completed,
    )
    db.add(sync_log)
    db.commit()
    return {
        "ok": bool(res.get("ok")),
        "status": log_status,
        "sync_mode": res.get("sync_mode", "live_api"),
        "fetched_count": len(fetched),
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "message": res.get("message", ""),
        "sync_log_id": sync_log.id,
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
    if payload.account_id:
        acct = db.query(TradingAccount.id).filter(
            TradingAccount.id == payload.account_id, TradingAccount.user_id == user.id
        ).first()
        if not acct:
            raise HTTPException(status_code=404, detail="Linked trading account not found.")

    ok, msg = adapter.validate_credentials(payload.credentials)
    conn = BrokerConnection(
        user_id=user.id,
        account_id=payload.account_id,
        broker_code=adapter.spec.code,
        display_name=payload.display_name.strip() or adapter.spec.name,
        status="configured" if ok else "pending_credentials",
        encrypted_credentials=encrypt_secret(json.dumps(payload.credentials)) if payload.credentials else "",
        read_only_confirmed=payload.read_only_confirmed,
        settings_json=payload.settings or {},
        last_error="" if ok else msg,
    )
    db.add(conn)
    db.flush()
    log_audit(db, user.id, "broker.connect", "broker_connection", conn.id, {"broker": conn.broker_code})
    db.commit()
    db.refresh(conn)
    return _serialize_connection(conn)


@router.put("/connections/{conn_id}")
def update_connection_settings(
    conn_id: str,
    payload: BrokerUpdateSettingsRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    if payload.display_name is not None:
        conn.display_name = payload.display_name.strip() or conn.display_name
    if payload.account_id is not None:
        if payload.account_id:
            acct = db.query(TradingAccount.id).filter(
                TradingAccount.id == payload.account_id, TradingAccount.user_id == user.id
            ).first()
            if not acct:
                raise HTTPException(status_code=404, detail="Linked trading account not found.")
        conn.account_id = payload.account_id or None
    if payload.settings is not None:
        merged = dict(conn.settings_json or {})
        merged.update(payload.settings)
        conn.settings_json = merged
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
def sync_connection(
    conn_id: str,
    symbol: Optional[str] = Query(default=None),
    async_job: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    if async_job:
        from app.services.job_queue import enqueue_job

        job = enqueue_job(db, user.id, "broker_sync", {"connection_id": conn.id, "symbol": symbol})
        return {"queued": True, "job_id": job.id, "status": job.status}
    return run_broker_sync_for_connection(db, conn, symbol=symbol)


@router.post("/connections/{conn_id}/refresh-token")
def refresh_connection_token(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    res = adapter.refresh_token(creds)
    if res.get("ok") and res.get("credentials"):
        conn.encrypted_credentials = encrypt_secret(json.dumps(res["credentials"]))
        db.commit()
    return {"ok": bool(res.get("ok")), "message": res.get("message", "")}


@router.get("/connections/{conn_id}/logs")
def get_connection_sync_logs(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    rows = (
        db.query(BrokerSyncLog)
        .filter(BrokerSyncLog.connection_id == conn.id, BrokerSyncLog.user_id == user.id)
        .order_by(BrokerSyncLog.started_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "broker_code": r.broker_code,
            "status": r.status,
            "symbol": r.symbol,
            "sync_mode": r.sync_mode,
            "fetched_count": r.fetched_count,
            "imported_count": r.imported_count,
            "skipped_duplicates": r.skipped_duplicates,
            "error_message": r.error_message,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in rows
    ]


@router.delete("/connections/{conn_id}")
def delete_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    db.delete(conn)
    log_audit(db, user.id, "broker.disconnect", "broker_connection", conn_id)
    db.commit()
    return {"ok": True}
