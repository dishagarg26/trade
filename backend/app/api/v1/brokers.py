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
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.helpers import invalidate_user_cache, recalculate_account_balance
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user, is_sandbox_demo_user, log_audit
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
from app.services.mt5_ledger_service import (
    build_broker_reconciliation_report,
    ingest_canonical_broker_deals,
)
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
    agent_version: Optional[str] = None
    account_metrics: Optional[dict[str, Any]] = None
    open_positions: Optional[list[dict[str, Any]]] = None
    deals: Optional[list[dict[str, Any]]] = None  # Canonical raw MT5 deals (trading + cash flows)
    trades: list[dict[str, Any]] = []  # Legacy pre-paired trades fallback
    sync_run_id: Optional[str] = None
    batch_index: Optional[int] = None
    batch_total: Optional[int] = None
    is_final_batch: bool = True
    had_batch_failures: bool = False


class BridgeDownloadRequest(BaseModel):
    bridge_key: str = "PASTE_YOUR_BRIDGE_KEY_HERE"


class BridgeHeartbeatPayload(BaseModel):
    source: str = "mt5_python_agent"
    agent_version: Optional[str] = None
    account_metrics: Optional[dict[str, Any]] = None
    open_positions: Optional[list[dict[str, Any]]] = None


HEARTBEAT_TTL_SECONDS = 60

STATUS_LABELS: dict[str, str] = {
    "pending_credentials": "Pending credentials",
    "configured": "Configured",
    "connecting": "Connecting",
    "verified": "Connected and verified",
    "synchronizing": "Synchronizing",
    "disconnected": "Disconnected",
    "auth_failed": "Authentication failed",
    "error": "Disconnected",
}


def _hash_bridge_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _is_heartbeat_alive(iso_ts: Optional[str]) -> bool:
    if not iso_ts:
        return False
    try:
        dt = datetime.fromisoformat(str(iso_ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt).total_seconds()
        return -30 <= age < HEARTBEAT_TTL_SECONDS
    except ValueError:
        return False


def _find_connection_by_bridge_key(db: Session, x_bridge_key: Optional[str]) -> BrokerConnection:
    if not x_bridge_key or not x_bridge_key.startswith("el_br_") or len(x_bridge_key.strip()) < 16:
        raise HTTPException(status_code=401, detail="Missing or invalid X-Bridge-Key header.")
    raw_key = x_bridge_key.strip()
    incoming_hash = _hash_bridge_key(raw_key)
    prefix = raw_key[:12]
    candidates = db.query(BrokerConnection).all()
    # Check prefix-matched connections first, then legacy entries lacking stored prefix
    ordered = sorted(
        candidates,
        key=lambda c: 0 if (c.settings_json or {}).get("bridge_key_prefix") == prefix else 1,
    )
    for c in ordered:
        s = c.settings_json or {}
        stored_hash = s.get("bridge_key_hash")
        if stored_hash and hmac.compare_digest(str(stored_hash), incoming_hash):
            return c
    raise HTTPException(status_code=401, detail="Invalid or revoked Bridge Key.")


def _forbid_sandbox_demo(user: User) -> None:
    if is_sandbox_demo_user(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public synthetic sandbox accounts cannot connect real brokerage accounts.",
        )


def _validate_mt5_account_identity(
    conn: BrokerConnection,
    account_metrics: Optional[dict[str, Any]],
    require_identity: bool = True,
) -> tuple[bool, int, str]:
    """Enforce mandatory MT5 account login & server identity validation on bridge payloads.

    Returns `(ok, http_status_if_failed, error_message)`.
    """
    is_mt5 = (conn.broker_code or "").lower() == "mt5"
    got_login = str((account_metrics or {}).get("login") or "").strip()
    got_server = str((account_metrics or {}).get("server") or "").strip()

    if is_mt5 and require_identity:
        if not account_metrics or not got_login or not got_server:
            return False, 422, (
                "Missing mandatory MT5 identity: bridge payload must include "
                "account_metrics.login and account_metrics.server."
            )

    if not conn.encrypted_credentials:
        if is_mt5 and require_identity:
            return False, 409, (
                "MT5 connection is missing configured login/server credentials. "
                "Configure both Account Login and Broker Server in Edit before syncing."
            )
        return True, 200, ""

    try:
        creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}")
    except Exception:
        if is_mt5 and require_identity:
            return False, 409, "Unable to decrypt MT5 connection credentials for identity verification."
        return True, 200, ""

    expected_login = str(creds.get("login") or "").strip()
    expected_server = str(creds.get("server") or "").strip()

    if is_mt5 and require_identity and (not expected_login or not expected_server):
        return False, 409, (
            "MT5 connection is missing bound Account Login or Broker Server. "
            "Configure both in Edit to enforce strict identity verification."
        )

    if expected_login and got_login and expected_login != got_login:
        return False, 409, (
            f"MT5 account identity mismatch: connection expects login #{expected_login}, "
            f"but bridge reported #{got_login}. Refusing to ingest."
        )
    if expected_server and got_server and expected_server.lower() != got_server.lower():
        return False, 409, (
            f"MT5 server identity mismatch: connection expects '{expected_server}', "
            f"but bridge reported '{got_server}'. Update server in Edit if this is intentional."
        )
    return True, 200, ""


def _count_imported_trades(db: Session, c: BrokerConnection) -> int:
    if not c.account_id:
        return 0
    return (
        db.query(Trade.id)
        .filter(
            Trade.user_id == c.user_id,
            Trade.account_id == c.account_id,
            Trade.external_id.isnot(None),
            Trade.external_id != "",
        )
        .count()
    )


def _merge_runtime_telemetry(
    conn: BrokerConnection,
    *,
    last_heartbeat_at: Optional[str] = None,
    agent_version: Optional[str] = None,
    account_metrics: Optional[dict[str, Any]] = None,
    open_positions: Optional[list[dict[str, Any]]] = None,
    metaapi_state: Optional[str] = None,
    connection_status: Optional[str] = None,
) -> None:
    merged = dict(conn.settings_json or {})
    if last_heartbeat_at is not None:
        merged["last_heartbeat_at"] = last_heartbeat_at
    if agent_version is not None:
        merged["agent_version"] = str(agent_version)[:32]
    if account_metrics is not None:
        merged["account_metrics"] = account_metrics
    if open_positions is not None:
        merged["open_positions"] = open_positions[:100]
    if metaapi_state is not None:
        merged["metaapi_state"] = str(metaapi_state)[:48]
    if connection_status is not None:
        merged["connection_status"] = str(connection_status)[:48]
    conn.settings_json = merged


def _serialize_connection(c: BrokerConnection, db: Optional[Session] = None) -> dict:
    masked_fields = {}
    if c.encrypted_credentials:
        try:
            raw = json.loads(decrypt_secret(c.encrypted_credentials) or "{}")
            masked_fields = {k: mask_secret(str(v)) for k, v in raw.items() if str(v).strip()}
        except Exception:
            masked_fields = {}
    s = dict(c.settings_json or {})
    has_bridge_key = bool(s.pop("bridge_key_hash", None))
    last_heartbeat_at = s.get("last_heartbeat_at")
    bridge_alive = _is_heartbeat_alive(last_heartbeat_at)
    effective_status = c.status or "configured"
    if has_bridge_key and last_heartbeat_at and not bridge_alive and effective_status == "verified":
        # Only flip to disconnected when a bridge heartbeat previously existed and went stale
        source = str((s.get("account_metrics") or {}).get("source") or "")
        if source != "metaapi_cloud":
            effective_status = "disconnected"
    imported_count = _count_imported_trades(db, c) if db is not None else 0
    return {
        "id": c.id,
        "broker_code": c.broker_code,
        "display_name": c.display_name,
        "account_id": c.account_id,
        "status": effective_status,
        "status_label": STATUS_LABELS.get(effective_status, effective_status),
        "read_only_confirmed": c.read_only_confirmed,
        "masked_credentials": masked_fields,
        "has_bridge_key": has_bridge_key,
        "bridge_alive": bridge_alive,
        "last_heartbeat_at": last_heartbeat_at,
        "imported_trade_count": imported_count,
        "account_metrics": s.get("account_metrics") or None,
        "open_positions": s.get("open_positions") or [],
        "agent_version": s.get("agent_version") or None,
        "metaapi_state": s.get("metaapi_state") or None,
        "connection_status": s.get("connection_status") or None,
        "metaapi_configured": bool((settings.METAAPI_TOKEN or "").strip()),
        "settings": {k: v for k, v in s.items() if k not in ("open_positions",)},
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
        # Compatibility guard: if a legacy v2.0 `mt5-deal-<ticket>` payload arrives for a trade
        # already upgraded to canonical `mt5-pos-<pos_id>`, recognize its canonical deal execution & skip!
        if ext_id.startswith(f"{conn.broker_code}-deal-"):
            raw_ticket = ext_id.split("-deal-", 1)[1]
            already_canon = (
                db.query(TradeExecution.id)
                .filter(
                    TradeExecution.account_id == acct.id,
                    TradeExecution.broker_code == conn.broker_code,
                    TradeExecution.external_exec_id == f"{conn.broker_code}:deal:{raw_ticket}",
                )
                .first()
            )
            if already_canon:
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
            account_id=acct.id,
            broker_code=conn.broker_code,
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
                account_id=acct.id,
                broker_code=conn.broker_code,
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
    runtime_creds = dict(creds)
    runtime_creds["_tenant_id"] = conn.user_id
    sym = symbol or (conn.settings_json or {}).get("default_symbol") or None
    since_iso = conn.last_sync_at.isoformat() if conn.last_sync_at else None

    started = datetime.now(timezone.utc)
    conn.status = "synchronizing"
    db.flush()
    res = adapter.sync_trades(runtime_creds, since_iso=since_iso, symbol=sym)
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
    _merge_runtime_telemetry(
        conn,
        account_metrics=res.get("account_metrics"),
        open_positions=res.get("open_positions"),
        metaapi_state=res.get("metaapi_state"),
        connection_status=res.get("connection_status"),
    )
    if res.get("ok"):
        if not warn_msg:
            conn.last_sync_at = completed
            conn.status = "verified"
            conn.last_error = ""
            log_status = "completed"
        else:
            conn.status = "verified"
            conn.last_error = warn_msg
            log_status = "partial"
    else:
        conn.status = str(res.get("status") or ("configured" if res.get("sync_mode") in ("not_configured", "bridge_required") else "disconnected"))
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
        "status": conn.status,
        "status_label": STATUS_LABELS.get(conn.status, conn.status),
        "log_status": log_status,
        "sync_mode": res.get("sync_mode", "live_api"),
        "fetched_count": len(fetched),
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "account_metrics": res.get("account_metrics"),
        "open_positions": res.get("open_positions") or [],
        "message": warn_msg or res.get("message", ""),
        "sync_log_id": sync_log.id,
    }


@router.get("/catalog")
def broker_catalog():
    specs = list_broker_specs()
    metaapi_ready = bool((settings.METAAPI_TOKEN or "").strip())
    for sp in specs:
        if sp["code"] in ("mt4", "mt5"):
            sp["metaapi_configured"] = metaapi_ready
    return specs


@router.get("/connections")
def list_connections(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(BrokerConnection).filter(BrokerConnection.user_id == user.id).order_by(BrokerConnection.created_at.desc()).all()
    return [_serialize_connection(c, db=db) for c in rows]


@router.post("/connections", status_code=status.HTTP_201_CREATED)
def create_connection(payload: BrokerConnectRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _forbid_sandbox_demo(user)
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
    return _serialize_connection(conn, db=db)


@router.put("/connections/{conn_id}")
def update_connection_settings(
    conn_id: str,
    payload: BrokerUpdateSettingsRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _forbid_sandbox_demo(user)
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
        # Tenant isolation: reject linking a MetaApi account already claimed by another user
        requested_meta_id = str(payload.credentials.get("metaapi_account_id") or "").strip()
        if requested_meta_id:
            for other in db.query(BrokerConnection).filter(
                BrokerConnection.user_id != user.id,
                BrokerConnection.broker_code.in_(("mt4", "mt5")),
            ).all():
                try:
                    oc = json.loads(decrypt_secret(other.encrypted_credentials) or "{}") if other.encrypted_credentials else {}
                    if str(oc.get("metaapi_account_id") or "").strip() == requested_meta_id:
                        raise HTTPException(
                            status_code=403,
                            detail="This MetaApi account ID is already linked to another user workspace.",
                        )
                except HTTPException:
                    raise
                except Exception:
                    continue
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
        protected = {"bridge_key_hash", "last_heartbeat_at", "account_metrics", "open_positions"}
        for k, v in payload.settings.items():
            if k not in protected:
                merged[k] = v
        conn.settings_json = merged
    db.commit()
    db.refresh(conn)
    return _serialize_connection(conn, db=db)


def _resolve_ingest_url(request: Request) -> str:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
    if host and "testserver" not in host:
        return f"{proto}://{host}/api/v1/brokers/ingest"
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/v1/brokers/ingest"


@router.post("/connections/{conn_id}/bridge-key")
def generate_bridge_key(conn_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Generate (or rotate) a 256-bit real-time push Bridge Key (only SHA-256 hash stored)."""
    _forbid_sandbox_demo(user)
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    raw_key = f"el_br_{secrets.token_urlsafe(32)}"
    merged = dict(conn.settings_json or {})
    merged["bridge_key_hash"] = _hash_bridge_key(raw_key)
    merged["bridge_key_prefix"] = raw_key[:12]
    merged["bridge_enabled"] = True
    merged.pop("last_heartbeat_at", None)  # require fresh heartbeat from new key before showing Bridge Active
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


def _render_agent_for_conn(conn: BrokerConnection, request: Request, bridge_key: str) -> PlainTextResponse:
    server_hint = ""
    login_hint = ""
    if conn.encrypted_credentials:
        try:
            raw_creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}")
            server_hint = str(raw_creds.get("server") or "").replace('"', "").strip()
            login_hint = str(raw_creds.get("login") or "").replace('"', "").strip()
        except Exception:
            pass
    ingest_url = _resolve_ingest_url(request)
    code = generate_mt5_python_agent(
        ingest_url=ingest_url,
        bridge_key=bridge_key.strip() or "PASTE_YOUR_BRIDGE_KEY_HERE",
        server_hint=server_hint,
        login_hint=login_hint,
    )
    return PlainTextResponse(
        content=code,
        headers={
            "Content-Disposition": 'attachment; filename="edgeledger_mt5_agent.py"',
            "Cache-Control": "no-store, private",
        },
    )


@router.post("/connections/{conn_id}/mt5-agent", response_class=PlainTextResponse)
def download_mt5_agent_post(
    conn_id: str,
    payload: BridgeDownloadRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Preferred secure download: passes Bridge Key in JSON POST body instead of URL logs."""
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    return _render_agent_for_conn(conn, request, payload.bridge_key)


@router.get("/connections/{conn_id}/mt5-agent.py", response_class=PlainTextResponse)
def download_mt5_agent(
    conn_id: str,
    request: Request,
    bridge_key: str = Query(default="PASTE_YOUR_BRIDGE_KEY_HERE"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if bridge_key.strip().startswith("el_br_"):
        raise HTTPException(
            status_code=400,
            detail="For security, do not pass live Bridge Keys in URL query strings. Use POST /mt5-agent with JSON body or set EDGELEDGER_BRIDGE_KEY.",
        )
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    return _render_agent_for_conn(conn, request, bridge_key)


@router.post("/connections/{conn_id}/mt-ea", response_class=PlainTextResponse)
def get_mql_ea_post(
    conn_id: str,
    payload: BridgeDownloadRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    plat = "mt4" if conn.broker_code == "mt4" else "mt5"
    ingest_url = _resolve_ingest_url(request)
    code = generate_mql_ea_snippet(ingest_url=ingest_url, bridge_key=payload.bridge_key.strip() or "PASTE_YOUR_BRIDGE_KEY_HERE", platform=plat)
    return PlainTextResponse(content=code, headers={"Cache-Control": "no-store, private"})


@router.get("/connections/{conn_id}/mt-ea", response_class=PlainTextResponse)
def get_mql_ea(
    conn_id: str,
    request: Request,
    bridge_key: str = Query(default="PASTE_YOUR_BRIDGE_KEY_HERE"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if bridge_key.strip().startswith("el_br_"):
        raise HTTPException(
            status_code=400,
            detail="For security, do not pass live Bridge Keys in URL query strings. Use POST /mt-ea with JSON body.",
        )
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    plat = "mt4" if conn.broker_code == "mt4" else "mt5"
    ingest_url = _resolve_ingest_url(request)
    code = generate_mql_ea_snippet(ingest_url=ingest_url, bridge_key=bridge_key.strip() or "PASTE_YOUR_BRIDGE_KEY_HERE", platform=plat)
    return PlainTextResponse(content=code, headers={"Cache-Control": "no-store, private"})


@router.post("/heartbeat")
def bridge_heartbeat(
    payload: BridgeHeartbeatPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    """Receive read-only heartbeat + live account snapshot with strict MT5 account identity validation."""
    response.headers["Cache-Control"] = "no-store, private"
    conn = _find_connection_by_bridge_key(db, x_bridge_key)
    id_ok, id_status, id_err = _validate_mt5_account_identity(conn, payload.account_metrics, require_identity=True)
    if not id_ok:
        conn.last_error = id_err
        db.commit()
        raise HTTPException(status_code=id_status, detail=id_err)

    now = datetime.now(timezone.utc)
    _merge_runtime_telemetry(
        conn,
        last_heartbeat_at=now.isoformat(),
        agent_version=payload.agent_version,
        account_metrics=payload.account_metrics,
        open_positions=payload.open_positions,
    )
    conn.status = "verified"
    conn.last_error = ""
    db.commit()
    s = conn.settings_json or {}
    return {
        "ok": True,
        "status": "verified",
        "status_label": STATUS_LABELS["verified"],
        "bridge_alive": True,
        "identity_verified": bool(payload.account_metrics and payload.account_metrics.get("login") and payload.account_metrics.get("server")),
        "last_heartbeat_at": now.isoformat(),
        "sync_cursor_at": s.get("sync_cursor_at") or s.get("last_committed_deal_at"),
        "last_committed_deal_at": s.get("last_committed_deal_at"),
        "last_committed_deal_id": s.get("last_committed_deal_id"),
        "oldest_open_position_at": s.get("oldest_open_position_at"),
        "imported_trade_count": _count_imported_trades(db, conn),
    }


@router.post("/ingest")
def ingest_from_bridge(
    payload: BridgeIngestPayload,
    response: Response,
    x_bridge_key: Optional[str] = Header(default=None, alias="X-Bridge-Key"),
    db: Session = Depends(get_db),
):
    """Real-time webhook ingest supporting canonical raw `deals` (preferred) & legacy `trades`."""
    response.headers["Cache-Control"] = "no-store, private"
    conn = _find_connection_by_bridge_key(db, x_bridge_key)
    id_ok, id_status, id_err = _validate_mt5_account_identity(conn, payload.account_metrics, require_identity=True)
    if not id_ok:
        conn.last_error = id_err
        db.add(BrokerSyncLog(
            user_id=conn.user_id, connection_id=conn.id, broker_code=conn.broker_code,
            status="failed", symbol="IDENTITY_MISMATCH" if id_status == 409 else "IDENTITY_MISSING",
            sync_mode=payload.source[:32],
            fetched_count=len(payload.deals or payload.trades), imported_count=0,
            skipped_duplicates=0, error_message=id_err,
            started_at=datetime.now(timezone.utc), completed_at=datetime.now(timezone.utc),
        ))
        db.commit()
        raise HTTPException(status_code=id_status, detail=id_err)

    started = datetime.now(timezone.utc)
    if payload.deals is not None:
        canon = ingest_canonical_broker_deals(db, conn, payload.deals)
        fetched_count = canon["deals_received"]
        imported = canon["trades_created"] + canon["trades_updated"] + canon["cash_flows_imported"]
        skipped = canon["deals_skipped"]
        warn_msg = canon["warning"]
        extra_canon = {
            "canonical": True,
            "deals_inserted": canon["deals_inserted"],
            "deals_skipped": canon["deals_skipped"],
            "cash_flows_imported": canon["cash_flows_imported"],
            "trades_created": canon["trades_created"],
            "trades_updated": canon["trades_updated"],
            "oldest_open_position_at": canon["oldest_open_position_at"],
            "last_committed_deal_at": canon["last_committed_deal_at"],
            "last_committed_deal_id": canon["last_committed_deal_id"],
            "orphan_exit_positions": canon["orphan_exit_positions"],
        }
    else:
        imported, skipped, warn_msg = _persist_normalized_trades(db, conn, payload.trades)
        fetched_count = len(payload.trades)
        extra_canon = {"canonical": False}

    completed = datetime.now(timezone.utc)
    merged = dict(conn.settings_json or {})
    merged["last_heartbeat_at"] = completed.isoformat()

    # Phase 13: NEVER advance sync_cursor_at to wall-clock time!
    # Advance strictly to the highest committed broker deal timestamp & ticket ID.
    if payload.deals is not None and extra_canon.get("last_committed_deal_at"):
        merged["sync_cursor_at"] = extra_canon["last_committed_deal_at"]
        merged["last_committed_deal_at"] = extra_canon["last_committed_deal_at"]
        merged["last_committed_deal_id"] = extra_canon["last_committed_deal_id"]
    if extra_canon.get("oldest_open_position_at") is not None:
        merged["oldest_open_position_at"] = extra_canon["oldest_open_position_at"]
    elif payload.deals is not None:
        merged.pop("oldest_open_position_at", None)
    if payload.agent_version is not None:
        merged["agent_version"] = str(payload.agent_version)[:32]
    if payload.account_metrics is not None:
        merged["account_metrics"] = payload.account_metrics
    if payload.open_positions is not None:
        merged["open_positions"] = payload.open_positions[:100]

    sync_failed = bool(payload.had_batch_failures)
    if sync_failed or not payload.is_final_batch:
        merged["pending_sync_run"] = {
            "sync_run_id": payload.sync_run_id,
            "batch_index": payload.batch_index,
            "batch_total": payload.batch_total,
            "had_batch_failures": sync_failed,
            "updated_at": completed.isoformat(),
        }
    elif not warn_msg:
        merged.pop("pending_sync_run", None)
    conn.settings_json = merged

    if sync_failed:
        fail_msg = warn_msg or "One or more import batches failed during synchronization; sync cursor retained at last committed broker deal."
        conn.status = "verified"
        conn.last_error = fail_msg
        log_status = "partial"
        final_msg = fail_msg
        ok_flag = False
    elif warn_msg:
        conn.status = "verified"
        conn.last_error = warn_msg
        log_status = "partial"
        final_msg = warn_msg
        ok_flag = False
    else:
        if payload.is_final_batch:
            conn.last_sync_at = completed
        conn.status = "verified"
        conn.last_error = ""
        log_status = "completed" if payload.is_final_batch else "in_progress"
        final_msg = f"Ingested {imported} record(s) in real time ({skipped} duplicates skipped)."
        ok_flag = True

    db.add(BrokerSyncLog(
        user_id=conn.user_id,
        connection_id=conn.id,
        broker_code=conn.broker_code,
        status=log_status,
        symbol="BRIDGE",
        sync_mode=payload.source[:32],
        fetched_count=fetched_count,
        imported_count=imported,
        skipped_duplicates=skipped,
        error_message=final_msg if not ok_flag else "",
        started_at=started,
        completed_at=completed,
    ))
    db.commit()
    return {
        "ok": ok_flag,
        "status": conn.status,
        "status_label": STATUS_LABELS.get(conn.status, conn.status),
        "log_status": log_status,
        "bridge_alive": True,
        "last_heartbeat_at": completed.isoformat(),
        "sync_cursor_at": merged.get("sync_cursor_at"),
        "last_committed_deal_at": merged.get("last_committed_deal_at"),
        "last_committed_deal_id": merged.get("last_committed_deal_id"),
        "fetched_count": fetched_count,
        "imported_count": imported,
        "skipped_duplicates": skipped,
        "imported_trade_count": _count_imported_trades(db, conn),
        **extra_canon,
        "message": final_msg,
    }


@router.get("/connections/{conn_id}/reconcile")
def reconcile_broker_connection(
    conn_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return audit-grade broker deal, cash-flow, P&L, and balance reconciliation report."""
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    return build_broker_reconciliation_report(db, conn)


@router.post("/connections/{conn_id}/import-statement")
async def import_mt_statement(
    conn_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Direct 1-click upload for MT4/MT5 Detailed HTML Statement exports."""
    _forbid_sandbox_demo(user)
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
    _forbid_sandbox_demo(user)
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    adapter = get_broker_adapter(conn.broker_code)
    creds = json.loads(decrypt_secret(conn.encrypted_credentials) or "{}") if conn.encrypted_credentials else {}
    runtime_creds = dict(creds)
    runtime_creds["_tenant_id"] = conn.user_id
    res = adapter.test_connection(runtime_creds)
    if res.get("provisioned_account_id") and not creds.get("metaapi_account_id"):
        creds["metaapi_account_id"] = res["provisioned_account_id"]
        if res.get("provisioned_region"):
            creds["metaapi_region"] = res["provisioned_region"]
        conn.encrypted_credentials = encrypt_secret(json.dumps(creds))
    _merge_runtime_telemetry(
        conn,
        account_metrics=res.get("account_metrics"),
        open_positions=res.get("open_positions"),
        metaapi_state=res.get("metaapi_state"),
        connection_status=res.get("connection_status"),
    )
    conn.status = res["status"]
    conn.last_error = "" if res["ok"] else res["message"]
    db.commit()
    res["status_label"] = STATUS_LABELS.get(conn.status, conn.status)
    return res


@router.get("/connections/{conn_id}/realtime")
def get_connection_realtime(conn_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return live read-only broker status, heartbeat, account metrics, and open positions."""
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Broker connection not found.")
    data = _serialize_connection(conn, db=db)
    data["read_only"] = True
    data["heartbeat_ttl_seconds"] = HEARTBEAT_TTL_SECONDS
    return data


@router.post("/connections/{conn_id}/sync")
def sync_connection(
    conn_id: str,
    symbol: Optional[str] = Query(default=None),
    async_job: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _forbid_sandbox_demo(user)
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
    _forbid_sandbox_demo(user)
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
