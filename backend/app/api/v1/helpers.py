"""Shared API v1 helpers: strict user-scoped queries, serializers, balance recalculation."""
from __future__ import annotations

from datetime import date, datetime, time as dt_time, timezone
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.cache import cache
from app.models.entities import (
    AccountTransaction,
    BrokerDeal,
    Strategy,
    Tag,
    Trade,
    TradeExecution,
    TradeRuleResult,
    TradeTag,
    TradingAccount,
)
from app.services.math_engine import (
    CashFlowRecord,
    ExecutionInput,
    TradeRecord,
    convert_currency,
    reconstruct_trade_from_executions,
    safe_float,
    to_decimal,
)
from app.services.live_market_service import REFERENCE_FX_RATES_TO_USD


def safe_zoneinfo(tz_name: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def to_local_dt(dt: datetime, tz_name: Optional[str] = "UTC") -> datetime:
    utc_dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return utc_dt.astimezone(safe_zoneinfo(tz_name))


def local_day_bounds_utc(target: date, tz_name: Optional[str] = "UTC") -> tuple[datetime, datetime]:
    tz = safe_zoneinfo(tz_name)
    start_local = datetime.combine(target, dt_time(0, 0, 0), tzinfo=tz)
    end_local = datetime.combine(target, dt_time(23, 59, 59, 999999), tzinfo=tz)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def convert_to_base_currency(amount: Decimal, from_currency: str, base_currency: str) -> Decimal:
    src = (from_currency or "USD").upper().strip()
    dst = (base_currency or "USD").upper().strip()
    if src == dst:
        return to_decimal(amount)
    if src in REFERENCE_FX_RATES_TO_USD and dst in REFERENCE_FX_RATES_TO_USD:
        return convert_currency(amount, src, dst, REFERENCE_FX_RATES_TO_USD)
    return to_decimal(amount)


def invalidate_user_cache(user_id: str) -> None:
    cache.delete_prefix(f"dash:{user_id}:")
    cache.delete_prefix(f"rep:{user_id}:")


def effective_initial_balance(db: Session, account: TradingAccount) -> Decimal:
    """Return initial balance baseline without double-counting imported canonical broker deposits.

    Handles both initial deposits AND subsequent deposits accurately:
    - If canonical broker cash-flow deposit deals exist AND the earliest canonical deposit
      is on/before the earliest canonical trading deal (or no trading deals exist yet),
      the broker deposit history already includes the opening deposit -> return 0 (without
      mutating stored `account.initial_balance`).
    - If canonical deposit deals exist ONLY strictly after the earliest trading deal
      (subsequent mid-history deposits without the opening deposit), keep `account.initial_balance`
      so opening capital is never lost.
    """
    from sqlalchemy import func

    first_canon_deposit_at = (
        db.query(func.min(AccountTransaction.occurred_at))
        .filter(
            AccountTransaction.account_id == account.id,
            AccountTransaction.tx_type == "deposit",
            AccountTransaction.source.like("%_deal"),
        )
        .scalar()
    )
    if first_canon_deposit_at is None:
        return to_decimal(account.initial_balance)

    first_trade_deal_at = (
        db.query(func.min(BrokerDeal.executed_at))
        .filter(
            BrokerDeal.account_id == account.id,
            BrokerDeal.is_cash_flow.is_(False),
        )
        .scalar()
    )
    if first_trade_deal_at is None:
        return Decimal("0")

    dep_utc = first_canon_deposit_at if first_canon_deposit_at.tzinfo else first_canon_deposit_at.replace(tzinfo=timezone.utc)
    trd_utc = first_trade_deal_at if first_trade_deal_at.tzinfo else first_trade_deal_at.replace(tzinfo=timezone.utc)
    if dep_utc <= trd_utc:
        return Decimal("0")
    return to_decimal(account.initial_balance)


def compute_open_position_costs(db: Session, account_id: str, trades: list[Trade]) -> Decimal:
    """Compute commissions, fees, and swaps charged on open/remaining legs not yet in realized net_pnl.

    Sign convention: commissions & fees are positive costs; swap is signed (MT5: negative = paid,
    positive = credit). So broker-balance cost deduction = abs(comm) + abs(fee) - swap.
    """
    total = Decimal("0")
    partial_pos_ids: dict[str, Trade] = {}
    for t in trades:
        if t.status == "open":
            # Canonical broker open trades keep net_pnl == 0 until closed; legacy manual/v2 open
            # trades may already include -(comm+fees) inside net_pnl — never double-deduct those.
            if to_decimal(t.net_pnl) == Decimal("0"):
                total += abs(to_decimal(t.commissions)) + abs(to_decimal(t.fees)) - to_decimal(t.swap_charges)
        elif t.status == "partial" and t.external_id and "-pos-" in t.external_id:
            seg_key = t.external_id.split("-pos-", 1)[1]
            base_pos_id = seg_key.split("-r", 1)[0]
            partial_pos_ids[base_pos_id] = t
    if partial_pos_ids:
        deals = (
            db.query(BrokerDeal)
            .filter(
                BrokerDeal.account_id == account_id,
                BrokerDeal.is_cash_flow.is_(False),
                BrokerDeal.position_id.in_(list(partial_pos_ids.keys())),
            )
            .all()
        )
        by_pos: dict[str, Decimal] = {}
        for d in deals:
            pid = d.position_id or ""
            by_pos[pid] = by_pos.get(pid, Decimal("0")) + (
                abs(to_decimal(d.commission)) + abs(to_decimal(d.fee)) - to_decimal(d.swap)
            )
        for pid, t in partial_pos_ids.items():
            if pid in by_pos:
                realized_cost = abs(to_decimal(t.commissions)) + abs(to_decimal(t.fees)) - to_decimal(t.swap_charges)
                rem = by_pos[pid] - realized_cost
                total += rem
    return total


def recalculate_account_balance(db: Session, account_id: str, user_id: str) -> Decimal:
    account = (
        db.query(TradingAccount)
        .filter(TradingAccount.id == account_id, TradingAccount.user_id == user_id)
        .first()
    )
    if not account:
        return Decimal("0")
    txs = db.query(AccountTransaction).filter(AccountTransaction.account_id == account_id).all()
    cf_total = Decimal("0")
    for tx in txs:
        amt = to_decimal(tx.amount)
        if tx.tx_type in ("withdrawal", "fee") and amt > 0:
            amt = -amt
        cf_total += amt
    trades = (
        db.query(Trade)
        .filter(Trade.account_id == account_id, Trade.user_id == user_id)
        .all()
    )
    realized = sum((to_decimal(t.net_pnl) for t in trades if t.status in ("closed", "partial")), Decimal("0"))
    open_costs = compute_open_position_costs(db, account_id, trades)
    eff_init = effective_initial_balance(db, account)
    account.current_balance = eff_init + cf_total + realized - open_costs
    db.flush()
    return account.current_balance


def serialize_trade(trade: Trade, include_details: bool = False) -> dict:
    tags = [
        {"id": tl.tag.id, "name": tl.tag.name, "category": tl.tag.category, "color": tl.tag.color, "assigned_by": tl.assigned_by}
        for tl in (trade.tag_links or [])
        if tl.tag is not None
    ]
    base = {
        "id": trade.id,
        "account_id": trade.account_id,
        "strategy_id": trade.strategy_id,
        "symbol": trade.symbol,
        "exchange": trade.exchange,
        "asset_class": trade.asset_class,
        "direction": trade.direction,
        "status": trade.status,
        "review_status": trade.review_status,
        "entry_time": trade.entry_time.isoformat() if trade.entry_time else None,
        "exit_time": trade.exit_time.isoformat() if trade.exit_time else None,
        "entry_price": safe_float(trade.entry_price, 6),
        "exit_price": safe_float(trade.exit_price, 6),
        "quantity": safe_float(trade.quantity, 6),
        "open_quantity": safe_float(trade.open_quantity, 6),
        "contract_multiplier": safe_float(trade.contract_multiplier, 4),
        "fx_rate_to_account": safe_float(trade.fx_rate_to_account, 6),
        "stop_loss": safe_float(trade.stop_loss, 6),
        "profit_target": safe_float(trade.profit_target, 6),
        "initial_risk": safe_float(trade.initial_risk, 2),
        "commissions": safe_float(trade.commissions, 2),
        "fees": safe_float(trade.fees, 2),
        "swap_charges": safe_float(trade.swap_charges, 2),
        "gross_pnl": safe_float(trade.gross_pnl, 2),
        "net_pnl": safe_float(trade.net_pnl, 2),
        "unrealized_pnl": safe_float(trade.unrealized_pnl, 2),
        "roi_percent": safe_float(trade.roi_percent, 2),
        "planned_rr": safe_float(trade.planned_rr, 2),
        "r_multiple": safe_float(trade.r_multiple, 2),
        "holding_duration_seconds": trade.holding_duration_seconds,
        "mfe": safe_float(trade.mfe, 2),
        "mae": safe_float(trade.mae, 2),
        "trading_session": trade.trading_session,
        "emotional_state": trade.emotional_state,
        "emotions": trade.emotions or [],
        "mistakes": trade.mistakes or [],
        "trade_rating": trade.trade_rating,
        "notes": trade.notes,
        "external_id": trade.external_id,
        "is_synthetic_demo": trade.is_synthetic_demo,
        "tags": tags,
        "created_at": trade.created_at.isoformat() if trade.created_at else None,
        "updated_at": trade.updated_at.isoformat() if trade.updated_at else None,
    }
    if include_details:
        base["executions"] = [
            {
                "id": ex.id,
                "side": ex.side,
                "execution_role": ex.execution_role,
                "executed_at": ex.executed_at.isoformat() if ex.executed_at else None,
                "price": safe_float(ex.price, 6),
                "quantity": safe_float(ex.quantity, 6),
                "commission": safe_float(ex.commission, 2),
                "fee": safe_float(ex.fee, 2),
                "swap": safe_float(ex.swap, 2),
                "notes": ex.notes,
            }
            for ex in (trade.executions or [])
        ]
        base["attachments"] = [
            {
                "id": att.id,
                "filename": att.filename,
                "content_type": att.content_type,
                "size_bytes": att.size_bytes,
                "caption": att.caption,
                "url": f"/api/v1/trades/{trade.id}/attachments/{att.id}/download",
                "created_at": att.created_at.isoformat() if att.created_at else None,
            }
            for att in (trade.attachments or [])
        ]
        base["rule_results"] = [
            {
                "id": rr.id,
                "rule_id": rr.rule_id,
                "followed": rr.followed,
                "notes": rr.notes,
            }
            for rr in (trade.rule_results or [])
        ]
    return base


def build_filtered_trades_query(
    db: Session,
    user_id: str,
    account_id: Optional[str] = None,
    asset_class: Optional[str] = None,
    symbol: Optional[str] = None,
    strategy_id: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    session: Optional[str] = None,
    tag_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
    include_demo: bool = True,
):
    q = db.query(Trade).filter(Trade.user_id == user_id)
    if not include_demo:
        q = q.filter(Trade.is_synthetic_demo.is_(False))
    if account_id:
        q = q.filter(Trade.account_id == account_id)
    if asset_class:
        q = q.filter(Trade.asset_class == asset_class)
    if symbol:
        q = q.filter(Trade.symbol.ilike(f"%{symbol.strip()}%"))
    if strategy_id:
        if strategy_id == "unassigned":
            q = q.filter(Trade.strategy_id.is_(None))
        else:
            q = q.filter(Trade.strategy_id == strategy_id)
    if direction:
        q = q.filter(Trade.direction == direction.lower())
    if status:
        q = q.filter(Trade.status == status.lower())
    if session:
        q = q.filter(Trade.trading_session == session)
    if tag_id:
        q = q.join(TradeTag, TradeTag.trade_id == Trade.id).filter(TradeTag.tag_id == tag_id)
    if date_from:
        try:
            dt = datetime.fromisoformat(date_from.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            q = q.filter(Trade.entry_time >= dt)
        except ValueError:
            pass
    if date_to:
        try:
            s = date_to
            if len(s) == 10:
                s = f"{s}T23:59:59+00:00"
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            q = q.filter(Trade.entry_time <= dt)
        except ValueError:
            pass
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(or_(Trade.symbol.ilike(like), Trade.notes.ilike(like), Trade.emotional_state.ilike(like)))
    return q


def trades_to_records(
    trades: list[Trade],
    account_currencies: Optional[dict[str, str]] = None,
    base_currency: Optional[str] = None,
) -> list[TradeRecord]:
    out: list[TradeRecord] = []
    for t in trades:
        src_ccy = (account_currencies or {}).get(t.account_id, base_currency or "USD")
        dst_ccy = base_currency or src_ccy
        def _cv(v: object) -> Decimal:
            d = to_decimal(v)
            return convert_to_base_currency(d, src_ccy, dst_ccy) if base_currency else d
        out.append(TradeRecord(
            id=t.id,
            symbol=t.symbol,
            direction=t.direction,
            status=t.status,
            entry_time=t.entry_time,
            exit_time=t.exit_time,
            gross_pnl=_cv(t.gross_pnl),
            net_pnl=_cv(t.net_pnl),
            commissions=_cv(abs(to_decimal(t.commissions))),
            fees=_cv(abs(to_decimal(t.fees))),
            swap_charges=_cv(t.swap_charges),
            r_multiple=t.r_multiple,
            planned_rr=t.planned_rr,
            holding_duration_seconds=t.holding_duration_seconds,
            strategy_id=t.strategy_id,
            trading_session=t.trading_session,
            asset_class=t.asset_class,
            unrealized_pnl=_cv(t.unrealized_pnl),
        ))
    return out


def recompute_trade_from_db_executions(db: Session, trade: Trade) -> None:
    execs = (
        db.query(TradeExecution)
        .filter(TradeExecution.trade_id == trade.id)
        .order_by(TradeExecution.executed_at.asc())
        .all()
    )
    if not execs:
        return
    inputs = [
        ExecutionInput(
            side=e.side,
            executed_at=e.executed_at,
            price=to_decimal(e.price),
            quantity=to_decimal(e.quantity),
            commission=to_decimal(e.commission),
            fee=to_decimal(e.fee),
            swap=to_decimal(e.swap),
            execution_role=e.execution_role,
        )
        for e in execs
    ]
    res = reconstruct_trade_from_executions(
        inputs,
        contract_multiplier=to_decimal(trade.contract_multiplier, Decimal("1")),
        fx_rate=to_decimal(trade.fx_rate_to_account, Decimal("1")),
        stop_loss=trade.stop_loss,
        profit_target=trade.profit_target,
        direction_hint=trade.direction,
    )
    trade.direction = res.direction
    trade.status = res.status
    trade.entry_time = res.entry_time
    trade.exit_time = res.exit_time
    trade.entry_price = res.entry_price
    trade.exit_price = res.exit_price
    trade.quantity = res.total_entry_qty
    trade.open_quantity = res.open_qty
    trade.commissions = res.commissions
    trade.fees = res.fees
    trade.swap_charges = res.swap_charges
    trade.gross_pnl = res.gross_pnl
    trade.net_pnl = res.net_pnl
    trade.roi_percent = res.roi_percent
    trade.initial_risk = res.initial_risk
    trade.planned_rr = res.planned_rr
    trade.r_multiple = res.r_multiple
    trade.holding_duration_seconds = res.holding_duration_seconds
    db.flush()


def get_initial_balance_and_flows(
    db: Session,
    user_id: str,
    account_id: Optional[str] = None,
    base_currency: Optional[str] = None,
) -> tuple[Decimal, list[CashFlowRecord]]:
    aq = db.query(TradingAccount).filter(TradingAccount.user_id == user_id)
    tq = db.query(AccountTransaction).filter(AccountTransaction.user_id == user_id)
    if account_id:
        aq = aq.filter(TradingAccount.id == account_id)
        tq = tq.filter(AccountTransaction.account_id == account_id)
    accounts = aq.all()
    txs = tq.all()
    acct_ccy = {a.id: (a.currency or "USD").upper() for a in accounts}
    init_bal = sum(
        (
            convert_to_base_currency(effective_initial_balance(db, a), acct_ccy[a.id], base_currency)
            if base_currency else effective_initial_balance(db, a)
            for a in accounts
        ),
        Decimal("0"),
    )
    flows = [
        CashFlowRecord(
            occurred_at=tx.occurred_at,
            tx_type=tx.tx_type,
            amount=(
                convert_to_base_currency(to_decimal(tx.amount), tx.currency or acct_ccy.get(tx.account_id, "USD"), base_currency)
                if base_currency else to_decimal(tx.amount)
            ),
        )
        for tx in txs
    ]
    return init_bal, flows


def get_account_currency_summary(
    db: Session, user_id: str, base_currency: str, account_id: Optional[str] = None
) -> dict:
    aq = db.query(TradingAccount).filter(TradingAccount.user_id == user_id)
    if account_id:
        aq = aq.filter(TradingAccount.id == account_id)
    accounts = aq.all()
    ccys = sorted({(a.currency or "USD").upper() for a in accounts})
    acct_map = {a.id: (a.currency or "USD").upper() for a in accounts}
    reporting = (base_currency or "USD").upper()
    if account_id and account_id in acct_map:
        reporting = acct_map[account_id]
    mixed = len(ccys) > 1 or (bool(ccys) and ccys != [reporting])
    return {
        "reporting_currency": reporting,
        "account_currencies": ccys,
        "account_currency_map": acct_map,
        "mixed_currencies": mixed,
        "fx_rates_source": "reference_rates_usd" if mixed else "native",
    }
