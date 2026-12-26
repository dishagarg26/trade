"""Background Jobs, Redis Cache Health & Storage Readiness API (Phase 9)."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import BackgroundJob, User
from app.services.job_queue import enqueue_job, execute_job, process_next_jobs
from app.services.storage_service import storage_status
from app.services.stripe_service import billing_status

router = APIRouter(tags=["Jobs & Infrastructure"])
settings = get_settings()


class EnqueueJobRequest(BaseModel):
    job_type: str = Field(pattern="^(broker_sync|market_data_fetch|scheduled_report|import_reconcile)$")
    payload: dict[str, Any] = {}
    run_immediately: bool = False


def _serialize_job(j: BackgroundJob) -> dict[str, Any]:
    return {
        "id": j.id,
        "job_type": j.job_type,
        "payload": j.payload_json,
        "status": j.status,
        "attempts": j.attempts,
        "max_attempts": j.max_attempts,
        "result": j.result_json,
        "error_message": j.error_message,
        "next_run_at": j.next_run_at.isoformat() if j.next_run_at else None,
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        "created_at": j.created_at.isoformat() if j.created_at else None,
    }


@router.get("/jobs")
def list_jobs(
    status_filter: Optional[str] = None,
    limit: int = 50,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(BackgroundJob).filter(BackgroundJob.user_id == user.id)
    if status_filter:
        q = q.filter(BackgroundJob.status == status_filter)
    rows = q.order_by(BackgroundJob.created_at.desc()).limit(min(max(1, limit), 200)).all()
    all_user = db.query(BackgroundJob.status).filter(BackgroundJob.user_id == user.id).all()
    counts: dict[str, int] = {"queued": 0, "running": 0, "retrying": 0, "succeeded": 0, "failed": 0}
    for (st,) in all_user:
        counts[st] = counts.get(st, 0) + 1
    return {"counts": counts, "items": [_serialize_job(j) for j in rows]}


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
def create_job(
    payload: EnqueueJobRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        job = enqueue_job(db, user.id, payload.job_type, payload.payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if payload.run_immediately:
        job = execute_job(db, job.id)
    return _serialize_job(job)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id, BackgroundJob.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return _serialize_job(job)


@router.post("/jobs/{job_id}/run")
def run_or_retry_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id, BackgroundJob.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.status == "failed":
        job.status = "queued"
        job.max_attempts = max(job.max_attempts, job.attempts + 1)
        db.commit()
    job = execute_job(db, job.id)
    return _serialize_job(job)


@router.post("/jobs/process-next")
def trigger_worker_tick(
    limit: int = 5,
    x_cron_secret: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Cron-safe worker endpoint. Requires CRON_SECRET header."""
    if not settings.CRON_SECRET or x_cron_secret != settings.CRON_SECRET:
        raise HTTPException(status_code=403, detail="Valid X-Cron-Secret header required for worker trigger.")
    processed = process_next_jobs(db, limit=min(max(1, limit), 20))
    return {"processed": len(processed), "items": [_serialize_job(j) for j in processed]}


@router.get("/storage/status")
def get_storage_status(user: User = Depends(get_current_user)):
    return storage_status()


@router.get("/system/integrations")
def get_integrations_status(user: User = Depends(get_current_user)):
    llm_ok = settings.LLM_PROVIDER.lower() not in ("none", "", "disabled") and bool(settings.LLM_API_KEY)
    return {
        "storage": storage_status(),
        "cache": cache.status(),
        "billing": billing_status(),
        "llm": {
            "configured": llm_ok,
            "provider": settings.LLM_PROVIDER if llm_ok else "statistical_engine",
            "model": settings.LLM_MODEL if llm_ok else "EdgeLedger Verified Analytics Engine",
            "supported_providers": ["openai", "anthropic", "gemini", "openai_compatible"],
        },
        "market_data": {
            "binance_public": True,
            "alpha_vantage": bool(settings.ALPHA_VANTAGE_API_KEY),
            "polygon": bool(settings.POLYGON_API_KEY),
        },
    }
