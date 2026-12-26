"""CSV/Excel Trade Import API: preview, auto-detect mapping, execute import, history."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.helpers import invalidate_user_cache, recalculate_account_balance
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.models.entities import ImportJob, Trade, TradeExecution, TradingAccount, User
from app.services.csv_importer import (
    CANONICAL_FIELDS,
    auto_detect_mapping,
    parse_and_validate_rows,
    read_tabular_file,
)

router = APIRouter(prefix="/imports", tags=["Trade Import"])


@router.get("/fields")
def get_canonical_fields():
    return CANONICAL_FIELDS


@router.post("/preview")
async def preview_import(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        df = read_tabular_file(content, file.filename or "trades.csv")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse file: {exc}")

    columns = list(df.columns)
    detected = auto_detect_mapping(columns)
    preview_rows = df.head(10).fillna("").astype(str).to_dict(orient="records")
    return {
        "filename": file.filename,
        "total_rows": len(df),
        "columns": columns,
        "detected_mapping": detected,
        "canonical_fields": CANONICAL_FIELDS,
        "preview_rows": preview_rows,
    }


@router.post("/execute")
async def execute_import(
    file: UploadFile = File(...),
    account_id: str = Form(...),
    column_mapping: str = Form(...),
    source_timezone: str = Form("UTC"),
    default_asset_class: str = Form("stocks"),
    skip_duplicates: bool = Form(True),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acct = db.query(TradingAccount).filter(
        TradingAccount.id == account_id, TradingAccount.user_id == user.id
    ).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Target trading account not found.")

    try:
        mapping = json.loads(column_mapping)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid column_mapping JSON.")

    required = {"symbol", "direction", "entry_time", "entry_price", "quantity"}
    missing = [f for f in required if not mapping.get(f)]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing required column mappings: {', '.join(missing)}")

    content = await file.read()
    try:
        df = read_tabular_file(content, file.filename or "trades.csv")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to read file: {exc}")

    job = ImportJob(
        user_id=user.id,
        account_id=acct.id,
        source="xlsx" if (file.filename or "").lower().endswith((".xlsx", ".xls")) else "csv",
        filename=file.filename or "upload.csv",
        status="processing",
        total_rows=len(df),
        column_mapping_json=mapping,
        timezone_used=source_timezone,
    )
    db.add(job)
    db.flush()

    valid_rows, errors = parse_and_validate_rows(
        df, mapping, account_id=acct.id, source_tz=source_timezone, default_asset_class=default_asset_class
    )

    existing_hashes = {
        h[0] for h in db.query(Trade.dedup_hash).filter(Trade.account_id == acct.id, Trade.dedup_hash.isnot(None)).all()
    }
    imported_trades = 0
    imported_execs = 0
    skipped = 0

    for row in valid_rows:
        dh = row["dedup_hash"]
        if skip_duplicates and dh in existing_hashes:
            skipped += 1
            continue
        existing_hashes.add(dh)

        t = Trade(
            user_id=user.id,
            account_id=acct.id,
            import_job_id=job.id,
            symbol=row["symbol"],
            exchange=row["exchange"],
            asset_class=row["asset_class"],
            direction=row["direction"],
            status=row["status"],
            entry_time=row["entry_time"],
            exit_time=row["exit_time"],
            entry_price=row["entry_price"],
            exit_price=row["exit_price"],
            quantity=row["quantity"],
            open_quantity=row["open_quantity"],
            contract_multiplier=row["contract_multiplier"],
            stop_loss=row["stop_loss"],
            profit_target=row["profit_target"],
            commissions=row["commissions"],
            fees=row["fees"],
            swap_charges=row["swap_charges"],
            gross_pnl=row["gross_pnl"],
            net_pnl=row["net_pnl"],
            roi_percent=row["roi_percent"],
            initial_risk=row["initial_risk"],
            planned_rr=row["planned_rr"],
            r_multiple=row["r_multiple"],
            holding_duration_seconds=row["holding_duration_seconds"],
            trading_session=row["trading_session"],
            notes=row["notes"],
            external_id=row["external_id"],
            dedup_hash=dh,
            is_synthetic_demo=acct.is_synthetic_demo,
        )
        db.add(t)
        db.flush()
        imported_trades += 1

        db.add(TradeExecution(
            user_id=user.id,
            trade_id=t.id,
            side="buy" if row["direction"] == "long" else "sell",
            execution_role="entry",
            executed_at=row["entry_time"],
            price=row["entry_price"],
            quantity=row["quantity"],
            commission=row["commissions"] / (2 if row["exit_price"] is not None else 1),
            fee=row["fees"] / (2 if row["exit_price"] is not None else 1),
            swap=row["swap_charges"],
        ))
        imported_execs += 1
        if row["exit_price"] is not None:
            db.add(TradeExecution(
                user_id=user.id,
                trade_id=t.id,
                side="sell" if row["direction"] == "long" else "buy",
                execution_role="exit",
                executed_at=row["exit_time"] or row["entry_time"],
                price=row["exit_price"],
                quantity=row["quantity"],
                commission=row["commissions"] / 2,
                fee=row["fees"] / 2,
            ))
            imported_execs += 1

    job.imported_trades = imported_trades
    job.imported_executions = imported_execs
    job.skipped_duplicates = skipped
    job.error_count = len(errors)
    job.errors_json = errors[:100]
    job.status = "completed" if not errors else ("partial" if imported_trades > 0 else "failed")
    job.completed_at = datetime.now(timezone.utc)

    recalculate_account_balance(db, acct.id, user.id)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "import.execute", "import_job", job.id, {"imported": imported_trades, "errors": len(errors)})
    db.commit()

    return {
        "job_id": job.id,
        "status": job.status,
        "total_rows": job.total_rows,
        "imported_trades": job.imported_trades,
        "imported_executions": job.imported_executions,
        "skipped_duplicates": job.skipped_duplicates,
        "error_count": job.error_count,
        "errors": job.errors_json,
    }


@router.get("/history")
def list_import_jobs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    jobs = (
        db.query(ImportJob)
        .filter(ImportJob.user_id == user.id)
        .order_by(ImportJob.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": j.id,
            "account_id": j.account_id,
            "source": j.source,
            "filename": j.filename,
            "status": j.status,
            "total_rows": j.total_rows,
            "imported_trades": j.imported_trades,
            "skipped_duplicates": j.skipped_duplicates,
            "error_count": j.error_count,
            "errors": j.errors_json,
            "timezone_used": j.timezone_used,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "completed_at": j.completed_at.isoformat() if j.completed_at else None,
        }
        for j in jobs
    ]
