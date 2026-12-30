"""Phase 14 — Isolated MT5 Multi-Asset Market Data Service.

Strictly read-only & decoupled from Phase 13 trade synchronization and financial reconciliation:
- Supports ALL MT5 timeframes from M1 through MN1.
- Classifies broker instruments (forex, metals, indices, commodities, crypto, cfd, stocks, other)
  while preserving exact broker symbol names, suffixes, contract sizes, currencies, and digits.
- Never substitutes synthetic prices. Explicitly reports live, stale, disconnected, partial, or unavailable.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import math
from typing import Any, Optional

# Canonical MT5 timeframes M1..MN1 (key = EdgeLedger canonical code, value = MT5 constant name + seconds)
MT5_TIMEFRAMES: dict[str, tuple[str, int]] = {
    "1m": ("TIMEFRAME_M1", 60),
    "2m": ("TIMEFRAME_M2", 120),
    "3m": ("TIMEFRAME_M3", 180),
    "4m": ("TIMEFRAME_M4", 240),
    "5m": ("TIMEFRAME_M5", 300),
    "6m": ("TIMEFRAME_M6", 360),
    "10m": ("TIMEFRAME_M10", 600),
    "12m": ("TIMEFRAME_M12", 720),
    "15m": ("TIMEFRAME_M15", 900),
    "20m": ("TIMEFRAME_M20", 1200),
    "30m": ("TIMEFRAME_M30", 1800),
    "1h": ("TIMEFRAME_H1", 3600),
    "2h": ("TIMEFRAME_H2", 7200),
    "3h": ("TIMEFRAME_H3", 10800),
    "4h": ("TIMEFRAME_H4", 14400),
    "6h": ("TIMEFRAME_H6", 21600),
    "8h": ("TIMEFRAME_H8", 28800),
    "12h": ("TIMEFRAME_H12", 43200),
    "1d": ("TIMEFRAME_D1", 86400),
    "1w": ("TIMEFRAME_W1", 604800),
    "1M": ("TIMEFRAME_MN1", 2592000),
}

MT5_TF_ALIASES: dict[str, str] = {
    "M1": "1m", "M2": "2m", "M3": "3m", "M4": "4m", "M5": "5m", "M6": "6m",
    "M10": "10m", "M12": "12m", "M15": "15m", "M20": "20m", "M30": "30m",
    "H1": "1h", "H2": "2h", "H3": "3h", "H4": "4h", "H6": "6h", "H8": "8h", "H12": "12h",
    "D1": "1d", "W1": "1w", "MN1": "1M", "MN": "1M",
    "1m": "1m", "2m": "2m", "3m": "3m", "4m": "4m", "5m": "5m", "6m": "6m",
    "10m": "10m", "12m": "12m", "15m": "15m", "20m": "20m", "30m": "30m",
    "1h": "1h", "2h": "2h", "3h": "3h", "4h": "4h", "6h": "6h", "8h": "8h", "12h": "12h",
    "1d": "1d", "1w": "1w", "1M": "1M",
}

QUOTE_STALE_SECONDS = 15
QUOTE_DISCONNECTED_SECONDS = 60

MARKET_DATA_USAGE_NOTICE = (
    "Prices, spreads, OHLCV bars, and ticks originate directly from your connected MT5 broker terminal. "
    "Market data is displayed strictly for personal trade analysis and journaling; respect your broker's "
    "market-data redistribution terms. Never redistributed publicly."
)


def normalize_mt5_timeframe(tf: str) -> str:
    raw = (tf or "").strip()
    if raw in MT5_TF_ALIASES:
        return MT5_TF_ALIASES[raw]
    up = raw.upper()
    if up in MT5_TF_ALIASES:
        return MT5_TF_ALIASES[up]
    lo = raw.lower()
    if lo in MT5_TF_ALIASES:
        return MT5_TF_ALIASES[lo]
    raise ValueError(f"Unsupported MT5 timeframe {tf!r}. Supported: M1..MN1 (e.g. 1m, 5m, 15m, 1h, 4h, 1d, 1w, 1M).")


def timeframe_seconds(tf: str) -> int:
    canon = normalize_mt5_timeframe(tf)
    return MT5_TIMEFRAMES[canon][1]


def classify_mt5_asset_class(symbol: str, path: str = "", description: str = "") -> str:
    """Classify broker instrument into standard multi-asset category without altering symbol string."""
    s = (symbol or "").upper()
    p = (path or "").lower()
    d = (description or "").lower()
    combined = f"{p} {d}"

    if any(k in s for k in ("XAU", "XAG", "GOLD", "SILVER", "XPT", "XPD")) or any(k in combined for k in ("metal", "gold", "silver", "platinum", "palladium")):
        return "metals"
    if any(k in combined for k in ("crypto", "bitcoin", "ethereum", "solana", "ripple")) or any(s.startswith(k) for k in ("BTC", "ETH", "SOL", "XRP", "LTC", "ADA", "DOGE", "BNB")):
        return "crypto"
    if any(k in combined for k in ("share", "stock", "equit", "etf")):
        return "stocks"
    if any(k in combined for k in ("indic", "index", "sp500", "nasdaq", "dow jones", "dax", "ftse", "nikkei")) or any(s.startswith(k) for k in ("US30", "US500", "NAS100", "USTEC", "SPX", "GER40", "DE40", "UK100", "JP225", "HK50", "FRA40", "AUS200", "DJ30")):
        return "indices"
    if any(k in combined for k in ("commodit", "energ", "oil", "crude", "brent", "wti", "natural gas", "coffee", "copper")) or any(s.startswith(k) for k in ("WTI", "BRENT", "CL-", "NGAS", "USO", "UKO", "XTI", "XBR")):
        return "commodities"
    if "forex" in p or "fx" in p or (len(s) >= 6 and s[:6].isalpha() and all(s[i:i+3] in {"EUR", "USD", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "CNH", "SGD", "HKD", "ZAR", "MXN", "TRY", "SEK", "NOK", "PLN", "CZK", "HUF", "INR"} for i in (0, 3))):
        return "forex"
    if "nyse" in combined:
        return "stocks"
    if "cfd" in combined:
        return "cfd"
    return "other"


def is_quote_stale(quote_time: Optional[datetime], now: Optional[datetime] = None) -> tuple[str, Optional[float]]:
    """Return `(feed_state, age_seconds)` where feed_state in {'live','stale','disconnected','unavailable'}."""
    if quote_time is None:
        return "unavailable", None
    now_dt = now or datetime.now(timezone.utc)
    qt = quote_time if quote_time.tzinfo else quote_time.replace(tzinfo=timezone.utc)
    age = max(0.0, (now_dt - qt).total_seconds())
    if age <= QUOTE_STALE_SECONDS:
        return "live", round(age, 1)
    if age <= QUOTE_DISCONNECTED_SECONDS:
        return "stale", round(age, 1)
    return "disconnected", round(age, 1)


def is_market_likely_open(asset_class: str, trade_mode: int, quote_time: Optional[datetime]) -> bool:
    """Honest market-open indicator combining MT5 trade_mode + asset hours + recent tick freshness."""
    # MT5 SYMBOL_TRADE_MODE_DISABLED = 0
    if int(trade_mode) == 0:
        return False
    if quote_time is not None:
        state, age = is_quote_stale(quote_time)
        if state == "live":
            return True
        if asset_class == "crypto":
            return True
        if age is not None and age > 600:
            # No tick in 10+ minutes on FX/metals/indices -> check weekend UTC closure
            now_utc = datetime.now(timezone.utc)
            wd = now_utc.weekday()  # Mon=0 .. Sun=6
            if wd == 5 or (wd == 4 and now_utc.hour >= 22) or (wd == 6 and now_utc.hour < 21):
                return False
            return False
    if asset_class == "crypto":
        return True
    now_utc = datetime.now(timezone.utc)
    wd = now_utc.weekday()
    if wd == 5 or (wd == 4 and now_utc.hour >= 22) or (wd == 6 and now_utc.hour < 21):
        return False
    return True


def parse_utc_timestamp(raw: Any) -> Optional[datetime]:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, (int, float)):
        val = float(raw)
        if not math.isfinite(val) or val <= 0:
            return None
        # Distinguish ms vs seconds
        if val > 1e12:
            val /= 1000.0
        return datetime.fromtimestamp(val, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def safe_pos_decimal(raw: Any, default: Optional[Decimal] = None) -> Optional[Decimal]:
    if raw is None or raw == "":
        return default
    try:
        f = float(raw)
        if not math.isfinite(f):
            return default
        return Decimal(str(raw))
    except Exception:
        return default
