"""Persistent Background Job Queue with Redis Acceleration & Retry/Backoff (Phase 9).

Works reliably across both:
- Redis-backed deployments (`REDIS_URL` set): pushes job IDs to a Redis queue for worker pickup.
- Serverless / local environments (no Redis): persists all jobs in PostgreSQL/SQLite so nothing
  is ever lost, and executes via `/api/v1/jobs/{id}/run` or `/api/v1/jobs/process-next` (cron).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.api.v1.helpers import invalidate_user_cache, recalculate_account_balance
from app.core.cache import cache
from app.core.config import get_settings
from app.models.entities import (
    BackgroundJob,
    BrokerConnection,
    JournalEntry,
    Strategy,
    Trade,
    TradeRuleResult,
    TradingAccount,
)

settings = get_settings()
QUEUE_KEY = "edgeledger:jobs:default"

JobHandler = Callable[[Session, BackgroundJob], dict[str, Any]]
_HANDLERS: dict[str, JobHandler] = {}


def register_job_handler(job_type: str):
    def _wrap(fn: JobHandler) -> JobHandler:
        _HANDLERS[job_type] = fn
        return fn
    return _wrap


def enqueue_job(
    db: Session,
    user_id: str,
    job_type: str,
    payload: dict[str, Any] | None = None,
    max_attempts: int | None = None,
) -> BackgroundJob:
    if job_type not in _HANDLERS:
        raise ValueError(f"Unsupported background job type: {job_type}")
    job = BackgroundJob(
        user_id=user_id,
        job_type=job_type,
        payload_json=payload or {},
        status="queued",
        attempts=0,
        max_attempts=max_attempts or settings.JOB_MAX_RETRIES,
        next_run_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    cache.push_job(QUEUE_KEY, job.id)
    return job


def claim_job(db: Session, job_id: str) -> Optional[BackgroundJob]:
    """Atomically claim a queued/retrying job so concurrent workers never double-execute."""
    now = datetime.now(timezone.utc)
    updated = (
        db.query(BackgroundJob)
        .filter(
            BackgroundJob.id == job_id,
            BackgroundJob.status.in_(["queued", "retrying"]),
        )
        .update(
            {
                BackgroundJob.status: "running",
                BackgroundJob.started_at: now,
                BackgroundJob.attempts: BackgroundJob.attempts + 1,
                BackgroundJob.error_message: "",
            },
            synchronize_session=False,
        )
    )
    db.commit()
    if updated != 1:
        return None
    return db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()


def execute_job(db: Session, job_id: str) -> BackgroundJob:
    job = claim_job(db, job_id)
    if not job:
        existing = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
        if not existing:
            raise ValueError(f"Job {job_id} not found.")
        return existing  # already running or terminal — skip duplicate execution

    handler = _HANDLERS.get(job.job_type)
    if not handler:
        job.status = "failed"
        job.error_message = f"No handler registered for job type '{job.job_type}'."
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return job

    try:
        result = handler(db, job)
        job.status = "succeeded"
        job.result_json = result or {}
        job.completed_at = datetime.now(timezone.utc)
        job.next_run_at = None
    except Exception as exc:
        err_msg = str(exc)[:1000]
        job.error_message = err_msg
        if job.attempts < job.max_attempts:
            backoff_seconds = min(3600, 15 * (2 ** (job.attempts - 1)))
            job.status = "retrying"
            job.next_run_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)
            cache.push_job(QUEUE_KEY, job.id)
        else:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
            job.next_run_at = None
    db.commit()
    db.refresh(job)
    return job


def process_next_jobs(db: Session, limit: int = 5) -> list[BackgroundJob]:
    processed: list[BackgroundJob] = []
    seen: set[str] = set()
    for _ in range(limit):
        job_id = cache.pop_job(QUEUE_KEY)
        if not job_id:
            now = datetime.now(timezone.utc)
            cand = (
                db.query(BackgroundJob)
                .filter(
                    BackgroundJob.status.in_(["queued", "retrying"]),
                    (BackgroundJob.next_run_at.is_(None)) | (BackgroundJob.next_run_at <= now),
                )
                .order_by(BackgroundJob.created_at.asc())
                .first()
            )
            if not cand:
                break
            job_id = cand.id
        if job_id in seen:
            break
        seen.add(job_id)
        processed.append(execute_job(db, job_id))
    return processed


# ---------------------------------------------------------------------------
# Registered Real Job Handlers
# ---------------------------------------------------------------------------
@register_job_handler("scheduled_report")
def _handle_scheduled_report(db: Session, job: BackgroundJob) -> dict[str, Any]:
    from app.services.ai_service import build_verified_analytics_snapshot, generate_report_markdown

    period = str(job.payload_json.get("period") or "weekly")
    account_id = job.payload_json.get("account_id")
    tq = db.query(Trade).filter(Trade.user_id == job.user_id)
    aq = db.query(TradingAccount).filter(TradingAccount.user_id == job.user_id)
    if account_id:
        tq = tq.filter(Trade.account_id == account_id)
        aq = aq.filter(TradingAccount.id == account_id)
    trades = tq.all()
    init_bal = float(sum(a.initial_balance for a in aq.all()))
    strategies = {s.id: s.name for s in db.query(Strategy).filter(Strategy.user_id == job.user_id).all()}
    trade_ids = [t.id for t in trades]
    rule_results = (
        [{"followed": r.followed, "rule_id": r.rule_id} for r in db.query(TradeRuleResult).filter(TradeRuleResult.trade_id.in_(trade_ids)).all()]
        if trade_ids else []
    )
    trade_dicts = [
        {
            "id": t.id, "symbol": t.symbol, "direction": t.direction, "status": t.status,
            "entry_time": t.entry_time, "exit_time": t.exit_time,
            "gross_pnl": float(t.gross_pnl), "net_pnl": float(t.net_pnl),
            "commissions": float(t.commissions), "fees": float(t.fees),
            "swap_charges": float(t.swap_charges),
            "r_multiple": float(t.r_multiple) if t.r_multiple is not None else None,
            "planned_rr": float(t.planned_rr) if t.planned_rr is not None else None,
            "holding_duration_seconds": t.holding_duration_seconds,
            "strategy_id": t.strategy_id, "trading_session": t.trading_session,
            "asset_class": t.asset_class, "emotional_state": t.emotional_state,
            "emotions": t.emotions or [], "mistakes": t.mistakes or [],
        }
        for t in trades
    ]
    snap = build_verified_analytics_snapshot(trade_dicts, strategies, rule_results, initial_balance=init_bal)
    report_md = generate_report_markdown(period=period, snapshot=snap)
    entry = JournalEntry(
        user_id=job.user_id,
        account_id=account_id,
        entry_type="weekly" if period == "weekly" else ("monthly" if period == "monthly" else "daily"),
        entry_date=datetime.now(timezone.utc).date(),
        title=f"Automated {period.title()} Review ({datetime.now(timezone.utc).strftime('%Y-%m-%d')})",
        content=report_md,
        tags_json=["automated_review", period],
    )
    db.add(entry)
    db.flush()
    return {"journal_entry_id": entry.id, "period": period, "closed_trades": snap["closed_trades"], "net_pnl": snap["net_pnl"]}


@register_job_handler("broker_sync")
def _handle_broker_sync(db: Session, job: BackgroundJob) -> dict[str, Any]:
    from app.api.v1.brokers import run_broker_sync_for_connection

    conn_id = job.payload_json.get("connection_id")
    if not conn_id:
        raise ValueError("Missing connection_id in broker_sync payload.")
    conn = db.query(BrokerConnection).filter(BrokerConnection.id == conn_id, BrokerConnection.user_id == job.user_id).first()
    if not conn:
        raise ValueError("Broker connection not found.")
    symbol = job.payload_json.get("symbol")
    res = run_broker_sync_for_connection(db, conn, symbol=symbol)
    if not res.get("ok") and res.get("sync_mode") == "live_error":
        raise RuntimeError(res.get("message") or "Broker API sync error")
    return res


@register_job_handler("market_data_fetch")
def _handle_market_data_fetch(db: Session, job: BackgroundJob) -> dict[str, Any]:
    from app.services.market_data import fetch_and_cache_candles

    symbol = str(job.payload_json.get("symbol") or "").strip()
    timeframe = str(job.payload_json.get("timeframe") or "1h")
    asset_class = str(job.payload_json.get("asset_class") or "crypto")
    provider = job.payload_json.get("provider")
    limit = int(job.payload_json.get("limit") or 200)
    if not symbol:
        raise ValueError("Missing symbol in market_data_fetch payload.")
    res = fetch_and_cache_candles(
        db=db,
        user_id=job.user_id,
        symbol=symbol,
        timeframe=timeframe,
        asset_class=asset_class,
        preferred_provider=provider,
        limit=limit,
    )
    return {
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "provider_used": res["provider_used"],
        "candles_fetched": len(res["candles"]),
        "inserted_db": res["inserted_db"],
        "is_synthetic": res["is_synthetic"],
        "fallback_used": res["fallback_used"],
    }


@register_job_handler("import_reconcile")
def _handle_import_reconcile(db: Session, job: BackgroundJob) -> dict[str, Any]:
    account_id = job.payload_json.get("account_id")
    if account_id:
        acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == job.user_id).first()
        if not acct:
            raise ValueError("Account not found.")
        recalculate_account_balance(db, acct.id, job.user_id)
        invalidate_user_cache(job.user_id)
        return {"reconciled_accounts": 1, "account_id": acct.id, "balance": float(acct.current_balance)}
    accts = db.query(TradingAccount).filter(TradingAccount.user_id == job.user_id).all()
    for a in accts:
        recalculate_account_balance(db, a.id, job.user_id)
    invalidate_user_cache(job.user_id)
    return {"reconciled_accounts": len(accts)}
