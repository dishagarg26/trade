"""Generic CSV/Excel trade importer with auto column detection, validation,
duplicate detection, time zone normalization, and automatic trade reconstruction."""
from __future__ import annotations

import hashlib
import io
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd

from app.services.math_engine import compute_single_trade_metrics, to_decimal

# Canonical field -> candidate column header synonyms (lowercase)
COLUMN_SYNONYMS: dict[str, list[str]] = {
    "symbol": ["symbol", "ticker", "instrument", "tradingsymbol", "pair", "market", "contract", "scrip"],
    "direction": ["direction", "side", "type", "action", "trade_type", "buy/sell", "b/s"],
    "entry_time": ["entry_time", "open_time", "entry date", "entry_date", "date", "time", "timestamp", "order_execution_time", "trade_date"],
    "exit_time": ["exit_time", "close_time", "exit date", "exit_date", "closed_at"],
    "entry_price": ["entry_price", "open_price", "price", "avg_price", "buy_price", "fill_price", "trade_price"],
    "exit_price": ["exit_price", "close_price", "sell_price", "avg_exit_price"],
    "quantity": ["quantity", "qty", "size", "volume", "lots", "contracts", "shares", "amount"],
    "commissions": ["commission", "commissions", "brokerage"],
    "fees": ["fee", "fees", "charges", "taxes", "stt"],
    "swap_charges": ["swap", "swap_charges", "financing", "funding"],
    "stop_loss": ["stop_loss", "sl", "stop", "s/l"],
    "profit_target": ["profit_target", "take_profit", "tp", "target", "t/p"],
    "asset_class": ["asset_class", "asset", "segment", "category", "instrument_type"],
    "exchange": ["exchange", "venue"],
    "contract_multiplier": ["multiplier", "contract_multiplier", "lot_size"],
    "notes": ["notes", "comment", "comments", "description"],
    "external_id": ["order_id", "trade_id", "ticket", "id", "exec_id", "fill_id"],
    "pnl": ["pnl", "profit", "net_pnl", "realized_pnl", "profit/loss"],
}

CANONICAL_FIELDS = [
    {"key": "symbol", "label": "Symbol", "required": True},
    {"key": "direction", "label": "Direction / Side (Long/Short/Buy/Sell)", "required": True},
    {"key": "entry_time", "label": "Entry Timestamp", "required": True},
    {"key": "entry_price", "label": "Entry Price", "required": True},
    {"key": "quantity", "label": "Quantity", "required": True},
    {"key": "exit_time", "label": "Exit Timestamp", "required": False},
    {"key": "exit_price", "label": "Exit Price", "required": False},
    {"key": "commissions", "label": "Commissions", "required": False},
    {"key": "fees", "label": "Fees / Charges", "required": False},
    {"key": "swap_charges", "label": "Swap / Financing", "required": False},
    {"key": "stop_loss", "label": "Stop Loss", "required": False},
    {"key": "profit_target", "label": "Profit Target", "required": False},
    {"key": "asset_class", "label": "Asset Class", "required": False},
    {"key": "exchange", "label": "Exchange", "required": False},
    {"key": "contract_multiplier", "label": "Contract Multiplier", "required": False},
    {"key": "external_id", "label": "External Trade/Order ID", "required": False},
    {"key": "notes", "label": "Notes", "required": False},
]


def read_tabular_file(content: bytes, filename: str) -> pd.DataFrame:
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xls"):
        df = pd.read_excel(io.BytesIO(content))
    else:
        # Try UTF-8-SIG then Latin-1 fallback
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1", errors="replace")
        df = pd.read_csv(io.StringIO(text))
    df.columns = [str(c).strip() for c in df.columns]
    df = df.dropna(how="all").reset_index(drop=True)
    return df


def auto_detect_mapping(columns: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    used_cols: set[str] = set()
    lower_map = {c.lower().strip().replace("-", "_"): c for c in columns}
    for field, synonyms in COLUMN_SYNONYMS.items():
        # Exact match first
        for syn in synonyms:
            norm = syn.lower().replace("-", "_")
            if norm in lower_map and lower_map[norm] not in used_cols:
                mapping[field] = lower_map[norm]
                used_cols.add(lower_map[norm])
                break
        if field in mapping:
            continue
        # Substring match fallback
        for syn in synonyms:
            for col_norm, col_orig in lower_map.items():
                if col_orig in used_cols:
                    continue
                if syn.replace("_", " ") in col_norm.replace("_", " "):
                    mapping[field] = col_orig
                    used_cols.add(col_orig)
                    break
            if field in mapping:
                break
    return mapping


def parse_timestamp(val: Any, source_tz: str = "UTC") -> Optional[datetime]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, pd.Timestamp):
        dt = val.to_pydatetime()
    elif isinstance(val, datetime):
        dt = val
    else:
        s = str(val).strip()
        if not s:
            return None
        try:
            parsed = pd.to_datetime(s, errors="raise")
            dt = parsed.to_pydatetime()
        except Exception:
            return None
    if dt.tzinfo is None:
        try:
            tz = ZoneInfo(source_tz)
        except Exception:
            tz = timezone.utc
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(timezone.utc)


def normalize_direction(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s in ("long", "buy", "b", "bot", "buy_long"):
        return "long"
    if s in ("short", "sell", "s", "sld", "sell_short"):
        return "short"
    return None


def normalize_asset_class(raw: Any) -> str:
    if raw is None:
        return "stocks"
    s = str(raw).strip().lower()
    if any(k in s for k in ("crypto", "btc", "eth", "perp", "usdt")):
        return "crypto"
    if any(k in s for k in ("forex", "fx", "currency")):
        return "forex"
    if any(k in s for k in ("fut", "nfo_fut")):
        return "futures"
    if any(k in s for k in ("opt", "ce", "pe", "call", "put")):
        return "options"
    if any(k in s for k in ("cfd",)):
        return "cfd"
    if any(k in s for k in ("nse", "bse", "inr", "indian")):
        return "indian_equity"
    return "stocks"


def make_dedup_hash(
    account_id: str,
    symbol: str,
    direction: str,
    entry_time: datetime,
    entry_price: Decimal,
    quantity: Decimal,
    external_id: Optional[str] = None,
) -> str:
    parts = [
        account_id,
        symbol.upper().strip(),
        direction,
        entry_time.isoformat(),
        str(entry_price.normalize()),
        str(quantity.normalize()),
        (external_id or "").strip(),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def safe_decimal(val: Any, default: Optional[Decimal] = None) -> Optional[Decimal]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    s = str(val).strip().replace(",", "").replace("$", "").replace("₹", "").replace("€", "")
    if not s:
        return default
    try:
        return Decimal(s)
    except InvalidOperation:
        return default


def infer_session(dt_utc: datetime, asset_class: str) -> str:
    if asset_class in ("indian_equity", "indian_fno"):
        hour = (dt_utc.hour + 5) % 24
        return "indian_morning" if hour < 12 else "indian_afternoon"
    h = dt_utc.hour
    if 0 <= h < 7:
        return "asian"
    if 7 <= h < 13:
        return "london"
    if 13 <= h < 21:
        return "new_york"
    return "post_market"


def parse_and_validate_rows(
    df: pd.DataFrame,
    mapping: dict[str, str],
    account_id: str,
    source_tz: str = "UTC",
    default_asset_class: str = "stocks",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (valid_trade_dicts, error_dicts)."""
    valid: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def _get(row: pd.Series, field: str) -> Any:
        col = mapping.get(field)
        if col and col in row.index:
            val = row[col]
            if isinstance(val, float) and pd.isna(val):
                return None
            return val
        return None

    for idx, row in df.iterrows():
        row_num = int(idx) + 2  # 1-based including header
        symbol_raw = _get(row, "symbol")
        if not symbol_raw or not str(symbol_raw).strip():
            errors.append({"row": row_num, "error": "Missing symbol"})
            continue
        symbol = str(symbol_raw).strip().upper()

        direction = normalize_direction(_get(row, "direction"))
        if not direction:
            errors.append({"row": row_num, "error": f"Invalid direction/side: {_get(row, 'direction')}"})
            continue

        entry_time = parse_timestamp(_get(row, "entry_time"), source_tz)
        if not entry_time:
            errors.append({"row": row_num, "error": f"Invalid entry timestamp: {_get(row, 'entry_time')}"})
            continue

        entry_price = safe_decimal(_get(row, "entry_price"))
        if entry_price is None or entry_price <= 0:
            errors.append({"row": row_num, "error": f"Invalid entry price: {_get(row, 'entry_price')}"})
            continue

        quantity = safe_decimal(_get(row, "quantity"))
        if quantity is None or quantity <= 0:
            errors.append({"row": row_num, "error": f"Invalid quantity: {_get(row, 'quantity')}"})
            continue

        exit_time_raw = _get(row, "exit_time")
        exit_time = parse_timestamp(exit_time_raw, source_tz) if exit_time_raw else None
        exit_price = safe_decimal(_get(row, "exit_price"))
        commissions = abs(safe_decimal(_get(row, "commissions"), Decimal("0")) or Decimal("0"))
        fees = abs(safe_decimal(_get(row, "fees"), Decimal("0")) or Decimal("0"))
        swap = safe_decimal(_get(row, "swap_charges"), Decimal("0")) or Decimal("0")
        stop_loss = safe_decimal(_get(row, "stop_loss"))
        profit_target = safe_decimal(_get(row, "profit_target"))
        mult = safe_decimal(_get(row, "contract_multiplier"), Decimal("1")) or Decimal("1")
        asset_class = (
            normalize_asset_class(_get(row, "asset_class"))
            if mapping.get("asset_class") and _get(row, "asset_class")
            else default_asset_class
        )
        exchange = str(_get(row, "exchange") or "").strip().upper()
        notes = str(_get(row, "notes") or "").strip()
        external_id = str(_get(row, "external_id") or "").strip() or None

        metrics = compute_single_trade_metrics(
            direction=direction,
            entry_price=entry_price,
            exit_price=exit_price,
            quantity=quantity,
            contract_multiplier=mult,
            stop_loss=stop_loss,
            profit_target=profit_target,
            commissions=commissions,
            fees=fees,
            swap_charges=swap,
            entry_time=entry_time,
            exit_time=exit_time,
        )

        valid.append({
            "symbol": symbol,
            "exchange": exchange,
            "asset_class": asset_class,
            "direction": direction,
            "entry_time": entry_time,
            "exit_time": exit_time if exit_price is not None else None,
            "entry_price": entry_price,
            "exit_price": exit_price,
            "quantity": quantity,
            "open_quantity": metrics["open_quantity"],
            "contract_multiplier": mult,
            "stop_loss": stop_loss,
            "profit_target": profit_target,
            "commissions": commissions,
            "fees": fees,
            "swap_charges": swap,
            "gross_pnl": metrics["gross_pnl"],
            "net_pnl": metrics["net_pnl"],
            "roi_percent": metrics["roi_percent"],
            "initial_risk": metrics["initial_risk"],
            "planned_rr": metrics["planned_rr"],
            "r_multiple": metrics["r_multiple"],
            "holding_duration_seconds": metrics["holding_duration_seconds"],
            "status": metrics["status"],
            "trading_session": infer_session(entry_time, asset_class),
            "notes": notes,
            "external_id": external_id,
            "dedup_hash": make_dedup_hash(account_id, symbol, direction, entry_time, entry_price, quantity, external_id),
        })

    return valid, errors
