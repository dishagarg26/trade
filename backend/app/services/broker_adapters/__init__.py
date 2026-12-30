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
    """Read-only MT4/MT5 adapter built for Vantage Markets and compatible brokers.

    Two fully operational read-only connection modes (zero fake syncs, zero order placement):
    1. MODE 1 — MetaApi Cloud:
       Uses server-side `METAAPI_TOKEN` (or optional per-connection `metaapi_token`) with ONLY
       MT5 Login ID + exact broker server + investor (read-only) password.
       Checks existing MetaApi accounts (no duplicates), provisions, deploys, waits for sync,
       and fetches balance, equity, margin, open positions, historical deals, commissions,
       swaps, and realized P&L.
    2. MODE 2 — Self-hosted Windows MT5 Bridge:
       When running on Windows with the official `MetaTrader5` Python package (local terminal
       or Windows VPS), connects read-only via `account_info()`, `positions_get()`, and
       `history_deals_get()`. Remote servers use the downloadable `edgeledger_mt5_agent.py`
       which pushes heartbeats, metrics, positions, and deduplicated deals every 15s.
    """

    VANTAGE_SERVERS = (
        "VantageInternational-Demo",
        "VantageInternational-Live 15",
        "VantageInternational-Live",
        "VantageGlobal-Demo",
        "VantageMarkets-Demo",
    )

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

    def _serialize_mt5_positions(self, positions: list[Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in positions or []:
            ticket = getattr(p, "ticket", None) or (p.get("id") if isinstance(p, dict) else None)
            if isinstance(p, dict):
                ptype = str(p.get("type", "")).upper()
                direction = "long" if "BUY" in ptype else "short"
                out.append({
                    "ticket": str(ticket or ""),
                    "symbol": str(p.get("symbol") or "").upper(),
                    "direction": direction,
                    "volume": float(p.get("volume") or 0),
                    "open_price": float(p.get("openPrice") or p.get("price_open") or 0),
                    "current_price": float(p.get("currentPrice") or p.get("price_current") or 0),
                    "stop_loss": float(p.get("stopLoss") or 0) if p.get("stopLoss") else None,
                    "take_profit": float(p.get("takeProfit") or 0) if p.get("takeProfit") else None,
                    "unrealized_pnl": round(float(p.get("profit") or 0), 2),
                    "swap": round(float(p.get("swap") or 0), 2),
                    "commission": round(float(p.get("commission") or 0), 2),
                    "open_time": str(p.get("time") or ""),
                })
            else:
                direction = "long" if getattr(p, "type", 0) == 0 else "short"
                out.append({
                    "ticket": str(ticket or ""),
                    "symbol": str(getattr(p, "symbol", "")).upper(),
                    "direction": direction,
                    "volume": float(getattr(p, "volume", 0)),
                    "open_price": float(getattr(p, "price_open", 0)),
                    "current_price": float(getattr(p, "price_current", 0)),
                    "stop_loss": float(getattr(p, "sl", 0)) if getattr(p, "sl", 0) else None,
                    "take_profit": float(getattr(p, "tp", 0)) if getattr(p, "tp", 0) else None,
                    "unrealized_pnl": round(float(getattr(p, "profit", 0)), 2),
                    "swap": round(float(getattr(p, "swap", 0)), 2),
                    "commission": 0.0,
                    "open_time": datetime.fromtimestamp(getattr(p, "time", 0), tz=timezone.utc).isoformat()
                    if getattr(p, "time", 0) else "",
                })
        return out

    def _try_local_mt5(self, credentials: dict[str, Any], action: str, since_iso: Optional[str] = None):
        """Directly log into MT5 via official Windows `MetaTrader5` package when available (read-only)."""
        if self.spec.code != "mt5":
            return None
        try:
            import MetaTrader5 as mt5  # type: ignore
        except ImportError:
            return None
        import os

        login_raw = str(credentials.get("login", "")).strip()
        password = str(credentials.get("investor_password", "")).strip()
        server = str(credentials.get("server", "")).strip()
        term_path = str(credentials.get("terminal_path") or os.getenv("MT5_TERMINAL_PATH") or "").strip()
        if not (login_raw.isdigit() and password and server):
            return None
        init_kwargs: dict[str, Any] = {
            "login": int(login_raw),
            "password": password,
            "server": server,
        }
        if term_path:
            init_kwargs["path"] = term_path
        try:
            if not mt5.initialize(**init_kwargs):
                err = mt5.last_error()
                err_code = err[0] if isinstance(err, (tuple, list)) and err else None
                status_val = "auth_failed" if err_code == -6 else "disconnected"
                return {
                    "ok": False,
                    "status": status_val,
                    "sync_mode": "local_mt5",
                    "trades": [],
                    "message": _redact(
                        f"MT5 direct login failed ({err}). Verify Vantage Server, Login ID, and Investor Password.",
                        [password],
                    ),
                }
            info = mt5.account_info()
            if not info:
                return {
                    "ok": False,
                    "status": "disconnected",
                    "sync_mode": "local_mt5",
                    "trades": [],
                    "message": f"MT5 terminal initialized but account_info() returned None: {mt5.last_error()}",
                }
            positions_raw = mt5.positions_get() or []
            positions = self._serialize_mt5_positions(list(positions_raw))
            metrics = {
                "login": str(info.login),
                "server": str(info.server),
                "currency": str(info.currency),
                "balance": round(float(info.balance), 2),
                "equity": round(float(info.equity), 2),
                "margin": round(float(getattr(info, "margin", 0)), 2),
                "free_margin": round(float(getattr(info, "margin_free", 0)), 2),
                "leverage": int(getattr(info, "leverage", 0)),
                "open_positions_count": len(positions),
                "source": "local_mt5",
            }
            if action == "test":
                return {
                    "ok": True,
                    "status": "verified",
                    "account_metrics": metrics,
                    "open_positions": positions,
                    "message": (
                        f"Connected and verified MT5 account #{info.login} on {info.server} "
                        f"(balance: {metrics['balance']} {metrics['currency']}, equity: {metrics['equity']})."
                    ),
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
                if getattr(d, "type", None) not in (0, 1):  # DEAL_TYPE_BUY / DEAL_TYPE_SELL only
                    continue
                by_pos.setdefault(d.position_id or d.ticket, []).append(d)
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
                deal_ids = ",".join(str(getattr(l, "ticket", "")) for l in legs if getattr(l, "ticket", ""))
                if outs:
                    ex = outs[-1]
                    gross = sum(float(l.profit) for l in outs)
                    trades.append({
                        "external_id": f"mt5-deal-{getattr(ex, 'ticket', pos_id)}",
                        "symbol": str(entry.symbol),
                        "asset_class": "forex",
                        "direction": direction,
                        "status": "closed",
                        "entry_time": datetime.fromtimestamp(entry.time, tz=timezone.utc).isoformat(),
                        "exit_time": datetime.fromtimestamp(ex.time, tz=timezone.utc).isoformat(),
                        "entry_price": str(entry.price),
                        "exit_price": str(ex.price),
                        "quantity": str(sum(float(l.volume) for l in outs)),
                        "commissions": str(round(comm, 4)),
                        "fees": str(round(fee, 4)),
                        "swap_charges": str(round(swap, 4)),
                        "gross_pnl": str(round(gross, 4)),
                        "net_pnl": str(round(gross - comm - fee + swap, 4)),
                        "exchange": "MT5",
                        "notes": f"MT5 position #{pos_id} (deals: {deal_ids})",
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
                        "swap_charges": str(round(swap, 4)),
                        "exchange": "MT5",
                        "notes": f"MT5 open position #{pos_id} (deals: {deal_ids})",
                    })
            return {
                "ok": True,
                "status": "verified",
                "trades": trades,
                "account_metrics": metrics,
                "open_positions": positions,
                "sync_mode": "local_mt5_direct",
                "message": f"Synced {len(trades)} trade(s) and {len(positions)} open position(s) directly from MT5 #{info.login}.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "status": "disconnected",
                "sync_mode": "local_mt5",
                "trades": [],
                "message": _redact(f"Direct MT5 error: {exc}", [password]),
            }
        finally:
            try:
                mt5.shutdown()
            except Exception:
                pass

    def _find_existing_metaapi_account(
        self,
        client: httpx.Client,
        prov_base: str,
        token: str,
        login: str,
        server: str,
        tenant_tag: str = "",
    ) -> Optional[dict[str, Any]]:
        """Tenant-isolated MetaApi lookup: NEVER reuse another tenant's account under a shared token."""
        try:
            r = client.get(
                f"{prov_base}/users/current/accounts",
                headers={"auth-token": token},
            )
            if r.status_code != 200:
                return None
            items = r.json()
            if not isinstance(items, list):
                return None
            for acc in items:
                matches_identity = (
                    str(acc.get("login") or "").strip() == login
                    and str(acc.get("server") or "").strip().lower() == server.lower()
                    and str(acc.get("platform") or "").strip().lower() == self.spec.code
                )
                if not matches_identity:
                    continue
                if tenant_tag:
                    # Strictly require tenant ownership prefix when shared METAAPI_TOKEN is used
                    acc_name = str(acc.get("name") or "")
                    if acc_name.startswith(f"EL:{tenant_tag}:"):
                        return acc
                    continue
                return acc
        except Exception:
            return None
        return None

    def provision_cloud_account(
        self, credentials: dict[str, Any]
    ) -> tuple[Optional[str], str, str, str]:
        """Find or auto-provision a tenant-isolated MetaApi Cloud MT4/MT5 account."""
        token = self._effective_metaapi_token(credentials)
        existing_id = str(credentials.get("metaapi_account_id") or "").strip()
        if existing_id:
            return existing_id, self._effective_region(credentials), "", "connecting"
        if not token:
            return None, self._effective_region(credentials), "", "configured"
        login = str(credentials.get("login") or "").strip()
        password = str(credentials.get("investor_password") or "").strip()
        server = str(credentials.get("server") or "").strip()
        tenant_tag = str(credentials.get("_tenant_id") or "").strip()[:12]
        if not (login and password and server):
            return (
                None,
                self._effective_region(credentials),
                "Exact Broker Server, Account Login ID, and Investor Password are required for MetaApi Cloud.",
                "configured",
            )
        try:
            prov_base = self._provision_url()
            with httpx.Client(timeout=25.0) as client:
                found = self._find_existing_metaapi_account(
                    client, prov_base, token, login, server, tenant_tag=tenant_tag
                )
                if found and found.get("_id"):
                    return (
                        str(found["_id"]),
                        str(found.get("region") or self._effective_region(credentials)),
                        "",
                        "connecting",
                    )
                if found and found.get("id"):
                    return (
                        str(found["id"]),
                        str(found.get("region") or self._effective_region(credentials)),
                        "",
                        "connecting",
                    )
                acc_label = (
                    f"EL:{tenant_tag}:{self.spec.code.upper()}:{login}"
                    if tenant_tag
                    else f"EdgeLedger {self.spec.code.upper()} {login} ({server})"
                )
                body = {
                    "name": acc_label,
                    "type": "cloud-g2",
                    "login": login,
                    "password": password,
                    "server": server,
                    "platform": self.spec.code,
                    "magic": 0,
                    "reliability": "regular",
                }
                r = client.post(
                    f"{prov_base}/users/current/accounts",
                    headers={"auth-token": token, "Content-Type": "application/json"},
                    json=body,
                )
            if r.status_code in (200, 201, 202):
                data = r.json()
                acc_id = str(data.get("id") or data.get("_id") or "")
                region = str(data.get("region") or self._effective_region(credentials))
                return acc_id, region, "", "connecting"
            if r.status_code in (401, 403):
                return (
                    None,
                    self._effective_region(credentials),
                    _redact(
                        f"MetaApi authentication failed (HTTP {r.status_code}). Check server METAAPI_TOKEN.",
                        [token, password],
                    ),
                    "auth_failed",
                )
            return (
                None,
                self._effective_region(credentials),
                _redact(
                    f"MetaApi provisioning failed (HTTP {r.status_code}): {r.text[:220]}",
                    [token, password],
                ),
                "disconnected",
            )
        except Exception as exc:
            return (
                None,
                self._effective_region(credentials),
                _redact(f"MetaApi provisioning error: {exc}", [token, password]),
                "disconnected",
            )

    def _ensure_deployed_and_synced(
        self,
        client: httpx.Client,
        prov_base: str,
        token: str,
        acc_id: str,
        region: str,
        max_polls: int = 3,
    ) -> dict[str, Any]:
        """Deploy the MetaApi account if needed and perform bounded polling for sync readiness."""
        headers = {"auth-token": token}
        last_state = ""
        last_conn = ""
        cur_region = region
        for attempt in range(max_polls):
            r = client.get(f"{prov_base}/users/current/accounts/{acc_id}", headers=headers)
            if r.status_code in (401, 403):
                return {
                    "ready": False,
                    "status": "auth_failed",
                    "region": cur_region,
                    "metaapi_state": last_state,
                    "connection_status": last_conn,
                    "message": f"MetaApi rejected token (HTTP {r.status_code}). Check METAAPI_TOKEN.",
                }
            if r.status_code != 200:
                return {
                    "ready": False,
                    "status": "connecting",
                    "region": cur_region,
                    "metaapi_state": last_state,
                    "connection_status": last_conn,
                    "message": f"MetaApi account status returned HTTP {r.status_code}. Retry shortly.",
                }
            acct = r.json()
            if not isinstance(acct, dict):
                return {"ready": True, "status": "verified", "region": cur_region, "metaapi_state": "", "connection_status": "", "message": ""}
            # Backwards-compatibility: if upstream returns only account-information shape (no state/connectionStatus)
            if "state" not in acct and "connectionStatus" not in acct:
                return {"ready": True, "status": "verified", "region": cur_region, "metaapi_state": "", "connection_status": "", "message": ""}

            last_state = str(acct.get("state") or "").upper()
            last_conn = str(acct.get("connectionStatus") or "").upper()
            if acct.get("region"):
                cur_region = str(acct["region"])

            if last_conn == "AUTHENTICATION_FAILED":
                return {
                    "ready": False,
                    "status": "auth_failed",
                    "region": cur_region,
                    "metaapi_state": last_state,
                    "connection_status": last_conn,
                    "message": "Broker authentication failed — check Vantage MT5 Login ID, exact server name, and Investor Password.",
                }
            if last_state in ("UNDEPLOYED", "CREATED", "DRAFT", ""):
                client.post(f"{prov_base}/users/current/accounts/{acc_id}/deploy", headers=headers)
                last_state = "DEPLOYING"
            if last_state == "DEPLOYED" and last_conn == "CONNECTED":
                return {
                    "ready": True,
                    "status": "verified",
                    "region": cur_region,
                    "metaapi_state": last_state,
                    "connection_status": last_conn,
                    "message": "",
                }
            if attempt < max_polls - 1:
                time.sleep(0.5)
        return {
            "ready": False,
            "status": "connecting",
            "region": cur_region,
            "metaapi_state": last_state,
            "connection_status": last_conn,
            "message": (
                f"MetaApi account deployed and synchronizing (state: {last_state or 'UNKNOWN'}, "
                f"connection: {last_conn or 'DISCONNECTED'}). Retry Test/Sync in 30–60 seconds."
            ),
        }

    def _fetch_metaapi_snapshot(
        self, client: httpx.Client, base: str, token: str, acc_id: str
    ) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]], int, str]:
        headers = {"auth-token": token}
        r = client.get(f"{base}/users/current/accounts/{acc_id}/account-information", headers=headers)
        if r.status_code != 200:
            return None, [], r.status_code, r.text[:200]
        info = r.json()
        positions: list[dict[str, Any]] = []
        try:
            pr = client.get(f"{base}/users/current/accounts/{acc_id}/positions", headers=headers)
            if pr.status_code == 200 and isinstance(pr.json(), list):
                positions = self._serialize_mt5_positions(pr.json())
        except Exception:
            positions = []
        metrics = {
            "login": str(info.get("login") or ""),
            "server": str(info.get("server") or ""),
            "currency": str(info.get("currency") or "USD"),
            "balance": round(float(info.get("balance") or 0), 2),
            "equity": round(float(info.get("equity") if info.get("equity") is not None else info.get("balance") or 0), 2),
            "margin": round(float(info.get("margin") or 0), 2),
            "free_margin": round(float(info.get("freeMargin") or 0), 2),
            "leverage": int(info.get("leverage") or 0),
            "open_positions_count": len(positions),
            "trade_allowed": bool(info.get("tradeAllowed", False)),
            "source": "metaapi_cloud",
        }
        return metrics, positions, 200, ""

    def validate_credentials(self, credentials: dict[str, Any]) -> tuple[bool, str]:
        if str(credentials.get("metaapi_account_id", "")).strip() and self._effective_metaapi_token(credentials):
            return True, "MetaApi Cloud bridge credentials validated (read-only)."
        if str(credentials.get("login", "")).strip() and str(credentials.get("server", "")).strip():
            if str(credentials.get("investor_password", "")).strip():
                return True, f"{self.spec.name} credentials saved (Server + Login ID + Investor Password)."
            return True, "Account metadata saved. Add Investor Password or use the Windows MT5 Bridge."
        return False, "Enter your exact Broker Server (e.g. VantageInternational-Demo), Account Login ID, and Investor (Read-Only) Password."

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

        # 2. MODE 1: MetaApi Cloud (uses server METAAPI_TOKEN to provision/deploy/sync from login+server+password)
        token = self._effective_metaapi_token(credentials)
        password = str(credentials.get("investor_password") or "").strip()
        acc_id = str(credentials.get("metaapi_account_id", "")).strip()
        region = self._effective_region(credentials)
        if token and not acc_id:
            new_id, region, err, prov_status = self.provision_cloud_account(credentials)
            if err:
                return {"ok": False, "status": prov_status, "message": err}
            acc_id = new_id or ""

        if not token or not acc_id:
            return {
                "ok": False,
                "status": "configured",
                "message": (
                    f"Direct cloud {self.spec.name} login requires setting server-side METAAPI_TOKEN in Vercel "
                    "Environment Variables (Mode 1: MetaApi Cloud), OR clicking 'Bridge & Setup' to run the free "
                    "Windows MT5 Bridge Agent (Mode 2)."
                ),
            }
        try:
            prov_base = self._provision_url()
            with httpx.Client(timeout=18.0) as client:
                state_res = self._ensure_deployed_and_synced(client, prov_base, token, acc_id, region)
                region = state_res["region"]
                if not state_res["ready"]:
                    return {
                        "ok": False,
                        "status": state_res["status"],
                        "provisioned_account_id": acc_id,
                        "provisioned_region": region,
                        "metaapi_state": state_res["metaapi_state"],
                        "connection_status": state_res["connection_status"],
                        "message": _redact(state_res["message"], [token, password]),
                    }
                base = self._region_client_url(region)
                metrics, positions, code, err_body = self._fetch_metaapi_snapshot(client, base, token, acc_id)
            if code == 200 and metrics is not None:
                return {
                    "ok": True,
                    "status": "verified",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "metaapi_state": state_res["metaapi_state"] or "DEPLOYED",
                    "connection_status": state_res["connection_status"] or "CONNECTED",
                    "account_metrics": metrics,
                    "open_positions": positions,
                    "message": (
                        f"{self.spec.name} connected and verified via MetaApi Cloud "
                        f"(balance: {metrics['balance']} {metrics['currency']}, equity: {metrics['equity']}, "
                        f"open positions: {len(positions)})."
                    ),
                }
            if code in (401, 403):
                return {
                    "ok": False,
                    "status": "auth_failed",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "message": _redact(f"MetaApi authentication failed (HTTP {code}).", [token, password]),
                }
            if code in (404, 503, 504):
                return {
                    "ok": False,
                    "status": "connecting",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "message": f"{self.spec.name} cloud terminal is synchronizing (HTTP {code}). Retry Test/Sync in 30–60 seconds.",
                }
            return {
                "ok": False,
                "status": "disconnected",
                "provisioned_account_id": acc_id,
                "provisioned_region": region,
                "message": _redact(f"MetaApi Cloud returned HTTP {code}: {err_body}", [token, password]),
            }
        except Exception as exc:
            return {"ok": False, "status": "disconnected", "message": _redact(f"MetaApi Cloud error: {exc}", [token, password])}

    def _normalize_metaapi_deals(self, deals: list[dict[str, Any]], symbol: Optional[str] = None) -> list[dict[str, Any]]:
        by_pos: dict[str, list[dict[str, Any]]] = {}
        for d in deals:
            if d.get("type") not in ("DEAL_TYPE_BUY", "DEAL_TYPE_SELL"):
                continue
            pid = str(d.get("positionId") or d.get("id") or "")
            if pid:
                by_pos.setdefault(pid, []).append(d)
        trades: list[dict[str, Any]] = []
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
            deal_ids = ",".join(str(l.get("id") or "") for l in legs if l.get("id"))
            if outs:
                ex = outs[-1]
                exit_deal_id = str(ex.get("id") or pid)
                gross = sum(float(l.get("profit") or 0) for l in outs)
                trades.append({
                    "external_id": f"mt5-deal-{exit_deal_id}",
                    "symbol": sym,
                    "asset_class": "forex",
                    "direction": direction,
                    "status": "closed",
                    "entry_time": str(entry.get("time")),
                    "exit_time": str(ex.get("time")),
                    "entry_price": str(entry.get("price", 0)),
                    "exit_price": str(ex.get("price", 0)),
                    "quantity": str(sum(float(l.get("volume") or 0) for l in outs) or entry.get("volume", 0)),
                    "commissions": str(round(comm, 4)),
                    "swap_charges": str(round(swap, 4)),
                    "gross_pnl": str(round(gross, 4)),
                    "net_pnl": str(round(gross - comm + swap, 4)),
                    "exchange": self.spec.code.upper(),
                    "notes": f"MetaApi {self.spec.code.upper()} position #{pid} (deals: {deal_ids})",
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
                    "swap_charges": str(round(swap, 4)),
                    "exchange": self.spec.code.upper(),
                    "notes": f"MetaApi {self.spec.code.upper()} open position #{pid} (deals: {deal_ids})",
                })
        return trades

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

        # 2. MODE 1: MetaApi Cloud sync (provisions, deploys, fetches metrics, positions & deals)
        token = self._effective_metaapi_token(credentials)
        password = str(credentials.get("investor_password") or "").strip()
        acc_id = str(credentials.get("metaapi_account_id", "")).strip()
        region = self._effective_region(credentials)
        if token and not acc_id:
            new_id, region, err, prov_status = self.provision_cloud_account(credentials)
            if err:
                return {"ok": False, "status": prov_status, "trades": [], "sync_mode": "live_error", "message": err}
            acc_id = new_id or ""

        if not token or not acc_id:
            return {
                "ok": False,
                "status": "configured",
                "trades": [],
                "sync_mode": "bridge_required",
                "message": (
                    f"To connect {self.spec.name} directly in the cloud (Mode 1), set METAAPI_TOKEN in Vercel "
                    "Environment Variables. Or click 'Bridge & Setup' to run the Windows MT5 Bridge Agent (Mode 2)."
                ),
            }
        try:
            from datetime import timedelta

            prov_base = self._provision_url()
            start_dt = (
                datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                if since_iso
                else datetime.now(timezone.utc) - timedelta(days=90)
            )
            end_dt = datetime.now(timezone.utc) + timedelta(minutes=5)
            with httpx.Client(timeout=25.0) as client:
                state_res = self._ensure_deployed_and_synced(client, prov_base, token, acc_id, region)
                region = state_res["region"]
                if not state_res["ready"]:
                    return {
                        "ok": False,
                        "status": state_res["status"],
                        "trades": [],
                        "sync_mode": "metaapi_cloud",
                        "provisioned_account_id": acc_id,
                        "provisioned_region": region,
                        "metaapi_state": state_res["metaapi_state"],
                        "connection_status": state_res["connection_status"],
                        "message": _redact(state_res["message"], [token, password]),
                    }
                base = self._region_client_url(region)
                metrics, positions, snap_code, snap_err = self._fetch_metaapi_snapshot(client, base, token, acc_id)
                if snap_code in (401, 403):
                    return {
                        "ok": False,
                        "status": "auth_failed",
                        "trades": [],
                        "sync_mode": "metaapi_cloud",
                        "provisioned_account_id": acc_id,
                        "provisioned_region": region,
                        "message": f"MetaApi authentication failed (HTTP {snap_code}).",
                    }
                r = client.get(
                    f"{base}/users/current/accounts/{acc_id}/history-deals/time/{start_dt.isoformat()}/{end_dt.isoformat()}",
                    headers={"auth-token": token},
                )
            if r.status_code in (401, 403):
                return {
                    "ok": False,
                    "status": "auth_failed",
                    "trades": [],
                    "sync_mode": "metaapi_cloud",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "message": f"MetaApi authentication failed fetching deals (HTTP {r.status_code}).",
                }
            if r.status_code != 200:
                return {
                    "ok": False,
                    "status": "connecting" if r.status_code in (404, 503, 504) else "disconnected",
                    "trades": [],
                    "sync_mode": "live_error",
                    "provisioned_account_id": acc_id,
                    "provisioned_region": region,
                    "account_metrics": metrics,
                    "open_positions": positions,
                    "message": _redact(f"MetaApi Cloud returned HTTP {r.status_code} fetching deals.", [token, password]),
                }
            raw_json = r.json()
            deals = raw_json if isinstance(raw_json, list) else raw_json.get("deals", [])
            trades = self._normalize_metaapi_deals(deals, symbol=symbol)
            return {
                "ok": True,
                "status": "verified",
                "trades": trades,
                "account_metrics": metrics,
                "open_positions": positions,
                "sync_mode": "metaapi_cloud",
                "provisioned_account_id": acc_id,
                "provisioned_region": region,
                "metaapi_state": state_res["metaapi_state"] or "DEPLOYED",
                "connection_status": state_res["connection_status"] or "CONNECTED",
                "message": (
                    f"Synced {len(trades)} {self.spec.name} trade(s) and {len(positions)} open position(s) "
                    f"via MetaApi Cloud."
                ),
            }
        except Exception as exc:
            return {
                "ok": False,
                "status": "disconnected",
                "trades": [],
                "sync_mode": "live_error",
                "message": _redact(f"MetaApi sync failed: {exc}", [token, password]),
            }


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
        auth_type="bridge", read_only_scope="Investor (Read-Only) Password — Mode 1: MetaApi Cloud | Mode 2: Windows MT5 Bridge",
        required_fields=[
            {"key": "server", "label": "Broker Server (e.g. VantageInternational-Demo)", "type": "text"},
            {"key": "login", "label": "Account Login ID", "type": "text"},
            {"key": "investor_password", "label": "Investor Password (Read-Only)", "type": "password"},
        ],
        supports_live_api_sync=True, supports_csv_import=True, supports_pagination=False,
        docs_note="Built for Vantage Markets & MT5 brokers. Mode 1: MetaApi Cloud (uses server METAAPI_TOKEN). Mode 2: Self-hosted Windows MT5 Bridge Agent (15s live heartbeat & sync). Strictly read-only.",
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
