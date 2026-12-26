"""Comprehensive backend test suite for EdgeLedger."""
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
from app.main import app
from app.services.backtest_engine import (
    apply_fill_friction,
    compute_simulated_pnl,
    evaluate_pending_order_on_bar,
    evaluate_sl_tp_on_bar,
    generate_synthetic_candles,
)
from app.services.csv_importer import auto_detect_mapping, parse_and_validate_rows, read_tabular_file
from app.services.indicators import atr, bollinger_bands, ema, macd, rsi, sma, vwap
from app.services.math_engine import (
    CashFlowRecord,
    ExecutionInput,
    TradeRecord,
    compute_portfolio_metrics,
    compute_single_trade_metrics,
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


def _register_and_token(client: TestClient, email: str, password: str = "StrongPass123!"):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": password, "full_name": email.split("@")[0]})
    assert r.status_code == 201, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


# ---------------------------------------------------------------------------
# 1. Trading Mathematics Engine Tests
# ---------------------------------------------------------------------------
def test_single_trade_long_and_short_decimal_safe():
    now = datetime(2025, 5, 1, 10, 0, tzinfo=timezone.utc)
    long_m = compute_single_trade_metrics(
        direction="long",
        entry_price=Decimal("100.10"),
        exit_price=Decimal("105.60"),
        quantity=Decimal("10"),
        contract_multiplier=Decimal("1"),
        stop_loss=Decimal("98.10"),
        profit_target=Decimal("106.10"),
        commissions=Decimal("2.00"),
        fees=Decimal("0.50"),
        entry_time=now,
        exit_time=now + timedelta(minutes=30),
    )
    assert long_m["status"] == "closed"
    assert long_m["gross_pnl"] == Decimal("55.0000")
    assert long_m["net_pnl"] == Decimal("52.5000")
    assert long_m["initial_risk"] == Decimal("20.0000")
    assert long_m["r_multiple"] == Decimal("2.6250")
    assert long_m["planned_rr"] == Decimal("3.0000")
    assert long_m["holding_duration_seconds"] == 1800

    # Short futures with contract multiplier 50
    short_m = compute_single_trade_metrics(
        direction="short",
        entry_price=Decimal("5800.00"),
        exit_price=Decimal("5790.00"),
        quantity=Decimal("2"),
        contract_multiplier=Decimal("50"),
        commissions=Decimal("8.00"),
        fees=Decimal("2.00"),
    )
    assert short_m["gross_pnl"] == Decimal("1000.0000")
    assert short_m["net_pnl"] == Decimal("990.0000")
    assert short_m["r_multiple"] is None  # missing stop-loss handled cleanly


def test_reconstruct_scaling_and_partial_close_fifo():
    t0 = datetime(2025, 5, 1, 9, 30, tzinfo=timezone.utc)
    execs = [
        ExecutionInput(side="buy", executed_at=t0, price=Decimal("100"), quantity=Decimal("10"), commission=Decimal("1")),
        ExecutionInput(side="buy", executed_at=t0 + timedelta(minutes=5), price=Decimal("102"), quantity=Decimal("10"), commission=Decimal("1")),
        ExecutionInput(side="sell", executed_at=t0 + timedelta(minutes=15), price=Decimal("106"), quantity=Decimal("10"), commission=Decimal("1")),
    ]
    res = reconstruct_trade_from_executions(execs, stop_loss=Decimal("99"))
    assert res.status == "partial"
    assert res.total_entry_qty == Decimal("20")
    assert res.closed_qty == Decimal("10")
    assert res.open_qty == Decimal("10")
    assert res.entry_price == Decimal("101.00000000")
    # FIFO matches first lot (10 @ 100 sold @ 106 -> gross 60) minus proportional comms:
    # 50% of entry comm ($2 * 0.5 = $1) + 100% of exit comm ($1) = $2 allocated -> net $58 ($1 unallocated)
    assert res.gross_pnl == Decimal("60.0000")
    assert res.allocated_commissions == Decimal("2.0000")
    assert res.unallocated_costs == Decimal("1.0000")
    assert res.net_pnl == Decimal("58.0000")


def test_portfolio_metrics_edge_cases_and_cash_flows():
    base = datetime(2025, 5, 1, 12, 0, tzinfo=timezone.utc)
    # Empty portfolio
    empty = compute_portfolio_metrics([], initial_balance=Decimal("10000"))
    assert empty["win_rate"] == 0.0
    assert empty["profit_factor"] is None
    assert empty["current_balance"] == 10000.0

    # All winners -> infinite profit factor sentinel
    winners_only = [
        TradeRecord("1", "AAPL", "long", "closed", base, base + timedelta(hours=1), Decimal("100"), Decimal("98")),
        TradeRecord("2", "MSFT", "long", "closed", base + timedelta(days=1), base + timedelta(days=1, hours=1), Decimal("200"), Decimal("196")),
    ]
    wm = compute_portfolio_metrics(winners_only, initial_balance=Decimal("10000"))
    assert wm["profit_factor_infinite"] is True
    assert wm["profit_factor"] is None
    assert wm["win_rate"] == 100.0
    assert wm["max_win_streak"] == 2

    # Mixed with deposit & drawdown
    mixed = [
        TradeRecord("1", "AAPL", "long", "closed", base, base + timedelta(hours=1), Decimal("500"), Decimal("500")),
        TradeRecord("2", "NVDA", "long", "closed", base + timedelta(days=1), base + timedelta(days=1, hours=1), Decimal("-300"), Decimal("-300")),
        TradeRecord("3", "TSLA", "short", "closed", base + timedelta(days=2), base + timedelta(days=2, hours=1), Decimal("0"), Decimal("0")),  # breakeven
        TradeRecord("4", "ES", "long", "closed", base + timedelta(days=3), base + timedelta(days=3, hours=1), Decimal("400"), Decimal("400")),
    ]
    flows = [CashFlowRecord(occurred_at=base + timedelta(days=1, minutes=5), tx_type="deposit", amount=Decimal("1000"))]
    mm = compute_portfolio_metrics(mixed, initial_balance=Decimal("10000"), cash_flows=flows)
    assert mm["winning_trades"] == 2
    assert mm["losing_trades"] == 1
    assert mm["breakeven_trades"] == 1
    assert mm["win_rate"] == 50.0
    assert mm["net_pnl"] == 600.0
    assert mm["current_balance"] == 11600.0  # 10000 + 1000 deposit + 600 net
    assert mm["profit_factor"] == 3.0  # 900 / 300
    assert mm["expectancy"] == 150.0
    assert mm["max_drawdown"] == 300.0
    assert mm["sharpe_ratio"] is not None


# ---------------------------------------------------------------------------
# 2. Indicators & Backtesting Tests
# ---------------------------------------------------------------------------
def test_indicators_and_backtest_ambiguity():
    raw = generate_synthetic_candles("TEST", "1h", count=100, base_price=100.0)
    chart = [{"time": int(c["timestamp"].timestamp()), "open": float(c["open"]), "high": float(c["high"]), "low": float(c["low"]), "close": float(c["close"]), "volume": float(c["volume"])} for c in raw]
    assert len(sma(chart, 20)) == 81
    assert len(ema(chart, 20)) == 81
    assert len(rsi(chart, 14)) == 86
    assert len(macd(chart)["histogram"]) > 50
    assert len(bollinger_bands(chart, 20)["upper"]) == 81
    assert len(vwap(chart)) == 100
    assert len(atr(chart, 14)) == 86

    # Ambiguous SL & TP hit inside same candle
    p_cons, r_cons = evaluate_sl_tp_on_bar("long", Decimal("95"), Decimal("108"), Decimal("110"), Decimal("94"), "conservative_sl_first")
    assert p_cons == Decimal("95") and r_cons == "sl_tp_ambiguous_sl"
    p_tp, r_tp = evaluate_sl_tp_on_bar("long", Decimal("95"), Decimal("108"), Decimal("110"), Decimal("94"), "tp_first")
    assert p_tp == Decimal("108") and r_tp == "sl_tp_ambiguous_tp"

    # Limit buy fills when low <= limit
    trig = evaluate_pending_order_on_bar("buy", "limit", Decimal("98"), None, Decimal("102"), Decimal("97"), Decimal("101"))
    assert trig == Decimal("98")

    # Friction raises buy price and lowers sell price
    bp, _ = apply_fill_friction(Decimal("100"), "buy", Decimal("2"), Decimal("1"))
    sp, _ = apply_fill_friction(Decimal("100"), "sell", Decimal("2"), Decimal("1"))
    assert bp > Decimal("100") and sp < Decimal("100")

    sim = compute_simulated_pnl("long", Decimal("100"), Decimal("105"), Decimal("10"), Decimal("0.10"), Decimal("98"))
    assert sim["gross_pnl"] == Decimal("50.0000")
    assert sim["net_pnl"] == Decimal("48.0000")


# ---------------------------------------------------------------------------
# 3. CSV Importer Tests
# ---------------------------------------------------------------------------
def test_csv_importer_detection_and_validation():
    csv_bytes = (
        "Symbol,Side,Entry Date,Exit Date,Entry Price,Exit Price,Qty,Commission\n"
        "AAPL,Buy,2025-05-01 09:30:00,2025-05-01 10:30:00,190.00,195.00,10,2.00\n"
        "BAD,,2025-05-01,2025-05-01,100,105,10,1\n"
    ).encode("utf-8")
    df = read_tabular_file(csv_bytes, "trades.csv")
    mapping = auto_detect_mapping(list(df.columns))
    assert mapping["symbol"] == "Symbol"
    assert mapping["direction"] == "Side"
    valid, errors = parse_and_validate_rows(df, mapping, account_id="acct-1")
    assert len(valid) == 1
    assert len(errors) == 1
    assert valid[0]["net_pnl"] == Decimal("48.0000")


# ---------------------------------------------------------------------------
# 4. Auth, Cross-User Isolation & Full API Integration Tests
# ---------------------------------------------------------------------------
def test_auth_and_cross_user_isolation(client: TestClient):
    headers_a, data_a = _register_and_token(client, "alice@example.com")
    headers_b, data_b = _register_and_token(client, "bob@example.com")

    # Verify email flow
    verify_tok = data_a["dev_verification_token"]
    vr = client.post("/api/v1/auth/verify-email", json={"token": verify_tok})
    assert vr.status_code == 200

    # Alice creates account + trade
    acct = client.post("/api/v1/accounts", headers=headers_a, json={
        "name": "Alice Live", "initial_balance": 20000, "account_type": "live"
    }).json()
    trade = client.post("/api/v1/trades", headers=headers_a, json={
        "account_id": acct["id"],
        "symbol": "NVDA",
        "direction": "long",
        "entry_time": "2025-05-10T14:30:00Z",
        "exit_time": "2025-05-10T16:00:00Z",
        "entry_price": 120.0,
        "exit_price": 126.0,
        "quantity": 100,
        "stop_loss": 118.0,
        "commissions": 5.0,
    }).json()
    assert trade["net_pnl"] == 595.0
    assert trade["r_multiple"] == 2.98

    # STRICT ISOLATION: Bob cannot read, update, or delete Alice's account or trade
    assert client.get(f"/api/v1/accounts/{acct['id']}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/trades/{trade['id']}", headers=headers_b).status_code == 404
    assert client.patch(f"/api/v1/trades/{trade['id']}", headers=headers_b, json={"notes": "hack"}).status_code == 404
    assert client.delete(f"/api/v1/trades/{trade['id']}", headers=headers_b).status_code == 404
    assert client.get("/api/v1/trades", headers=headers_b).json()["total"] == 0

    # Alice's dashboard reflects exact DB math
    dash = client.get("/api/v1/dashboard/summary", headers=headers_a).json()
    assert dash["metrics"]["net_pnl"] == 595.0
    assert dash["metrics"]["current_balance"] == 20595.0
    assert dash["metrics"]["win_rate"] == 100.0

    # Forgot & reset password flow
    fg = client.post("/api/v1/auth/forgot-password", json={"email": "alice@example.com"}).json()
    rst = client.post("/api/v1/auth/reset-password", json={
        "token": fg["dev_reset_token"], "new_password": "NewStrongPassword99!"
    })
    assert rst.status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "NewStrongPassword99!"}).status_code == 200


def test_full_platform_workflows(client: TestClient):
    headers, _ = _register_and_token(client, "trader@example.com")

    # Onboarding + synthetic demo workspace
    onb = client.post("/api/v1/auth/onboarding", headers=headers, json={
        "timezone": "America/New_York",
        "base_currency": "USD",
        "load_synthetic_demo": True,
    })
    assert onb.status_code == 200

    # Dashboard, Reports, Calendar, Strategies, Psychology, Goals
    assert client.get("/api/v1/dashboard/summary", headers=headers).json()["metrics"]["total_trades"] >= 60
    assert len(client.get("/api/v1/reports/overview", headers=headers).json()["by_symbol"]) >= 1
    now = datetime.now(timezone.utc)
    assert client.get(f"/api/v1/calendar?year={now.year}&month={now.month}", headers=headers).status_code == 200
    assert len(client.get("/api/v1/strategies", headers=headers).json()) == 3
    assert len(client.get("/api/v1/psychology/overview", headers=headers).json()["emotions"]) >= 1
    goals = client.get("/api/v1/goals", headers=headers).json()
    assert len(goals["goals"]) >= 1 and len(goals["challenges"]) >= 1

    # AI Trading Assistant grounded reply
    ai_res = client.post("/api/v1/ai/chat", headers=headers, json={"message": "Which strategy performed best?"}).json()
    assert "Opening Range Breakout" in ai_res["message"]["content"] or "Strategy Performance" in ai_res["message"]["content"]
    assert ai_res["message"]["evidence"]["closed_trades"] > 0

    # Backtesting session + market order + step forward + close
    sess = client.post("/api/v1/backtesting/sessions", headers=headers, json={
        "name": "BTC 1h Test", "symbol": "DEMO_BTC", "timeframe": "1h", "initial_balance": 25000, "base_price": 90000
    }).json()
    sid = sess["session"]["id"]
    sess = client.post(f"/api/v1/backtesting/sessions/{sid}/orders", headers=headers, json={
        "side": "buy", "order_type": "market", "quantity": 0.1
    }).json()
    assert len(sess["trades"]) == 1 and sess["trades"][0]["status"] == "open"
    sess = client.post(f"/api/v1/backtesting/sessions/{sid}/step", headers=headers, json={"bars": 5}).json()
    assert sess["session"]["current_bar_index"] == 45
    tid = sess["trades"][0]["id"]
    sess = client.post(f"/api/v1/backtesting/sessions/{sid}/trades/{tid}/close", headers=headers).json()
    assert sess["trades"][0]["status"] == "closed"

    # CSV import via API + duplicate detection
    accts = client.get("/api/v1/accounts", headers=headers).json()
    real_acct = next(a for a in accts if not a["is_synthetic_demo"])
    csv_data = (
        "Symbol,Direction,Entry Time,Exit Time,Entry Price,Exit Price,Quantity,Commission\n"
        "RELIANCE,Long,2025-04-10 09:45:00,2025-04-10 14:15:00,1280,1310,10,4\n"
    ).encode("utf-8")
    import json
    mapping = json.dumps({
        "symbol": "Symbol", "direction": "Direction", "entry_time": "Entry Time",
        "exit_time": "Exit Time", "entry_price": "Entry Price", "exit_price": "Exit Price",
        "quantity": "Quantity", "commissions": "Commission",
    })
    imp1 = client.post(
        "/api/v1/imports/execute",
        headers=headers,
        files={"file": ("sample.csv", io.BytesIO(csv_data), "text/csv")},
        data={"account_id": real_acct["id"], "column_mapping": mapping},
    ).json()
    assert imp1["imported_trades"] == 1
    imp2 = client.post(
        "/api/v1/imports/execute",
        headers=headers,
        files={"file": ("sample.csv", io.BytesIO(csv_data), "text/csv")},
        data={"account_id": real_acct["id"], "column_mapping": mapping},
    ).json()
    assert imp2["skipped_duplicates"] == 1 and imp2["imported_trades"] == 0

    # Broker catalog honest status
    cat = client.get("/api/v1/brokers/catalog", headers=headers).json()
    assert len(cat) == 8
