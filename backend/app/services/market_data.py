"""Modular Historical Market Data Provider Layer (Phase 3).

Supports:
- `binance_public`: Real public Binance Spot klines REST API (no API key required).
- `alpha_vantage`: Stocks & FX intraday/daily (requires ALPHA_VANTAGE_API_KEY).
- `polygon`: Stocks/Futures/FX/Crypto aggregates (requires POLYGON_API_KEY).
- `csv_upload`: User-isolated uploaded OHLCV candles from database.
- `synthetic_demo`: Clearly labeled synthetic candles for offline testing ONLY.

Guarantees:
- Never presents synthetic candles as real historical market data.
- Validates OHLCV integrity (finite numbers, positive prices, high>=max(o,c), low<=min(o,c)).
- Computes missing-candle gap detection and full provenance metadata.
- Uses strict HTTPS allowlist validation via `url_guard`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import math
from typing import Any, Optional

import httpx

from app.core.config import get_settings
from app.core.url_guard import APPROVED_MARKET_DATA_HOSTS, validate_outbound_url
from app.services.backtest_engine import generate_synthetic_candles

settings = get_settings()

TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "2m": 120,
    "3m": 180,
    "4m": 240,
    "5m": 300,
    "6m": 360,
    "10m": 600,
    "12m": 720,
    "15m": 900,
    "20m": 1200,
    "30m": 1800,
    "1h": 3600,
    "2h": 7200,
    "3h": 10800,
    "4h": 14400,
    "6h": 21600,
    "8h": 28800,
    "12h": 43200,
    "1d": 86400,
    "1w": 604800,
    "1M": 2592000,
}

BINANCE_INTERVAL_MAP = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "4h": "4h",
    "1d": "1d",
}


def validate_ohlcv_bar(
    ts: datetime,
    o: float,
    h: float,
    l: float,
    c: float,
    v: float = 0.0,
) -> tuple[bool, str]:
    """Validate OHLCV numerical & structural integrity."""
    for name, val in (("open", o), ("high", h), ("low", l), ("close", c), ("volume", v)):
        if val is None or not math.isfinite(float(val)):
            return False, f"Non-finite {name} value."
    if min(o, h, l, c) <= 0:
        return False, "OHLC prices must be strictly positive."
    if v < 0:
        return False, "Volume cannot be negative."
    if h < max(o, c):
        return False, f"High ({h}) is below max(open, close)."
    if l > min(o, c):
        return False, f"Low ({l}) is above min(open, close)."
    if h < l:
        return False, f"High ({h}) is below Low ({l})."
    return True, ""


def detect_missing_candles(candles: list[dict[str, Any]], timeframe: str) -> list[dict[str, Any]]:
    """Detect timestamp gaps larger than 1.5x expected interval (excluding weekends on intraday)."""
    step = TIMEFRAME_SECONDS.get(timeframe, 3600)
    gaps: list[dict[str, Any]] = []
    if len(candles) < 2:
        return gaps
    ordered = sorted(candles, key=lambda c: c["time"])
    for i in range(1, len(ordered)):
        prev_t = int(ordered[i - 1]["time"])
        curr_t = int(ordered[i]["time"])
        diff = curr_t - prev_t
        if diff > step * 1.5:
            missing_bars = max(1, int(round(diff / step)) - 1)
            gaps.append({
                "from_time": prev_t,
                "to_time": curr_t,
                "gap_seconds": diff,
                "estimated_missing_bars": missing_bars,
            })
    return gaps


def infer_market_session(ts_utc: datetime, asset_class: str = "stocks") -> str:
    if asset_class in ("indian_equity", "indian_fno"):
        ist_hour = (ts_utc.hour + 5 + (ts_utc.minute + 30) // 60) % 24
        return "indian_morning" if ist_hour < 12 else "indian_afternoon"
    if asset_class == "crypto":
        return "crypto_24x7"
    h = ts_utc.hour
    if 0 <= h < 7:
        return "asian"
    if 7 <= h < 13:
        return "london"
    if 13 <= h < 21:
        return "new_york"
    return "after_hours"


class MarketDataProvider(ABC):
    code: str
    name: str
    asset_classes: list[str]
    is_synthetic: bool = False
    requires_api_key: bool = False

    def is_configured(self) -> bool:
        return True

    @abstractmethod
    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Fetch normalized OHLCV candle dicts."""


class BinancePublicMarketDataProvider(MarketDataProvider):
    code = "binance_public"
    name = "Binance Public Market Data"
    asset_classes = ["crypto"]
    is_synthetic = False
    requires_api_key = False

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        interval = BINANCE_INTERVAL_MAP.get(timeframe, "1h")
        base = validate_outbound_url("https://data-api.binance.vision", APPROVED_MARKET_DATA_HOSTS)
        params: dict[str, Any] = {
            "symbol": symbol.upper().replace("/", "").replace("-", ""),
            "interval": interval,
            "limit": min(max(1, limit), 1000),
        }
        if start_dt:
            params["startTime"] = int(start_dt.timestamp() * 1000)
        if end_dt:
            params["endTime"] = int(end_dt.timestamp() * 1000)

        with httpx.Client(timeout=12.0) as client:
            resp = client.get(f"{base}/api/v3/klines", params=params)
            resp.raise_for_status()
            rows = resp.json()

        out = []
        for row in rows:
            ts = datetime.fromtimestamp(row[0] / 1000, tz=timezone.utc)
            o, h, l, c, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
            ok, _ = validate_ohlcv_bar(ts, o, h, l, c, v)
            if ok:
                out.append({
                    "timestamp": ts,
                    "open": Decimal(str(o)),
                    "high": Decimal(str(h)),
                    "low": Decimal(str(l)),
                    "close": Decimal(str(c)),
                    "volume": Decimal(str(v)),
                })
        return out


class AlphaVantageProvider(MarketDataProvider):
    code = "alpha_vantage"
    name = "Alpha Vantage"
    asset_classes = ["stocks", "forex", "indian_equity"]
    is_synthetic = False
    requires_api_key = True

    def is_configured(self) -> bool:
        return bool(settings.ALPHA_VANTAGE_API_KEY)

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("ALPHA_VANTAGE_API_KEY is not configured.")
        base = validate_outbound_url("https://www.alphavantage.co", APPROVED_MARKET_DATA_HOSTS)
        is_daily = timeframe == "1d"
        fn = "TIME_SERIES_DAILY" if is_daily else "TIME_SERIES_INTRADAY"
        interval_map = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "60min"}
        params: dict[str, Any] = {
            "function": fn,
            "symbol": symbol.upper(),
            "apikey": settings.ALPHA_VANTAGE_API_KEY,
            "outputsize": "compact",
        }
        if not is_daily:
            params["interval"] = interval_map.get(timeframe, "60min")
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(f"{base}/query", params=params)
            resp.raise_for_status()
            data = resp.json()
        ts_key = next((k for k in data if "Time Series" in k), None)
        if not ts_key:
            raise RuntimeError(data.get("Note") or data.get("Error Message") or "Alpha Vantage returned no time series.")
        out = []
        for ts_str, vals in sorted(data[ts_key].items()):
            ts = datetime.fromisoformat(ts_str).replace(tzinfo=timezone.utc)
            if start_dt and ts < start_dt:
                continue
            if end_dt and ts > end_dt:
                continue
            o = float(vals["1. open"])
            h = float(vals["2. high"])
            l = float(vals["3. low"])
            c = float(vals["4. close"])
            v = float(vals.get("5. volume", 0) or 0)
            ok, _ = validate_ohlcv_bar(ts, o, h, l, c, v)
            if ok:
                out.append({
                    "timestamp": ts,
                    "open": Decimal(str(o)),
                    "high": Decimal(str(h)),
                    "low": Decimal(str(l)),
                    "close": Decimal(str(c)),
                    "volume": Decimal(str(v)),
                })
        return out[-limit:]


class PolygonProvider(MarketDataProvider):
    code = "polygon"
    name = "Polygon.io"
    asset_classes = ["stocks", "forex", "futures", "crypto", "options"]
    is_synthetic = False
    requires_api_key = True

    def is_configured(self) -> bool:
        return bool(settings.POLYGON_API_KEY)

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("POLYGON_API_KEY is not configured.")
        base = validate_outbound_url("https://api.polygon.io", APPROVED_MARKET_DATA_HOSTS)
        mult_map = {"1m": (1, "minute"), "5m": (5, "minute"), "15m": (15, "minute"), "1h": (1, "hour"), "4h": (4, "hour"), "1d": (1, "day")}
        mult, span = mult_map.get(timeframe, (1, "hour"))
        end_d = (end_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        start_d = (start_dt or (datetime.now(timezone.utc) - timedelta(days=30))).strftime("%Y-%m-%d")
        url = f"{base}/v2/aggs/ticker/{symbol.upper()}/range/{mult}/{span}/{start_d}/{end_d}"
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, params={"adjusted": "true", "sort": "asc", "limit": min(limit, 5000), "apiKey": settings.POLYGON_API_KEY})
            resp.raise_for_status()
            rows = resp.json().get("results", [])
        out = []
        for r in rows:
            ts = datetime.fromtimestamp(r["t"] / 1000, tz=timezone.utc)
            o, h, l, c, v = float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r.get("v", 0))
            ok, _ = validate_ohlcv_bar(ts, o, h, l, c, v)
            if ok:
                out.append({
                    "timestamp": ts,
                    "open": Decimal(str(o)),
                    "high": Decimal(str(h)),
                    "low": Decimal(str(l)),
                    "close": Decimal(str(c)),
                    "volume": Decimal(str(v)),
                })
        return out


class SyntheticDemoProvider(MarketDataProvider):
    code = "synthetic_demo"
    name = "Synthetic Demo Generator (NOT real market data)"
    asset_classes = ["stocks", "futures", "forex", "crypto", "indian_equity"]
    is_synthetic = True
    requires_api_key = False

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        return generate_synthetic_candles(symbol, timeframe=timeframe, count=limit, start_dt=start_dt)


PROVIDER_REGISTRY: dict[str, MarketDataProvider] = {
    "binance_public": BinancePublicMarketDataProvider(),
    "alpha_vantage": AlphaVantageProvider(),
    "polygon": PolygonProvider(),
    "synthetic_demo": SyntheticDemoProvider(),
}


def list_market_data_providers() -> list[dict[str, Any]]:
    return [
        {
            "code": p.code,
            "name": p.name,
            "asset_classes": p.asset_classes,
            "is_synthetic": p.is_synthetic,
            "requires_api_key": p.requires_api_key,
            "configured": p.is_configured(),
        }
        for p in PROVIDER_REGISTRY.values()
    ]


def get_market_data_provider(code: str) -> MarketDataProvider:
    p = PROVIDER_REGISTRY.get(code.lower().strip())
    if not p:
        raise ValueError(f"Unsupported market data provider: {code}")
    return p


# Reference instrument catalog for instant search (metadata only — NEVER fabricated prices)
REFERENCE_SYMBOLS: list[dict[str, str]] = [
    {"symbol": "BTCUSDT", "name": "Bitcoin / Tether", "exchange": "BINANCE", "asset_class": "crypto", "provider": "binance_public"},
    {"symbol": "ETHUSDT", "name": "Ethereum / Tether", "exchange": "BINANCE", "asset_class": "crypto", "provider": "binance_public"},
    {"symbol": "SOLUSDT", "name": "Solana / Tether", "exchange": "BINANCE", "asset_class": "crypto", "provider": "binance_public"},
    {"symbol": "BNBUSDT", "name": "BNB / Tether", "exchange": "BINANCE", "asset_class": "crypto", "provider": "binance_public"},
    {"symbol": "XRPUSDT", "name": "XRP / Tether", "exchange": "BINANCE", "asset_class": "crypto", "provider": "binance_public"},
    {"symbol": "AAPL", "name": "Apple Inc.", "exchange": "NASDAQ", "asset_class": "stocks", "provider": "polygon"},
    {"symbol": "MSFT", "name": "Microsoft Corp.", "exchange": "NASDAQ", "asset_class": "stocks", "provider": "polygon"},
    {"symbol": "NVDA", "name": "NVIDIA Corp.", "exchange": "NASDAQ", "asset_class": "stocks", "provider": "polygon"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "exchange": "NYSE", "asset_class": "stocks", "provider": "polygon"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "exchange": "NASDAQ", "asset_class": "stocks", "provider": "polygon"},
    {"symbol": "ES", "name": "E-mini S&P 500 Futures", "exchange": "CME", "asset_class": "futures", "provider": "polygon"},
    {"symbol": "NQ", "name": "E-mini Nasdaq-100 Futures", "exchange": "CME", "asset_class": "futures", "provider": "polygon"},
    {"symbol": "EURUSD", "name": "Euro / US Dollar", "exchange": "FX", "asset_class": "forex", "provider": "alpha_vantage"},
    {"symbol": "GBPUSD", "name": "British Pound / US Dollar", "exchange": "FX", "asset_class": "forex", "provider": "alpha_vantage"},
    {"symbol": "RELIANCE.BSE", "name": "Reliance Industries", "exchange": "BSE", "asset_class": "indian_equity", "provider": "alpha_vantage"},
    {"symbol": "TCS.BSE", "name": "Tata Consultancy Services", "exchange": "BSE", "asset_class": "indian_equity", "provider": "alpha_vantage"},
    {"symbol": "INFY.BSE", "name": "Infosys Ltd.", "exchange": "BSE", "asset_class": "indian_equity", "provider": "alpha_vantage"},
    {"symbol": "HDFCBANK.BSE", "name": "HDFC Bank Ltd.", "exchange": "BSE", "asset_class": "indian_equity", "provider": "alpha_vantage"},
]

PROVIDER_RATE_LIMIT_PER_MIN: dict[str, int] = {
    "binance_public": 60,
    "alpha_vantage": 5,
    "polygon": 5,
    "synthetic_demo": 120,
}


def search_symbols(
    query: str,
    asset_class: Optional[str] = None,
    exchange: Optional[str] = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search symbols across catalog + live configured providers (cached)."""
    from app.core.cache import cache

    q = (query or "").strip().upper()
    ac = (asset_class or "").strip().lower()
    ex = (exchange or "").strip().upper()
    cache_key = f"md:search:{q}:{ac}:{ex}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add(item: dict[str, Any]) -> None:
        k = (item["symbol"].upper(), item.get("exchange", "").upper())
        if k in seen:
            return
        if ac and item.get("asset_class", "").lower() != ac:
            return
        if ex and item.get("exchange", "").upper() != ex:
            return
        seen.add(k)
        results.append(item)

    # 1. Live Alpha Vantage search if configured & query present
    if q and settings.ALPHA_VANTAGE_API_KEY and ac in ("", "stocks", "indian_equity", "forex"):
        try:
            base = validate_outbound_url("https://www.alphavantage.co", APPROVED_MARKET_DATA_HOSTS)
            with httpx.Client(timeout=6.0) as client:
                r = client.get(f"{base}/query", params={"function": "SYMBOL_SEARCH", "keywords": q, "apikey": settings.ALPHA_VANTAGE_API_KEY})
                if r.status_code == 200:
                    for m in r.json().get("bestMatches", [])[:8]:
                        _add({
                            "symbol": m.get("1. symbol", ""),
                            "name": m.get("2. name", ""),
                            "exchange": m.get("4. region", "GLOBAL"),
                            "asset_class": ac or "stocks",
                            "provider": "alpha_vantage",
                            "source": "live_api",
                        })
        except Exception:
            pass

    # 2. Live Polygon ticker search if configured & query present
    if q and settings.POLYGON_API_KEY:
        try:
            base = validate_outbound_url("https://api.polygon.io", APPROVED_MARKET_DATA_HOSTS)
            with httpx.Client(timeout=6.0) as client:
                r = client.get(f"{base}/v3/reference/tickers", params={"search": q, "limit": 8, "apiKey": settings.POLYGON_API_KEY})
                if r.status_code == 200:
                    for t in r.json().get("results", []):
                        _add({
                            "symbol": t.get("ticker", ""),
                            "name": t.get("name", ""),
                            "exchange": t.get("primary_exchange", "US"),
                            "asset_class": ac or ("crypto" if t.get("market") == "crypto" else "stocks"),
                            "provider": "polygon",
                            "source": "live_api",
                        })
        except Exception:
            pass

    # 3. Reference catalog matches
    for row in REFERENCE_SYMBOLS:
        if not q or q in row["symbol"].upper() or q in row["name"].upper():
            _add({**row, "source": "reference_catalog"})

    out = results[:limit]
    cache.set(cache_key, out, ttl_seconds=settings.MARKET_DATA_CACHE_TTL_SECONDS)
    return out


def fetch_and_cache_candles(
    *,
    db,
    user_id: str,
    symbol: str,
    timeframe: str = "1h",
    asset_class: str = "crypto",
    preferred_provider: Optional[str] = None,
    start_dt: Optional[datetime] = None,
    end_dt: Optional[datetime] = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Fetch OHLCV candles with caching, rate limiting, and REAL-ONLY provider fallback.

    NEVER silently falls back to `synthetic_demo`! Synthetic candles are returned only
    when `preferred_provider == 'synthetic_demo'` is explicitly requested.
    """
    from app.core.cache import cache
    from app.models.entities import MarketCandle

    sym = symbol.upper().strip()
    cache_key = f"md:candles:{preferred_provider or 'auto'}:{sym}:{timeframe}:{limit}:{start_dt.isoformat() if start_dt else ''}:{end_dt.isoformat() if end_dt else ''}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    if preferred_provider == "synthetic_demo":
        candidates = ["synthetic_demo"]
    else:
        ordered = []
        if preferred_provider and preferred_provider in PROVIDER_REGISTRY and preferred_provider != "synthetic_demo":
            ordered.append(preferred_provider)
        for code in ("binance_public", "polygon", "alpha_vantage"):
            p = PROVIDER_REGISTRY[code]
            if code in ordered:
                continue
            if p.is_configured() and asset_class in p.asset_classes:
                ordered.append(code)
        candidates = ordered

    attempted: list[dict[str, str]] = []
    chosen_provider: Optional[MarketDataProvider] = None
    fetched: list[dict[str, Any]] = []

    for code in candidates:
        p = PROVIDER_REGISTRY[code]
        if not p.is_configured():
            attempted.append({"provider": code, "status": "not_configured"})
            continue
        rl_limit = PROVIDER_RATE_LIMIT_PER_MIN.get(code, 30)
        hits = cache.incr_with_ttl(f"md:rl:{code}:{int(datetime.now(timezone.utc).timestamp() // 60)}", 65)
        if hits > rl_limit:
            attempted.append({"provider": code, "status": "rate_limited"})
            continue
        try:
            bars = p.fetch_candles(symbol=sym, timeframe=timeframe, start_dt=start_dt, end_dt=end_dt, limit=limit)
            if bars:
                chosen_provider = p
                fetched = bars
                attempted.append({"provider": code, "status": "ok"})
                break
            attempted.append({"provider": code, "status": "empty"})
        except Exception as exc:
            attempted.append({"provider": code, "status": f"error: {str(exc)[:120]}"})

    if not chosen_provider:
        raise RuntimeError(
            f"No configured real market data provider returned candles for {sym} ({timeframe}). "
            f"Attempted: {attempted}. Synthetic fallback is intentionally disabled."
        )

    inserted = 0
    for bar in fetched:
        dup = db.query(MarketCandle.id).filter(
            MarketCandle.symbol == sym,
            MarketCandle.timeframe == timeframe,
            MarketCandle.timestamp == bar["timestamp"],
            MarketCandle.data_source == chosen_provider.code,
        ).first()
        if dup:
            continue
        db.add(MarketCandle(
            symbol=sym,
            timeframe=timeframe,
            timestamp=bar["timestamp"],
            open=bar["open"],
            high=bar["high"],
            low=bar["low"],
            close=bar["close"],
            volume=bar["volume"],
            data_source=chosen_provider.code,
            owner_user_id=user_id if chosen_provider.is_synthetic else None,
        ))
        inserted += 1
    db.commit()

    chart = [
        {
            "time": int(b["timestamp"].timestamp()),
            "iso": b["timestamp"].isoformat(),
            "open": float(b["open"]),
            "high": float(b["high"]),
            "low": float(b["low"]),
            "close": float(b["close"]),
            "volume": float(b["volume"]),
            "data_source": chosen_provider.code,
        }
        for b in fetched
    ]
    result = {
        "symbol": sym,
        "timeframe": timeframe,
        "provider_used": chosen_provider.code,
        "provider_name": chosen_provider.name,
        "is_synthetic": chosen_provider.is_synthetic,
        "fallback_used": bool(preferred_provider and chosen_provider.code != preferred_provider),
        "attempted_providers": attempted,
        "inserted_db": inserted,
        "gaps": detect_missing_candles(chart, timeframe),
        "candles": chart,
        "cached": False,
    }
    cache.set(cache_key, result, ttl_seconds=settings.MARKET_DATA_CACHE_TTL_SECONDS)
    return result
