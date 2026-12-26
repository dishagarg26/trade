"""Modular Broker Adapter Architecture.

HONESTY & SECURITY CONTRACT:
- Every adapter uses read-only, authorized broker APIs where possible.
- No fake or simulated trade syncs are ever returned as real broker data.
- Credentials are encrypted at rest with Fernet and masked in all API responses.
- When external API credentials or proprietary SDK gateways (e.g., MT4/MT5 Terminal
  or IBKR Client Portal Gateway) are absent, adapters return clear status reports
  and direct users to configure credentials or use the CSV/Excel importer.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class BrokerSpec:
    code: str
    name: str
    asset_classes: list[str]
    auth_type: str  # api_key | oauth | gateway | bridge
    read_only_scope: str
    required_fields: list[dict[str, str]]
    supports_live_api_sync: bool
    supports_csv_import: bool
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
                "Live API handshake requires network access to the broker's authorized endpoint "
                "and valid production/paper API keys. No synthetic trades were imported."
            ),
        }

    def sync_trades(self, credentials: dict[str, Any], since_iso: Optional[str] = None) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "trades": [], "message": msg}
        return {
            "ok": False,
            "trades": [],
            "message": (
                f"Automated sync for {self.spec.name} is not executed without live verified "
                "broker session/credentials. Please verify API connectivity or upload your "
                "broker export CSV/Excel statement in Import Trades."
            ),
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
    """Read-only Binance Spot/Futures trade history adapter (requires user API key + secret)."""

    def test_connection(self, credentials: dict[str, Any]) -> dict[str, Any]:
        ok, msg = self.validate_credentials(credentials)
        if not ok:
            return {"ok": False, "status": "pending_credentials", "message": msg}
        import hashlib
        import hmac
        import time
        import httpx

        api_key = str(credentials["api_key"]).strip()
        api_secret = str(credentials["api_secret"]).strip()
        base_url = str(credentials.get("base_url") or "https://api.binance.com").rstrip("/")
        ts = int(time.time() * 1000)
        query = f"timestamp={ts}&recvWindow=5000"
        sig = hmac.new(api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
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
            return {"ok": False, "status": "error", "message": f"Unable to reach Binance API: {exc}"}


BROKER_REGISTRY: dict[str, BaseBrokerAdapter] = {
    "mt4": GenericKeyAdapter(BrokerSpec(
        code="mt4",
        name="MetaTrader 4",
        asset_classes=["forex", "cfd", "futures"],
        auth_type="bridge",
        read_only_scope="Investor (read-only) password or HTML/CSV statement export",
        required_fields=[
            {"key": "server", "label": "Broker Server", "type": "text"},
            {"key": "login", "label": "Account Login", "type": "text"},
            {"key": "investor_password", "label": "Investor Password (Read-Only)", "type": "password"},
        ],
        supports_live_api_sync=False,
        supports_csv_import=True,
        docs_note="MT4 does not expose a native cloud REST API. Export your Detailed Statement CSV/HTML or deploy an authorized read-only MT4 bridge EA.",
    )),
    "mt5": GenericKeyAdapter(BrokerSpec(
        code="mt5",
        name="MetaTrader 5",
        asset_classes=["forex", "cfd", "futures", "stocks"],
        auth_type="bridge",
        read_only_scope="Investor (read-only) password via MT5 Python Terminal Bridge",
        required_fields=[
            {"key": "server", "label": "Broker Server", "type": "text"},
            {"key": "login", "label": "Account Login", "type": "text"},
            {"key": "investor_password", "label": "Investor Password (Read-Only)", "type": "password"},
        ],
        supports_live_api_sync=False,
        supports_csv_import=True,
        docs_note="Live MT5 sync requires the MetaTrader5 desktop terminal running locally on Windows with your read-only investor password. CSV/XLSX history export works cross-platform.",
    )),
    "ibkr": GenericKeyAdapter(BrokerSpec(
        code="ibkr",
        name="Interactive Brokers",
        asset_classes=["stocks", "options", "futures", "forex", "cfd"],
        auth_type="gateway",
        read_only_scope="Flex Query Token (Read-Only) or Client Portal Gateway",
        required_fields=[
            {"key": "flex_token", "label": "Flex Web Service Token", "type": "password"},
            {"key": "query_id", "label": "Flex Query ID", "type": "text"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Enable a read-only Activity Flex Query in IBKR Client Portal to pull executed trades securely without order-placement privileges.",
    )),
    "binance": BinanceAdapter(BrokerSpec(
        code="binance",
        name="Binance",
        asset_classes=["crypto"],
        auth_type="api_key",
        read_only_scope="Enable Reading only (disable Spot/Margin/Futures trading & withdrawals)",
        required_fields=[
            {"key": "api_key", "label": "API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Create a read-only Binance API key restricted by IP. Live handshake calls /api/v3/account with HMAC-SHA256 signing.",
    )),
    "bybit": GenericKeyAdapter(BrokerSpec(
        code="bybit",
        name="Bybit",
        asset_classes=["crypto"],
        auth_type="api_key",
        read_only_scope="Read-Only API Key (Contract & Spot Trade History)",
        required_fields=[
            {"key": "api_key", "label": "API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Use a V5 read-only API key with no trade/transfer permissions. Trade history CSV export is also supported.",
    )),
    "zerodha": GenericKeyAdapter(BrokerSpec(
        code="zerodha",
        name="Zerodha Kite",
        asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="oauth",
        read_only_scope="Kite Connect API (Order/Tradebook Read-Only)",
        required_fields=[
            {"key": "api_key", "label": "Kite API Key", "type": "text"},
            {"key": "api_secret", "label": "Kite API Secret", "type": "password"},
            {"key": "access_token", "label": "Daily Access Token", "type": "password"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Requires an active Kite Connect developer app subscription (paid API from Zerodha). Console Tradebook CSV import works immediately at zero cost.",
        requires_external_subscription=True,
    )),
    "upstox": GenericKeyAdapter(BrokerSpec(
        code="upstox",
        name="Upstox",
        asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="oauth",
        read_only_scope="Upstox API v2 Read-Only OAuth Token",
        required_fields=[
            {"key": "api_key", "label": "Client ID / API Key", "type": "text"},
            {"key": "api_secret", "label": "API Secret", "type": "password"},
            {"key": "access_token", "label": "OAuth Access Token", "type": "password"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Generate an Upstox developer app and authorize read-only OAuth access, or upload your Upstox trade report CSV.",
    )),
    "angel_one": GenericKeyAdapter(BrokerSpec(
        code="angel_one",
        name="Angel One",
        asset_classes=["indian_equity", "indian_fno", "stocks", "futures", "options"],
        auth_type="api_key",
        read_only_scope="SmartAPI Tradebook Read-Only Session",
        required_fields=[
            {"key": "api_key", "label": "SmartAPI Key", "type": "text"},
            {"key": "client_code", "label": "Client Code", "type": "text"},
            {"key": "jwt_token", "label": "Session JWT Token", "type": "password"},
        ],
        supports_live_api_sync=True,
        supports_csv_import=True,
        docs_note="Uses Angel One SmartAPI credentials. For offline workflows, upload your Angel One tradebook CSV/Excel export.",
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
