"""Phase 12 Financial Integrity v2 Regression Test Suite.

Covers all 12 audited requirements:
1. Canonical MT5 execution ledger (`broker_deals`) with unique broker deal identifiers.
2. Position lifecycle reconstruction: open, scaling in, partial close, full close, and INOUT reversal.
3. Idempotent upserts & DB-level deduplication (preserving user notes/tags/strategies on re-sync).
4. Durable incremental sync without losing long-held positions (IN weeks ago, OUT today).
5. Deposits, withdrawals, commissions, swaps, broker-reported realized P&L & reconciliation report.
6. Strict MT5 account identity validation (HTTP 409 on wrong login/server).
7. Calendar & reports using consistent user-timezone & realized close-date logic.
8. Accurate multi-currency portfolio aggregation (USD + INR/EUR converted to base_currency).
9. Backtesting aggregate margin reservations & buying-power checks (place_order + fill-time rejection).
10. Replay candle coverage validation & honest MFE/MAE labeling (never fabricating from unrelated bars).
11. Secure bridge key handling (reject live key in GET query param, POST body works, MetaApi tenant isolation).
12. Complete email delivery status (honest unconfigured + mocked SMTP sent) & refresh-token revocation on reset.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import app
from app.models.entities import AccountTransaction, BrokerDeal, MarketCandle, Trade
from app.services.broker_adapters import BROKER_REGISTRY
from app.services.math_engine import compute_mfe_mae
from app.services.mt_bridge_service import generate_mt5_python_agent

_engine = create_engine(
    "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
)
_Session = sessionmaker(autocommit=False, autoflush=False, bind=_engine, future=True)
client = TestClient(app)


@pytest.fixture(autouse=True, scope="module")
def _setup():
    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)

    def _override():
        db = _Session()
        try:
            yield db
        finally:
            db.close()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override
    yield
    if prev is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = prev


def _register_and_account(email: str, tz: str = "UTC", base_ccy: str = "USD", init_bal: float = 0.0, acct_ccy: str = "USD"):
    r = client.post("/api/v1/auth/register", json={
        "email": email, "password": "StrongPass123!", "full_name": "P12", "timezone": tz, "base_currency": base_ccy,
    })
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    a = client.post("/api/v1/accounts", headers=h, json={
        "name": f"Acct {acct_ccy}", "broker_name": "Vantage MT5", "account_type": "live",
        "currency": acct_ccy, "initial_balance": init_bal,
    }).json()
    return h, a["id"], r.json()


def _create_mt5_conn(h: dict, aid: str, login: str = "35084045", server: str = "VantageMarkets-Live 15") -> tuple[str, str]:
    c = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": "Vantage MT5", "account_id": aid,
        "credentials": {"server": server, "login": login, "investor_password": "InvReadOnly123"},
    })
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    gk = client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h)
    return cid, gk.json()["bridge_key"]


def test_1_to_5_canonical_mt5_lifecycle_long_held_cashflow_and_reconciliation():
    h, aid, _ = _register_and_account("p12.canon@example.com", init_bal=0.0)
    cid, bkey = _create_mt5_conn(h, aid)

    # Batch 1: Deposit + open long position (POS_1) opened 40 days ago + scaling-in leg + withdrawal
    t_old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    t_scale = (datetime.now(timezone.utc) - timedelta(days=39)).isoformat()
    batch1 = [
        {"broker_deal_id": "1001", "deal_type": 2, "entry_type": 0, "executed_at": t_old, "profit": "1000.0", "comment": "Initial deposit"},
        {"broker_deal_id": "1002", "position_id": "POS_1", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": t_old, "price": "1.0500", "volume": "1.0", "commission": "-4.0", "swap": "0.0"},
        {"broker_deal_id": "1003", "position_id": "POS_1", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": t_scale, "price": "1.0600", "volume": "1.0", "commission": "-4.0", "swap": "0.0"},
        {"broker_deal_id": "1004", "deal_type": 2, "entry_type": 0, "executed_at": t_scale, "profit": "-200.0", "comment": "Withdrawal"},
    ]
    r1 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 800.0, "equity": 800.0, "currency": "USD"},
        "deals": batch1,
    })
    assert r1.status_code == 200 and r1.json()["cash_flows_imported"] == 2
    assert r1.json()["trades_created"] == 1
    assert r1.json()["oldest_open_position_at"] is not None

    # User adds notes on the open trade — MUST be preserved when position closes later!
    trades = client.get("/api/v1/trades", headers=h).json()["items"]
    assert len(trades) == 1 and trades[0]["status"] == "open"
    assert abs(float(trades[0]["entry_price"]) - 1.055) < 0.0001  # weighted avg (1.05 + 1.06)/2
    tid = trades[0]["id"]
    client.patch(f"/api/v1/trades/{tid}", headers=h, json={"notes": "My sacred journal note!"})

    # Batch 2 (days later, ONLY partial exit deal arrives — NO opening deal in payload!)
    t_part = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 893.0, "equity": 893.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "1005", "position_id": "POS_1", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": t_part, "price": "1.0650", "volume": "1.0", "commission": "-2.0", "swap": "-1.0", "profit": "100.0"},
        ],
    })
    assert r2.status_code == 200 and r2.json()["trades_updated"] == 1
    t_after_part = client.get(f"/api/v1/trades/{tid}", headers=h).json()
    assert t_after_part["status"] == "partial"
    assert abs(t_after_part["open_quantity"] - 1.0) < 0.0001
    # Proportional commission allocation: 50% of entry comm ($4) + full exit comm ($2) = $6
    assert abs(t_after_part["commissions"] - 6.0) < 0.01
    assert abs(t_after_part["net_pnl"] - 93.0) < 0.01  # 100 - 6 + (-1)
    assert t_after_part["notes"] == "My sacred journal note!"

    # Batch 3: Final close of remaining 1.0 lot + duplicate replay of deal 1001 & 1005!
    t_close = datetime.now(timezone.utc).isoformat()
    r3 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 987.0, "equity": 987.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "1001", "deal_type": 2, "entry_type": 0, "executed_at": t_old, "profit": "1000.0"},  # dupe cash flow
            {"broker_deal_id": "1005", "position_id": "POS_1", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": t_part, "price": "1.0650", "volume": "1.0", "commission": "-2.0", "swap": "-1.0", "profit": "100.0"},  # dupe exit
            {"broker_deal_id": "1006", "position_id": "POS_1", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": t_close, "price": "1.0700", "volume": "1.0", "commission": "-2.0", "swap": "-2.0", "profit": "100.0"},
        ],
    })
    assert r3.status_code == 200
    assert r3.json()["deals_skipped"] == 2
    assert r3.json()["cash_flows_imported"] == 0  # deposit NOT double-counted!

    t_closed = client.get(f"/api/v1/trades/{tid}", headers=h).json()
    assert t_closed["status"] == "closed"
    assert abs(t_closed["commissions"] - 12.0) < 0.01  # 4 + 4 + 2 + 2
    assert abs(t_closed["swap_charges"] - (-3.0)) < 0.01  # -1 + -2
    assert abs(t_closed["gross_pnl"] - 200.0) < 0.01
    assert abs(t_closed["net_pnl"] - 185.0) < 0.01  # 200 - 12 - 3
    assert t_closed["notes"] == "My sacred journal note!"

    # Update metrics balance to exact broker expected (1000 - 200 + 185 = 985.00) and check reconciliation report!
    client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 985.0, "equity": 985.0, "currency": "USD"},
    })
    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert rec["is_reconciled"] is True
    assert abs(rec["total_deposits"] - 1000.0) < 0.01
    assert abs(rec["total_withdrawals"] - 200.0) < 0.01
    assert abs(rec["broker_realized_net_pnl"] - 185.0) < 0.01
    assert abs(rec["journal_realized_net_pnl"] - 185.0) < 0.01
    assert abs(rec["balance_drift"]) < 0.01


def test_2_inout_reversal_splits_into_close_and_opposite_open_segment():
    h, aid, _ = _register_and_account("p12.rev@example.com", init_bal=5000.0)
    _, bkey = _create_mt5_conn(h, aid, login="990011")
    t0 = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    t1 = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    r = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "990011", "server": "VantageMarkets-Live 15", "balance": 5094.0},
        "deals": [
            {"broker_deal_id": "2001", "position_id": "REV_1", "symbol": "GBPUSD", "deal_type": 0, "entry_type": 0, "executed_at": t0, "price": "1.2500", "volume": "1.0", "commission": "-2.0"},
            # Sell 3.0 INOUT -> closes 1.0 long (1/3 comm = 2.0) AND opens 2.0 short (2/3 comm = 4.0)
            {"broker_deal_id": "2002", "position_id": "REV_1", "symbol": "GBPUSD", "deal_type": 1, "entry_type": 2, "executed_at": t1, "price": "1.2600", "volume": "3.0", "commission": "-6.0", "profit": "100.0"},
        ],
    })
    assert r.status_code == 200 and r.json()["trades_created"] == 2
    items = client.get("/api/v1/trades", headers=h).json()["items"]
    closed_leg = next(x for x in items if x["status"] == "closed")
    open_leg = next(x for x in items if x["status"] == "open")
    assert closed_leg["direction"] == "long" and abs(closed_leg["quantity"] - 1.0) < 0.001
    assert abs(closed_leg["commissions"] - 4.0) < 0.01  # 2.0 entry + 2.0 exit share
    assert abs(closed_leg["net_pnl"] - 96.0) < 0.01
    assert open_leg["direction"] == "short" and abs(open_leg["quantity"] - 2.0) < 0.001
    assert abs(open_leg["commissions"] - 4.0) < 0.01


def test_3_db_level_unique_constraints_enforce_no_duplicates():
    db = _Session()
    h, aid, _ = _register_and_account("p12.uniq@example.com")
    cid, _ = _create_mt5_conn(h, aid, login="778899")
    uid = client.get("/api/v1/auth/me", headers=h).json()["id"]
    now = datetime.now(timezone.utc)
    db.add(BrokerDeal(user_id=uid, account_id=aid, connection_id=cid, broker_code="mt5", broker_deal_id="DUP1", deal_type="buy", entry_type="in", executed_at=now))
    db.commit()
    db.add(BrokerDeal(user_id=uid, account_id=aid, connection_id=cid, broker_code="mt5", broker_deal_id="DUP1", deal_type="buy", entry_type="in", executed_at=now))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(AccountTransaction(user_id=uid, account_id=aid, tx_type="deposit", amount=Decimal("100"), dedup_hash="txhash1"))
    db.commit()
    db.add(AccountTransaction(user_id=uid, account_id=aid, tx_type="deposit", amount=Decimal("100"), dedup_hash="txhash1"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.close()


def test_6_strict_mt5_account_identity_validation_rejects_mismatch():
    h, aid, _ = _register_and_account("p12.id@example.com")
    _, bkey = _create_mt5_conn(h, aid, login="11112222", server="VantageMarkets-Live 15")

    bad_hb = client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "99998888", "server": "VantageMarkets-Live 15", "balance": 100.0},
    })
    assert bad_hb.status_code == 409 and "identity mismatch" in bad_hb.json()["detail"].lower()

    bad_srv = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "11112222", "server": "MetaQuotes-Demo", "balance": 100.0},
        "deals": [{"broker_deal_id": "X1", "deal_type": 2, "profit": "500"}],
    })
    assert bad_srv.status_code == 409
    assert len(client.get("/api/v1/trades", headers=h).json()["items"]) == 0


def test_7_and_8_timezone_calendar_reports_and_multicurrency_fx():
    h, usd_aid, _ = _register_and_account("p12.tzfx@example.com", tz="Asia/Kolkata", base_ccy="USD", init_bal=1000.0, acct_ccy="USD")
    inr_acct = client.post("/api/v1/accounts", headers=h, json={
        "name": "NSE INR", "broker_name": "Zerodha", "account_type": "live", "currency": "INR", "initial_balance": 84000.0,
    }).json()["id"]

    # Trade closed at 2026-12-20 22:30 UTC == 2026-12-21 04:00 IST (+05:30)!
    client.post("/api/v1/trades", headers=h, json={
        "account_id": usd_aid, "symbol": "AAPL", "asset_class": "stocks", "direction": "long",
        "entry_time": "2026-12-20T20:00:00Z", "exit_time": "2026-12-20T22:30:00Z",
        "entry_price": 200, "exit_price": 205, "quantity": 10,
    })
    # INR trade: +8,400 INR (~$100 USD, definitely NOT +8,400 USD!)
    client.post("/api/v1/trades", headers=h, json={
        "account_id": inr_acct, "symbol": "RELIANCE", "asset_class": "indian_equity", "direction": "long",
        "entry_time": "2026-12-21T05:00:00Z", "exit_time": "2026-12-21T06:00:00Z",
        "entry_price": 2500, "exit_price": 2584, "quantity": 100,
    })

    cal = client.get("/api/v1/calendar?year=2026&month=12", headers=h).json()
    assert cal["timezone"] == "Asia/Kolkata"
    assert cal["mixed_currencies"] is True
    day20 = next(d for d in cal["days"] if d["date"] == "2026-12-20")
    day21 = next(d for d in cal["days"] if d["date"] == "2026-12-21")
    # Both trades belong to Dec 21 in IST!
    assert day20["trades"] == 0
    assert day21["trades"] == 2
    assert 130 < day21["net_pnl"] < 170  # $50 USD + ~INR 8,400 converted (~$100)

    rep = client.get("/api/v1/reports/overview", headers=h).json()
    assert rep["currency_summary"]["mixed_currencies"] is True
    assert 130 < rep["overall"]["net_pnl"] < 170

    dash = client.get("/api/v1/dashboard/summary", headers=h).json()
    assert dash["currency_summary"]["reporting_currency"] == "USD"
    assert 130 < dash["metrics"]["net_pnl"] < 170


def test_9_backtesting_aggregate_margin_reservation():
    h, _, _ = _register_and_account("p12.bt@example.com")
    s = client.post("/api/v1/backtesting/sessions", headers=h, json={
        "name": "Margin Test", "symbol": "DEMO_MARG", "asset_class": "stocks",
        "timeframe": "1h", "data_source": "synthetic_demo", "initial_balance": 10000, "base_price": 100, "total_bars": 80,
    }).json()
    sid = s["session"]["id"]
    cur_px = s["session"]["current_price"]
    # Qty requiring ~$7,000 margin at 1x leverage
    qty1 = round(7000 / cur_px, 2)
    o1 = client.post(f"/api/v1/backtesting/sessions/{sid}/orders", headers=h, json={
        "side": "buy", "order_type": "market", "quantity": qty1, "leverage": 1.0,
    })
    assert o1.status_code == 201
    assert o1.json()["session"]["used_margin"] > 6500
    assert o1.json()["session"]["free_margin"] < 3500

    # Second order requiring ~$6,000 margin MUST be rejected by aggregate buying power!
    qty2 = round(6000 / cur_px, 2)
    o2 = client.post(f"/api/v1/backtesting/sessions/{sid}/orders", headers=h, json={
        "side": "buy", "order_type": "limit", "quantity": qty2, "limit_price": cur_px * 0.99, "leverage": 1.0,
    })
    assert o2.status_code == 400 and "aggregate buying power" in o2.json()["detail"].lower()


def test_10_replay_candle_coverage_and_honest_mfe_mae():
    candles_unrelated = [
        {"time": int(datetime(2024, 1, 1, 10, 0, tzinfo=timezone.utc).timestamp()), "high": 500, "low": 490, "open": 495, "close": 498}
    ]
    res = compute_mfe_mae(
        direction="long",
        entry_price=Decimal("100"),
        entry_time=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
        candles=candles_unrelated,
        allow_closest_fallback=False,
    )
    assert res["mfe"] is None and res["mae"] is None
    assert res["coverage_status"] == "no_coverage"

    # API replay returns honest `insufficient_coverage` instead of fabricated numbers!
    h, aid, _ = _register_and_account("p12.rep@example.com")
    tr = client.post("/api/v1/trades", headers=h, json={
        "account_id": aid, "symbol": "COVTEST", "asset_class": "stocks", "direction": "long",
        "entry_time": "2026-12-10T10:00:00Z", "exit_time": "2026-12-10T12:00:00Z",
        "entry_price": 100, "exit_price": 105, "quantity": 10,
    }).json()
    uid = client.get("/api/v1/auth/me", headers=h).json()["id"]
    db = _Session()
    db.add(MarketCandle(
        symbol="COVTEST", timeframe="15m",
        timestamp=datetime(2024, 5, 1, 10, 0, tzinfo=timezone.utc),
        open=Decimal("50"), high=Decimal("55"), low=Decimal("49"), close=Decimal("54"),
        volume=Decimal("1000"), data_source=f"csv_upload:{uid[:8]}", owner_user_id=uid,
    ))
    db.commit()
    db.close()

    rep = client.get(f"/api/v1/replay/trade/{tr['id']}?timeframe=15m", headers=h).json()
    assert rep["mfe_mae"]["mfe"] is None
    assert rep["mfe_mae"]["status"] == "insufficient_coverage"
    assert rep["candle_coverage"]["covered"] is False


def test_11_bridge_key_url_block_post_download_and_metaapi_tenant_isolation():
    h1, aid1, _ = _register_and_account("p12.sec1@example.com")
    h2, aid2, _ = _register_and_account("p12.sec2@example.com")
    cid1, bkey1 = _create_mt5_conn(h1, aid1, login="100001")
    cid2, _ = _create_mt5_conn(h2, aid2, login="100001")

    # Passing live key in GET URL query string MUST be rejected (HTTP 400)!
    bad_get = client.get(f"/api/v1/brokers/connections/{cid1}/mt5-agent.py?bridge_key={bkey1}", headers=h1)
    assert bad_get.status_code == 400

    # Secure POST body download succeeds with Cache-Control: no-store
    ok_post = client.post(f"/api/v1/brokers/connections/{cid1}/mt5-agent", headers=h1, json={"bridge_key": bkey1})
    assert ok_post.status_code == 200
    assert "no-store" in ok_post.headers.get("cache-control", "")
    assert "fetch_canonical_deals" in ok_post.text and "BATCH_SIZE" in ok_post.text

    # Cross-tenant MetaApi lookup MUST ignore account owned by a different tenant!
    mt5_ad = BROKER_REGISTRY["mt5"]
    list_resp = MagicMock(status_code=200)
    list_resp.json.return_value = [
        {"_id": "meta-user1", "name": "EL:tenant1:MT5:100001", "login": "100001", "server": "VantageMarkets-Live 15", "platform": "mt5", "region": "london"}
    ]
    create_resp = MagicMock(status_code=201)
    create_resp.json.return_value = {"id": "meta-user2", "region": "new-york"}
    with patch.object(get_settings(), "METAAPI_TOKEN", "shared_tok"), patch("app.services.broker_adapters.httpx.Client") as mock_cli:
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.return_value = list_resp
        inst.post.return_value = create_resp
        acc_id, _, _, _ = mt5_ad.provision_cloud_account({
            "_tenant_id": "tenant2", "login": "100001", "server": "VantageMarkets-Live 15", "investor_password": "pw",
        })
        assert acc_id == "meta-user2"  # did NOT hijack tenant1's account!

    # Also verify cross-tenant claim block in PUT /connections/{id}
    client.put(f"/api/v1/brokers/connections/{cid1}", headers=h1, json={"credentials": {"metaapi_account_id": "shared_claimed_id"}})
    hijack = client.put(f"/api/v1/brokers/connections/{cid2}", headers=h2, json={"credentials": {"metaapi_account_id": "shared_claimed_id"}})
    assert hijack.status_code == 403

    # Verify v3 generated agent compiles cleanly and is strictly read-only
    code = generate_mt5_python_agent("https://example.com/api/v1/brokers/ingest", "el_br_x")
    compile(code, "agent_v3.py", "exec")
    assert "order_send" not in code and "history_deals_get" in code


def test_12_email_delivery_status_and_reset_revokes_refresh_tokens():
    # Without SMTP, status is honestly reported as "unconfigured"
    _, _, reg_data = _register_and_account("p12.mail@example.com")
    assert reg_data["email_delivery"]["status"] == "unconfigured"
    old_refresh = reg_data["refresh_token"]

    # With SMTP mocked, forgot-password reports "sent" and reset revokes active refresh token!
    with patch("app.services.email_service.is_smtp_configured", return_value=True), patch(
        "app.api.v1.auth.is_smtp_configured", return_value=True
    ), patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        fp = client.post("/api/v1/auth/forgot-password", json={"email": "p12.mail@example.com"})
        assert fp.status_code == 200 and fp.json()["email_delivery_status"] == "sent"
        assert mock_smtp.return_value.__enter__.return_value.send_message.called

    # Without SMTP, dev_reset_token allows end-to-end reset verification
    fp_dev = client.post("/api/v1/auth/forgot-password", json={"email": "p12.mail@example.com"})
    reset_tok = fp_dev.json()["dev_reset_token"]
    rr = client.post("/api/v1/auth/reset-password", json={"token": reset_tok, "new_password": "NewStrongPass999!"})
    assert rr.status_code == 200 and rr.json()["revoked_sessions"] >= 1

    # Old refresh token MUST now be rejected!
    ref = client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert ref.status_code == 401

    # New password works!
    login_ok = client.post("/api/v1/auth/login", json={"email": "p12.mail@example.com", "password": "NewStrongPass999!"})
    assert login_ok.status_code == 200


def test_v2_to_v3_upgrade_and_coexistence_zero_duplicates_preserves_metadata():
    """Critical pre-production regression test matching real Vantage MT5 v2.0 rows."""
    h, aid, _ = _register_and_account("p12.v2v3@example.com", init_bal=500.0)
    cid, bkey = _create_mt5_conn(h, aid, login="35084045", server="VantageMarkets-Live 15")

    # 1. Create a strategy & tag so we verify they are 100% preserved during upgrade
    strat = client.post("/api/v1/strategies", headers=h, json={"name": "Gold Breakout"}).json()
    tag = client.post("/api/v1/tags", headers=h, json={"name": "A-Setup", "category": "setup"}).json()

    # 2. Simulate Bridge Agent v2.0 historical import (exact production format!)
    legacy_trade = {
        "external_id": "mt5-deal-129206425",
        "symbol": "XAUUSD",
        "asset_class": "forex",
        "direction": "long",
        "status": "closed",
        "entry_time": "2026-12-21T09:00:00Z",
        "exit_time": "2026-12-21T09:30:00Z",
        "entry_price": "2620.00",
        "exit_price": "2614.81",
        "quantity": "0.01",
        "commissions": "0.0",
        "fees": "0.0",
        "swap_charges": "0.0",
        "gross_pnl": "-5.19",
        "net_pnl": "-5.19",
        "exchange": "MT5",
        "notes": "MT5 position #138565529 (deals: 129205224,129206425)",
    }
    r_v2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "2.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 494.81, "equity": 494.81, "currency": "USD"},
        "trades": [legacy_trade],
    })
    assert r_v2.status_code == 200 and r_v2.json()["imported_count"] == 1
    trades_before = client.get("/api/v1/trades", headers=h).json()["items"]
    assert len(trades_before) == 1
    tid = trades_before[0]["id"]

    # Attach user metadata (strategy, tag, custom note, rating)
    client.patch(f"/api/v1/trades/{tid}", headers=h, json={
        "strategy_id": strat["id"], "notes": "Keep my XAUUSD review!", "trade_rating": 4, "tag_ids": [tag["id"]],
    })

    # 3. Now Bridge Agent v3.0 sends the exact same position as canonical raw `deals`
    r_v3 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 494.81, "equity": 494.81, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "129205224", "position_id": "138565529", "symbol": "XAUUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-12-21T09:00:00Z", "price": "2620.00", "volume": "0.01", "commission": "0", "swap": "0", "profit": "0"},
            {"broker_deal_id": "129206425", "position_id": "138565529", "symbol": "XAUUSD", "deal_type": 1, "entry_type": 1, "executed_at": "2026-12-21T09:30:00Z", "price": "2614.81", "volume": "0.01", "commission": "0", "swap": "0", "profit": "-5.19"},
        ],
    })
    assert r_v3.status_code == 200
    assert r_v3.json()["trades_created"] == 0
    assert r_v3.json()["trades_updated"] == 1

    # Verify ZERO duplicates, canonical upgrade, EXACTLY 2 executions, and ALL metadata preserved!
    trades_after = client.get("/api/v1/trades", headers=h).json()["items"]
    assert len(trades_after) == 1
    td = client.get(f"/api/v1/trades/{tid}", headers=h).json()
    assert td["external_id"] == "mt5-pos-138565529"
    assert td["strategy_id"] == strat["id"]
    assert td["notes"] == "Keep my XAUUSD review!"
    assert td["trade_rating"] == 4
    assert any(t["id"] == tag["id"] for t in td["tags"])
    assert len(td["executions"]) == 2

    # Account balance NOT double-counted (500.00 - 5.19 = 494.81)
    accts = client.get("/api/v1/accounts", headers=h).json()
    my_acct = next(a for a in accts if a["id"] == aid)
    assert abs(float(my_acct["current_balance"]) - 494.81) < 0.01

    # 4. Coexistence check: old Bridge Agent v2.0 re-sending mt5-deal-129206425 MUST be skipped!
    r_v2_again = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "2.0.0",
        "account_metrics": {"login": "35084045", "server": "VantageMarkets-Live 15", "balance": 494.81},
        "trades": [legacy_trade],
    })
    assert r_v2_again.status_code == 200
    assert r_v2_again.json()["imported_count"] == 0
    assert r_v2_again.json()["skipped_duplicates"] == 1
    assert len(client.get("/api/v1/trades", headers=h).json()["items"]) == 1

    # Verify reconciliation report matches exactly
    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert rec["is_reconciled"] is True
    assert abs(rec["balance_drift"]) < 0.01
