"""Broker Integrations API: encrypted credentials, real-time bridge ingest, MetaApi/REST sync, logs & statement upload."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import hmac
import json
import secrets
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.helpers import invalidate_user_cache, recalculate_account_balance
from app.core.config import get_settings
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
from app.services.mt_bridge_service import (
    generate_mql_ea_snippet,
    generate_mt5_python_agent,
    parse_mt_html_statement,
)

router = APIRouter(prefix="/brokers", tags=["Broker Integrations"])
settings = get_settings()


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
    credentials: Optional[dict[str, Any]] = None
    settings: Optional[dict[str, Any]] = None


class BridgeIngestPayload(BaseModel):
    source: str = "bridge_agent"
    trades: list[dict[str, Any]] = []


def _hash_bridge_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _serialize_connection(c: BrokerConnection) -> dict:
    masked_fields = {}
    if c.encrypted_credentials:
        try:
            raw = json.loads(decrypt_secret(c.encrypted_credentials) or "{}")
            masked_fields = {k: mask_secret(str(v)) for k, v in raw.items() if str(v).strip()}
        except Exception:
            masked_fields = {}
    s = dict(c.settings_json or {})
    has_bridge_key = bool(s.pop("bridge_key_hash", None))
    return {
        "id": c.id,
        "broker_code": c.broker_code,
        "display_name": c.display_name,
        "account_id": c.account_id,
        "status": c.status,
        "read_only_confirmed": c.read_only_confirmed,
        "masked_credentials": masked_fields,
        "has_bridge_key": has_bridge_key,
        "settings": s,
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_error": c.last_error,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def _dedup_hash(broker_code: str, external_id: str, account_id: str) -> str:
    raw = f"broker:{broker_code}:{account_id}:{external_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:48]


def _parse_iso_utc(raw: Any) -> datetime:
    s = str(raw or "").strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _persist_normalized_trades(
    db: Session,
    conn: BrokerConnection,
    items: list[dict[str, Any]],
) -> tuple[int, int, str]:
    """Persist open or closed normalized trades with dedup protection & balance recalculation."""
    if not items:
        return 0, 0, ""
    if not conn.account_id:
        return 0, 0, f"Link a trading account first (click Edit) to import {len(items)} fetched trade(s)."

    acct = db.query(TradingAccount).filter(
        TradingAccount.id == conn.account_id, TradingAccount.user_id == conn.user_id
    ).first()
    if not acct:
        return 0, 0, "Linked trading account not found. Update connection settings."

    existing_hashes = {
        h[0]
        for h in db.query(Trade.dedup_hash)
        .filter(Trade.account_id == acct.id, Trade.dedup_hash.isnot(None))
        .all()
    }
    imported = 0
    skipped = 0

    for item in items:
        ext_id = str(item.get("external_id") or "").strip()
        if not ext_id:
            continue
        dh = _dedup_hash(conn.broker_code, ext_id, acct.id)
        if dh in existing_hashes:
            skipped += 1
            continue
        existing_hashes.add(dh)

        entry_dt = _parse_iso_utc(item.get("entry_time"))
        qty = to_decimal(item.get("quantity", 0))
        entry_px = to_decimal(item.get("entry_price", 0))
        if qty <= 0:
            continue
        comm = abs(to_decimal(item.get("commissions", 0)))
        fees = abs(to_decimal(item.get("fees", 0)))
        swap = to_decimal(item.get("swap_charges", 0))
        mult = to_decimal(item.get("contract_multiplier", 1))
        if mult <= 0:
            mult = Decimal("1")
        direction = "short" if str(item.get("direction", "long")).lower() == "short" else "long"
        is_closed = str(item.get("status", "open")).lower() == "closed" or item.get("exit_price") is not None

        exit_dt = _parse_iso_utc(item.get("exit_time")) if (is_closed and item.get("exit_time")) else (entry_dt if is_closed else None)
        exit_px = to_decimal(item["exit_price"]) if item.get("exit_price") is not None else None
        if is_closed:
            if item.get("gross_pnl") is not None:
                gross_pnl = to_decimal(item["gross_pnl"])
            elif exit_px is not None:
                diff = (exit_px - entry_px) if direction == "long" else (entry_px - exit_px)
                gross_pnl = diff * qty * mult
            else:
                gross_pnl = Decimal("0")
            if item.get("net_pnl") is not None:
                net_pnl = to_decimal(item["net_pnl"])
            else:
                net_pnl = gross_pnl - comm - fees + swap
            dur = int(max(0, (exit_dt - entry_dt).total_seconds())) if exit_dt else 0
            status_val = "closed"
            open_qty = Decimal("0")
        else:
            gross_pnl = Decimal("0")
            net_pnl = -(comm + fees)
            dur = None
            status_val = "open"
            open_qty = qty

        t = Trade(
            user_id=conn.user_id,
            account_id=acct.id,
            symbol=str(item.get("symbol", "")).upper(),
            exchange=str(item.get("exchange") or conn.broker_code.upper()),
            asset_class=str(item.get("asset_class") or "stocks"),
            direction=direction,
            status=status_val,
            entry_time=entry_dt,
            exit_time=exit_dt,
            entry_price=entry_px,
            exit_price=exit_px,
            quantity=qty,
            open_quantity=open_qty,
            contract_multiplier=mult,
            commissions=comm,
            fees=fees,
            swap_charges=swap,
            gross_pnl=gross_pnl,
            net_pnl=net_pnl,
            holding_duration_seconds=dur,
            notes=str(item.get("notes") or "")[:2000],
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
            price=entry_px,
            quantity=qty,
            commission=comm / 2 if is_closed else comm,
            fee=fees / 2 if is_closed else fees,
            swap=swap if not is_closed else Decimal("0"),
            external_exec_id=f"{ext_id}:in",
        ))
        if is_closed and exit_px is not None:
            db.add(TradeExecution(
                user_id=conn.user_id,
                trade_id=t.id,
                side="sell" if direction == "long" else "buy",
                execution_role="exit",
                executed_at=exit_dt or entry_dt,
                price=exit_px,
                quantity=qty,
                commission=comm / 2,
                fee=fees / 2,
                swap=swap,
                external_exec_id=f"{ext_id}:out",
            ))
        imported += 1

    if imported > 0:
        recalculate_account_balance(db, acct.id, conn.user_id)
        invalidate_user_cache(conn.user_id)
    return imported, skipped, ""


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
    if res.get("provisioned_account_id") and not creds.get("metaapi_account_id"):
        creds["metaapi_account_id"] = res["provisioned_account_id"]
        if res.get("provisioned_region"):
            creds["metaapi_region"] = res["provisioned_region"]
        conn.encrypted_credentials = encrypt_secret(json.dumps(creds))
    fetched = res.get("trades") or []
    imported = 0
    skipped = 0
    warn_msg = ""

    if res.get("ok") and fetched:
        imported, skipped, warn_msg = _persist_normalized_trades(db, conn, fetched)

    completed = datetime.now(timezone.utc)
    if res.get("ok"):
        if not warn_msg:
            conn.last_sync_at = completed
            conn.status = "verified"
            conn.last_error = ""
            log_status = "completed"
        else:
            conn.last_error = warn_msg
            log_status = "partial"
    else:
        conn.last_error = res.get("message", "")
        log_status = "not_configured" if res.get("sync_mode") in ("not_configured", "bridge_required") else "failed"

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
        error_message=warn_msg if res.get("ok") else str(res.get("message") or ""),
        started_at=started,
        completed_at=completed,
    )
    db.add(sync_log)
    db.commit()
    return {
        "ok": bool(res.get("ok")) and not warn_msg,
        "status": log_status,
        "sync_mode": res.get("sync_mode", "live_api"),
        "fetched_count": len(fetched),
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "message": warn_msg or res.get("message", ""),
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
    acct_id = payload.account_id
    if acct_id:
        acct = db.query(TradingAccount.id).filter(
            TradingAccount.id == acct_id, TradingAccount.user_id == user.id
        ).first()
        if not acct:
            raise HTTPException(status_code=404, detail="Linked trading account not found.")

    ok, msg = adapter.validate_credentials(payload.credentials)
    conn = BrokerConnection(
        user_id=user.id,
        account_id=acct_id,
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
    if payload.credentials is not None:
        existing = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
        for k, v in payload.credentials.items():
            if v is not None and str(v).strip() != "":
                existing[k] = str(v).strip()
        conn.encrypted_credentials = encrypt_secret(json.dumps(existing))
        adapter = get_broker_adapter(conn.broker_code)
        ok, msg = adapter.validate_credentials(existing)
        if ok:
            conn.status = "configured"
            conn.last_error = ""
        else:
            conn.last_error = msg
    if payload.settings is not None:
        merged = dict(conn.settings_json or {})
        for k, v in payload.settings.items():
            if k != "bridge_key_hash":  # never allow overwriting bridge hash via settings PUT
                merged[k] = v
        conn.settings_json = merged
    db.commit()
    db.refresh(conn)
    return _serialize_connection(conn)


def _resolve_ingest_url(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
    if host and "testserver" not in host:
        return f"{proto}://{host}/api/v1/brokers/ingest"
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/v1/brokers/ingest"


@router.post("/connections/{conn_id}/bridge-key")
def generate_bridge_key(conn_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Generate (or rotate) a 256-bit real-time push Bridge Key (only SHA-256 hash stored)."""
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    raw_key = f"el_br_{secrets.token_urlsafe(32)}"
    merged = dict(conn.settings_json or {})
    merged["bridge_key_hash"] = _hash_bridge_key(raw_key)
    merged["bridge_enabled"] = True
    conn.settings_json = merged
    log_audit(db, user.id, "broker.bridge_key_rotated", "broker_connection", conn.id)
    db.commit()
    ingest_url = _resolve_ingest_url(request)
    return {
        "ok": True,
        "bridge_key": raw_key,
        "ingest_url": ingest_url,
        "warning": "Copy this key now — it is hashed at rest and will not be shown again.",
    }


@router.get("/connections/{conn_id}/mt5-agent.py", response_class=PlainTextResponse)
def download_mt5_agent(
    conn_id: str,
    request: Request,
    bridge_key: str = Query(default="PASTE_YOUR_BRIDGE_KEY_HERE"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    ingest_url = _resolve_ingest_url(request)
    code = generate_mt5_python_agent(ingest_url=ingest_url, bridge_key=bridge_key.strip() or "PASTE_YOUR_BRIDGE_KEY_HERE")
    return PlainTextResponse(
        content=code,
        headers={"Content-Disposition": 'attachment; filename="edgeledger_mt5_agent.py"'},
    )


@router.get("/connections/{conn_id}/mt-ea", response_class=PlainTextResponse)
def get_mql_ea(
    conn_id: str,
    request: Request,
    bridge_key: str = Query(default="PASTE_YOUR_BRIDGE_KEY_HERE"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    plat = "mt4" if conn.broker_code == "mt4" else "mt5"
    ingest_url = _resolve_ingest_url(request)
    code = generate_mql_ea_snippet(ingest_url=ingest_url, bridge_key=bridge_key.strip() or "PASTE_YOUR_BRIDGE_KEY_HERE", platform=plat)
    return PlainTextResponse(content=code)


@router.post("/ingest")
def ingest_from_bridge(
    payload: BridgeIngestPayload,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    """Real-time webhook ingest endpoint for MT4/MT5 Python Agent & MQL Expert Advisors."""
    if not x_bridge_key or not x_bridge_key.startswith("el_br_"):
        raise HTTPException(status_code=401, detail="Missing or invalid X-Bridge-Key header.")
    incoming_hash = _hash_bridge_key(x_bridge_key.strip())
    # Scan only connections that have a bridge key hash set
    candidates = db.query(BrokerConnection).all()
    conn = None
    for c in candidates:
        stored_hash = (c.settings_json or {}).get("bridge_key_hash")
        if stored_hash and hmac.compare_digest(str(stored_hash), incoming_hash):
            conn = c
            break
    if not conn:
        raise HTTPException(status_code=401, detail="Invalid or revoked Bridge Key.")

    started = datetime.now(timezone.utc)
    imported, skipped, warn_msg = _persist_normalized_trades(db, conn, payload.trades)
    completed = datetime.now(timezone.utc)
    if not warn_msg:
        conn.last_sync_at = completed
        conn.status = "verified"
        conn.last_error = ""
        log_status = "completed"
    else:
        conn.last_error = warn_msg
        log_status = "partial"

    db.add(BrokerSyncLog(
        user_id=conn.user_id,
        connection_id=conn.id,
        broker_code=conn.broker_code,
        status=log_status,
        symbol="BRIDGE",
        sync_mode=payload.source[:32],
        fetched_count=len(payload.trades),
        imported_count=imported,
        skipped_duplicates=skipped,
        error_message=warn_msg,
        started_at=started,
        completed_at=completed,
    ))
    db.commit()
    return {
        "ok": not warn_msg,
        "fetched_count": len(payload.trades),
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "message": warn_msg or f"Ingested {imported} trade(s) in real time ({skipped} duplicates skipped).",
    }


@router.post("/connections/{conn_id}/import-statement")
async def import_mt_statement(
    conn_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Direct 1-click upload for MT4/MT5 Detailed HTML Statement exports."""
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    raw = await file.read()
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Statement file must be non-empty and under 10 MB.")
    try:
        text = raw.decode("utf-16") if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw.decode("utf-8", errors="replace")
    except Exception:
        text = raw.decode("utf-8", errors="replace")

    parsed = parse_mt_html_statement(text)
    if not parsed:
        raise HTTPException(
            status_code=400,
            detail="No closed trades recognized in HTML statement. Ensure it is an MT4/MT5 Detailed Statement HTML report (or use Import Trades for CSV/XLSX).",
        )
    imported, skipped, warn_msg = _persist_normalized_trades(db, conn, parsed)
    now = datetime.now(timezone.utc)
    if not warn_msg:
        conn.last_sync_at = now
        conn.status = "verified"
        conn.last_error = ""
    db.add(BrokerSyncLog(
        user_id=conn.user_id,
        connection_id=conn.id,
        broker_code=conn.broker_code,
        status="completed" if not warn_msg else "partial",
        symbol="STATEMENT",
        sync_mode="html_statement",
        fetched_count=len(parsed),
        imported_count=imported,
        skipped_duplicates=skipped,
        error_message=warn_msg,
        started_at=now,
        completed_at=now,
    ))
    db.commit()
    return {
        "ok": not warn_msg,
        "fetched_count": len(parsed),
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "message": warn_msg or f"Imported {imported} closed trade(s) from {file.filename} ({skipped} duplicates skipped).",
    }


@router.post("/connections/{conn_id}/test")
def test_connection(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    res = adapter.test_connection(creds)
    if res.get("provisioned_account_id") and not creds.get("metaapi_account_id"):
        creds["metaapi_account_id"] = res["provisioned_account_id"]
        if res.get("provisioned_region"):
            creds["metaapi_region"] = res["provisioned_region"]
        conn.encrypted_credentials = encrypt_secret(json.dumps(creds))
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
