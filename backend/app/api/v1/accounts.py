"""Trading accounts CRUD, cash flows (deposits/withdrawals), and account analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.helpers import (
    get_initial_balance_and_flows,
    invalidate_user_cache,
    recalculate_account_balance,
    trades_to_records,
)
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.core.entitlements import enforce_account_limit
from app.models.entities import AccountTransaction, Trade, TradingAccount, User
from app.services.math_engine import (
    compute_portfolio_metrics,
    reconcile_account_balance,
    safe_float,
    to_decimal,
)

router = APIRouter(prefix="/accounts", tags=["Trading Accounts"])


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    broker_name: str = "Manual"
    account_type: str = "live"  # live | demo | paper | funded | prop_eval
    account_number_masked: str = ""
    currency: str = "USD"
    initial_balance: float = 0.0
    profit_target: Optional[float] = None
    max_drawdown_limit: Optional[float] = None
    daily_loss_limit: Optional[float] = None
    color: str = "#4F6EF7"
    notes: str = ""


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    broker_name: Optional[str] = None
    account_type: Optional[str] = None
    account_number_masked: Optional[str] = None
    currency: Optional[str] = None
    initial_balance: Optional[float] = None
    profit_target: Optional[float] = None
    max_drawdown_limit: Optional[float] = None
    daily_loss_limit: Optional[float] = None
    is_archived: Optional[bool] = None
    color: Optional[str] = None
    notes: Optional[str] = None


class CashFlowCreate(BaseModel):
    tx_type: str = Field(pattern="^(deposit|withdrawal|adjustment|fee)$")
    amount: float
    currency: Optional[str] = None
    occurred_at: Optional[datetime] = None
    description: str = ""


def _serialize_account(a: TradingAccount, stats: Optional[dict] = None) -> dict:
    return {
        "id": a.id,
        "name": a.name,
        "broker_name": a.broker_name,
        "account_type": a.account_type,
        "account_number_masked": a.account_number_masked,
        "currency": a.currency,
        "initial_balance": safe_float(a.initial_balance, 2),
        "current_balance": safe_float(a.current_balance, 2),
        "profit_target": safe_float(a.profit_target, 2),
        "max_drawdown_limit": safe_float(a.max_drawdown_limit, 2),
        "daily_loss_limit": safe_float(a.daily_loss_limit, 2),
        "is_synthetic_demo": a.is_synthetic_demo,
        "is_archived": a.is_archived,
        "color": a.color,
        "notes": a.notes,
        "stats": stats,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }


@router.get("")
def list_accounts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accounts = (
        db.query(TradingAccount)
        .filter(TradingAccount.user_id == user.id)
        .order_by(TradingAccount.is_archived.asc(), TradingAccount.created_at.asc())
        .all()
    )
    out = []
    for a in accounts:
        trades = db.query(Trade).filter(Trade.account_id == a.id, Trade.user_id == user.id).all()
        init_bal, flows = get_initial_balance_and_flows(db, user.id, a.id)
        m = compute_portfolio_metrics(trades_to_records(trades), init_bal, flows)
        out.append(_serialize_account(a, {
            "total_trades": m["total_trades"],
            "net_pnl": m["net_pnl"],
            "win_rate": m["win_rate"],
            "profit_factor": m["profit_factor"],
            "max_drawdown": m["max_drawdown"],
        }))
    return out


@router.post("", status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_account_limit(db, user)
    acct = TradingAccount(
        user_id=user.id,
        name=payload.name.strip(),
        broker_name=payload.broker_name.strip(),
        account_type=payload.account_type,
        account_number_masked=payload.account_number_masked.strip(),
        currency=payload.currency.upper(),
        initial_balance=Decimal(str(payload.initial_balance)),
        current_balance=Decimal(str(payload.initial_balance)),
        profit_target=Decimal(str(payload.profit_target)) if payload.profit_target is not None else None,
        max_drawdown_limit=Decimal(str(payload.max_drawdown_limit)) if payload.max_drawdown_limit is not None else None,
        daily_loss_limit=Decimal(str(payload.daily_loss_limit)) if payload.daily_loss_limit is not None else None,
        color=payload.color,
        notes=payload.notes,
    )
    db.add(acct)
    db.flush()
    log_audit(db, user.id, "account.create", "trading_account", acct.id, {"name": acct.name})
    invalidate_user_cache(user.id)
    db.commit()
    db.refresh(acct)
    return _serialize_account(acct)


@router.get("/{account_id}")
def get_account(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    trades = db.query(Trade).filter(Trade.account_id == acct.id, Trade.user_id == user.id).all()
    init_bal, flows = get_initial_balance_and_flows(db, user.id, acct.id)
    m = compute_portfolio_metrics(trades_to_records(trades), init_bal, flows)
    return _serialize_account(acct, m)


@router.patch("/{account_id}")
def update_account(
    account_id: str,
    payload: AccountUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        if k in ("initial_balance", "profit_target", "max_drawdown_limit", "daily_loss_limit"):
            setattr(acct, k, Decimal(str(v)) if v is not None else None)
        elif k == "currency" and v:
            setattr(acct, k, v.upper())
        else:
            setattr(acct, k, v)
    recalculate_account_balance(db, acct.id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    db.refresh(acct)
    return _serialize_account(acct)


@router.delete("/{account_id}")
def delete_account(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    db.delete(acct)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "account.delete", "trading_account", account_id)
    db.commit()
    return {"ok": True}


@router.get("/{account_id}/reconcile")
def reconcile_account(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    trades = db.query(Trade).filter(Trade.account_id == acct.id, Trade.user_id == user.id).all()
    init_bal, flows = get_initial_balance_and_flows(db, user.id, acct.id)
    rec = reconcile_account_balance(
        initial_balance=init_bal,
        recorded_balance=to_decimal(acct.current_balance),
        trades=trades_to_records(trades),
        cash_flows=flows,
    )
    return {"account_id": acct.id, "account_name": acct.name, "currency": acct.currency, **rec}


@router.get("/{account_id}/transactions")
def list_transactions(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    txs = (
        db.query(AccountTransaction)
        .filter(AccountTransaction.account_id == account_id, AccountTransaction.user_id == user.id)
        .order_by(AccountTransaction.occurred_at.desc())
        .all()
    )
    return [
        {
            "id": tx.id,
            "tx_type": tx.tx_type,
            "amount": safe_float(tx.amount, 2),
            "currency": tx.currency,
            "occurred_at": tx.occurred_at.isoformat() if tx.occurred_at else None,
            "description": tx.description,
        }
        for tx in txs
    ]


@router.post("/{account_id}/transactions", status_code=status.HTTP_201_CREATED)
def add_transaction(
    account_id: str,
    payload: CashFlowCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    tx = AccountTransaction(
        user_id=user.id,
        account_id=account_id,
        tx_type=payload.tx_type,
        amount=to_decimal(payload.amount),
        currency=(payload.currency or acct.currency).upper(),
        occurred_at=payload.occurred_at or datetime.now(timezone.utc),
        description=payload.description,
    )
    db.add(tx)
    db.flush()
    recalculate_account_balance(db, account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    return {
        "id": tx.id,
        "tx_type": tx.tx_type,
        "amount": safe_float(tx.amount, 2),
        "currency": tx.currency,
        "occurred_at": tx.occurred_at.isoformat(),
        "description": tx.description,
        "new_balance": safe_float(acct.current_balance, 2),
    }


@router.delete("/{account_id}/transactions/{tx_id}")
def delete_transaction(
    account_id: str,
    tx_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tx = (
        db.query(AccountTransaction)
        .filter(AccountTransaction.id == tx_id, AccountTransaction.account_id == account_id, AccountTransaction.user_id == user.id)
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    db.delete(tx)
    db.flush()
    recalculate_account_balance(db, account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    return {"ok": True}


@router.get("/{account_id}/reconcile")
def reconcile_account(account_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(TradingAccount.id == account_id, TradingAccount.user_id == user.id).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")
    trades = db.query(Trade).filter(Trade.account_id == acct.id, Trade.user_id == user.id).all()
    init_bal, flows = get_initial_balance_and_flows(db, user.id, acct.id)
    rec = reconcile_account_balance(
        initial_balance=init_bal,
        recorded_balance=to_decimal(acct.current_balance),
        trades=trades_to_records(trades),
        cash_flows=flows,
    )
    return {"account_id": acct.id, "account_name": acct.name, "currency": acct.currency, **rec}
