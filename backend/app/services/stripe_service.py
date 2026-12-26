"""Stripe Billing REST Client & Webhook Signature Verifier (Phase 9).

Uses pure stdlib HMAC-SHA256 + httpx (strict HTTPS api.stripe.com via url_guard).
Zero extra heavyweight SDK dependency; supports both test (`sk_test_`) and live (`sk_live_`) modes.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Optional

import httpx

from app.core.config import get_settings
from app.core.url_guard import APPROVED_BILLING_HOSTS, validate_outbound_url

settings = get_settings()

PRICE_ID_MAP = {
    ("pro", "monthly"): lambda: settings.STRIPE_PRICE_PRO_MONTHLY,
    ("pro", "yearly"): lambda: settings.STRIPE_PRICE_PRO_YEARLY,
    ("institutional", "monthly"): lambda: settings.STRIPE_PRICE_INSTITUTIONAL_MONTHLY,
    ("institutional", "yearly"): lambda: settings.STRIPE_PRICE_INSTITUTIONAL_YEARLY,
}


def billing_status() -> dict[str, Any]:
    key = (settings.STRIPE_SECRET_KEY or "").strip()
    if not key:
        mode = "unconfigured"
    elif key.startswith("sk_test_") or key.startswith("rk_test_"):
        mode = "stripe_test"
    elif key.startswith("sk_live_") or key.startswith("rk_live_"):
        mode = "stripe_live"
    else:
        mode = "stripe_configured"
    return {
        "configured": bool(key),
        "mode": mode,
        "webhook_configured": bool(settings.STRIPE_WEBHOOK_SECRET),
        "prices_configured": {
            "pro_monthly": bool(settings.STRIPE_PRICE_PRO_MONTHLY),
            "pro_yearly": bool(settings.STRIPE_PRICE_PRO_YEARLY),
            "institutional_monthly": bool(settings.STRIPE_PRICE_INSTITUTIONAL_MONTHLY),
            "institutional_yearly": bool(settings.STRIPE_PRICE_INSTITUTIONAL_YEARLY),
        },
        "required_env_vars": [
            "STRIPE_SECRET_KEY",
            "STRIPE_WEBHOOK_SECRET",
            "STRIPE_PRICE_PRO_MONTHLY",
            "STRIPE_PRICE_PRO_YEARLY",
            "STRIPE_PRICE_INSTITUTIONAL_MONTHLY",
            "STRIPE_PRICE_INSTITUTIONAL_YEARLY",
        ],
    }


def verify_stripe_signature(payload: bytes, sig_header: str, secret: str, tolerance_seconds: int = 300) -> bool:
    """Verify Stripe `Stripe-Signature` header (`t=<ts>,v1=<hex_sig>`) with replay tolerance."""
    if not sig_header or not secret:
        return False
    parts: dict[str, list[str]] = {}
    for item in sig_header.split(","):
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        parts.setdefault(k.strip(), []).append(v.strip())
    ts_list = parts.get("t")
    sigs = parts.get("v1", [])
    if not ts_list or not sigs:
        return False
    try:
        ts_int = int(ts_list[0])
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > tolerance_seconds:
        return False
    signed_payload = f"{ts_int}.".encode("utf-8") + payload
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


def create_checkout_session(
    *,
    user_id: str,
    user_email: str,
    plan_code: str,
    billing_cycle: str,
    success_url: str,
    cancel_url: str,
    customer_id: Optional[str] = None,
) -> dict[str, Any]:
    if not settings.STRIPE_SECRET_KEY:
        raise RuntimeError("STRIPE_SECRET_KEY is not configured.")
    price_fn = PRICE_ID_MAP.get((plan_code, billing_cycle))
    price_id = price_fn() if price_fn else ""
    if not price_id:
        raise RuntimeError(f"Stripe Price ID not configured for {plan_code}/{billing_cycle}.")

    base = validate_outbound_url("https://api.stripe.com", APPROVED_BILLING_HOSTS)
    form: dict[str, str] = {
        "mode": "subscription",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": user_id,
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "metadata[user_id]": user_id,
        "metadata[plan_code]": plan_code,
        "metadata[billing_cycle]": billing_cycle,
        "subscription_data[metadata][user_id]": user_id,
        "subscription_data[metadata][plan_code]": plan_code,
        "subscription_data[metadata][billing_cycle]": billing_cycle,
    }
    if customer_id:
        form["customer"] = customer_id
    else:
        form["customer_email"] = user_email

    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            f"{base}/v1/checkout/sessions",
            auth=(settings.STRIPE_SECRET_KEY, ""),
            data=form,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Stripe Checkout error (HTTP {resp.status_code}): {resp.text[:300]}")
        data = resp.json()
    return {"session_id": data["id"], "url": data["url"]}


def create_portal_session(*, customer_id: str, return_url: str) -> dict[str, Any]:
    if not settings.STRIPE_SECRET_KEY:
        raise RuntimeError("STRIPE_SECRET_KEY is not configured.")
    if not customer_id:
        raise ValueError("No Stripe customer is linked to this account yet.")
    base = validate_outbound_url("https://api.stripe.com", APPROVED_BILLING_HOSTS)
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            f"{base}/v1/billing_portal/sessions",
            auth=(settings.STRIPE_SECRET_KEY, ""),
            data={"customer": customer_id, "return_url": return_url},
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Stripe Portal error (HTTP {resp.status_code}): {resp.text[:300]}")
        data = resp.json()
    return {"url": data["url"]}
