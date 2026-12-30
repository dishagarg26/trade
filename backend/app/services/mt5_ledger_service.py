"""Canonical MT5 / Broker Execution Ledger & Position Lifecycle Reconstruction (Phase 12).

Financial Integrity Guarantees:
- Every raw broker deal (trading AND cash-flow) is persisted idempotently in `broker_deals`
  with unique identity `(account_id, broker_code, broker_deal_id)`.
- Supports full position lifecycle reconstruction from canonical deals:
  - Open positions
  - Scaling in (weighted-average entry price)
  - Partial closes (FIFO matching + proportional entry commission/fee/swap allocation)
  - Full closes (broker-reported realized profit reconciled against commissions, fees & swaps)
  - Position reversals (`DEAL_ENTRY_INOUT`) split cleanly into close leg + new opposite segment
  - `DEAL_ENTRY_OUT_BY` close-by deals
- Incremental sync safe: even if only an `OUT` deal arrives today for a position opened
  months ago, reconstruction reloads ALL canonical deals for that `position_id` from DB.
- Upserts `Trade` rows in place (`open -> partial -> closed`) while preserving user-authored
  notes, strategies, tags, emotions, mistakes, ratings, and review status.
- Imports balance/deposit/withdrawal/credit/charge/commission cash flows idempotently into
  `account_transactions` for exact broker-to-ledger balance reconciliation.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.helpers import (
    compute_open_position_costs,
    effective_initial_balance,
    invalidate_user_cache,
    recalculate_account_balance,
)
from app.models.entities import (
    AccountTransaction,
    BrokerConnection,
    BrokerDeal,
    Trade,
    TradeExecution,
    TradingAccount,
)
from app.services.math_engine import ZERO, q4, to_decimal

MT5_DEAL_TYPE_MAP: dict[Any, str] = {
    0: "buy",
    1: "sell",
    2: "balance",
    3: "credit",
    4: "charge",
    5: "correction",
    6: "bonus",
    7: "commission",
    8: "commission_daily",
    9: "commission_monthly",
    10: "commission_agent_daily",
    11: "commission_agent_monthly",
    12: "interest",
    15: "dividend",
    17: "tax",
    "DEAL_TYPE_BUY": "buy",
    "DEAL_TYPE_SELL": "sell",
    "DEAL_TYPE_BALANCE": "balance",
    "DEAL_TYPE_CREDIT": "credit",
    "DEAL_TYPE_CHARGE": "charge",
    "DEAL_TYPE_CORRECTION": "correction",
    "DEAL_TYPE_BONUS": "bonus",
    "DEAL_TYPE_COMMISSION": "commission",
    "DEAL_TYPE_COMMISSION_DAILY": "commission_daily",
    "DEAL_TYPE_COMMISSION_MONTHLY": "commission_monthly",
    "DEAL_TYPE_INTEREST": "interest",
    "DEAL_TYPE_DIVIDEND": "dividend",
    "DEAL_TYPE_TAX": "tax",
    "buy": "buy",
    "sell": "sell",
    "balance": "balance",
    "credit": "credit",
    "charge": "charge",
    "correction": "correction",
    "bonus": "bonus",
    "commission": "commission",
    "interest": "interest",
    "dividend": "dividend",
    "tax": "tax",
}

MT5_ENTRY_TYPE_MAP: dict[Any, str] = {
    0: "in",
    1: "out",
    2: "inout",
    3: "out_by",
    "DEAL_ENTRY_IN": "in",
    "DEAL_ENTRY_OUT": "out",
    "DEAL_ENTRY_INOUT": "inout",
    "DEAL_ENTRY_OUT_BY": "out_by",
    "in": "in",
    "out": "out",
    "inout": "inout",
    "out_by": "out_by",
}

CASH_FLOW_TYPES = {
    "balance",
    "credit",
    "charge",
    "correction",
    "bonus",
    "commission",
    "commission_daily",
    "commission_monthly",
    "commission_agent_daily",
    "commission_agent_monthly",
    "interest",
    "dividend",
    "tax",
}


def _d8(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def _dedup_hash(prefix: str, broker_code: str, account_id: str, external_id: str) -> str:
    raw = f"{prefix}:{broker_code}:{account_id}:{external_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:48]


def _parse_dt_utc(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(float(raw), tz=timezone.utc)
    s = str(raw or "").strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def normalize_deal_type(raw: Any) -> str:
    if raw in MT5_DEAL_TYPE_MAP:
        return MT5_DEAL_TYPE_MAP[raw]
    s = str(raw or "").strip().upper()
    if s in MT5_DEAL_TYPE_MAP:
        return MT5_DEAL_TYPE_MAP[s]
    return MT5_DEAL_TYPE_MAP.get(s.lower(), "other")


def normalize_entry_type(raw: Any) -> str:
    if raw in MT5_ENTRY_TYPE_MAP:
        return MT5_ENTRY_TYPE_MAP[raw]
    s = str(raw or "").strip().upper()
    if s in MT5_ENTRY_TYPE_MAP:
        return MT5_ENTRY_TYPE_MAP[s]
    return MT5_ENTRY_TYPE_MAP.get(s.lower(), "")


@dataclass
class _Leg:
    deal_id: str
    order_id: str
    side: str  # buy | sell
    role: str  # entry | exit
    executed_at: datetime
    price: Decimal
    quantity: Decimal
    commission: Decimal
    fee: Decimal
    swap: Decimal
    profit: Decimal
    comment: str


@dataclass
class PositionSegment:
    segment_key: str
    external_id: str
    position_id: str
    symbol: str
    direction: str  # long | short
    status: str  # open | partial | closed
    entry_time: datetime
    exit_time: Optional[datetime]
    entry_price: Decimal
    exit_price: Optional[Decimal]
    entry_qty: Decimal
    closed_qty: Decimal
    open_qty: Decimal
    commissions: Decimal
    fees: Decimal
    swap_charges: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal
    holding_duration_seconds: Optional[int]
    legs: list[_Leg]


def _finalize_segment(
    seg_key: str,
    position_id: str,
    symbol: str,
    direction: str,
    entry_legs: list[_Leg],
    exit_legs: list[_Leg],
    all_legs: list[_Leg],
    broker_code: str,
) -> PositionSegment:
    entry_qty = sum((l.quantity for l in entry_legs), ZERO)
    closed_qty = sum((l.quantity for l in exit_legs), ZERO)
    open_qty = max(ZERO, entry_qty - closed_qty)
    entry_notional = sum((l.quantity * l.price for l in entry_legs), ZERO)
    exit_notional = sum((l.quantity * l.price for l in exit_legs), ZERO)

    avg_entry = _d8(entry_notional / entry_qty) if entry_qty > ZERO else (all_legs[0].price if all_legs else ZERO)
    avg_exit = _d8(exit_notional / closed_qty) if closed_qty > ZERO else None

    entry_comm = sum((abs(l.commission) for l in entry_legs), ZERO)
    entry_fee = sum((abs(l.fee) for l in entry_legs), ZERO)
    entry_swap = sum((l.swap for l in entry_legs), ZERO)
    exit_comm = sum((abs(l.commission) for l in exit_legs), ZERO)
    exit_fee = sum((abs(l.fee) for l in exit_legs), ZERO)
    exit_swap = sum((l.swap for l in exit_legs), ZERO)

    # Broker-reported realized gross profit comes directly from closing deals
    gross_pnl = sum((l.profit for l in exit_legs), ZERO)

    if closed_qty > ZERO:
        if open_qty <= Decimal("0.0000001"):
            open_qty = ZERO
            status = "closed"
            alloc_comm = entry_comm + exit_comm
            alloc_fee = entry_fee + exit_fee
            alloc_swap = entry_swap + exit_swap
        else:
            status = "partial"
            ratio = (closed_qty / entry_qty) if entry_qty > ZERO else ZERO
            alloc_comm = entry_comm * ratio + exit_comm
            alloc_fee = entry_fee * ratio + exit_fee
            alloc_swap = entry_swap * ratio + exit_swap
        # Sign convention: commissions & fees are positive costs; swap is signed (MT5: negative = paid, positive = credit)
        net_pnl = gross_pnl - alloc_comm - alloc_fee + alloc_swap
    else:
        status = "open"
        alloc_comm = entry_comm
        alloc_fee = entry_fee
        alloc_swap = entry_swap
        # Open positions keep realized P&L = 0 until closed (never distort balance!)
        net_pnl = ZERO

    entry_time = entry_legs[0].executed_at if entry_legs else all_legs[0].executed_at
    exit_time = exit_legs[-1].executed_at if (exit_legs and status in ("closed", "partial")) else None
    duration = None
    if exit_time is not None:
        et = entry_time if entry_time.tzinfo else entry_time.replace(tzinfo=timezone.utc)
        xt = exit_time if exit_time.tzinfo else exit_time.replace(tzinfo=timezone.utc)
        duration = max(0, int((xt - et).total_seconds()))

    return PositionSegment(
        segment_key=seg_key,
        external_id=f"{broker_code}-pos-{seg_key}",
        position_id=position_id,
        symbol=symbol.upper(),
        direction=direction,
        status=status,
        entry_time=entry_time,
        exit_time=exit_time,
        entry_price=avg_entry,
        exit_price=avg_exit,
        entry_qty=entry_qty,
        closed_qty=closed_qty,
        open_qty=open_qty,
        commissions=q4(alloc_comm),
        fees=q4(alloc_fee),
        swap_charges=q4(alloc_swap),
        gross_pnl=q4(gross_pnl),
        net_pnl=q4(net_pnl),
        holding_duration_seconds=duration,
        legs=all_legs,
    )


def reconstruct_position_lifecycle(
    deals: list[BrokerDeal],
    broker_code: str = "mt5",
) -> list[PositionSegment]:
    """Reconstruct complete position segment(s) from canonical deals for one `position_id`.

    Correctly handles:
    - open, scaling-in, partial close, full close, OUT_BY
    - `DEAL_ENTRY_INOUT` reversal (splits into close leg + new opposite-direction segment)
    """
    ordered = sorted(
        [d for d in deals if not d.is_cash_flow and d.deal_type in ("buy", "sell") and to_decimal(d.volume) > ZERO],
        key=lambda d: (
            d.executed_at if d.executed_at.tzinfo else d.executed_at.replace(tzinfo=timezone.utc),
            str(d.broker_deal_id).zfill(20),
        ),
    )
    if not ordered:
        return []

    segments: list[PositionSegment] = []
    pos_id = ordered[0].position_id or ordered[0].broker_deal_id
    symbol = ordered[0].symbol or ""

    cur_dir: Optional[str] = None
    cur_open_qty = ZERO
    entry_legs: list[_Leg] = []
    exit_legs: list[_Leg] = []
    all_legs: list[_Leg] = []
    seg_idx = 0

    def _flush_current() -> None:
        nonlocal cur_dir, cur_open_qty, entry_legs, exit_legs, all_legs, seg_idx
        if all_legs and cur_dir is not None:
            seg_key = pos_id if seg_idx == 0 else f"{pos_id}-r{seg_idx}"
            segments.append(_finalize_segment(
                seg_key=seg_key,
                position_id=pos_id,
                symbol=symbol,
                direction=cur_dir,
                entry_legs=entry_legs,
                exit_legs=exit_legs,
                all_legs=all_legs,
                broker_code=broker_code,
            ))
            seg_idx += 1
        cur_dir = None
        cur_open_qty = ZERO
        entry_legs = []
        exit_legs = []
        all_legs = []

    for d in ordered:
        side = d.deal_type  # buy | sell
        etype = d.entry_type or ("in" if cur_dir is None else ("out" if side != ("buy" if cur_dir == "long" else "sell") else "in"))
        vol = to_decimal(d.volume)
        px = to_decimal(d.price)
        comm = abs(to_decimal(d.commission))
        fee = abs(to_decimal(d.fee))
        swap = to_decimal(d.swap)
        profit = to_decimal(d.profit)
        exec_dt = d.executed_at if d.executed_at.tzinfo else d.executed_at.replace(tzinfo=timezone.utc)
        deal_dir = "long" if side == "buy" else "short"

        if etype == "in":
            if cur_dir is None:
                cur_dir = deal_dir
            elif cur_dir != deal_dir:
                # Netting account fallback: opposite deal without explicit inout
                close_qty = min(cur_open_qty, vol)
                rem_qty = vol - close_qty
                close_ratio = (close_qty / vol) if vol > ZERO else ZERO
                c_leg = _Leg(
                    deal_id=d.broker_deal_id, order_id=d.order_id or "", side=side, role="exit",
                    executed_at=exec_dt, price=px, quantity=close_qty,
                    commission=comm * close_ratio, fee=fee * close_ratio,
                    swap=swap * close_ratio, profit=profit, comment=d.comment,
                )
                exit_legs.append(c_leg)
                all_legs.append(c_leg)
                cur_open_qty -= close_qty
                if cur_open_qty <= Decimal("0.0000001"):
                    _flush_current()
                if rem_qty > Decimal("0.0000001"):
                    cur_dir = deal_dir
                    rem_ratio = rem_qty / vol
                    o_leg = _Leg(
                        deal_id=f"{d.broker_deal_id}:rev", order_id=d.order_id or "", side=side, role="entry",
                        executed_at=exec_dt, price=px, quantity=rem_qty,
                        commission=comm * rem_ratio, fee=fee * rem_ratio,
                        swap=swap * rem_ratio, profit=ZERO, comment=d.comment,
                    )
                    entry_legs.append(o_leg)
                    all_legs.append(o_leg)
                    cur_open_qty = rem_qty
                continue
            leg = _Leg(
                deal_id=d.broker_deal_id, order_id=d.order_id or "", side=side, role="entry",
                executed_at=exec_dt, price=px, quantity=vol,
                commission=comm, fee=fee, swap=swap, profit=ZERO, comment=d.comment,
            )
            entry_legs.append(leg)
            all_legs.append(leg)
            cur_open_qty += vol

        elif etype in ("out", "out_by"):
            if cur_dir is None:
                # Orphan OUT deal (e.g., opening deal predates history export window) — skip without inventing entry!
                continue
            leg = _Leg(
                deal_id=d.broker_deal_id, order_id=d.order_id or "", side=side, role="exit",
                executed_at=exec_dt, price=px, quantity=vol,
                commission=comm, fee=fee, swap=swap, profit=profit, comment=d.comment,
            )
            exit_legs.append(leg)
            all_legs.append(leg)
            cur_open_qty = max(ZERO, cur_open_qty - vol)
            if cur_open_qty <= Decimal("0.0000001"):
                _flush_current()

        elif etype == "inout":
            if cur_dir is None:
                cur_dir = deal_dir
                leg = _Leg(
                    deal_id=d.broker_deal_id, order_id=d.order_id or "", side=side, role="entry",
                    executed_at=exec_dt, price=px, quantity=vol,
                    commission=comm, fee=fee, swap=swap, profit=ZERO, comment=d.comment,
                )
                entry_legs.append(leg)
                all_legs.append(leg)
                cur_open_qty += vol
                continue

            close_qty = min(cur_open_qty, vol)
            rem_qty = max(ZERO, vol - close_qty)
            close_ratio = (close_qty / vol) if vol > ZERO else ZERO
            c_leg = _Leg(
                deal_id=d.broker_deal_id, order_id=d.order_id or "", side=side, role="exit",
                executed_at=exec_dt, price=px, quantity=close_qty,
                commission=comm * close_ratio, fee=fee * close_ratio,
                swap=swap * close_ratio, profit=profit, comment=d.comment,
            )
            exit_legs.append(c_leg)
            all_legs.append(c_leg)
            _flush_current()

            if rem_qty > Decimal("0.0000001"):
                cur_dir = deal_dir
                rem_ratio = rem_qty / vol
                o_leg = _Leg(
                    deal_id=f"{d.broker_deal_id}:rev", order_id=d.order_id or "", side=side, role="entry",
                    executed_at=exec_dt, price=px, quantity=rem_qty,
                    commission=comm * rem_ratio, fee=fee * rem_ratio,
                    swap=swap * rem_ratio, profit=ZERO, comment=f"Reversal from #{pos_id}: {d.comment}".strip(),
                )
                entry_legs.append(o_leg)
                all_legs.append(o_leg)
                cur_open_qty = rem_qty

    if all_legs:
        _flush_current()
    return segments


def _upsert_cash_flow_tx(
    db: Session,
    conn: BrokerConnection,
    acct: TradingAccount,
    deal: BrokerDeal,
) -> bool:
    """Idempotently create an AccountTransaction for a broker balance/deposit/withdrawal/fee deal."""
    dh = _dedup_hash("tx", conn.broker_code, acct.id, f"deal-{deal.broker_deal_id}")
    exists = db.query(AccountTransaction.id).filter(
        AccountTransaction.account_id == acct.id,
        AccountTransaction.dedup_hash == dh,
    ).first()
    if exists:
        return False

    net_cf = to_decimal(deal.profit) + to_decimal(deal.commission) + to_decimal(deal.fee) + to_decimal(deal.swap)
    if net_cf == ZERO:
        return False

    if deal.deal_type in ("balance", "bonus"):
        if net_cf > ZERO:
            tx_type = "deposit"
            amt = net_cf
        else:
            tx_type = "withdrawal"
            amt = abs(net_cf)
    elif deal.deal_type in ("charge", "commission", "commission_daily", "commission_monthly", "commission_agent_daily", "commission_agent_monthly", "tax"):
        if net_cf < ZERO:
            tx_type = "fee"
            amt = abs(net_cf)
        else:
            tx_type = "adjustment"
            amt = net_cf
    else:
        tx_type = "adjustment"
        amt = net_cf

    tx = AccountTransaction(
        user_id=conn.user_id,
        account_id=acct.id,
        tx_type=tx_type,
        amount=q4(amt),
        currency=acct.currency,
        occurred_at=deal.executed_at,
        description=(deal.comment or f"{conn.broker_code.upper()} {deal.deal_type} deal #{deal.broker_deal_id}")[:255],
        external_id=f"{conn.broker_code}-deal-{deal.broker_deal_id}",
        dedup_hash=dh,
        source=f"{conn.broker_code}_deal",
    )
    try:
        with db.begin_nested():
            db.add(tx)
            db.flush()
        return True
    except IntegrityError:
        return False


def ingest_canonical_broker_deals(
    db: Session,
    conn: BrokerConnection,
    raw_deals: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist canonical raw deals, sync cash flows, and idempotently upsert position lifecycles."""
    if not raw_deals:
        return {
            "deals_received": 0, "deals_inserted": 0, "deals_skipped": 0,
            "cash_flows_imported": 0, "trades_created": 0, "trades_updated": 0,
            "orphan_exit_positions": [], "oldest_open_position_at": None,
            "last_committed_deal_at": None, "last_committed_deal_id": None,
            "warning": "",
        }
    if not conn.account_id:
        return {
            "deals_received": len(raw_deals), "deals_inserted": 0, "deals_skipped": 0,
            "cash_flows_imported": 0, "trades_created": 0, "trades_updated": 0,
            "orphan_exit_positions": [], "oldest_open_position_at": None,
            "last_committed_deal_at": None, "last_committed_deal_id": None,
            "warning": f"Link a trading account first (click Edit) to ingest {len(raw_deals)} canonical deal(s).",
        }

    acct = db.query(TradingAccount).filter(
        TradingAccount.id == conn.account_id, TradingAccount.user_id == conn.user_id
    ).first()
    if not acct:
        return {
            "deals_received": len(raw_deals), "deals_inserted": 0, "deals_skipped": 0,
            "cash_flows_imported": 0, "trades_created": 0, "trades_updated": 0,
            "orphan_exit_positions": [], "oldest_open_position_at": None,
            "last_committed_deal_at": None, "last_committed_deal_id": None,
            "warning": "Linked trading account not found.",
        }

    deals_inserted = 0
    deals_skipped = 0
    cash_flows_imported = 0
    touched_pos_ids: set[str] = set()

    for raw in raw_deals:
        deal_id = str(raw.get("broker_deal_id") or raw.get("ticket") or raw.get("id") or "").strip()
        if not deal_id:
            continue
        dtype = normalize_deal_type(raw.get("deal_type") if raw.get("deal_type") is not None else raw.get("type"))
        if dtype == "other":
            continue
        is_cf = dtype in CASH_FLOW_TYPES
        etype = "" if is_cf else normalize_entry_type(raw.get("entry_type") if raw.get("entry_type") is not None else raw.get("entry"))
        pos_id = None if is_cf else str(raw.get("position_id") or raw.get("positionId") or deal_id).strip()
        exec_dt = _parse_dt_utc(raw.get("executed_at") or raw.get("time_msc") and (float(raw["time_msc"]) / 1000.0) or raw.get("time"))

        exists = db.query(BrokerDeal).filter(
            BrokerDeal.account_id == acct.id,
            BrokerDeal.broker_code == conn.broker_code,
            BrokerDeal.broker_deal_id == deal_id,
        ).first()
        if exists:
            deals_skipped += 1
            if not is_cf and exists.position_id:
                touched_pos_ids.add(exists.position_id)
            continue

        bd = BrokerDeal(
            user_id=conn.user_id,
            account_id=acct.id,
            connection_id=conn.id,
            broker_code=conn.broker_code,
            broker_deal_id=deal_id,
            position_id=pos_id,
            order_id=str(raw.get("order_id") or raw.get("order") or "")[:128] or None,
            symbol=str(raw.get("symbol") or "").upper()[:40],
            deal_type=dtype,
            entry_type=etype,
            executed_at=exec_dt,
            price=to_decimal(raw.get("price", 0)),
            volume=to_decimal(raw.get("volume", 0)),
            commission=to_decimal(raw.get("commission", 0)),
            fee=to_decimal(raw.get("fee", 0)),
            swap=to_decimal(raw.get("swap", 0)),
            profit=to_decimal(raw.get("profit", 0)),
            contract_multiplier=to_decimal(raw.get("contract_multiplier", 1)) or Decimal("1"),
            comment=str(raw.get("comment") or "")[:255],
            is_cash_flow=is_cf,
            raw_json={k: str(v) if isinstance(v, (Decimal, datetime)) else v for k, v in raw.items() if k != "password"},
        )
        try:
            with db.begin_nested():
                db.add(bd)
                db.flush()
            deals_inserted += 1
        except IntegrityError:
            deals_skipped += 1
            continue

        if is_cf:
            if _upsert_cash_flow_tx(db, conn, acct, bd):
                cash_flows_imported += 1
        elif pos_id:
            touched_pos_ids.add(pos_id)

    trades_created = 0
    trades_updated = 0
    orphan_exits: list[str] = []

    # Reconstruct EVERY touched position from its FULL canonical deal history in DB
    for pos_id in sorted(touched_pos_ids):
        pos_deals = (
            db.query(BrokerDeal)
            .filter(
                BrokerDeal.account_id == acct.id,
                BrokerDeal.broker_code == conn.broker_code,
                BrokerDeal.position_id == pos_id,
                BrokerDeal.is_cash_flow.is_(False),
            )
            .all()
        )
        segments = reconstruct_position_lifecycle(pos_deals, broker_code=conn.broker_code)
        if not segments:
            if any(d.entry_type in ("out", "out_by") for d in pos_deals):
                orphan_exits.append(pos_id)
            continue

        for seg in segments:
            dh = _dedup_hash("broker", conn.broker_code, acct.id, seg.external_id)
            existing_trade = db.query(Trade).filter(
                Trade.account_id == acct.id,
                Trade.dedup_hash == dh,
            ).first()
            upgraded_from_legacy = False
            if not existing_trade:
                # Backward-compatible v2.0 -> v3.0 upgrade lookup (prevents duplicating historical MT5 trades!)
                legacy_ext_ids = [f"{conn.broker_code}-deal-{l.deal_id}" for l in seg.legs if ":rev" not in l.deal_id]
                legacy_ext_ids.append(f"{conn.broker_code}-open-{seg.position_id}")
                existing_trade = (
                    db.query(Trade)
                    .filter(
                        Trade.account_id == acct.id,
                        Trade.user_id == conn.user_id,
                        Trade.external_id.in_(legacy_ext_ids),
                    )
                    .first()
                )
                if not existing_trade and seg.segment_key == seg.position_id:
                    existing_trade = (
                        db.query(Trade)
                        .filter(
                            Trade.account_id == acct.id,
                            Trade.user_id == conn.user_id,
                            Trade.notes.like(f"{conn.broker_code.upper()} position #{seg.position_id} %"),
                        )
                        .first()
                    )
                if existing_trade:
                    upgraded_from_legacy = True
            deal_ids_note = ",".join(l.deal_id for l in seg.legs)

            if existing_trade:
                # Preserve user notes, strategy, tags, emotions, mistakes, rating, review_status!
                existing_trade.direction = seg.direction
                existing_trade.status = seg.status
                existing_trade.entry_time = seg.entry_time
                existing_trade.exit_time = seg.exit_time
                existing_trade.entry_price = seg.entry_price
                existing_trade.exit_price = seg.exit_price
                existing_trade.quantity = seg.entry_qty
                existing_trade.open_quantity = seg.open_qty
                existing_trade.commissions = seg.commissions
                existing_trade.fees = seg.fees
                existing_trade.swap_charges = seg.swap_charges
                existing_trade.gross_pnl = seg.gross_pnl
                existing_trade.net_pnl = seg.net_pnl
                existing_trade.holding_duration_seconds = seg.holding_duration_seconds
                existing_trade.external_id = seg.external_id
                existing_trade.dedup_hash = dh  # atomically upgrade legacy hash -> canonical hash
                trade_obj = existing_trade
                trades_updated += 1
            else:
                trade_obj = Trade(
                    user_id=conn.user_id,
                    account_id=acct.id,
                    symbol=seg.symbol,
                    exchange=conn.broker_code.upper(),
                    asset_class="forex",
                    direction=seg.direction,
                    status=seg.status,
                    entry_time=seg.entry_time,
                    exit_time=seg.exit_time,
                    entry_price=seg.entry_price,
                    exit_price=seg.exit_price,
                    quantity=seg.entry_qty,
                    open_quantity=seg.open_qty,
                    contract_multiplier=Decimal("1"),
                    commissions=seg.commissions,
                    fees=seg.fees,
                    swap_charges=seg.swap_charges,
                    gross_pnl=seg.gross_pnl,
                    net_pnl=seg.net_pnl,
                    holding_duration_seconds=seg.holding_duration_seconds,
                    notes=f"{conn.broker_code.upper()} position #{seg.segment_key} (deals: {deal_ids_note})"[:2000],
                    external_id=seg.external_id,
                    dedup_hash=dh,
                    is_synthetic_demo=acct.is_synthetic_demo,
                )
                try:
                    with db.begin_nested():
                        db.add(trade_obj)
                        db.flush()
                    trades_created += 1
                except IntegrityError:
                    trade_obj = db.query(Trade).filter(
                        Trade.account_id == acct.id, Trade.dedup_hash == dh
                    ).first()
                    if not trade_obj:
                        continue
                    trades_updated += 1

            # Remove legacy synthetic ':in'/':out' execution rows when upgrading a v2.0 trade to canonical deals
            if upgraded_from_legacy:
                legacy_exec_ids = [
                    f"{conn.broker_code}-deal-{l.deal_id}:in" for l in seg.legs
                ] + [
                    f"{conn.broker_code}-deal-{l.deal_id}:out" for l in seg.legs
                ] + [
                    f"{conn.broker_code}-open-{seg.position_id}:in"
                ]
                db.query(TradeExecution).filter(
                    TradeExecution.trade_id == trade_obj.id,
                    TradeExecution.external_exec_id.in_(legacy_exec_ids),
                ).delete(synchronize_session=False)

            # Upsert exact canonical TradeExecution legs scoped by (account_id, broker_code, external_exec_id)
            for leg in seg.legs:
                ext_exec_id = f"{conn.broker_code}:deal:{leg.deal_id}"
                existing_exec = db.query(TradeExecution).filter(
                    TradeExecution.account_id == acct.id,
                    TradeExecution.broker_code == conn.broker_code,
                    TradeExecution.external_exec_id == ext_exec_id,
                ).first()
                if existing_exec:
                    existing_exec.trade_id = trade_obj.id
                    existing_exec.execution_role = leg.role
                    existing_exec.price = leg.price
                    existing_exec.quantity = leg.quantity
                    existing_exec.commission = leg.commission
                    existing_exec.fee = leg.fee
                    existing_exec.swap = leg.swap
                else:
                    try:
                        with db.begin_nested():
                            db.add(TradeExecution(
                                user_id=conn.user_id,
                                account_id=acct.id,
                                broker_code=conn.broker_code,
                                trade_id=trade_obj.id,
                                side=leg.side,
                                execution_role=leg.role,
                                executed_at=leg.executed_at,
                                price=leg.price,
                                quantity=leg.quantity,
                                commission=leg.commission,
                                fee=leg.fee,
                                swap=leg.swap,
                                external_exec_id=ext_exec_id,
                                notes=leg.comment[:255],
                            ))
                            db.flush()
                    except IntegrityError:
                        pass

    # Compute durable committed broker-deal cursor (NEVER wall-clock!)
    latest_deal = (
        db.query(BrokerDeal.executed_at, BrokerDeal.broker_deal_id)
        .filter(
            BrokerDeal.account_id == acct.id,
            BrokerDeal.broker_code == conn.broker_code,
        )
        .order_by(BrokerDeal.executed_at.desc(), BrokerDeal.broker_deal_id.desc())
        .first()
    )
    last_committed_deal_at = None
    last_committed_deal_id = None
    if latest_deal and latest_deal[0]:
        ldt = latest_deal[0]
        last_committed_deal_at = (ldt if ldt.tzinfo else ldt.replace(tzinfo=timezone.utc)).isoformat()
        last_committed_deal_id = str(latest_deal[1])

    # Compute oldest open position timestamp for durable incremental cursor
    oldest_open = (
        db.query(Trade.entry_time)
        .filter(
            Trade.account_id == acct.id,
            Trade.user_id == conn.user_id,
            Trade.status.in_(("open", "partial")),
        )
        .order_by(Trade.entry_time.asc())
        .first()
    )
    oldest_open_iso = None
    if oldest_open and oldest_open[0]:
        odt = oldest_open[0]
        oldest_open_iso = (odt if odt.tzinfo else odt.replace(tzinfo=timezone.utc)).isoformat()

    if trades_created or trades_updated or cash_flows_imported:
        recalculate_account_balance(db, acct.id, conn.user_id)
        invalidate_user_cache(conn.user_id)

    return {
        "deals_received": len(raw_deals),
        "deals_inserted": deals_inserted,
        "deals_skipped": deals_skipped,
        "cash_flows_imported": cash_flows_imported,
        "trades_created": trades_created,
        "trades_updated": trades_updated,
        "orphan_exit_positions": orphan_exits,
        "oldest_open_position_at": oldest_open_iso,
        "last_committed_deal_at": last_committed_deal_at,
        "last_committed_deal_id": last_committed_deal_id,
        "warning": (
            f"Orphan exit deal(s) without opening deal for position(s): {', '.join(orphan_exits[:5])}. Expand lookback window."
            if orphan_exits else ""
        ),
    }


def build_broker_reconciliation_report(db: Session, conn: BrokerConnection) -> dict[str, Any]:
    """Produce a full audit-grade reconciliation report comparing canonical broker deals,
    account cash-flow transactions, reconstructed trades, and broker-reported balance."""
    metrics = (conn.settings_json or {}).get("account_metrics") or {}
    broker_bal = to_decimal(metrics.get("balance")) if metrics.get("balance") is not None else None
    broker_eq = to_decimal(metrics.get("equity")) if metrics.get("equity") is not None else None

    if not conn.account_id:
        return {
            "connection_id": conn.id,
            "linked": False,
            "is_reconciled": False,
            "message": "No trading account linked to this broker connection.",
        }

    acct = db.query(TradingAccount).filter(
        TradingAccount.id == conn.account_id, TradingAccount.user_id == conn.user_id
    ).first()
    if not acct:
        return {"connection_id": conn.id, "linked": False, "is_reconciled": False, "message": "Account not found."}

    deals = db.query(BrokerDeal).filter(
        BrokerDeal.account_id == acct.id,
        BrokerDeal.broker_code == conn.broker_code,
    ).all()
    txs = db.query(AccountTransaction).filter(AccountTransaction.account_id == acct.id).all()
    trades = db.query(Trade).filter(Trade.account_id == acct.id, Trade.user_id == conn.user_id).all()

    total_deposits = sum((to_decimal(t.amount) for t in txs if t.tx_type == "deposit"), ZERO)
    total_withdrawals = sum((abs(to_decimal(t.amount)) for t in txs if t.tx_type == "withdrawal"), ZERO)
    total_tx_fees = sum((abs(to_decimal(t.amount)) for t in txs if t.tx_type == "fee"), ZERO)
    total_adjustments = sum((to_decimal(t.amount) for t in txs if t.tx_type == "adjustment"), ZERO)

    trading_deals = [d for d in deals if not d.is_cash_flow]
    cf_deals = [d for d in deals if d.is_cash_flow]

    broker_gross = sum((to_decimal(d.profit) for d in trading_deals), ZERO)
    broker_comm = sum((abs(to_decimal(d.commission)) for d in trading_deals), ZERO)
    broker_fee = sum((abs(to_decimal(d.fee)) for d in trading_deals), ZERO)
    broker_swap = sum((to_decimal(d.swap) for d in trading_deals), ZERO)
    broker_total_trading_net = broker_gross - broker_comm - broker_fee + broker_swap

    journal_realized_net = sum((to_decimal(t.net_pnl) for t in trades if t.status in ("closed", "partial")), ZERO)
    open_position_costs = compute_open_position_costs(db, acct.id, trades)
    broker_realized_net = broker_total_trading_net + open_position_costs
    configured_initial = to_decimal(acct.initial_balance)
    effective_initial = effective_initial_balance(db, acct)
    double_count_prevented = effective_initial != configured_initial
    expected_bal = (
        effective_initial
        + total_deposits
        - total_withdrawals
        - total_tx_fees
        + total_adjustments
        + journal_realized_net
        - open_position_costs
    )
    balance_drift = (broker_bal - expected_bal) if broker_bal is not None else None
    pnl_drift = (broker_realized_net - journal_realized_net) if trading_deals else ZERO

    by_status = defaultdict(int)
    for t in trades:
        by_status[t.status] += 1

    # Commit-derived cursor (never wall-clock)
    latest_deal = max(
        deals,
        key=lambda d: (
            d.executed_at if d.executed_at.tzinfo else d.executed_at.replace(tzinfo=timezone.utc),
            str(d.broker_deal_id).zfill(20),
        ),
    ) if deals else None
    last_committed_at = (
        (latest_deal.executed_at if latest_deal.executed_at.tzinfo else latest_deal.executed_at.replace(tzinfo=timezone.utc)).isoformat()
        if latest_deal else None
    )
    last_committed_id = str(latest_deal.broker_deal_id) if latest_deal else None

    is_reconciled = (abs(balance_drift) <= Decimal("0.02")) if balance_drift is not None else False
    if broker_bal is None:
        recon_status = "missing_broker_balance"
    elif is_reconciled:
        recon_status = "verified"
    elif not cf_deals:
        recon_status = "pending_full_deal_history"
    else:
        recon_status = "drift_detected"

    return {
        "connection_id": conn.id,
        "account_id": acct.id,
        "account_name": acct.name,
        "currency": acct.currency,
        "linked": True,
        "initial_balance": float(q4(effective_initial)),
        "configured_initial_balance": float(q4(configured_initial)),
        "effective_initial_balance": float(q4(effective_initial)),
        "balance_basis": "broker_cash_flow_deals" if double_count_prevented else "configured_initial_balance",
        "initial_balance_double_count_prevented": double_count_prevented,
        "total_deposits": float(q4(total_deposits)),
        "total_withdrawals": float(q4(total_withdrawals)),
        "total_tx_fees": float(q4(total_tx_fees)),
        "total_adjustments": float(q4(total_adjustments)),
        "open_position_costs": float(q4(open_position_costs)),
        "broker_deals_count": len(deals),
        "trading_deals_count": len(trading_deals),
        "cash_flow_deals_count": len(cf_deals),
        "broker_realized_gross_pnl": float(q4(broker_gross)),
        "broker_commissions": float(q4(broker_comm)),
        "broker_fees": float(q4(broker_fee)),
        "broker_swaps": float(q4(broker_swap)),
        "broker_realized_net_pnl": float(q4(broker_realized_net)),
        "journal_realized_net_pnl": float(q4(journal_realized_net)),
        "pnl_drift": float(q4(pnl_drift)),
        "ledger_expected_balance": float(q4(expected_bal)),
        "recorded_account_balance": float(q4(to_decimal(acct.current_balance))),
        "broker_reported_balance": float(q4(broker_bal)) if broker_bal is not None else None,
        "broker_reported_equity": float(q4(broker_eq)) if broker_eq is not None else None,
        "balance_drift": float(q4(balance_drift)) if balance_drift is not None else None,
        "is_reconciled": is_reconciled,
        "reconciliation_status": recon_status,
        "open_positions_count": by_status["open"],
        "partial_positions_count": by_status["partial"],
        "closed_positions_count": by_status["closed"],
        "sync_cursor_at": (conn.settings_json or {}).get("sync_cursor_at") or last_committed_at,
        "last_committed_deal_at": last_committed_at,
        "last_committed_deal_id": last_committed_id,
        "oldest_open_position_at": (conn.settings_json or {}).get("oldest_open_position_at"),
    }
