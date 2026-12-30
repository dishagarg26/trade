"""Hardened Modular Broker Adapter Architecture (Phases 2 & 6).

SECURITY & HONESTY CONTRACT:
- Every outbound broker URL is strictly validated against `APPROVED_BROKER_HOSTS` via `url_guard`
  (HTTPS only, exact host allowlist, zero SSRF / private IP / metadata access).
- Every adapter uses read-only, authorized broker APIs.
- Credentials are Fernet-encrypted at rest and redacted from all error strings & responses.
- Supports pagination, incremental sync (`since_iso`), normalized execution output, and honest
  status reports. No fake trades are ever returned.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import time
from typing import Any, Optional
import xml.etree.ElementTree as ET

import httpx

from app.core.url_guard import validate_broker_base_url


def _redact(text: str, secrets_to_hide: list[str]) -> str:
    out = text
    for s in secrets_to_hide:
        if s and len(s) >= 4:
            out = out.replace(s, "[REDACTED]")
    return out


@dataclass
class BrokerSpec:
    code: str
    name: str
    asset_classes: list[str]
    auth_type: str
    read_only_scope: str
    required_fields: list[dict[str, str]]
    supports_live_api_sync: bool
    supports_csv_import: bool
    supports_pagination: bool
    docs_note: str
    requires_external_subscription: bool = False


class BaseBrokerAdapter(ABC):
    spec: BrokerSpec

    @abstractmethod
    def validate_credentials(self, credentials: dict[str, Any]) -> tuple[bool, str]:
        """Validate required fields without leaking secrets."""

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        return {
            "ok": False,
            "status": "configured",
            "message": (
                f"{self.spec.name} credentials saved securely (encrypted, read-only). "
                "Live API handshake requires valid broker API keys and network access. "
                "No synthetic trades were imported."
            ),
        }

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        return {
            "ok": False,
            "trades": [],
            "message": (
                f"Automated sync for {self.spec.name} requires a verified live broker session. "
                "Upload your broker CSV/Excel export in Import Trades for immediate ingestion."
            ),
            "sync_mode": "manual_csv_fallback",
        }

    def refresh_token(self, credentials: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": False,
            "credentials": credentials,
            "message": f"{self.spec.name} does not expose an automated token refresh flow; update credentials when expired.",
        }


class GenericKeyAdapter(BaseBrokerAdapter):
    def __init__(self, spec: BrokerSpec) -> None:
        self.spec = spec

    def validate_credentials(self, credentials: dict[str, Any]) -> tuple[bool, str]:
        missing = [
            f["label"]
            for f in self.spec.required_fields
            if not str(credentials.get(f["key"], "")).strip()
        ]
        if missing:
            return False, f"Missing required fields: {', '.join(missing)}"
        return True, "Credentials format validated."


class BinanceAdapter(GenericKeyAdapter):
    """Read-only Binance Spot trade history adapter with SSRF allowlist & pagination."""

    def _base(self, credentials: dict[str, Any]) -> str:
        raw = str(credentials.get("base_url") or "https://api.binance.com").strip()
        return validate_broker_base_url("binance", raw)

    def _sign(self, query: str, api_secret: str) -> str:
        return hmac.new(api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        api_key = str(credentials["api_key"]).strip()
        api_secret = str(credentials["api_secret"]).strip()
        try:
            base_url = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "status": "error", "message": f"Blocked unsafe endpoint URL: {exc}"}

        ts = int(time.time() * 1000)
        query = f"timestamp={ts}&recvWindow=5000"
        sig = self._sign(query, api_secret)
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{base_url}/api/v3/account?{query}&signature={sig}",
                    headers={"X-MBX-APIKEY": api_key},
                )
            if r.status_code == 200:
                return {"ok": True, "status": "verified", "message": "Binance read-only API connection verified."}
            return {"ok": False, "status": "error", "message": f"Binance rejected credentials (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"Binance API error: {exc}", [api_key, api_secret])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg}
        api_key = str(credentials["api_key"]).strip()
        api_secret = str(credentials["api_secret"]).strip()
        try:
            base_url = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "trades": [], "message": f"Blocked unsafe endpoint URL: {exc}"}

        start_ms = None
        if since_iso:
            start_ms = int(datetime.fromisoformat(since_iso.replace("Z", "+00:00")).timestamp() * 1000)
        trades: list[dict[str, Any]] = []
        from_id = None
        try:
            with httpx.Client(timeout=12.0) as client:
                if not symbol:
                    # Auto-discover active spot symbols from account balances when no default symbol is set
                    acc_ts = int(time.time() * 1000)
                    acc_q = f"timestamp={acc_ts}&recvWindow=5000"
                    acc_sig = self._sign(acc_q, api_secret)
                    ar = client.get(f"{base_url}/api/v3/account?{acc_q}&signature={acc_sig}", headers={"X-MBX-APIKEY": api_key})
                    if ar.status_code != 200:
                        return {"ok": False, "trades": [], "message": f"Binance account discovery failed (HTTP {ar.status_code}). Specify a symbol (e.g. BTCUSDT).", "sync_mode": "live_error"}
                    bals = ar.json().get("balances", [])
                    discovered = [
                        f"{b['asset'].upper()}USDT"
                        for b in bals
                        if b.get("asset", "").upper() not in ("USDT", "USDC", "BUSD", "USD", "FDUSD")
                        and (float(b.get("free", 0)) + float(b.get("locked", 0))) > 0
                    ][:10]
                    target_symbols = discovered or ["BTCUSDT", "ETHUSDT"]
                else:
                    target_symbols = [s.strip().upper() for s in symbol.split(",") if s.strip()][:10]
                for target_sym in target_symbols:
                    from_id = None
                    for _page in range(5):  # safe pagination cap
                        params = [f"symbol={target_sym}", "limit=500", f"timestamp={int(time.time()*1000)}", "recvWindow=5000"]
                        if from_id is not None:
                            params.append(f"fromId={from_id}")
                        elif start_ms is not None:
                            params.append(f"startTime={start_ms}")
                        query = "&".join(params)
                        sig = self._sign(query, api_secret)
                        r = client.get(f"{base_url}/api/v3/myTrades?{query}&signature={sig}", headers={"X-MBX-APIKEY": api_key})
                        if r.status_code == 400 and len(target_symbols) > 1:
                            break  # skip non-existent USDT pair during auto-discovery
                        if r.status_code != 200:
                            return {"ok": False, "trades": trades, "message": f"Binance returned HTTP {r.status_code} for {target_sym}.", "sync_mode": "live_error"}
                        batch = r.json()
                        if not batch:
                            break
                        for item in batch:
                            trades.append({
                                "external_id": str(item["id"]),
                                "symbol": item["symbol"],
                                "asset_class": "crypto",
                                "direction": "long" if item.get("isBuyer") else "short",
                                "entry_time": datetime.fromtimestamp(item["time"] / 1000, tz=timezone.utc).isoformat(),
                                "entry_price": str(item["price"]),
                                "quantity": str(item["qty"]),
                                "commissions": str(item.get("commission", "0")),
                                "exchange": "BINANCE",
                            })
                        if len(batch) < 500:
                            break
                        from_id = int(batch[-1]["id"]) + 1
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Binance executions across {len(target_symbols)} symbol(s).", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": trades, "message": _redact(f"Sync failed: {exc}", [api_key, api_secret])}


class BybitAdapter(GenericKeyAdapter):
    """Read-only Bybit V5 execution list adapter (HMAC-SHA256)."""

    def _base(self, credentials: dict[str, Any]) -> str:
        raw = str(credentials.get("base_url") or "https://api.bybit.com").strip()
        return validate_broker_base_url("bybit", raw)

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        api_key = str(credentials["api_key"]).strip()
        api_secret = str(credentials["api_secret"]).strip()
        try:
            base = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "status": "error", "message": str(exc)}
        ts = str(int(time.time() * 1000))
        recv = "5000"
        qs = "accountType=UNIFIED"
        sig = hmac.new(api_secret.encode(), f"{ts}{api_key}{recv}{qs}".encode(), hashlib.sha256).hexdigest()
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{base}/v5/account/wallet-balance?{qs}",
                    headers={"X-BAPI-API-KEY": api_key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": recv, "X-BAPI-SIGN": sig},
                )
            if r.status_code == 200 and r.json().get("retCode") == 0:
                return {"ok": True, "status": "verified", "message": "Bybit V5 read-only connection verified."}
            return {"ok": False, "status": "error", "message": f"Bybit rejected request (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"Bybit API error: {exc}", [api_key, api_secret])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        api_key = str(credentials["api_key"]).strip()
        api_secret = str(credentials["api_secret"]).strip()
        try:
            base = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "trades": [], "message": str(exc), "sync_mode": "live_error"}
        category = str(credentials.get("category") or "linear")
        start_ms = None
        if since_iso:
            start_ms = int(datetime.fromisoformat(since_iso.replace("Z", "+00:00")).timestamp() * 1000)
        trades: list[dict[str, Any]] = []
        cursor = ""
        try:
            with httpx.Client(timeout=12.0) as client:
                for _page in range(5):
                    parts = [f"category={category}", "limit=100"]
                    if symbol:
                        parts.append(f"symbol={symbol.upper()}")
                    if start_ms is not None:
                        parts.append(f"startTime={start_ms}")
                    if cursor:
                        parts.append(f"cursor={cursor}")
                    qs = "&".join(parts)
                    ts = str(int(time.time() * 1000))
                    recv = "5000"
                    sig = hmac.new(api_secret.encode(), f"{ts}{api_key}{recv}{qs}".encode(), hashlib.sha256).hexdigest()
                    r = client.get(
                        f"{base}/v5/execution/list?{qs}",
                        headers={"X-BAPI-API-KEY": api_key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": recv, "X-BAPI-SIGN": sig},
                    )
                    if r.status_code != 200:
                        return {"ok": False, "trades": trades, "message": f"Bybit returned HTTP {r.status_code}.", "sync_mode": "live_error"}
                    data = r.json()
                    if data.get("retCode") != 0:
                        return {"ok": False, "trades": trades, "message": _redact(str(data.get("retMsg", "Bybit API error")), [api_key, api_secret]), "sync_mode": "live_error"}
                    result = data.get("result") or {}
                    rows = result.get("list") or []
                    for item in rows:
                        trades.append({
                            "external_id": str(item.get("execId", "")),
                            "symbol": str(item.get("symbol", "")).upper(),
                            "asset_class": "crypto",
                            "direction": "long" if str(item.get("side", "")).lower() == "buy" else "short",
                            "entry_time": datetime.fromtimestamp(int(item["execTime"]) / 1000, tz=timezone.utc).isoformat(),
                            "entry_price": str(item.get("execPrice", "0")),
                            "quantity": str(item.get("execQty", "0")),
                            "commissions": str(item.get("execFee", "0")),
                            "exchange": "BYBIT",
                        })
                    cursor = result.get("nextPageCursor") or ""
                    if not cursor or not rows:
                        break
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Bybit executions.", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": trades, "message": _redact(f"Bybit sync failed: {exc}", [api_key, api_secret]), "sync_mode": "live_error"}


class IBKRAdapter(GenericKeyAdapter):
    """Read-only Interactive Brokers Flex Web Service (2-step SendRequest -> GetStatement XML)."""

    def _base(self, credentials: dict[str, Any]) -> str:
        raw = str(credentials.get("base_url") or "https://gdcdyn.interactivebrokers.com").strip()
        return validate_broker_base_url("ibkr", raw)

    def _parse_flex_trades_xml(self, xml_text: str) -> list[dict[str, Any]]:
        trades: list[dict[str, Any]] = []
        root = ET.fromstring(xml_text)
        asset_map = {
            "STK": "stocks", "OPT": "options", "FUT": "futures",
            "CASH": "forex", "CFD": "cfd", "CRYPTO": "crypto",
        }
        for el in root.iter():
            if el.tag not in ("Trade", "TradeConfirm"):
                continue
            a = el.attrib
            qty_raw = a.get("quantity") or a.get("qty") or "0"
            try:
                qty_val = abs(float(qty_raw))
            except ValueError:
                continue
            if qty_val <= 0:
                continue
            sym = (a.get("symbol") or "").strip().upper()
            if not sym:
                continue
            dt_raw = a.get("dateTime") or a.get("tradeDate") or ""
            ts = datetime.now(timezone.utc)
            for fmt in ("%Y%m%d;%H%M%S", "%Y-%m-%d %H:%M:%S", "%Y%m%d", "%Y-%m-%d"):
                try:
                    ts = datetime.strptime(dt_raw, fmt).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue
            side = (a.get("buySell") or "BUY").upper()
            trades.append({
                "external_id": str(a.get("tradeID") or a.get("ibExecID") or f"{sym}-{dt_raw}-{qty_raw}"),
                "symbol": sym,
                "asset_class": asset_map.get((a.get("assetCategory") or "STK").upper(), "stocks"),
                "direction": "long" if side in ("BUY", "BOT") else "short",
                "entry_time": ts.isoformat(),
                "entry_price": str(a.get("tradePrice") or a.get("price") or "0"),
                "quantity": str(qty_val),
                "contract_multiplier": str(a.get("multiplier") or "1"),
                "commissions": str(abs(float(a.get("ibCommission") or a.get("commission") or 0))),
                "exchange": str(a.get("exchange") or "IBKR"),
            })
        return trades

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        token = str(credentials["flex_token"]).strip()
        query_id = str(credentials["query_id"]).strip()
        try:
            base = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "status": "error", "message": str(exc)}
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get(
                    f"{base}/Universal/servlet/FlexStatementService.SendRequest",
                    params={"t": token, "q": query_id, "v": "3"},
                )
            if r.status_code != 200:
                return {"ok": False, "status": "error", "message": f"IBKR Flex returned HTTP {r.status_code}."}
            root = ET.fromstring(r.text)
            status_el = root.find("Status")
            if status_el is not None and status_el.text == "Success":
                return {"ok": True, "status": "verified", "message": "Interactive Brokers Flex Query connection verified."}
            err = root.find("ErrorMessage")
            return {"ok": False, "status": "error", "message": _redact(err.text if err is not None and err.text else "IBKR rejected Flex request.", [token])}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"IBKR API error: {exc}", [token])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        token = str(credentials["flex_token"]).strip()
        query_id = str(credentials["query_id"]).strip()
        try:
            base = self._base(credentials)
        except ValueError as exc:
            return {"ok": False, "trades": [], "message": str(exc), "sync_mode": "live_error"}
        try:
            with httpx.Client(timeout=20.0) as client:
                send = client.get(
                    f"{base}/Universal/servlet/FlexStatementService.SendRequest",
                    params={"t": token, "q": query_id, "v": "3"},
                )
                send.raise_for_status()
                sroot = ET.fromstring(send.text)
                if (sroot.findtext("Status") or "") != "Success":
                    err = sroot.findtext("ErrorMessage") or "Flex SendRequest failed."
                    return {"ok": False, "trades": [], "message": _redact(err, [token]), "sync_mode": "live_error"}
                ref_code = sroot.findtext("ReferenceCode") or ""
                if not ref_code:
                    return {"ok": False, "trades": [], "message": "IBKR did not return a ReferenceCode.", "sync_mode": "live_error"}
                stmt_text = ""
                for attempt in range(3):
                    stmt = client.get(
                        f"{base}/Universal/servlet/FlexStatementService.GetStatement",
                        params={"t": token, "q": ref_code, "v": "3"},
                    )
                    stmt.raise_for_status()
                    stmt_text = stmt.text
                    if "<ErrorCode>1019</ErrorCode>" in stmt_text and attempt < 2:
                        time.sleep(2.0)
                        continue
                    break
                trades = self._parse_flex_trades_xml(stmt_text)
            if symbol:
                trades = [t for t in trades if t["symbol"] == symbol.upper()]
            if since_iso:
                cutoff = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                trades = [t for t in trades if datetime.fromisoformat(t["entry_time"].replace("Z", "+00:00")) >= cutoff]
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Interactive Brokers executions.", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": [], "message": _redact(f"IBKR sync failed: {exc}", [token]), "sync_mode": "live_error"}


class ZerodhaAdapter(GenericKeyAdapter):
    """Read-only Zerodha Kite Connect tradebook adapter."""

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        api_key = str(credentials["api_key"]).strip()
        token = str(credentials["access_token"]).strip()
        base = validate_broker_base_url("zerodha", "https://api.kite.trade")
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{base}/user/profile",
                    headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"},
                )
            if r.status_code == 200:
                return {"ok": True, "status": "verified", "message": "Zerodha Kite read-only session verified."}
            return {"ok": False, "status": "error", "message": f"Kite Connect rejected token (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"Kite API error: {exc}", [api_key, token])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        api_key = str(credentials["api_key"]).strip()
        token = str(credentials["access_token"]).strip()
        base = validate_broker_base_url("zerodha", "https://api.kite.trade")
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get(
                    f"{base}/trades",
                    headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{token}"},
                )
            if r.status_code != 200:
                return {"ok": False, "trades": [], "message": f"Kite /trades returned HTTP {r.status_code}.", "sync_mode": "live_error"}
            rows = (r.json().get("data")) or []
            trades = []
            for item in rows:
                sym = str(item.get("tradingsymbol", "")).upper()
                if symbol and sym != symbol.upper():
                    continue
                ts_raw = str(item.get("fill_timestamp") or item.get("order_timestamp") or "")
                try:
                    ts = datetime.fromisoformat(ts_raw).replace(tzinfo=timezone.utc)
                except ValueError:
                    ts = datetime.now(timezone.utc)
                trades.append({
                    "external_id": str(item.get("trade_id") or item.get("order_id") or ""),
                    "symbol": sym,
                    "asset_class": "indian_fno" if item.get("exchange") in ("NFO", "BFO") else "indian_equity",
                    "direction": "long" if str(item.get("transaction_type", "")).upper() == "BUY" else "short",
                    "entry_time": ts.isoformat(),
                    "entry_price": str(item.get("average_price", "0")),
                    "quantity": str(item.get("quantity", "0")),
                    "commissions": "0",
                    "exchange": str(item.get("exchange") or "NSE"),
                })
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Zerodha tradebook executions.", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": [], "message": _redact(f"Kite sync failed: {exc}", [api_key, token]), "sync_mode": "live_error"}


class UpstoxAdapter(GenericKeyAdapter):
    """Read-only Upstox API v2 tradebook adapter."""

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        token = str(credentials["access_token"]).strip()
        base = validate_broker_base_url("upstox", "https://api.upstox.com")
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{base}/v2/user/profile",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
            if r.status_code == 200:
                return {"ok": True, "status": "verified", "message": "Upstox v2 read-only session verified."}
            return {"ok": False, "status": "error", "message": f"Upstox rejected token (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"Upstox API error: {exc}", [token])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        token = str(credentials["access_token"]).strip()
        base = validate_broker_base_url("upstox", "https://api.upstox.com")
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get(
                    f"{base}/v2/order/trades/get-trades-for-day",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
            if r.status_code != 200:
                return {"ok": False, "trades": [], "message": f"Upstox returned HTTP {r.status_code}.", "sync_mode": "live_error"}
            rows = (r.json().get("data")) or []
            trades = []
            for item in rows:
                sym = str(item.get("trading_symbol") or item.get("tradingsymbol") or "").upper()
                if symbol and sym != symbol.upper():
                    continue
                ts_raw = str(item.get("exchange_timestamp") or "")
                try:
                    ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                    if not ts.tzinfo:
                        ts = ts.replace(tzinfo=timezone.utc)
                except ValueError:
                    ts = datetime.now(timezone.utc)
                trades.append({
                    "external_id": str(item.get("trade_id") or item.get("order_id") or ""),
                    "symbol": sym,
                    "asset_class": "indian_fno" if item.get("exchange") in ("NFO", "BFO") else "indian_equity",
                    "direction": "long" if str(item.get("transaction_type", "")).upper() == "BUY" else "short",
                    "entry_time": ts.isoformat(),
                    "entry_price": str(item.get("average_price", "0")),
                    "quantity": str(item.get("quantity", "0")),
                    "commissions": "0",
                    "exchange": str(item.get("exchange") or "NSE"),
                })
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Upstox tradebook executions.", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": [], "message": _redact(f"Upstox sync failed: {exc}", [token]), "sync_mode": "live_error"}


class AngelOneAdapter(GenericKeyAdapter):
    """Read-only Angel One SmartAPI tradebook adapter."""

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        api_key = str(credentials["api_key"]).strip()
        jwt_token = str(credentials["jwt_token"]).strip()
        base = validate_broker_base_url("angel_one", "https://apiconnect.angelone.in")
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(
                    f"{base}/rest/secure/angelbroking/user/v1/getProfile",
                    headers={
                        "Authorization": f"Bearer {jwt_token}",
                        "X-PrivateKey": api_key,
                        "Accept": "application/json",
                        "X-UserType": "USER",
                        "X-SourceID": "WEB",
                    },
                )
            if r.status_code == 200 and r.json().get("status") is True:
                return {"ok": True, "status": "verified", "message": "Angel One SmartAPI read-only session verified."}
            return {"ok": False, "status": "error", "message": f"Angel One rejected session (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"Angel One API error: {exc}", [api_key, jwt_token])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg, "sync_mode": "not_configured"}
        api_key = str(credentials["api_key"]).strip()
        jwt_token = str(credentials["jwt_token"]).strip()
        base = validate_broker_base_url("angel_one", "https://apiconnect.angelone.in")
        try:
            with httpx.Client(timeout=12.0) as client:
                r = client.get(
                    f"{base}/rest/secure/angelbroking/order/v1/getTradeBook",
                    headers={
                        "Authorization": f"Bearer {jwt_token}",
                        "X-PrivateKey": api_key,
                        "Accept": "application/json",
                        "X-UserType": "USER",
                        "X-SourceID": "WEB",
                    },
                )
            if r.status_code != 200:
                return {"ok": False, "trades": [], "message": f"Angel One tradebook returned HTTP {r.status_code}.", "sync_mode": "live_error"}
            rows = (r.json().get("data")) or []
            trades = []
            for item in rows:
                sym = str(item.get("tradingsymbol") or "").upper()
                if symbol and sym != symbol.upper():
                    continue
                ts_raw = str(item.get("filltime") or "")
                try:
                    ts = datetime.strptime(ts_raw, "%H:%M:%S").replace(
                        year=datetime.now(timezone.utc).year,
                        month=datetime.now(timezone.utc).month,
                        day=datetime.now(timezone.utc).day,
                        tzinfo=timezone.utc,
                    )
                except ValueError:
                    ts = datetime.now(timezone.utc)
                trades.append({
                    "external_id": str(item.get("tradeid") or item.get("orderid") or ""),
                    "symbol": sym,
                    "asset_class": "indian_fno" if item.get("exchange") in ("NFO", "BFO") else "indian_equity",
                    "direction": "long" if str(item.get("transactiontype", "")).upper() == "BUY" else "short",
                    "entry_time": ts.isoformat(),
                    "entry_price": str(item.get("fillprice", "0")),
                    "quantity": str(item.get("fillsize", "0")),
                    "commissions": "0",
                    "exchange": str(item.get("exchange") or "NSE"),
                })
            return {"ok": True, "trades": trades, "message": f"Fetched {len(trades)} Angel One tradebook executions.", "sync_mode": "live_api"}
        except Exception as exc:
            return {"ok": False, "trades": [], "message": _redact(f"Angel One sync failed: {exc}", [api_key, jwt_token]), "sync_mode": "live_error"}


class MetaTraderAdapter(GenericKeyAdapter):
    """Direct MT4/MT5 adapter using ONLY Broker Server + Account Login + Investor Password.

    Connection priority (zero fake syncs):
    1. Local Windows MetaTrader5 Python terminal (`mt5.initialize(login, password, server)`)
       when running on Windows with the `MetaTrader5` package installed.
    2. MetaApi Cloud automatic provisioning & sync (when server `METAAPI_TOKEN` env var or
       per-connection `metaapi_token` is configured) — logs into the user's real MT4/MT5
       account in the cloud using ONLY `server + login + investor_password`.
    3. Honest actionable status if neither local Windows MT5 nor `METAAPI_TOKEN` is available
       (directing the user to set `METAAPI_TOKEN` for cloud login, run the free Python Agent,
       attach the MQL EA, or upload an HTML Statement).
    """

    def _effective_metaapi_token(self, credentials: dict[str, Any]) -> str:
        from app.core.config import get_settings

        return (
            str(credentials.get("metaapi_token") or "").strip()
            or (get_settings().METAAPI_TOKEN or "").strip()
        )

    def _effective_region(self, credentials: dict[str, Any]) -> str:
        from app.core.config import get_settings

        return (
            str(credentials.get("metaapi_region") or "").strip()
            or (get_settings().METAAPI_DEFAULT_REGION or "new-york").strip()
        )

    def _provision_url(self) -> str:
        return validate_broker_base_url(self.spec.code, "https://mt-provisioning-api-v1.agiliumtrade.ai")

    def _try_local_mt5(self, credentials: dict[str, Any], action: str, since_iso: Optional[str] = None):
        """Directly log into MT5 via official Windows `MetaTrader5` package when available."""
        if self.spec.code != "mt5":
            return None
        try:
            import MetaTrader5 as mt5  # type: ignore
        except ImportError:
            return None
        login_raw = str(credentials.get("login", "")).strip()
        password = str(credentials.get("investor_password", "")).strip()
        server = str(credentials.get("server", "")).strip()
        if not (login_raw.isdigit() and password and server):
            return None
        try:
            if not mt5.initialize(login=int(login_raw), password=password, server=server):
                err = mt5.last_error()
                return {
                    "ok": False,
                    "status": "error",
                    "sync_mode": "local_mt5",
                    "trades": [],
                    "message": _redact(f"MT5 direct login failed: {err}. Verify Server, Login ID, and Investor Password.", [password]),
                }
            info = mt5.account_info()
            if action == "test":
                return {
                    "ok": True,
                    "status": "verified",
                    "message": f"Connected directly to MT5 account #{info.login} on {info.server} (balance: {info.balance} {info.currency}).",
                }
            from datetime import timedelta

            start_dt = (
                datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                if since_iso
                else datetime.now(timezone.utc) - timedelta(days=90)
            )
            end_dt = datetime.now(timezone.utc) + timedelta(minutes=5)
            deals = mt5.history_deals_get(start_dt, end_dt) or []
            by_pos: dict[int, list[Any]] = {}
            for d in deals:
                by_pos.setdefault(d.position_id, []).append(d)
            trades = []
            for pos_id, legs in by_pos.items():
                if not pos_id:
                    continue
                legs.sort(key=lambda x: x.time_msc)
                ins = [l for l in legs if l.entry == 0]
                outs = [l for l in legs if l.entry in (1, 2)]
                if not ins:
                    continue
                entry = ins[0]
                direction = "long" if entry.type == 0 else "short"
                comm = sum(abs(float(l.commission)) for l in legs)
                swap = sum(float(l.swap) for l in legs)
                fee = sum(abs(float(l.fee)) for l in legs if hasattr(l, "fee"))
                if outs:
                    ex = outs[-1]
                    gross = sum(float(l.profit) for l in outs)
                    trades.append({
                        "external_id": f"mt5-pos-{pos_id}",
                        "symbol": str(entry.symbol),
                        "asset_class": "forex",
                        "direction": direction,
                        "status": "closed",
                        "entry_time": datetime.fromtimestamp(entry.time, tz=timezone.utc).isoformat(),
                        "exit_time": datetime.fromtimestamp(ex.time, tz=timezone.utc).isoformat(),
                        "entry_price": str(entry.price),
                        "exit_price": str(ex.price),
                        "quantity": str(entry.volume),
                        "commissions": str(round(comm, 4)),
                        "fees": str(round(fee, 4)),
                        "swap_charges": str(round(swap, 4)),
                        "gross_pnl": str(round(gross, 4)),
                        "net_pnl": str(round(gross - comm - fee + swap, 4)),
                        "exchange": "MT5",
                    })
                else:
                    trades.append({
                        "external_id": f"mt5-open-{pos_id}",
                        "symbol": str(entry.symbol),
                        "asset_class": "forex",
                        "direction": direction,
                        "status": "open",
                        "entry_time": datetime.fromtimestamp(entry.time, tz=timezone.utc).isoformat(),
                        "entry_price": str(entry.price),
                        "quantity": str(entry.volume),
                        "commissions": str(round(comm, 4)),
                        "exchange": "MT5",
                    })
            return {
                "ok": True,
                "trades": trades,
                "sync_mode": "local_mt5_direct",
                "message": f"Synced {len(trades)} trades directly from MT5 #{info.login}.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "status": "error",
                "sync_mode": "local_mt5",
                "trades": [],
                "message": _redact(f"Direct MT5 error: {exc}", [password]),
            }
        finally:
            try:
                mt5.shutdown()
            except Exception:
                pass

    def provision_cloud_account(self, credentials: dict[str, Any]) -> tuple[Optional[str], str, str]:
        """Auto-provision a MetaApi Cloud MT4/MT5 account from raw login + password + server."""
        token = self._effective_metaapi_token(credentials)
        existing_id = str(credentials.get("metaapi_account_id") or "").strip()
        if existing_id:
            return existing_id, self._effective_region(credentials), ""
        if not token:
            return None, self._effective_region(credentials), ""
        login = str(credentials.get("login") or "").strip()
        password = str(credentials.get("investor_password") or "").strip()
        server = str(credentials.get("server") or "").strip()
        if not (login and password and server):
            return None, self._effective_region(credentials), "Server, Login ID, and Investor Password are required for cloud MT connection."
        try:
            prov_base = self._provision_url()
            body = {
                "name": f"EdgeLedger {self.spec.code.upper()} {login}",
                "type": "cloud-g2",
                "login": login,
                "password": password,
                "server": server,
                "platform": self.spec.code,
                "magic": 0,
                "reliability": "regular",
            }
            with httpx.Client(timeout=25.0) as client:
                r = client.post(
                    f"{prov_base}/users/current/accounts",
                    headers={"auth-token": token, "Content-Type": "application/json"},
                    json=body,
                )
            if r.status_code in (200, 201, 202):
                data = r.json()
                acc_id = str(data.get("id") or "")
                region = str(data.get("region") or self._effective_region(credentials))
                return acc_id, region, ""
            return None, self._effective_region(credentials), _redact(f"MetaApi provisioning failed (HTTP {r.status_code}): {r.text[:180]}", [token, password])
        except Exception as exc:
            return None, self._effective_region(credentials), _redact(f"MetaApi provisioning error: {exc}", [token, password])

    def validate_credentials(self, credentials: dict[str, Any]) -> tuple[bool, str]:
        if str(credentials.get("metaapi_account_id", "")).strip() and self._effective_metaapi_token(credentials):
            return True, "MetaApi Cloud bridge credentials validated."
        if str(credentials.get("login", "")).strip() and str(credentials.get("server", "")).strip():
            if str(credentials.get("investor_password", "")).strip():
                return True, f"{self.spec.name} credentials saved (Server + Login ID + Investor Password)."
            return True, "Account metadata saved. Add Investor Password or use Bridge / Statement Upload."
        return False, "Enter your Broker Server, Account Login ID, and Investor (Read-Only) Password."

    def _region_client_url(self, region: str) -> str:
        region_map = {
            "new-york": "https://mt-client-api-v1.new-york.agiliumtrade.ai",
            "london": "https://mt-client-api-v1.london.agiliumtrade.ai",
            "singapore": "https://mt-client-api-v1.singapore.agiliumtrade.ai",
        }
        raw = region_map.get((region or "new-york").lower().strip(), region_map["new-york"])
        return validate_broker_base_url(self.spec.code, raw)

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        # 1. Try direct local Windows MT5 terminal first when running locally on Windows
        local_res = self._try_local_mt5(credentials, action="test")
        if local_res is not None:
            return local_res

        # 2. Try MetaApi Cloud (server METAAPI_TOKEN auto-provisions using login + password + server!)
        token = self._effective_metaapi_token(credentials)
        acc_id = str(credentials.get("metaapi_account_id", "")).strip()
        region = self._effective_region(credentials)
        if token and not acc_id:
            new_id, region, err = self.provision_cloud_account(credentials)
            if err:
                return {"ok": False, "status": "error", "message": err}
            acc_id = new_id or ""

        if not token or not acc_id:
            return {
                "ok": False,
                "status": "configured",
                "message": (
                    f"Direct cloud {self.spec.name} login (using Server + Login + Password on Vercel Linux) requires "
                    "adding METAAPI_TOKEN to Vercel Environment Variables (free tier available at metaapi.cloud), "
                    "OR clicking 'Bridge & Setup' to run the free Windows MT5 Agent / MQL EA."
                ),
            }
        try:
            base = self._region_client_url(region)
            with httpx.Client(timeout=12.0) as client:
                r = client.get(
                    f"{base}/users/current/accounts/{acc_id}/account-information",
                    headers={"auth-token": token},
                )
            if r.status_code == 200:
                info = r.json()
                bal = info.get("balance")
                return {
                    "ok": True,
                    "status": "verified",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "message": f"{self.spec.name} live connection verified directly (balance: {bal} {info.get('currency', '')}).",
                }
            if r.status_code in (404, 503, 504):
                return {
                    "ok": False,
                    "status": "configured",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "message": f"{self.spec.name} cloud terminal is provisioning (HTTP {r.status_code}). Retry Test/Sync in 30–60 seconds.",
                }
            return {"ok": False, "status": "error", "message": f"MetaApi Cloud rejected credentials (HTTP {r.status_code})."}
        except Exception as exc:
            return {"ok": False, "status": "error", "message": _redact(f"MetaApi Cloud error: {exc}", [token])}

    def sync_trades(
        self,
        credentials: dict[str, Any],
        since_iso: Optional[str] = None,
        symbol: Optional[str] = None,
    ) -> dict[str, Any]:
        # 1. Try direct local Windows MT5 terminal first
        local_res = self._try_local_mt5(credentials, action="sync", since_iso=since_iso)
        if local_res is not None:
            return local_res

        # 2. Cloud MetaApi sync (auto-provisions from Server + Login + Password if METAAPI_TOKEN is set)
        token = self._effective_metaapi_token(credentials)
        acc_id = str(credentials.get("metaapi_account_id", "")).strip()
        region = self._effective_region(credentials)
        if token and not acc_id:
            new_id, region, err = self.provision_cloud_account(credentials)
            if err:
                return {"ok": False, "trades": [], "sync_mode": "live_error", "message": err}
            acc_id = new_id or ""

        if not token or not acc_id:
            return {
                "ok": False,
                "trades": [],
                "sync_mode": "bridge_required",
                "message": (
                    f"To connect {self.spec.name} directly in the cloud with Server + Login + Password, set "
                    "METAAPI_TOKEN in Vercel Environment Variables. Or click 'Bridge & Setup' to use the free "
                    "Windows MT5 Python Agent, MQL EA, or HTML Statement Upload."
                ),
            }
        try:
            from datetime import timedelta

            base = self._region_client_url(region)
            start_dt = (
                datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                if since_iso
                else datetime.now(timezone.utc) - timedelta(days=90)
            )
            end_dt = datetime.now(timezone.utc) + timedelta(minutes=5)
            with httpx.Client(timeout=20.0) as client:
                r = client.get(
                    f"{base}/users/current/accounts/{acc_id}/history-deals/time/{start_dt.isoformat()}/{end_dt.isoformat()}",
                    headers={"auth-token": token},
                )
            if r.status_code != 200:
                return {"ok": False, "trades": [], "sync_mode": "live_error", "message": f"MetaApi Cloud returned HTTP {r.status_code}."}
            deals = r.json() if isinstance(r.json(), list) else r.json().get("deals", [])
            by_pos: dict[str, list[dict[str, Any]]] = {}
            for d in deals:
                pid = str(d.get("positionId") or d.get("id") or "")
                if pid and d.get("type") in ("DEAL_TYPE_BUY", "DEAL_TYPE_SELL"):
                    by_pos.setdefault(pid, []).append(d)
            trades = []
            for pid, legs in by_pos.items():
                legs.sort(key=lambda x: str(x.get("time", "")))
                ins = [l for l in legs if l.get("entryType") == "DEAL_ENTRY_IN"]
                outs = [l for l in legs if l.get("entryType") in ("DEAL_ENTRY_OUT", "DEAL_ENTRY_INOUT")]
                if not ins:
                    continue
                entry = ins[0]
                sym = str(entry.get("symbol") or "").upper()
                if symbol and sym != symbol.upper():
                    continue
                direction = "long" if entry.get("type") == "DEAL_TYPE_BUY" else "short"
                comm = sum(abs(float(l.get("commission") or 0)) for l in legs)
                swap = sum(float(l.get("swap") or 0) for l in legs)
                if outs:
                    ex = outs[-1]
                    gross = sum(float(l.get("profit") or 0) for l in outs)
                    trades.append({
                        "external_id": f"metaapi-pos-{pid}",
                        "symbol": sym,
                        "asset_class": "forex",
                        "direction": direction,
                        "status": "closed",
                        "entry_time": str(entry.get("time")),
                        "exit_time": str(ex.get("time")),
                        "entry_price": str(entry.get("price", 0)),
                        "exit_price": str(ex.get("price", 0)),
                        "quantity": str(entry.get("volume", 0)),
                        "commissions": str(round(comm, 4)),
                        "swap_charges": str(round(swap, 4)),
                        "gross_pnl": str(round(gross, 4)),
                        "net_pnl": str(round(gross - comm + swap, 4)),
                        "exchange": self.spec.code.upper(),
                    })
                else:
                    trades.append({
                        "external_id": f"metaapi-open-{pid}",
                        "symbol": sym,
                        "asset_class": "forex",
                        "direction": direction,
                        "status": "open",
                        "entry_time": str(entry.get("time")),
                        "entry_price": str(entry.get("price", 0)),
                        "quantity": str(entry.get("volume", 0)),
                        "commissions": str(round(comm, 4)),
                        "exchange": self.spec.code.upper(),
                    })
            return {
                "ok": True,
                "trades": trades,
                "sync_mode": "metaapi_cloud",
                "provisioned_account_id": acc_id,
                "provisioned_region": region,
                "message": f"Synced {len(trades)} {self.spec.name} trades directly via MetaApi Cloud.",
            }
        except Exception as exc:
            return {"ok": False, "trades": [], "sync_mode": "live_error", "message": _redact(f"MetaApi sync failed: {exc}", [token])}


BROKER_REGISTRY: dict[str, BaseBrokerAdapter] = {
    "mt4": MetaTraderAdapter(BrokerSpec(
        code="mt4", name="MetaTrader 4", asset_classes=["forex", "cfd", "futures"],
        auth_type="bridge", read_only_scope="Investor (Read-Only) Password — Direct Cloud (MetaApi) or MQL4 EA Bridge",
        required_fields=[
            {"key": "server", "label": "Broker Server (e.g. ICMarkets-Live)", "type": "text"},
            {"key": "login", "label": "Account Login ID", "type": "text"},
            {"key": "investor_password", "label": "Investor Password (Read-Only)", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Enter Server + Login ID + Investor Password. Direct cloud login uses server METAAPI_TOKEN (no user token needed), or use the free MQL4 EA / Statement Upload.",
    )),
    "mt5": MetaTraderAdapter(BrokerSpec(
        code="mt5", name="MetaTrader 5", asset_classes=["forex", "cfd", "futures", "stocks"],
        auth_type="bridge", read_only_scope="Investor (Read-Only) Password — Direct Cloud (MetaApi), Local MT5, or Python Agent",
        required_fields=[
            {"key": "server", "label": "Broker Server (e.g. VantageInternational-Live 15)", "type": "text"},
            {"key": "login", "label": "Account Login ID", "type": "text"},
            {"key": "investor_password", "label": "Investor Password (Read-Only)", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Enter Server + Login ID + Investor Password. Connects directly via MetaApi Cloud (when METAAPI_TOKEN is set on the server), local Windows MT5, or the downloadable Python Agent.",
    )),
    "ibkr": IBKRAdapter(BrokerSpec(
        code="ibkr", name="Interactive Brokers", asset_classes=["stocks", "options", "futures", "forex", "cfd"],
        auth_type="gateway", read_only_scope="Activity Flex Query Token (Read-Only)",
        required_fields=[
            {"key": "flex_token", "label": "Flex Web Service Token", "type": "password"},
            {"key": "query_id", "label": "Flex Query ID", "type": "text"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Use a read-only Activity Flex Query in IBKR Client Portal (strictly allowlisted to *.interactivebrokers.com).",
    )),
    "binance": BinanceAdapter(BrokerSpec(
        code="binance", name="Binance", asset_classes=["crypto"],
        auth_type="api_key", read_only_scope="Enable Reading ONLY (disable trading/withdrawals)",
        required_fields=[
            {"key": "api_key", "label": "API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=True,
        docs_note="Signed HMAC-SHA256 read-only /api/v3/account test & paginated /api/v3/myTrades sync (allowlisted Binance HTTPS hosts only).",
    )),
    "bybit": BybitAdapter(BrokerSpec(
        code="bybit", name="Bybit", asset_classes=["crypto"],
        auth_type="api_key", read_only_scope="Read-Only V5 API Key",
        required_fields=[
            {"key": "api_key", "label": "API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=True,
        docs_note="Signed Bybit V5 read-only connection test (allowlisted Bybit HTTPS hosts only). CSV export also supported.",
    )),
    "zerodha": ZerodhaAdapter(BrokerSpec(
        code="zerodha", name="Zerodha Kite", asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="oauth", read_only_scope="Kite Connect Read-Only Tradebook",
        required_fields=[
            {"key": "api_key", "label": "Kite API Key", "type": "text"},
            {"key": "api_secret", "label": "Kite API Secret", "type": "password"},
            {"key": "access_token", "label": "Daily Access Token", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Requires paid Kite Connect subscription. Console Tradebook CSV import works immediately at zero cost.",
        requires_external_subscription=True,
    )),
    "upstox": UpstoxAdapter(BrokerSpec(
        code="upstox", name="Upstox", asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="oauth", read_only_scope="Upstox API v2 Read-Only OAuth Token",
        required_fields=[
            {"key": "api_key", "label": "Client ID / API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
            {"key": "access_token", "label": "OAuth Access Token", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Read-only Upstox v2 profile handshake & tradebook CSV import.",
    )),
    "angel_one": AngelOneAdapter(BrokerSpec(
        code="angel_one", name="Angel One", asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="api_key", read_only_scope="SmartAPI Tradebook Read-Only Session",
        required_fields=[
            {"key": "api_key", "label": "SmartAPI Key", "type": "text"},
            {"key": "client_code", "label": "Client Code", "type": "text"},
            {"key": "jwt_token", "label": "Session JWT Token", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Uses Angel One SmartAPI credentials (allowlisted to apiconnect.angelone.in). Tradebook CSV import works offline.",
    )),
}


def list_broker_specs() -> list[dict[str, Any]]:
    return [
        {
            "code": a.spec.code,
            "name": a.spec.name,
            "asset_classes": a.spec.asset_classes,
            "auth_type": a.spec.auth_type,
            "read_only_scope": a.spec.read_only_scope,
            "required_fields": a.spec.required_fields,
            "supports_live_api_sync": a.spec.supports_live_api_sync,
            "supports_csv_import": a.spec.supports_csv_import,
            "supports_pagination": a.spec.supports_pagination,
            "docs_note": a.spec.docs_note,
            "requires_external_subscription": a.spec.requires_external_subscription,
        }
        for a in BROKER_REGISTRY.values()
    ]


def get_broker_adapter(code: str) -> BaseBrokerAdapter:
    adapter = BROKER_REGISTRY.get(code.lower().strip())
    if not adapter:
        raise ValueError(f"Unsupported broker adapter: {code}")
    return adapter
