"""Comprehensive Trade Management API: CRUD, executions, partial closes, merge/split,
bulk actions, CSV/Excel export, screenshots, rule checklist, and tag assignment."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import asc, desc
from sqlalchemy.orm import Session, joinedload

from app.api.v1.helpers import (
    build_filtered_trades_query,
    invalidate_user_cache,
    recalculate_account_balance,
    recompute_trade_from_db_executions,
    serialize_trade,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user, log_audit
from app.models.entities import (
    Strategy,
    StrategyRule,
    Tag,
    Trade,
    TradeAttachment,
    TradeExecution,
    TradeRuleResult,
    TradeTag,
    TradingAccount,
    User,
)
from app.services.ai_service import suggest_auto_tags
from app.services.math_engine import compute_single_trade_metrics, to_decimal

router = APIRouter(prefix="/trades", tags=["Trades"])
settings = get_settings()

ALLOWED_ATTACHMENT_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"}


class ExecutionCreate(BaseModel):
    side: str = Field(pattern="^(buy|sell)$")
    execution_role: str = Field(default="entry", pattern="^(entry|exit)$")
    executed_at: datetime
    price: float = Field(gt=0)
    quantity: float = Field(gt=0)
    commission: float = 0.0
    fee: float = 0.0
    swap: float = 0.0
    notes: str = ""


class TradeCreate(BaseModel):
    account_id: str
    strategy_id: Optional[str] = None
    symbol: str = Field(min_length=1, max_length=40)
    exchange: str = ""
    asset_class: str = "stocks"
    direction: str = Field(pattern="^(long|short)$")
    entry_time: datetime
    exit_time: Optional[datetime] = None
    entry_price: float = Field(gt=0)
    exit_price: Optional[float] = Field(default=None, gt=0)
    quantity: float = Field(gt=0)
    open_quantity: Optional[float] = None
    contract_multiplier: float = 1.0
    fx_rate_to_account: float = 1.0
    stop_loss: Optional[float] = None
    profit_target: Optional[float] = None
    commissions: float = 0.0
    fees: float = 0.0
    swap_charges: float = 0.0
    trading_session: str = "regular"
    emotional_state: str = ""
    emotions: list[str] = []
    mistakes: list[str] = []
    trade_rating: Optional[int] = Field(default=None, ge=1, le=5)
    review_status: str = "unreviewed"
    notes: str = ""
    tag_ids: list[str] = []
    auto_tag: bool = True


class TradeUpdate(BaseModel):
    account_id: Optional[str] = None
    strategy_id: Optional[str] = None
    symbol: Optional[str] = None
    exchange: Optional[str] = None
    asset_class: Optional[str] = None
    direction: Optional[str] = None
    entry_time: Optional[datetime] = None
    exit_time: Optional[datetime] = None
    entry_price: Optional[float] = None
    exit_price: Optional[float] = None
    quantity: Optional[float] = None
    open_quantity: Optional[float] = None
    contract_multiplier: Optional[float] = None
    fx_rate_to_account: Optional[float] = None
    stop_loss: Optional[float] = None
    profit_target: Optional[float] = None
    commissions: Optional[float] = None
    fees: Optional[float] = None
    swap_charges: Optional[float] = None
    mfe: Optional[float] = None
    mae: Optional[float] = None
    trading_session: Optional[str] = None
    emotional_state: Optional[str] = None
    emotions: Optional[list[str]] = None
    mistakes: Optional[list[str]] = None
    trade_rating: Optional[int] = None
    review_status: Optional[str] = None
    notes: Optional[str] = None
    tag_ids: Optional[list[str]] = None


class BulkActionRequest(BaseModel):
    trade_ids: list[str]
    action: str = Field(pattern="^(delete|mark_reviewed|assign_strategy|add_tag)$")
    strategy_id: Optional[str] = None
    tag_id: Optional[str] = None


class MergeTradesRequest(BaseModel):
    trade_ids: list[str] = Field(min_length=2)


class SplitTradeRequest(BaseModel):
    split_quantity: float = Field(gt=0)


class RuleResultInput(BaseModel):
    rule_id: str
    followed: bool
    notes: str = ""


class RuleChecklistSave(BaseModel):
    results: list[RuleResultInput]


@router.get("")
def list_trades(
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    sort_by: str = Query("entry_time"),
    sort_dir: str = Query("desc"),
    account_id: Optional[str] = None,
    asset_class: Optional[str] = None,
    symbol: Optional[str] = None,
    strategy_id: Optional[str] = None,
    direction: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    session: Optional[str] = None,
    tag_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
    include_demo: bool = True,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = build_filtered_trades_query(
        db,
        user.id,
        account_id=account_id,
        asset_class=asset_class,
        symbol=symbol,
        strategy_id=strategy_id,
        direction=direction,
        status=status_filter,
        session=session,
        tag_id=tag_id,
        date_from=date_from,
        date_to=date_to,
        search=search,
        include_demo=include_demo,
    )
    total = q.count()
    sort_col_map = {
        "entry_time": Trade.entry_time,
        "exit_time": Trade.exit_time,
        "symbol": Trade.symbol,
        "net_pnl": Trade.net_pnl,
        "gross_pnl": Trade.gross_pnl,
        "r_multiple": Trade.r_multiple,
        "quantity": Trade.quantity,
        "holding_duration_seconds": Trade.holding_duration_seconds,
        "trade_rating": Trade.trade_rating,
    }
    col = sort_col_map.get(sort_by, Trade.entry_time)
    q = q.options(joinedload(Trade.tag_links).joinedload(TradeTag.tag))
    q = q.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    rows = q.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "items": [serialize_trade(t) for t in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/export")
def export_trades(
    fmt: str = Query("csv", pattern="^(csv|xlsx)$"),
    account_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = build_filtered_trades_query(db, user.id, account_id=account_id, date_from=date_from, date_to=date_to)
    trades = q.order_by(Trade.entry_time.desc()).all()
    rows = [
        {
            "Trade ID": t.id,
            "Symbol": t.symbol,
            "Exchange": t.exchange,
            "Asset Class": t.asset_class,
            "Direction": t.direction,
            "Status": t.status,
            "Entry Time": t.entry_time.isoformat() if t.entry_time else "",
            "Exit Time": t.exit_time.isoformat() if t.exit_time else "",
            "Entry Price": float(t.entry_price),
            "Exit Price": float(t.exit_price) if t.exit_price is not None else "",
            "Quantity": float(t.quantity),
            "Multiplier": float(t.contract_multiplier),
            "Stop Loss": float(t.stop_loss) if t.stop_loss is not None else "",
            "Profit Target": float(t.profit_target) if t.profit_target is not None else "",
            "Commissions": float(t.commissions),
            "Fees": float(t.fees),
            "Swap": float(t.swap_charges),
            "Gross P&L": float(t.gross_pnl),
            "Net P&L": float(t.net_pnl),
            "ROI %": float(t.roi_percent) if t.roi_percent is not None else "",
            "R-Multiple": float(t.r_multiple) if t.r_multiple is not None else "",
            "Session": t.trading_session,
            "Emotional State": t.emotional_state,
            "Mistakes": ", ".join(t.mistakes or []),
            "Rating": t.trade_rating or "",
            "Notes": t.notes,
            "Synthetic Demo": t.is_synthetic_demo,
        }
        for t in trades
    ]
    df = pd.DataFrame(rows)
    if fmt == "xlsx":
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Trades")
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="edgeledger_trades.xlsx"'},
        )
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    return StreamingResponse(
        io.BytesIO(csv_bytes),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="edgeledger_trades.csv"'},
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_trade(payload: TradeCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    acct = db.query(TradingAccount).filter(
        TradingAccount.id == payload.account_id, TradingAccount.user_id == user.id
    ).first()
    if not acct:
        raise HTTPException(status_code=404, detail="Trading account not found.")

    if payload.strategy_id:
        strat = db.query(Strategy).filter(Strategy.id == payload.strategy_id, Strategy.user_id == user.id).first()
        if not strat:
            raise HTTPException(status_code=404, detail="Strategy not found.")

    entry_t = payload.entry_time if payload.entry_time.tzinfo else payload.entry_time.replace(tzinfo=timezone.utc)
    exit_t = (
        payload.exit_time if (payload.exit_time is None or payload.exit_time.tzinfo)
        else payload.exit_time.replace(tzinfo=timezone.utc)
    )
    m = compute_single_trade_metrics(
        direction=payload.direction,
        entry_price=to_decimal(payload.entry_price),
        exit_price=to_decimal(payload.exit_price) if payload.exit_price is not None else None,
        quantity=to_decimal(payload.quantity),
        contract_multiplier=to_decimal(payload.contract_multiplier, Decimal("1")),
        fx_rate=to_decimal(payload.fx_rate_to_account, Decimal("1")),
        stop_loss=to_decimal(payload.stop_loss) if payload.stop_loss is not None else None,
        profit_target=to_decimal(payload.profit_target) if payload.profit_target is not None else None,
        commissions=to_decimal(payload.commissions),
        fees=to_decimal(payload.fees),
        swap_charges=to_decimal(payload.swap_charges),
        entry_time=entry_t,
        exit_time=exit_t,
        open_quantity=to_decimal(payload.open_quantity) if payload.open_quantity is not None else None,
    )

    trade = Trade(
        user_id=user.id,
        account_id=acct.id,
        strategy_id=payload.strategy_id,
        symbol=payload.symbol.strip().upper(),
        exchange=payload.exchange.strip().upper(),
        asset_class=payload.asset_class,
        direction=payload.direction,
        status=str(m["status"]),
        review_status=payload.review_status,
        entry_time=entry_t,
        exit_time=exit_t if payload.exit_price is not None else None,
        entry_price=to_decimal(payload.entry_price),
        exit_price=to_decimal(payload.exit_price) if payload.exit_price is not None else None,
        quantity=to_decimal(payload.quantity),
        open_quantity=m["open_quantity"],  # type: ignore[arg-type]
        contract_multiplier=to_decimal(payload.contract_multiplier, Decimal("1")),
        fx_rate_to_account=to_decimal(payload.fx_rate_to_account, Decimal("1")),
        stop_loss=to_decimal(payload.stop_loss) if payload.stop_loss is not None else None,
        profit_target=to_decimal(payload.profit_target) if payload.profit_target is not None else None,
        initial_risk=m["initial_risk"],  # type: ignore[arg-type]
        commissions=to_decimal(payload.commissions),
        fees=to_decimal(payload.fees),
        swap_charges=to_decimal(payload.swap_charges),
        gross_pnl=m["gross_pnl"],  # type: ignore[arg-type]
        net_pnl=m["net_pnl"],  # type: ignore[arg-type]
        roi_percent=m["roi_percent"],  # type: ignore[arg-type]
        planned_rr=m["planned_rr"],  # type: ignore[arg-type]
        r_multiple=m["r_multiple"],  # type: ignore[arg-type]
        holding_duration_seconds=m["holding_duration_seconds"],  # type: ignore[arg-type]
        trading_session=payload.trading_session,
        emotional_state=payload.emotional_state,
        emotions=payload.emotions,
        mistakes=payload.mistakes,
        trade_rating=payload.trade_rating,
        notes=payload.notes,
        is_synthetic_demo=acct.is_synthetic_demo,
    )
    db.add(trade)
    db.flush()

    # Initial executions
    db.add(TradeExecution(
        user_id=user.id,
        trade_id=trade.id,
        side="buy" if payload.direction == "long" else "sell",
        execution_role="entry",
        executed_at=entry_t,
        price=to_decimal(payload.entry_price),
        quantity=to_decimal(payload.quantity),
        commission=to_decimal(payload.commissions) / (2 if payload.exit_price is not None else 1),
        fee=to_decimal(payload.fees) / (2 if payload.exit_price is not None else 1),
        swap=to_decimal(payload.swap_charges),
    ))
    if payload.exit_price is not None:
        closed_q = to_decimal(payload.quantity) - m["open_quantity"]  # type: ignore[operator]
        if closed_q > 0:
            db.add(TradeExecution(
                user_id=user.id,
                trade_id=trade.id,
                side="sell" if payload.direction == "long" else "buy",
                execution_role="exit",
                executed_at=exit_t or entry_t,
                price=to_decimal(payload.exit_price),
                quantity=closed_q,
                commission=to_decimal(payload.commissions) / 2,
                fee=to_decimal(payload.fees) / 2,
            ))

    # User-specified tags
    for tid in payload.tag_ids:
        tag = db.query(Tag).filter(Tag.id == tid, Tag.user_id == user.id).first()
        if tag:
            db.add(TradeTag(trade_id=trade.id, tag_id=tag.id, assigned_by="user"))

    # Rule-based automatic tagging
    if payload.auto_tag and trade.status == "closed":
        auto_names = suggest_auto_tags({
            "r_multiple": m["r_multiple"],
            "holding_duration_seconds": m["holding_duration_seconds"],
            "gross_pnl": m["gross_pnl"],
            "commissions": payload.commissions,
            "fees": payload.fees,
        })
        for name in auto_names:
            tag = db.query(Tag).filter(Tag.user_id == user.id, Tag.name == name).first()
            if not tag:
                tag = Tag(user_id=user.id, name=name, category="auto", color="#6366F1")
                db.add(tag)
                db.flush()
            exists = db.query(TradeTag).filter(TradeTag.trade_id == trade.id, TradeTag.tag_id == tag.id).first()
            if not exists:
                db.add(TradeTag(trade_id=trade.id, tag_id=tag.id, assigned_by="auto_rule"))

    recalculate_account_balance(db, acct.id, user.id)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "trade.create", "trade", trade.id, {"symbol": trade.symbol})
    db.commit()
    db.refresh(trade)
    return serialize_trade(trade, include_details=True)


@router.post("/bulk")
def bulk_action(payload: BulkActionRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    trades = db.query(Trade).filter(Trade.id.in_(payload.trade_ids), Trade.user_id == user.id).all()
    if not trades:
        raise HTTPException(status_code=404, detail="No matching trades found.")
    affected_accounts = {t.account_id for t in trades}
    if payload.action == "delete":
        for t in trades:
            db.delete(t)
    elif payload.action == "mark_reviewed":
        for t in trades:
            t.review_status = "reviewed"
    elif payload.action == "assign_strategy":
        for t in trades:
            t.strategy_id = payload.strategy_id
    elif payload.action == "add_tag" and payload.tag_id:
        tag = db.query(Tag).filter(Tag.id == payload.tag_id, Tag.user_id == user.id).first()
        if not tag:
            raise HTTPException(status_code=404, detail="Tag not found.")
        for t in trades:
            exists = db.query(TradeTag).filter(TradeTag.trade_id == t.id, TradeTag.tag_id == tag.id).first()
            if not exists:
                db.add(TradeTag(trade_id=t.id, tag_id=tag.id))
    db.flush()
    for aid in affected_accounts:
        recalculate_account_balance(db, aid, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    return {"ok": True, "affected": len(trades)}


@router.post("/merge")
def merge_trades(payload: MergeTradesRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    trades = db.query(Trade).filter(Trade.id.in_(payload.trade_ids), Trade.user_id == user.id).all()
    if len(trades) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 valid trades to merge.")
    symbols = {t.symbol for t in trades}
    accounts = {t.account_id for t in trades}
    if len(symbols) > 1 or len(accounts) > 1:
        raise HTTPException(status_code=400, detail="Merged trades must share the same symbol and account.")
    trades.sort(key=lambda t: t.entry_time)
    primary = trades[0]
    for other in trades[1:]:
        execs = db.query(TradeExecution).filter(TradeExecution.trade_id == other.id).all()
        for ex in execs:
            ex.trade_id = primary.id
        db.flush()
        if other.notes:
            primary.notes = f"{primary.notes}\n{other.notes}".strip()
        db.delete(other)
    db.flush()
    recompute_trade_from_db_executions(db, primary)
    recalculate_account_balance(db, primary.account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    db.refresh(primary)
    return serialize_trade(primary, include_details=True)


@router.get("/{trade_id}")
def get_trade(trade_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    trade = (
        db.query(Trade)
        .options(
            joinedload(Trade.executions),
            joinedload(Trade.attachments),
            joinedload(Trade.rule_results),
            joinedload(Trade.tag_links).joinedload(TradeTag.tag),
        )
        .filter(Trade.id == trade_id, Trade.user_id == user.id)
        .first()
    )
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    return serialize_trade(trade, include_details=True)


@router.patch("/{trade_id}")
def update_trade(
    trade_id: str,
    payload: TradeUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    data = payload.model_dump(exclude_unset=True)
    tag_ids = data.pop("tag_ids", None)
    recalc_fields = {
        "direction", "entry_price", "exit_price", "quantity", "open_quantity",
        "contract_multiplier", "fx_rate_to_account", "stop_loss", "profit_target",
        "commissions", "fees", "swap_charges", "entry_time", "exit_time",
    }
    need_recalc = bool(recalc_fields.intersection(data.keys()))
    for k, v in data.items():
        if k in ("entry_price", "exit_price", "quantity", "open_quantity", "contract_multiplier",
                 "fx_rate_to_account", "stop_loss", "profit_target", "commissions", "fees",
                 "swap_charges", "mfe", "mae"):
            setattr(trade, k, to_decimal(v) if v is not None else None)
        elif k in ("symbol", "exchange") and v is not None:
            setattr(trade, k, v.strip().upper())
        else:
            setattr(trade, k, v)

    if need_recalc:
        m = compute_single_trade_metrics(
            direction=trade.direction,
            entry_price=to_decimal(trade.entry_price),
            exit_price=to_decimal(trade.exit_price) if trade.exit_price is not None else None,
            quantity=to_decimal(trade.quantity),
            contract_multiplier=to_decimal(trade.contract_multiplier, Decimal("1")),
            fx_rate=to_decimal(trade.fx_rate_to_account, Decimal("1")),
            stop_loss=trade.stop_loss,
            profit_target=trade.profit_target,
            commissions=to_decimal(trade.commissions),
            fees=to_decimal(trade.fees),
            swap_charges=to_decimal(trade.swap_charges),
            entry_time=trade.entry_time,
            exit_time=trade.exit_time,
            open_quantity=trade.open_quantity if "open_quantity" in data else None,
        )
        trade.status = str(m["status"])
        trade.open_quantity = m["open_quantity"]  # type: ignore[assignment]
        trade.gross_pnl = m["gross_pnl"]  # type: ignore[assignment]
        trade.net_pnl = m["net_pnl"]  # type: ignore[assignment]
        trade.roi_percent = m["roi_percent"]  # type: ignore[assignment]
        trade.initial_risk = m["initial_risk"]  # type: ignore[assignment]
        trade.planned_rr = m["planned_rr"]  # type: ignore[assignment]
        trade.r_multiple = m["r_multiple"]  # type: ignore[assignment]
        trade.holding_duration_seconds = m["holding_duration_seconds"]  # type: ignore[assignment]

    if tag_ids is not None:
        db.query(TradeTag).filter(TradeTag.trade_id == trade.id).delete()
        for tid in tag_ids:
            tag = db.query(Tag).filter(Tag.id == tid, Tag.user_id == user.id).first()
            if tag:
                db.add(TradeTag(trade_id=trade.id, tag_id=tag.id))

    db.flush()
    recalculate_account_balance(db, trade.account_id, user.id)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "trade.update", "trade", trade.id)
    db.commit()
    db.refresh(trade)
    return serialize_trade(trade, include_details=True)


@router.delete("/{trade_id}")
def delete_trade(trade_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    account_id = trade.account_id
    db.delete(trade)
    db.flush()
    recalculate_account_balance(db, account_id, user.id)
    invalidate_user_cache(user.id)
    log_audit(db, user.id, "trade.delete", "trade", trade_id)
    db.commit()
    return {"ok": True}


@router.post("/{trade_id}/split", status_code=status.HTTP_201_CREATED)
def split_trade(
    trade_id: str,
    payload: SplitTradeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    sq = to_decimal(payload.split_quantity)
    orig_q = to_decimal(trade.quantity)
    if sq >= orig_q:
        raise HTTPException(status_code=400, detail="Split quantity must be less than total trade quantity.")
    ratio_new = sq / orig_q
    ratio_old = Decimal("1") - ratio_new

    new_trade = Trade(
        user_id=user.id,
        account_id=trade.account_id,
        strategy_id=trade.strategy_id,
        symbol=trade.symbol,
        exchange=trade.exchange,
        asset_class=trade.asset_class,
        direction=trade.direction,
        entry_time=trade.entry_time,
        exit_time=trade.exit_time,
        entry_price=trade.entry_price,
        exit_price=trade.exit_price,
        quantity=sq,
        contract_multiplier=trade.contract_multiplier,
        fx_rate_to_account=trade.fx_rate_to_account,
        stop_loss=trade.stop_loss,
        profit_target=trade.profit_target,
        commissions=to_decimal(trade.commissions) * ratio_new,
        fees=to_decimal(trade.fees) * ratio_new,
        swap_charges=to_decimal(trade.swap_charges) * ratio_new,
        trading_session=trade.trading_session,
        notes=f"Split from trade {trade.id[:8]}.",
        is_synthetic_demo=trade.is_synthetic_demo,
    )
    trade.quantity = orig_q - sq
    trade.commissions = to_decimal(trade.commissions) * ratio_old
    trade.fees = to_decimal(trade.fees) * ratio_old
    trade.swap_charges = to_decimal(trade.swap_charges) * ratio_old

    for t in (trade, new_trade):
        m = compute_single_trade_metrics(
            direction=t.direction,
            entry_price=to_decimal(t.entry_price),
            exit_price=to_decimal(t.exit_price) if t.exit_price is not None else None,
            quantity=to_decimal(t.quantity),
            contract_multiplier=to_decimal(t.contract_multiplier, Decimal("1")),
            stop_loss=t.stop_loss,
            profit_target=t.profit_target,
            commissions=to_decimal(t.commissions),
            fees=to_decimal(t.fees),
            swap_charges=to_decimal(t.swap_charges),
            entry_time=t.entry_time,
            exit_time=t.exit_time,
        )
        t.status = str(m["status"])
        t.open_quantity = m["open_quantity"]  # type: ignore[assignment]
        t.gross_pnl = m["gross_pnl"]  # type: ignore[assignment]
        t.net_pnl = m["net_pnl"]  # type: ignore[assignment]
        t.roi_percent = m["roi_percent"]  # type: ignore[assignment]
        t.initial_risk = m["initial_risk"]  # type: ignore[assignment]
        t.r_multiple = m["r_multiple"]  # type: ignore[assignment]

    db.add(new_trade)
    db.flush()
    recalculate_account_balance(db, trade.account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    return {"original": serialize_trade(trade), "split": serialize_trade(new_trade)}


@router.post("/{trade_id}/executions", status_code=status.HTTP_201_CREATED)
def add_execution(
    trade_id: str,
    payload: ExecutionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    exec_time = payload.executed_at if payload.executed_at.tzinfo else payload.executed_at.replace(tzinfo=timezone.utc)
    ex = TradeExecution(
        user_id=user.id,
        trade_id=trade.id,
        side=payload.side,
        execution_role=payload.execution_role,
        executed_at=exec_time,
        price=to_decimal(payload.price),
        quantity=to_decimal(payload.quantity),
        commission=to_decimal(payload.commission),
        fee=to_decimal(payload.fee),
        swap=to_decimal(payload.swap),
        notes=payload.notes,
    )
    db.add(ex)
    db.flush()
    recompute_trade_from_db_executions(db, trade)
    recalculate_account_balance(db, trade.account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    db.refresh(trade)
    return serialize_trade(trade, include_details=True)


@router.delete("/{trade_id}/executions/{exec_id}")
def delete_execution(
    trade_id: str,
    exec_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    ex = db.query(TradeExecution).filter(TradeExecution.id == exec_id, TradeExecution.trade_id == trade.id).first()
    if not ex:
        raise HTTPException(status_code=404, detail="Execution not found.")
    db.delete(ex)
    db.flush()
    recompute_trade_from_db_executions(db, trade)
    recalculate_account_balance(db, trade.account_id, user.id)
    invalidate_user_cache(user.id)
    db.commit()
    return serialize_trade(trade, include_details=True)


@router.put("/{trade_id}/rule-results")
def save_rule_results(
    trade_id: str,
    payload: RuleChecklistSave,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    for item in payload.results:
        rule = (
            db.query(StrategyRule)
            .join(Strategy, Strategy.id == StrategyRule.strategy_id)
            .filter(StrategyRule.id == item.rule_id, Strategy.user_id == user.id)
            .first()
        )
        if not rule:
            continue
        existing = db.query(TradeRuleResult).filter(
            TradeRuleResult.trade_id == trade.id, TradeRuleResult.rule_id == item.rule_id
        ).first()
        if existing:
            existing.followed = item.followed
            existing.notes = item.notes
        else:
            db.add(TradeRuleResult(
                user_id=user.id,
                trade_id=trade.id,
                rule_id=item.rule_id,
                followed=item.followed,
                notes=item.notes,
            ))
    db.commit()
    return {"ok": True}


@router.post("/{trade_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    trade_id: str,
    file: UploadFile = File(...),
    caption: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.storage_service import (
        build_user_storage_key,
        get_storage_backend,
        is_ephemeral_storage_blocked,
        verify_file_signature,
    )

    if is_ephemeral_storage_blocked():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Permanent file storage is not configured in this production environment. "
                "Uploads to ephemeral /tmp disk are disabled. Configure BLOB_READ_WRITE_TOKEN "
                "(Vercel Blob) or S3 credentials (S3_BUCKET, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY)."
            ),
        )

    trade = db.query(Trade).filter(Trade.id == trade_id, Trade.user_id == user.id).first()
    if not trade:
        raise HTTPException(status_code=404, detail="Trade not found.")
    orig_name = Path(file.filename or "upload.png").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_ATTACHMENT_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'. Allowed: images and PDF.")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail=f"File exceeds {settings.MAX_UPLOAD_MB} MB limit.")
    if not verify_file_signature(content, ext):
        raise HTTPException(status_code=400, detail=f"File contents do not match declared type '{ext}'.")

    storage = get_storage_backend()
    storage_key = build_user_storage_key(user.id, trade.id, ext)
    content_type = file.content_type or "application/octet-stream"
    try:
        stored_ref = storage.put_bytes(storage_key, content, content_type)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Object storage upload failed: {exc}")

    att = TradeAttachment(
        user_id=user.id,
        trade_id=trade.id,
        filename=orig_name,
        stored_path=stored_ref,
        storage_provider=storage.provider_name,
        storage_key=storage_key,
        content_type=content_type,
        size_bytes=len(content),
        caption=caption,
    )
    db.add(att)
    log_audit(db, user.id, "attachment.upload", "trade_attachment", trade.id, {"provider": storage.provider_name, "bytes": len(content)})
    db.commit()
    db.refresh(att)
    return {
        "id": att.id,
        "filename": att.filename,
        "content_type": att.content_type,
        "size_bytes": att.size_bytes,
        "caption": att.caption,
        "storage_provider": att.storage_provider,
        "url": f"/api/v1/trades/{trade.id}/attachments/{att.id}/download",
    }


@router.get("/{trade_id}/attachments/{att_id}/download")
def download_attachment(
    trade_id: str,
    att_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from fastapi.responses import Response
    from app.services.storage_service import get_storage_backend_by_name

    att = (
        db.query(TradeAttachment)
        .filter(TradeAttachment.id == att_id, TradeAttachment.trade_id == trade_id, TradeAttachment.user_id == user.id)
        .first()
    )
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    storage = get_storage_backend_by_name(att.storage_provider or "local")
    try:
        data = storage.get_bytes(att.stored_path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Attachment object not found in storage.")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to retrieve attachment: {exc}")
    safe_name = Path(att.filename).name.replace('"', "")
    return Response(
        content=data,
        media_type=att.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{safe_name}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{trade_id}/attachments/{att_id}")
def delete_attachment(
    trade_id: str,
    att_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.services.storage_service import get_storage_backend_by_name

    att = (
        db.query(TradeAttachment)
        .filter(TradeAttachment.id == att_id, TradeAttachment.trade_id == trade_id, TradeAttachment.user_id == user.id)
        .first()
    )
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    storage = get_storage_backend_by_name(att.storage_provider or "local")
    deleted_remote = storage.delete(att.stored_path)
    db.delete(att)
    log_audit(db, user.id, "attachment.delete", "trade_attachment", att_id, {"provider": att.storage_provider, "remote_deleted": deleted_remote})
    db.commit()
    return {"ok": True, "deleted_from_storage": deleted_remote}
