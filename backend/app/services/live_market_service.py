"""Real-Time Binance Public Market Data Service (Phase 10).

GUARANTEES:
- Strictly uses read-only public Binance Spot market data endpoints (`data-api.binance.vision`
  and `wss://stream.binance.com:9443`), allowlisted via `url_guard`.
- Requires ZERO API keys or user credentials.
- Validates OHLCV bars and orderbook levels; NEVER fabricates synthetic prices.
- Short-TTL Redis/memory caching shields Binance public rate limits across concurrent users.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

import httpx

from app.core.cache import cache
from app.core.url_guard import APPROVED_MARKET_DATA_HOSTS, validate_outbound_url
from app.services.market_data import validate_ohlcv_bar

BINANCE_REST_BASE = "https://data-api.binance.vision"
BINANCE_WS_BASE = "wss://stream.binance.com:9443"

VALID_INTERVALS = {"1m", "3m", "5m", "15m", "30m", "1h", "4h", "1d"}

LIVE_CRYPTO_SYMBOLS: list[dict[str, str]] = [
    {"symbol": "BTCUSDT", "base": "BTC", "quote": "USDT", "name": "Bitcoin"},
    {"symbol": "ETHUSDT", "base": "ETH", "quote": "USDT", "name": "Ethereum"},
    {"symbol": "SOLUSDT", "base": "SOL", "quote": "USDT", "name": "Solana"},
    {"symbol": "BNBUSDT", "base": "BNB", "quote": "USDT", "name": "BNB"},
    {"symbol": "XRPUSDT", "base": "XRP", "quote": "USDT", "name": "XRP"},
    {"symbol": "ADAUSDT", "base": "ADA", "quote": "USDT", "name": "Cardano"},
    {"symbol": "DOGEUSDT", "base": "DOGE", "quote": "USDT", "name": "Dogecoin"},
    {"symbol": "AVAXUSDT", "base": "AVAX", "quote": "USDT", "name": "Avalanche"},
    {"symbol": "LINKUSDT", "base": "LINK", "quote": "USDT", "name": "Chainlink"},
    {"symbol": "DOTUSDT", "base": "DOT", "quote": "USDT", "name": "Polkadot"},
]


def _normalize_symbol(symbol: str) -> str:
    clean = symbol.upper().replace("/", "").replace("-", "").strip()
    if not clean or not clean.isalnum() or len(clean) > 20:
        raise ValueError(f"Invalid symbol format: {symbol!r}")
    return clean


def _rest_base() -> str:
    return validate_outbound_url(BINANCE_REST_BASE, APPROVED_MARKET_DATA_HOSTS)


def fetch_live_tickers(symbols: list[str] | None = None) -> dict[str, Any]:
    """Fetch 24h ticker statistics for requested Binance symbols (10s cached)."""
    sym_list = [_normalize_symbol(s) for s in (symbols or [x["symbol"] for x in LIVE_CRYPTO_SYMBOLS])]
    sym_list = list(dict.fromkeys(sym_list))[:20]
    cache_key = f"live:tickers:{','.join(sorted(sym_list))}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    base = _rest_base()
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.get(
                f"{base}/api/v3/ticker/24hr",
                params={"symbols": json.dumps(sym_list, separators=(",", ":"))},
            )
            resp.raise_for_status()
            rows = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Binance live tickers unavailable: {exc}") from exc

    tickers = []
    for r in rows:
        try:
            tickers.append({
                "symbol": str(r["symbol"]),
                "last_price": float(r["lastPrice"]),
                "price_change": float(r["priceChange"]),
                "price_change_percent": float(r["priceChangePercent"]),
                "high_24h": float(r["highPrice"]),
                "low_24h": float(r["lowPrice"]),
                "volume_24h": float(r["volume"]),
                "quote_volume_24h": float(r["quoteVolume"]),
                "open_price": float(r["openPrice"]),
                "bid_price": float(r.get("bidPrice") or 0),
                "ask_price": float(r.get("askPrice") or 0),
            })
        except (KeyError, ValueError, TypeError):
            continue

    payload = {
        "provider": "binance_public",
        "is_synthetic": False,
        "ws_base_url": BINANCE_WS_BASE,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "tickers": tickers,
        "cached": False,
    }
    cache.set(cache_key, payload, ttl_seconds=10)
    return payload


def fetch_live_klines(symbol: str, interval: str = "1m", limit: int = 120) -> dict[str, Any]:
    """Fetch real Binance OHLCV klines snapshot with strict integrity validation."""
    sym = _normalize_symbol(symbol)
    iv = interval.strip().lower()
    if iv not in VALID_INTERVALS:
        raise ValueError(f"Unsupported interval {interval!r}. Allowed: {sorted(VALID_INTERVALS)}")
    lim = min(max(10, int(limit)), 500)
    cache_key = f"live:klines:{sym}:{iv}:{lim}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    base = _rest_base()
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{base}/api/v3/klines",
                params={"symbol": sym, "interval": iv, "limit": lim},
            )
            resp.raise_for_status()
            rows = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Binance live klines unavailable for {sym}: {exc}") from exc

    candles = []
    for row in rows:
        ts = datetime.fromtimestamp(row[0] / 1000, tz=timezone.utc)
        o, h, l, c, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
        ok, _ = validate_ohlcv_bar(ts, o, h, l, c, v)
        if ok:
            candles.append({
                "time": int(row[0] // 1000),
                "iso": ts.isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
                "data_source": "binance_public",
            })

    payload = {
        "symbol": sym,
        "interval": iv,
        "provider": "binance_public",
        "is_synthetic": False,
        "ws_stream": f"{BINANCE_WS_BASE}/ws/{sym.lower()}@kline_{iv}",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "candles": candles,
        "cached": False,
    }
    cache.set(cache_key, payload, ttl_seconds=5)
    return payload


def fetch_live_orderbook(symbol: str, limit: int = 15) -> dict[str, Any]:
    """Fetch real Binance Spot top-of-book depth snapshot with spread calculation."""
    sym = _normalize_symbol(symbol)
    lim = min(max(5, int(limit)), 50)
    # Binance valid limits: 5, 10, 20, 50, 100
    binance_limit = 5 if lim <= 5 else 10 if lim <= 10 else 20 if lim <= 20 else 50
    cache_key = f"live:depth:{sym}:{binance_limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    base = _rest_base()
    try:
        with httpx.Client(timeout=8.0) as client:
            resp = client.get(f"{base}/api/v3/depth", params={"symbol": sym, "limit": binance_limit})
            resp.raise_for_status()
            raw = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Binance orderbook unavailable for {sym}: {exc}") from exc

    bids = [{"price": float(p), "qty": float(q), "total": round(float(p) * float(q), 2)} for p, q in raw.get("bids", [])[:lim]]
    asks = [{"price": float(p), "qty": float(q), "total": round(float(p) * float(q), 2)} for p, q in raw.get("asks", [])[:lim]]
    best_bid = bids[0]["price"] if bids else 0.0
    best_ask = asks[0]["price"] if asks else 0.0
    mid = (best_bid + best_ask) / 2 if best_bid and best_ask else 0.0
    spread = round(best_ask - best_bid, 8) if best_bid and best_ask else 0.0
    spread_bps = round((spread / mid) * 10000, 2) if mid > 0 else 0.0

    payload = {
        "symbol": sym,
        "provider": "binance_public",
        "is_synthetic": False,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread": spread,
        "spread_bps": spread_bps,
        "bid_volume": round(sum(b["qty"] for b in bids), 6),
        "ask_volume": round(sum(a["qty"] for a in asks), 6),
        "bids": bids,
        "asks": asks,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
    }
    cache.set(cache_key, payload, ttl_seconds=3)
    return payload


def normalize_ws_kline_message(raw_msg: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a raw Binance WebSocket `@kline_*` event into EdgeLedger candle schema."""
    k = raw_msg.get("k")
    if not isinstance(k, dict):
        return None
    try:
        t_ms = int(k["t"])
        o, h, l, c, v = float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]), float(k["v"])
    except (KeyError, ValueError, TypeError):
        return None
    ts = datetime.fromtimestamp(t_ms / 1000, tz=timezone.utc)
    ok, _ = validate_ohlcv_bar(ts, o, h, l, c, v)
    if not ok:
        return None
    return {
        "type": "kline",
        "symbol": str(k.get("s") or raw_msg.get("s") or "").upper(),
        "interval": str(k.get("i") or ""),
        "is_closed": bool(k.get("x")),
        "candle": {
            "time": t_ms // 1000,
            "iso": ts.isoformat(),
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": v,
            "data_source": "binance_public",
        },
    }
