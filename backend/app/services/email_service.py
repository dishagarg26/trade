"""Transactional Email Delivery Service (Phase 12).

Supports real SMTP with STARTTLS / SSL for:
- Email verification links
- Password reset links
- Security notifications (password changed)

Honesty guarantee:
- Returns explicit delivery status (`sent`, `unconfigured`, or `failed`).
- Never claims an email was sent when SMTP is unconfigured or fails.
"""
from __future__ import annotations

from email.message import EmailMessage
import html
import logging
import smtplib
import ssl
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger("edgeledger.email")


def is_smtp_configured() -> bool:
    s = get_settings()
    return bool((s.SMTP_HOST or "").strip() and (s.SMTP_FROM or "").strip())


def send_email(
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> dict[str, Any]:
    """Send an email via configured SMTP server. Never raises on unconfigured SMTP."""
    s = get_settings()
    if not is_smtp_configured():
        return {
            "sent": False,
            "status": "unconfigured",
            "detail": "SMTP_HOST / SMTP_FROM environment variables are not configured.",
        }

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s.SMTP_FROM
    msg["To"] = to_email
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        timeout = 12
        context = ssl.create_default_context()
        if int(s.SMTP_PORT) == 465:
            with smtplib.SMTP_SSL(s.SMTP_HOST, int(s.SMTP_PORT), timeout=timeout, context=context) as server:
                if s.SMTP_USER and s.SMTP_PASSWORD:
                    server.login(s.SMTP_USER, s.SMTP_PASSWORD)
                server.send_message(msg)
        else:
            with smtplib.SMTP(s.SMTP_HOST, int(s.SMTP_PORT), timeout=timeout) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                if s.SMTP_USER and s.SMTP_PASSWORD:
                    server.login(s.SMTP_USER, s.SMTP_PASSWORD)
                server.send_message(msg)
        return {"sent": True, "status": "sent", "detail": "Email delivered via SMTP."}
    except Exception as exc:
        logger.warning("SMTP send failed for %s: %s", to_email, exc)
        return {"sent": False, "status": "failed", "detail": f"Email delivery failed: {type(exc).__name__}"}


def send_verification_email(to_email: str, full_name: str, verify_url: str) -> dict[str, Any]:
    safe_name = html.escape(full_name or "Trader")
    safe_url = html.escape(verify_url)
    subject = "Verify your EdgeLedger email address"
    text_body = (
        f"Hi {full_name or 'Trader'},\n\n"
        f"Please verify your EdgeLedger email address by opening:\n{verify_url}\n\n"
        "This link expires in 24 hours. If you did not create an account, ignore this email."
    )
    html_body = (
        f"<div style='font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px'>"
        f"<h2 style='color:#4F46E5'>Verify your EdgeLedger account</h2>"
        f"<p>Hi {safe_name},</p>"
        f"<p>Confirm your email address to complete your EdgeLedger setup:</p>"
        f"<p><a href='{safe_url}' style='display:inline-block;background:#4F46E5;color:#fff;"
        f"padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600'>Verify Email</a></p>"
        f"<p style='color:#64748B;font-size:12px'>This link expires in 24 hours.</p></div>"
    )
    return send_email(to_email, subject, text_body, html_body)


def send_password_reset_email(to_email: str, full_name: str, reset_url: str) -> dict[str, Any]:
    safe_name = html.escape(full_name or "Trader")
    safe_url = html.escape(reset_url)
    subject = "Reset your EdgeLedger password"
    text_body = (
        f"Hi {full_name or 'Trader'},\n\n"
        f"A password reset was requested for your EdgeLedger account. Open this link to set a new password:\n{reset_url}\n\n"
        "This link expires in 2 hours. If you did not request this, you can safely ignore this email."
    )
    html_body = (
        f"<div style='font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px'>"
        f"<h2 style='color:#4F46E5'>Password Reset Request</h2>"
        f"<p>Hi {safe_name},</p>"
        f"<p>Click the button below to choose a new password for your EdgeLedger account:</p>"
        f"<p><a href='{safe_url}' style='display:inline-block;background:#4F46E5;color:#fff;"
        f"padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600'>Reset Password</a></p>"
        f"<p style='color:#64748B;font-size:12px'>Expires in 2 hours. All existing sessions will be signed out after reset.</p></div>"
    )
    return send_email(to_email, subject, text_body, html_body)


def send_password_changed_notice(to_email: str, full_name: str) -> dict[str, Any]:
    safe_name = html.escape(full_name or "Trader")
    subject = "Your EdgeLedger password was changed"
    text_body = (
        f"Hi {full_name or 'Trader'},\n\n"
        "Your EdgeLedger password was successfully updated and active refresh sessions were revoked.\n"
        "If you did not make this change, contact support immediately."
    )
    html_body = (
        f"<div style='font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:24px'>"
        f"<h2 style='color:#10B981'>Password Updated</h2>"
        f"<p>Hi {safe_name},</p>"
        f"<p>Your EdgeLedger password was changed and existing sessions were revoked for security.</p></div>"
    )
    return send_email(to_email, subject, text_body, html_body)
