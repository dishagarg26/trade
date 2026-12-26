"""Phase 9 Production Integrations & Security Tests.

Covers:
1. Permanent private object storage abstraction, magic-byte validation, ownership & delete.
2. Redis/cache atomic counters & persistent background jobs with retry/backoff & cron guard.
3. Market data symbol search, caching, and strict real-only fallback (no silent synthetic).
4. Advanced AI assistant: NL query filter extraction, trade-level evidence, review generation.
5. Broker sync: IBKR Flex XML parser, Bybit/Zerodha/Upstox normalization, deduplication & logs.
6. Stripe billing: HMAC-SHA256 webhook verification, replay protection, idempotency, 402 guard.
7. Collaboration & mentor sharing: hashed invite tokens, scoped read-only access, revocation.
8. Entitlement enforcement for backtesting session limits.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import app
from app.models.entities import BacktestingSession, ShareInvitation, Trade
from app.services.ai_service import extract_query_filters
from app.services.broker_adapters import IBKRAdapter, get_broker_adapter
from app.services.market_data import fetch_and_cache_candles, search_symbols
from app.services.storage_service import LocalStorageBackend, verify_file_signature
from app.services.stripe_service import verify_stripe_signature

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    future=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_test_engine, future=True)
client = TestClient(app)


@pytest.fixture(autouse=True, scope="module")
def _fresh_db():
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_db
    yield
    if prev is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = prev


def _register_and_login(email: str, password: str = "StrongPass123!") -> tuple[dict, str]:
    r = client.post("/api/v1/auth/register", json={"email": email, "password": password, "full_name": email.split("@")[0]})
    if r.status_code == 201:
        token = r.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}, r.json()["user"]["id"]
    r2 = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r2.status_code == 200, r2.text
    token = r2.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, r2.json()["user"]["id"]


def _create_account(headers: dict, name: str = "Phase9 Acct") -> str:
    r = client.post("/api/v1/accounts", headers=headers, json={
        "name": name, "broker_name": "Manual", "account_type": "live", "currency": "USD", "initial_balance": 25000,
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_trade(headers: dict, account_id: str, symbol: str = "NVDA") -> str:
    r = client.post("/api/v1/trades", headers=headers, json={
        "account_id": account_id,
        "symbol": symbol,
        "asset_class": "stocks",
        "direction": "long",
        "entry_time": "2026-11-10T14:30:00Z",
        "exit_time": "2026-11-10T16:00:00Z",
        "entry_price": 130.0,
        "exit_price": 136.0,
        "quantity": 10,
        "commissions": 2.0,
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_storage_magic_bytes_upload_download_delete_and_isolation():
    h1, _ = _register_and_login("p9.storage1@example.com")
    h2, _ = _register_and_login("p9.storage2@example.com")
    acct_id = _create_account(h1)
    trade_id = _create_trade(h1, acct_id, "AAPL")

    # Magic bytes validation
    assert verify_file_signature(b"\x89PNG\r\n\x1a\nfake", ".png") is True
    assert verify_file_signature(b"not-a-png", ".png") is False

    # Fake PNG rejected
    bad = client.post(
        f"/api/v1/trades/{trade_id}/attachments",
        headers=h1,
        files={"file": ("evil.png", b"not-a-real-png", "image/png")},
    )
    assert bad.status_code == 400

    # Valid PNG uploaded, downloaded privately, blocked cross-user, then deleted
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRtest"
    up = client.post(
        f"/api/v1/trades/{trade_id}/attachments",
        headers=h1,
        files={"file": ("setup.png", png_bytes, "image/png")},
        data={"caption": "Breakout chart"},
    )
    assert up.status_code == 201, up.text
    att_id = up.json()["id"]
    assert up.json()["storage_provider"] == "local"

    dl_owner = client.get(f"/api/v1/trades/{trade_id}/attachments/{att_id}/download", headers=h1)
    assert dl_owner.status_code == 200
    assert dl_owner.content == png_bytes
    assert "private" in dl_owner.headers.get("cache-control", "")

    # Cross-user download & delete blocked
    assert client.get(f"/api/v1/trades/{trade_id}/attachments/{att_id}/download", headers=h2).status_code == 404
    assert client.delete(f"/api/v1/trades/{trade_id}/attachments/{att_id}", headers=h2).status_code == 404

    # Owner delete works and download then returns 404
    d = client.delete(f"/api/v1/trades/{trade_id}/attachments/{att_id}", headers=h1)
    assert d.status_code == 200 and d.json()["ok"] is True
    assert client.get(f"/api/v1/trades/{trade_id}/attachments/{att_id}/download", headers=h1).status_code == 404

    # Local path traversal guard
    try:
        LocalStorageBackend()._safe_path("../../etc/passwd")
        assert False, "Expected ValueError on traversal"
    except ValueError:
        pass

    st = client.get("/api/v1/storage/status", headers=h1)
    assert st.status_code == 200 and "active_provider" in st.json()


def test_cache_counters_and_background_jobs_with_isolation():
    h1, _ = _register_and_login("p9.jobs1@example.com")
    h2, _ = _register_and_login("p9.jobs2@example.com")
    acct_id = _create_account(h1)
    _create_trade(h1, acct_id, "MSFT")

    c1 = cache.incr_with_ttl("test:rl:p9", 60)
    c2 = cache.incr_with_ttl("test:rl:p9", 60)
    assert c2 == c1 + 1

    # Enqueue and execute scheduled_report job -> creates real JournalEntry
    j = client.post("/api/v1/jobs", headers=h1, json={
        "job_type": "scheduled_report",
        "payload": {"period": "weekly"},
        "run_immediately": True,
    })
    assert j.status_code == 201, j.text
    assert j.json()["status"] == "succeeded"
    assert j.json()["result"]["journal_entry_id"]
    job_id = j.json()["id"]

    # Cross-user job isolation
    assert client.get(f"/api/v1/jobs/{job_id}", headers=h2).status_code == 404

    # Worker cron endpoint requires CRON_SECRET
    assert client.post("/api/v1/jobs/process-next").status_code == 403

    # Integration health endpoint
    integ = client.get("/api/v1/system/integrations", headers=h1)
    assert integ.status_code == 200
    assert {"storage", "cache", "billing", "llm", "market_data"} <= set(integ.json().keys())


def test_market_data_symbol_search_and_no_silent_synthetic_fallback():
    h1, _ = _register_and_login("p9.md1@example.com")
    res = client.get("/api/v1/replay/symbols/search?q=BTC&asset_class=crypto", headers=h1)
    assert res.status_code == 200
    syms = [r["symbol"] for r in res.json()["results"]]
    assert "BTCUSDT" in syms

    # Ensure search_symbols filters Indian equities accurately
    in_res = search_symbols("RELIANCE", asset_class="indian_equity")
    assert any(r["symbol"] == "RELIANCE.BSE" for r in in_res)

    # Real-only fallback chain MUST raise instead of silently returning synthetic data
    db = SessionLocal()
    try:
        with patch("app.services.market_data.BinancePublicMarketDataProvider.fetch_candles", side_effect=RuntimeError("offline")):
            try:
                fetch_and_cache_candles(db=db, user_id="u1", symbol="BTCUSDT", timeframe="1h", asset_class="crypto")
                assert False, "Must NOT silently fall back to synthetic_demo"
            except RuntimeError as exc:
                assert "Synthetic fallback is intentionally disabled" in str(exc)
    finally:
        db.close()


def test_ai_nl_filters_evidence_trades_and_review_generation():
    h1, _ = _register_and_login("p9.ai1@example.com")
    acct_id = _create_account(h1)
    tid = _create_trade(h1, acct_id, "TSLA")

    f = extract_query_filters("How did my long TSLA trades do this week?", ["TSLA", "AAPL"])
    assert f.get("direction") == "long"
    assert f.get("symbol") == "TSLA"
    assert "start_dt" in f

    chat = client.post("/api/v1/ai/chat", headers=h1, json={"message": "Analyze my long TSLA trade"})
    assert chat.status_code == 200, chat.text
    ev = chat.json()["message"]["evidence"]
    assert any(t["id"] == tid for t in ev["evidence_trades"])

    rev = client.post("/api/v1/ai/review/generate", headers=h1, json={"period": "weekly", "save_to_journal": True})
    assert rev.status_code == 200, rev.text
    assert rev.json()["journal_entry_id"]
    assert "Verified DB Records" in rev.json()["markdown"]


def test_ibkr_flex_xml_parser_and_broker_sync_logs():
    adapter = get_broker_adapter("ibkr")
    assert isinstance(adapter, IBKRAdapter)
    sample_xml = """
    <FlexQueryResponse>
      <FlexStatements>
        <FlexStatement>
          <Trades>
            <Trade tradeID="T9001" symbol="ESZ6" assetCategory="FUT" buySell="BUY"
                   quantity="2" tradePrice="5950.25" multiplier="50" ibCommission="-4.50"
                   dateTime="20261201;143000" exchange="CME" />
          </Trades>
        </FlexStatement>
      </FlexStatements>
    </FlexQueryResponse>
    """
    parsed = adapter._parse_flex_trades_xml(sample_xml)
    assert len(parsed) == 1
    assert parsed[0]["symbol"] == "ESZ6"
    assert parsed[0]["asset_class"] == "futures"
    assert parsed[0]["direction"] == "long"
    assert parsed[0]["contract_multiplier"] == "50"
    assert parsed[0]["commissions"] == "4.5"

    h1, _ = _register_and_login("p9.broker1@example.com")
    acct_id = _create_account(h1)
    conn = client.post("/api/v1/brokers/connections", headers=h1, json={
        "broker_code": "ibkr",
        "display_name": "IBKR Paper",
        "account_id": acct_id,
        "credentials": {"flex_token": "tok123456", "query_id": "999999"},
    })
    assert conn.status_code == 201, conn.text
    cid = conn.json()["id"]

    # Sync with mocked IBKR adapter response -> deduplicates on second run!
    fake_sync = {
        "ok": True,
        "trades": parsed,
        "message": "Fetched 1 Interactive Brokers executions.",
        "sync_mode": "live_api",
    }
    with patch.object(IBKRAdapter, "sync_trades", return_value=fake_sync):
        s1 = client.post(f"/api/v1/brokers/connections/{cid}/sync", headers=h1)
        assert s1.status_code == 200 and s1.json()["imported_count"] == 1
        s2 = client.post(f"/api/v1/brokers/connections/{cid}/sync", headers=h1)
        assert s2.status_code == 200 and s2.json()["imported_count"] == 0 and s2.json()["skipped_duplicates"] == 1

    logs = client.get(f"/api/v1/brokers/connections/{cid}/logs", headers=h1)
    assert logs.status_code == 200 and len(logs.json()) == 2
    ref = client.post(f"/api/v1/brokers/connections/{cid}/refresh-token", headers=h1)
    assert ref.status_code == 200


def test_stripe_webhook_signature_idempotency_and_entitlements():
    h1, uid = _register_and_login("p9.stripe1@example.com")
    secret = "whsec_test_secret_phase9"
    body_dict = {
        "id": "evt_p9_checkout_001",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "customer": "cus_test_p9",
                "subscription": "sub_test_p9",
                "metadata": {"user_id": uid, "plan_code": "pro", "billing_cycle": "monthly"},
            }
        },
    }
    raw = json.dumps(body_dict).encode("utf-8")
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    good_hdr = f"t={ts},v1={sig}"

    assert verify_stripe_signature(raw, good_hdr, secret) is True
    assert verify_stripe_signature(raw, f"t={ts},v1=deadbeef", secret) is False
    assert verify_stripe_signature(raw, f"t={ts - 999},v1={sig}", secret) is False

    settings = get_settings()
    with patch.object(settings, "STRIPE_WEBHOOK_SECRET", secret), patch.object(settings, "STRIPE_SECRET_KEY", "sk_test_fake"):
        # Invalid signature rejected
        bad = client.post("/api/v1/subscriptions/webhook", content=raw, headers={"Stripe-Signature": f"t={ts},v1=bad"})
        assert bad.status_code == 400

        # Valid checkout webhook upgrades plan to pro
        ok1 = client.post("/api/v1/subscriptions/webhook", content=raw, headers={"Stripe-Signature": good_hdr})
        assert ok1.status_code == 200 and ok1.json()["duplicate"] is False

        # Duplicate webhook is strictly idempotent
        ok2 = client.post("/api/v1/subscriptions/webhook", content=raw, headers={"Stripe-Signature": good_hdr})
        assert ok2.status_code == 200 and ok2.json()["duplicate"] is True

        # Local free-tier bypass blocked when Stripe key is active
        bypass = client.post("/api/v1/subscriptions/change", headers=h1, json={"plan_code": "institutional"})
        assert bypass.status_code == 402

    sub = client.get("/api/v1/subscriptions", headers=h1)
    assert sub.status_code == 200 and sub.json()["current"]["plan_code"] == "pro"


def test_mentor_sharing_hashed_token_scoped_readonly_and_revocation():
    owner_h, _ = _register_and_login("p9.owner@example.com")
    mentor_h, _ = _register_and_login("p9.mentor@example.com")
    stranger_h, _ = _register_and_login("p9.stranger@example.com")

    acct_a = _create_account(owner_h, "Shared Account")
    acct_b = _create_account(owner_h, "Private Account")
    t_shared = _create_trade(owner_h, acct_a, "AAPL")
    _create_trade(owner_h, acct_b, "SECRET")

    # Cannot share someone else's account
    bad = client.post("/api/v1/sharing/invitations", headers=mentor_h, json={
        "invitee_email": "p9.stranger@example.com", "scope_type": "account", "resource_ids": [acct_a],
    })
    assert bad.status_code == 403

    inv = client.post("/api/v1/sharing/invitations", headers=owner_h, json={
        "invitee_email": "p9.mentor@example.com",
        "scope_type": "account",
        "resource_ids": [acct_a],
        "message": "Please review my AAPL setups",
    })
    assert inv.status_code == 201, inv.text
    raw_token = inv.json()["invite_token"]
    inv_id = inv.json()["id"]

    # Raw token is NOT stored in DB (only SHA-256 hash)
    db = SessionLocal()
    try:
        row = db.query(ShareInvitation).filter(ShareInvitation.id == inv_id).first()
        assert row is not None and row.token_hash != raw_token
        assert row.token_hash == hashlib.sha256(raw_token.encode()).hexdigest()
    finally:
        db.close()

    # Wrong email cannot accept
    assert client.post("/api/v1/sharing/invitations/accept", headers=stranger_h, json={"token": raw_token}).status_code == 403

    # Mentor accepts
    acc = client.post("/api/v1/sharing/invitations/accept", headers=mentor_h, json={"token": raw_token})
    assert acc.status_code == 200 and acc.json()["status"] == "accepted"

    # Mentor sees ONLY Shared Account trades (never Private Account SECRET trade!)
    trades_view = client.get(f"/api/v1/sharing/view/{inv_id}/trades", headers=mentor_h)
    assert trades_view.status_code == 200
    assert [t["id"] for t in trades_view.json()] == [t_shared]
    assert client.get(f"/api/v1/sharing/view/{inv_id}/summary", headers=mentor_h).status_code == 200
    assert client.get(f"/api/v1/sharing/view/{inv_id}/journal", headers=mentor_h).status_code == 403

    # Revoke immediately blocks access
    assert client.delete(f"/api/v1/sharing/invitations/{inv_id}", headers=owner_h).status_code == 200
    assert client.get(f"/api/v1/sharing/view/{inv_id}/trades", headers=mentor_h).status_code == 403
    assert client.get(f"/api/v1/sharing/view/{inv_id}/summary", headers=mentor_h).status_code == 403


def test_backtest_session_entitlement_limit():
    h1, uid = _register_and_login("p9.btlimit@example.com")
    db = SessionLocal()
    try:
        for i in range(5):
            db.add(BacktestingSession(
                user_id=uid, name=f"BT {i}", symbol="SPY", asset_class="stocks", timeframe="1h", data_source="synthetic_demo",
            ))
        db.commit()
    finally:
        db.close()
    res = client.post("/api/v1/backtesting/sessions", headers=h1, json={
        "name": "BT 6 Blocked", "symbol": "SPY", "timeframe": "1h", "data_source": "synthetic_demo",
    })
    assert res.status_code == 403


def test_ephemeral_storage_blocked_in_serverless_production():
    import os
    from app.services.storage_service import is_ephemeral_storage_blocked, storage_status

    h1, _ = _register_and_login("p9.ephem@example.com")
    acct_id = _create_account(h1)
    trade_id = _create_trade(h1, acct_id, "AMD")
    settings = get_settings()
    with patch.dict(os.environ, {"VERCEL": "1"}), patch.object(settings, "ENVIRONMENT", "production"), patch.object(
        settings, "ALLOW_EPHEMERAL_STORAGE", False
    ), patch.object(settings, "BLOB_READ_WRITE_TOKEN", ""), patch.object(settings, "S3_BUCKET", ""):
        assert is_ephemeral_storage_blocked() is True
        st = storage_status()
        assert st["uploads_enabled"] is False
        assert st["ephemeral_storage_blocked"] is True
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRtest"
        resp = client.post(
            f"/api/v1/trades/{trade_id}/attachments",
            headers=h1,
            files={"file": ("setup.png", png_bytes, "image/png")},
        )
        assert resp.status_code == 503
        assert "ephemeral" in resp.json()["detail"].lower()


def test_background_job_concurrent_claim_and_retry_backoff():
    from app.services.job_queue import claim_job, enqueue_job, execute_job

    _, uid = _register_and_login("p9.concurrency@example.com")
    db = SessionLocal()
    try:
        # 1. Atomic claim: only first worker wins
        j = enqueue_job(db, uid, "import_reconcile", {}, max_attempts=2)
        c1 = claim_job(db, j.id)
        c2 = claim_job(db, j.id)
        assert c1 is not None and c1.status == "running" and c1.attempts == 1
        assert c2 is None  # second concurrent worker MUST NOT claim the running job

        # 2. Failure retry backoff -> terminal 'failed' after max_attempts
        j2 = enqueue_job(db, uid, "broker_sync", {"connection_id": "missing-conn"}, max_attempts=2)
        r1 = execute_job(db, j2.id)
        assert r1.status == "retrying" and r1.attempts == 1 and r1.next_run_at is not None
        r2 = execute_job(db, j2.id)
        assert r2.status == "failed" and r2.attempts == 2 and r2.completed_at is not None
    finally:
        db.close()


def test_production_postgres_skips_auto_create_all():
    import asyncio
    from app.main import lifespan

    settings = get_settings()
    with patch.object(settings, "DATABASE_URL", "postgresql+psycopg2://user:pass@host/db"), patch.object(
        settings, "ENVIRONMENT", "production"
    ), patch.object(settings, "AUTO_CREATE_SCHEMA", False), patch("app.main.Base.metadata.create_all") as mock_create:
        async def _run():
            async with lifespan(app):
                pass
        asyncio.run(_run())
        mock_create.assert_not_called()
