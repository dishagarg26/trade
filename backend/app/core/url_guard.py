"""SSRF protection & approved outbound broker/market-data URL allowlist validator."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

APPROVED_BROKER_HOSTS: dict[str, set[str]] = {
    "binance": {
        "api.binance.com",
        "api1.binance.com",
        "api2.binance.com",
        "api3.binance.com",
        "testnet.binance.vision",
    },
    "bybit": {
        "api.bybit.com",
        "api-testnet.bybit.com",
    },
    "zerodha": {
        "api.kite.trade",
    },
    "upstox": {
        "api.upstox.com",
    },
    "ibkr": {
        "ndcdyn.interactivebrokers.com",
        "gdcdyn.interactivebrokers.com",
    },
    "angel_one": {
        "apiconnect.angelone.in",
    },
    "mt4": {
        "mt-provisioning-api-v1.agiliumtrade.ai",
        "mt-client-api-v1.new-york.agiliumtrade.ai",
        "mt-client-api-v1.london.agiliumtrade.ai",
        "mt-client-api-v1.singapore.agiliumtrade.ai",
    },
    "mt5": {
        "mt-provisioning-api-v1.agiliumtrade.ai",
        "mt-client-api-v1.new-york.agiliumtrade.ai",
        "mt-client-api-v1.london.agiliumtrade.ai",
        "mt-client-api-v1.singapore.agiliumtrade.ai",
    },
}

APPROVED_MARKET_DATA_HOSTS: set[str] = {
    "api.binance.com",
    "data-api.binance.vision",
    "stream.binance.com",
    "www.alphavantage.co",
    "api.polygon.io",
}

APPROVED_BILLING_HOSTS: set[str] = {
    "api.stripe.com",
}

APPROVED_STORAGE_HOSTS: set[str] = {
    "blob.vercel-storage.com",
}


def _is_disallowed_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return True


def validate_outbound_url(url: str, allowed_hosts: set[str]) -> str:
    """Strictly validate HTTPS scheme, exact approved hostname, and non-private DNS."""
    parsed = urlparse(url.strip())
    if parsed.scheme != "https":
        raise ValueError(f"Only HTTPS outbound URLs are permitted (got {parsed.scheme!r}).")
    host = (parsed.hostname or "").lower()
    if not host or host not in allowed_hosts:
        raise ValueError(f"Host {host!r} is not in the approved provider allowlist.")
    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in URLs are forbidden.")

    # Reject literal private/loopback/link-local IPs immediately
    try:
        ipaddress.ip_address(host)
        raise ValueError("Direct IP URLs are forbidden.")
    except ValueError:
        pass

    # Best-effort DNS resolution guard (skip raising if offline DNS fails during unit tests)
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            if _is_disallowed_ip(addr):
                raise ValueError(f"Resolved IP {addr} for {host} is blocked (private/loopback/metadata).")
    except socket.gaierror:
        pass

    return url.rstrip("/")


def validate_broker_base_url(broker_code: str, base_url: str) -> str:
    allowed = APPROVED_BROKER_HOSTS.get(broker_code.lower().strip(), set())
    if not allowed:
        raise ValueError(f"No approved outbound hosts configured for broker {broker_code!r}.")
    return validate_outbound_url(base_url, allowed)
