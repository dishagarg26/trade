"""Regression & Audit Upgrade Tests covering Phases 1 through 8."""
from __future__ import annotations

import io
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.url_guard import validate_broker_base_url
from app.main import app
from app.services.backtest_engine import check_margin_available, evaluate_sl_tp_on_bar
from app.services.broker_adapters import BinanceAdapter, BROKER_REGISTRY
from app.services.market_data import detect_missing_candles, validate_ohlcv_bar
from app.services.math_engine import (
    CashFlowRecord,
    ExecutionInput,
    TradeRecord,
    compute_mfe_mae,
    compute_portfolio_metrics,
    convert_currency,
    reconstruct_trade_from_executions,
)


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    Base.metadata.create_all(bind=engine)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _auth(client: TestClient, email: str):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPassword123!"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Phase 1: Financial Accuracy
# ---------------------------------------------------------------------------
def test_partial_close_commission_allocation_and_reversal():
    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    # Buy 10 @ 100 (comm $4), sell 5 @ 110 (comm $2) -> 50% entry comm ($2) + exit comm ($2) = $4 allocated
    execs = [
        ExecutionInput("buy", t0, Decimal("100"), Decimal("10"), commission=Decimal("4")),
        ExecutionInput("sell", t0 + timedelta(minutes=10), Decimal("110"), Decimal("5"), commission=Decimal("2")),
    ]
    res = reconstruct_trade_from_executions(execs, mark_price=Decimal("108"))
    assert res.status == "partial"
    assert res.gross_pnl == Decimal("50.0000")
    assert res.allocated_commissions == Decimal("4.0000")
    assert res.unallocated_costs == Decimal("2.0000")
    assert res.net_pnl == Decimal("46.0000")
    assert res.unrealized_pnl == Decimal("40.0000")  # (108 - 100) * 5
    assert res.over_exit_detected is False

    # Oversized exit: buy 5 @ 100, sell 8 @ 105 (comm $8 on exit -> 5/8 = $5 allocated to close)
    execs_rev = [
        ExecutionInput("buy", t0, Decimal("100"), Decimal("5"), commission=Decimal("2")),
        ExecutionInput("sell", t0 + timedelta(minutes=10), Decimal("105"), Decimal("8"), commission=Decimal("8")),
    ]
    rev = reconstruct_trade_from_executions(execs_rev)
    assert rev.status == "closed"
    assert rev.over_exit_detected is True
    assert rev.reversal_qty == Decimal("3")
    assert rev.reversal_side == "short"
    assert rev.reversal_avg_price == Decimal("105.00000000")
    assert rev.gross_pnl == Decimal("25.0000")
    assert rev.allocated_commissions == Decimal("7.0000")  # 2 entry + 5 exit
    assert rev.net_pnl == Decimal("18.0000")


def test_withdrawal_never_creates_fake_drawdown():
    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    trades = [
        TradeRecord("1", "AAPL", "long", "closed", t0, t0 + timedelta(hours=1), Decimal("500"), Decimal("500")),
        TradeRecord("2", "MSFT", "long", "closed", t0 + timedelta(days=2), t0 + timedelta(days=2, hours=1), Decimal("300"), Decimal("300")),
    ]
    flows = [CashFlowRecord(occurred_at=t0 + timedelta(days=1), tx_type="withdrawal", amount=Decimal("10000"))]
    m = compute_portfolio_metrics(trades, initial_balance=Decimal("20000"), cash_flows=flows)
    assert m["current_balance"] == 10800.0
    assert m["max_drawdown"] == 0.0
    assert m["max_drawdown_pct"] == 0.0
    assert m["twr_return_pct"] > 0.0


def test_timezone_day_bucketing_and_currency_conversion():
    # 2025-06-01 20:30 UTC is 2025-06-02 02:00 IST (Asia/Kolkata)
    t = TradeRecord(
        "1", "RELIANCE", "long", "closed",
        datetime(2025, 6, 1, 19, 0, tzinfo=timezone.utc),
        datetime(2025, 6, 1, 20, 30, tzinfo=timezone.utc),
        Decimal("100"), Decimal("100"),
    )
    utc_m = compute_portfolio_metrics([t], display_tz="UTC")
    ist_m = compute_portfolio_metrics([t], display_tz="Asia/Kolkata")
    assert utc_m["daily_pnl"][0]["date"] == "2025-06-01"
    assert ist_m["daily_pnl"][0]["date"] == "2025-06-02"

    fx = {"USD": 1, "EUR": 1.08, "INR": 0.012}
    assert convert_currency(100, "EUR", "USD", fx) == Decimal("108.0000")
    assert convert_currency(108, "USD", "INR", fx) == Decimal("9000.0000")
    with pytest.raises(ValueError):
        convert_currency(10, "GBP", "USD", fx)


def test_mfe_mae_calculation():
    t0 = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    candles = [
        {"time": int(t0.timestamp()), "open": 100, "high": 104, "low": 97, "close": 102},
        {"time": int((t0 + timedelta(hours=1)).timestamp()), "open": 102, "high": 110, "low": 99, "close": 105},
    ]
    res = compute_mfe_mae("long", Decimal("100"), t0, t0 + timedelta(hours=2), candles, quantity=Decimal("10"))
    assert res["mfe"] == Decimal("100.0000")
    assert res["mae"] == Decimal("-30.0000")


# ---------------------------------------------------------------------------
# Phase 2 & 3: Security, SSRF, OHLCV Validation & User Candle Isolation
# ---------------------------------------------------------------------------
def test_ssrf_url_guard_and_binance_adapter():
    assert validate_broker_base_url("binance", "https://api.binance.com") == "https://api.binance.com"
    for bad in [
        "http://api.binance.com",
        "https://169.254.169.254/latest/meta-data",
        "https://127.0.0.1:8000",
        "https://evil.example.com",
        "https://user:pass@api.binance.com",
    ]:
        with pytest.raises(ValueError):
            validate_broker_base_url("binance", bad)

    adapter: BinanceAdapter = BROKER_REGISTRY["binance"]  # type: ignore[assignment]
    res = adapter.test_connection({"api_key": "abc123", "api_secret": "xyz789", "base_url": "http://169.254.169.254"})
    assert res["ok"] is False and "Blocked" in res["message"]


def test_ohlcv_validation_and_gap_detection():
    ts = datetime(2025, 6, 1, 10, 0, tzinfo=timezone.utc)
    assert validate_ohlcv_bar(ts, 100, 105, 98, 102, 1000)[0] is True
    assert validate_ohlcv_bar(ts, 100, 99, 98, 102, 1000)[0] is False  # high < close
    assert validate_ohlcv_bar(ts, 100, 105, 101, 102, 1000)[0] is False  # low > open
    assert validate_ohlcv_bar(ts, -1, 105, 98, 102, 1000)[0] is False

    gaps = detect_missing_candles(
        [{"time": 3600}, {"time": 7200}, {"time": 18000}], timeframe="1h"
    )
    assert len(gaps) == 1 and gaps[0]["estimated_missing_bars"] == 2


def test_user_isolated_candles_and_validation_via_api(client: TestClient):
    ha = _auth(client, "usera@example.com")
    hb = _auth(client, "userb@example.com")

    good_and_bad_csv = (
        "timestamp,open,high,low,close,volume\n"
        "2025-05-01T10:00:00Z,100,105,99,104,500\n"
        "2025-05-01T11:00:00Z,104,102,99,103,500\n"  # invalid: high < open
    ).encode("utf-8")
    up = client.post(
        "/api/v1/replay/candles/upload",
        headers=ha,
        files={"file": ("a.csv", io.BytesIO(good_and_bad_csv), "text/csv")},
        data={"symbol": "PRIV", "timeframe": "1h"},
    ).json()
    assert up["inserted"] == 1 and up["rejected"] == 1

    # User B cannot see User A's private uploaded candles
    syms_b = client.get("/api/v1/replay/symbols", headers=hb).json()
    assert not any(s["symbol"] == "PRIV" for s in syms_b)
    # User B deleting PRIV deletes 0 rows
    del_b = client.delete("/api/v1/replay/candles?symbol=PRIV&timeframe=1h", headers=hb).json()
    assert del_b["deleted"] == 0
    # User A still has PRIV candle
    syms_a = client.get("/api/v1/replay/symbols", headers=ha).json()
    assert any(s["symbol"] == "PRIV" for s in syms_a)


# ---------------------------------------------------------------------------
# Phase 5, 7, 8: Gap-Aware SL, Margin, Immutable Snapshot, AI Rules, Entitlements
# ---------------------------------------------------------------------------
def test_backtest_gap_sl_margin_cancel_partial_and_snapshot(client: TestClient):
    # Gap-aware stop-loss
    p, reason = evaluate_sl_tp_on_bar("long", Decimal("100"), Decimal("115"), Decimal("102"), Decimal("94"), bar_open=Decimal("95"))
    assert p == Decimal("95") and reason == "stop_loss_gap"

    ok, req = check_margin_available(Decimal("1000"), Decimal("100"), Decimal("200"), multiplier=Decimal("1"), leverage=Decimal("10"))
    assert ok is False and req == Decimal("2000.0000")

    h = _auth(client, "btpro@example.com")
    s = client.post("/api/v1/backtesting/sessions", headers=h, json={
        "name": "Futures Test", "symbol": "DEMO_ES", "asset_class": "futures",
        "timeframe": "1h", "initial_balance": 100000, "base_price": 5000,
    }).json()
    sid = s["session"]["id"]
    assert s["session"]["dataset_immutable"] is True
    assert s["session"]["contract_multiplier"] == 50.0

    # Place pending limit order and cancel it
    s2 = client.post(f"/api/v1/backtesting/sessions/{sid}/orders", headers=h, json={
        "side": "buy", "order_type": "limit", "quantity": 1, "limit_price": 4500, "leverage": 20,
    }).json()
    oid = s2["orders"][0]["id"]
    s3 = client.delete(f"/api/v1/backtesting/sessions/{sid}/orders/{oid}", headers=h).json()
    assert s3["orders"][0]["status"] == "cancelled"

    # Market order qty 2 -> partial close qty 1
    s4 = client.post(f"/api/v1/backtesting/sessions/{sid}/orders", headers=h, json={
        "side": "buy", "order_type": "market", "quantity": 2, "leverage": 20,
    }).json()
    tid = s4["trades"][0]["id"]
    s5 = client.post(f"/api/v1/backtesting/sessions/{sid}/trades/{tid}/close", headers=h, json={"close_quantity": 1}).json()
    statuses = sorted(t["status"] for t in s5["trades"])
    assert statuses == ["closed", "open"]


def test_reconcile_ai_auto_tag_rules_and_entitlements(client: TestClient):
    h = _auth(client, "entitled@example.com")
    # Starter plan allows 3 live accounts; 4th is blocked server-side
    for i in range(3):
        r = client.post("/api/v1/accounts", headers=h, json={"name": f"Acct {i+1}", "initial_balance": 10000})
        assert r.status_code == 201
    acct_id = client.get("/api/v1/accounts", headers=h).json()[0]["id"]
    assert client.post("/api/v1/accounts", headers=h, json={"name": "Acct 4", "initial_balance": 5000}).status_code == 403

    # Create winning trade + reconcile account balance
    client.post("/api/v1/trades", headers=h, json={
        "account_id": acct_id, "symbol": "AAPL", "direction": "long",
        "entry_time": "2025-05-01T14:00:00Z", "exit_time": "2025-05-01T16:00:00Z",
        "entry_price": 100, "exit_price": 110, "quantity": 10, "stop_loss": 98,
    })
    rec = client.get(f"/api/v1/accounts/{acct_id}/reconcile", headers=h).json()
    assert rec["is_reconciled"] is True
    assert rec["expected_balance"] == 10100.0

    # User-defined auto-tagging rule + apply + pre-market plan
    client.post("/api/v1/ai/auto-tag-rules", headers=h, json={
        "tag_name": "MonsterR", "field": "r_multiple", "operator": ">=", "value": "3",
    })
    applied = client.post("/api/v1/ai/auto-tag-rules/apply", headers=h).json()
    assert applied["tagged"] == 1
    plan = client.get("/api/v1/ai/pre-market-plan", headers=h).json()
    assert len(plan["checklist"]) >= 1


def test_seeded_demo_accounts_reconcile_and_timestamps_ordered(client: TestClient):
    h = _auth(client, "seedcheck@example.com")
    client.post("/api/v1/auth/onboarding", headers=h, json={"create_account": False, "load_synthetic_demo": True})
    accts = client.get("/api/v1/accounts", headers=h).json()
    assert len(accts) >= 2
    for a in accts:
        rec = client.get(f"/api/v1/accounts/{a['id']}/reconcile", headers=h).json()
        assert rec["is_reconciled"] is True, f"Account {a['name']} failed reconcile: {rec}"
    trades = client.get("/api/v1/trades?page_size=100", headers=h).json()["items"]
    for t in trades:
        if t["exit_time"]:
            assert t["entry_time"] <= t["exit_time"], f"Inverted timestamps on {t['id']}"
