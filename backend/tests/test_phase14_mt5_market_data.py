"""Phase 14 — Real-Time Multi-Asset MT5 Market Data Test Suite.

Covers all 14 Phase 14 requirements:
- MT5 Bridge Agent v4.0 syntax, read-only enforcement & all 6 official MetaTrader5 functions
- Symbol discovery preserving exact broker suffixes, contract sizes, currencies & digits
- Multi-asset classification (forex, metals, indices, commodities, crypto, cfd, stocks)
- Timeframes M1..MN1 normalization & gap detection
- Live quote ingestion (bid/ask/spread + broker-reported balance/equity/margin/free_margin)
- Rate-limiting/validation & zero synthetic substitution
- Stale/disconnected feed state detection
- On-demand command queue (Vercel serverless compatible)
- Trade Replay, MFE/MAE & Backtesting immutable snapshot integration with real MT5 bars
- Strict cross-user isolation & sandbox demo lockout (HTTP 403)
- Complete decoupling from Phase 13 trade sync & financial reconciliation
- Strict MT5 identity validation on market ingest endpoints (422 missing, 409 mismatch)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import Mt5Instrument, User
from app.services.mt5_market_service import (
    MT5_TIMEFRAMES,
    classify_mt5_asset_class,
    is_quote_stale,
    normalize_mt5_timeframe,
)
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


def _setup_user_mt5(email: str, login: str = "81001122", server: str = "VantageMarkets-Live 15"):
    r = client.post("/api/v1/auth/register", json={
        "email": email, "password": "StrongPass123!", "full_name": "P14", "timezone": "UTC", "base_currency": "USD",
    })
    assert r.status_code == 201, r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    a = client.post("/api/v1/accounts", headers=h, json={
        "name": "MT5 Live", "broker_name": "Vantage", "account_type": "live", "currency": "USD", "initial_balance": 1000.0,
    }).json()
    c = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": "Vantage Markets", "account_id": a["id"],
        "credentials": {"server": server, "login": login, "investor_password": "ReadOnly123"},
    })
    assert c.status_code == 201
    cid = c.json()["id"]
    bkey = client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h).json()["bridge_key"]
    return h, a["id"], cid, bkey


def test_agent_v4_functions_isolation_and_strict_readonly():
    code = generate_mt5_python_agent(
        ingest_url="https://edgeledger-ruby.vercel.app/api/v1/brokers/ingest",
        bridge_key="el_br_testkey",
        server_hint="VantageMarkets-Live 15",
        login_hint="81001122",
    )
    compile(code, "edgeledger_mt5_agent_v4.py", "exec")
    assert 'AGENT_VERSION = "4.0.0"' in code
    for fn in (
        "symbols_get",
        "symbol_info",
        "symbol_info_tick",
        "copy_rates_range",
        "copy_rates_from_pos",
        "copy_ticks_range",
    ):
        assert fn in code, f"Missing official MT5 function: {fn}"
    # Strictly read-only
    for forbidden in ("order_send", "order_check", "TRADE_ACTION_DEAL"):
        assert forbidden not in code
    # Market data thread decoupled from trade sync
    assert "market_data_worker" in code and "_mt5_lock" in code
    assert "MARKET_BASE_URL" in code


def test_timeframes_m1_to_mn1_and_asset_classification():
    assert len(MT5_TIMEFRAMES) >= 21
    for alias, expected in (("M1", "1m"), ("M5", "5m"), ("M15", "15m"), ("M30", "30m"), ("H1", "1h"), ("H4", "4h"), ("D1", "1d"), ("W1", "1w"), ("MN1", "1M")):
        assert normalize_mt5_timeframe(alias) == expected
    with pytest.raises(ValueError):
        normalize_mt5_timeframe("M99")

    assert classify_mt5_asset_class("EURUSD+", "Forex\\Majors") == "forex"
    assert classify_mt5_asset_class("XAUUSD+", "Metals\\Spot") == "metals"
    assert classify_mt5_asset_class("XAGUSD", "Metals") == "metals"
    assert classify_mt5_asset_class("US30", "Indices\\Cash") == "indices"
    assert classify_mt5_asset_class("CL-OIL", "Commodities\\Energy") == "commodities"
    assert classify_mt5_asset_class("BTCUSD", "Crypto") == "crypto"
    assert classify_mt5_asset_class("AAPL.US", "Stocks\\NASDAQ") == "stocks"


def test_symbols_quotes_stale_states_and_command_queue_end_to_end():
    h, aid, cid, bkey = _setup_user_mt5("p14.e2e@example.com", login="81001122")
    ident = {"login": "81001122", "server": "VantageMarkets-Live 15", "balance": 1250.5, "equity": 1265.25, "margin": 100.0, "free_margin": 1165.25, "profit": 14.75, "currency": "USD", "leverage": 500}

    # Wrong identity rejected (409)
    bad = client.post("/api/v1/mt5-market/ingest/symbols", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "99999999", "server": "VantageMarkets-Live 15"},
        "symbols": [],
    })
    assert bad.status_code == 409

    # Discover exact broker symbols preserving suffixes, digits, contract size & currencies
    now_iso = datetime.now(timezone.utc).isoformat()
    sr = client.post("/api/v1/mt5-market/ingest/symbols", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": ident,
        "agent_version": "4.0.0",
        "symbols": [
            {"symbol": "XAUUSD+", "description": "Gold vs US Dollar", "path": "Metals\\Spot", "base_currency": "XAU", "profit_currency": "USD", "margin_currency": "XAU", "digits": 2, "point": 0.01, "contract_size": 100, "spread_points": 18, "is_selected": True, "bid": 2620.10, "ask": 2620.28, "quote_time": now_iso},
            {"symbol": "EURUSD.r", "description": "Euro vs US Dollar", "path": "Forex\\Majors", "base_currency": "EUR", "profit_currency": "USD", "margin_currency": "EUR", "digits": 5, "point": 0.00001, "contract_size": 100000, "spread_points": 2, "is_selected": True, "bid": 1.05123, "ask": 1.05125, "quote_time": now_iso},
            {"symbol": "US30", "description": "Dow Jones Index", "path": "Indices", "base_currency": "USD", "profit_currency": "USD", "digits": 1, "contract_size": 1, "spread_points": 15, "is_selected": False},
        ],
    })
    assert sr.status_code == 200 and sr.json()["inserted"] == 3

    # Verify exact suffix preservation & filtering
    syms = client.get("/api/v1/mt5-market/symbols?q=XAUUSD%2B", headers=h).json()
    assert syms["total"] == 1
    assert syms["items"][0]["symbol"] == "XAUUSD+"
    assert syms["items"][0]["digits"] == 2
    assert syms["items"][0]["contract_size"] == 100.0
    assert syms["items"][0]["asset_class"] == "metals"

    # Stream live quotes + broker-reported account equity/margin/free_margin
    qr = client.post("/api/v1/mt5-market/ingest/quotes", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": ident,
        "agent_version": "4.0.0",
        "quotes": [
            {"symbol": "XAUUSD+", "bid": 2621.50, "ask": 2621.68, "spread_points": 18, "quote_time": now_iso, "market_open": True},
        ],
        "open_positions": [{"ticket": "777", "symbol": "XAUUSD+", "direction": "long", "volume": 0.1, "open_price": 2620.0, "current_price": 2621.5, "swap": 0.0, "unrealized_pnl": 14.75}],
    })
    assert qr.status_code == 200

    live_q = client.get("/api/v1/mt5-market/quotes?symbols=XAUUSD%2B", headers=h).json()
    assert live_q["feed_state"] == "live"
    # Regression test: GET /quotes WITHOUT ?symbols= must return 200 (never order_by-after-limit 500!)
    all_q = client.get("/api/v1/mt5-market/quotes", headers=h)
    assert all_q.status_code == 200 and len(all_q.json()["quotes"]) >= 1
    assert live_q["quotes"][0]["bid"] == 2621.5
    assert live_q["quotes"][0]["ask"] == 2621.68
    assert abs(live_q["quotes"][0]["spread_price"] - 0.18) < 0.001
    assert live_q["account_snapshot"]["equity"] == 1265.25
    assert live_q["account_snapshot"]["free_margin"] == 1165.25
    assert live_q["account_snapshot"]["open_positions"][0]["unrealized_pnl"] == 14.75

    # Phase 13 decoupling: market data quotes NEVER mutated trading_accounts.current_balance!
    acct = next(a for a in client.get("/api/v1/accounts", headers=h).json() if a["id"] == aid)
    assert float(acct["current_balance"]) == 1000.0

    # Stale/disconnected feed state helper check
    now_dt = datetime.now(timezone.utc)
    assert is_quote_stale(now_dt - timedelta(seconds=5), now_dt)[0] == "live"
    assert is_quote_stale(now_dt - timedelta(seconds=25), now_dt)[0] == "stale"
    assert is_quote_stale(now_dt - timedelta(seconds=90), now_dt)[0] == "disconnected"
    assert is_quote_stale(None, now_dt)[0] == "unavailable"

    # Pin watchlist & queue history request -> Agent polls /commands -> ingests rates -> clears command
    assert client.post("/api/v1/mt5-market/watchlist", headers=h, json={"symbols": ["XAUUSD+", "EURUSD.r"]}).status_code == 200
    req_r = client.post("/api/v1/mt5-market/request-history", headers=h, json={"symbol": "XAUUSD+", "timeframe": "M15", "count": 50, "include_ticks": True})
    assert req_r.status_code == 200
    req_id = req_r.json()["request_id"]

    cmds = client.get("/api/v1/mt5-market/commands", headers={"X-Bridge-Key": bkey}).json()
    assert cmds["watchlist"] == ["XAUUSD+", "EURUSD.r"]
    assert any(c["id"] == req_id for c in cmds["requests"])

    # Ingest 20 real bars (plus 1 invalid bar high<low to confirm validation)
    t_base = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    rates = [
        {"time": int((t_base + timedelta(minutes=15 * i)).timestamp()), "open": 2620.0 + i * 0.5, "high": 2621.5 + i * 0.5, "low": 2619.2 + i * 0.5, "close": 2620.4 + i * 0.5, "tick_volume": 120 + i}
        for i in range(20)
    ]
    rates.append({"time": int((t_base + timedelta(minutes=15 * 20)).timestamp()), "open": 2625.0, "high": 2620.0, "low": 2626.0, "close": 2624.0, "tick_volume": 10})
    rr = client.post("/api/v1/mt5-market/ingest/rates", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": ident, "symbol": "XAUUSD+", "timeframe": "15m", "rates": rates, "request_id": req_id,
    })
    assert rr.status_code == 200
    assert rr.json()["inserted"] == 20 and rr.json()["rejected"] == 1

    # Pending command cleared after fulfilled rate ingest
    cmds_after = client.get("/api/v1/mt5-market/commands", headers={"X-Bridge-Key": bkey}).json()
    assert all(c["id"] != req_id for c in cmds_after["requests"])

    # Ingest ticks (with duplicate)
    tr = client.post("/api/v1/mt5-market/ingest/ticks", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": ident, "symbol": "XAUUSD+",
        "ticks": [
            {"time_msc": 1766224800100, "bid": 2620.1, "ask": 2620.28, "volume": 1},
            {"time_msc": 1766224800100, "bid": 2620.1, "ask": 2620.28, "volume": 1},
            {"time_msc": 1766224800500, "bid": 2620.3, "ask": 2620.48, "volume": 2},
        ],
    })
    assert tr.status_code == 200 and tr.json()["inserted"] == 2 and tr.json()["skipped"] == 1
    assert len(client.get("/api/v1/mt5-market/ticks?symbol=XAUUSD%2B", headers=h).json()["ticks"]) == 2

    # Uncached symbol returns explicit unavailable (NEVER synthetic!)
    empty_c = client.get("/api/v1/mt5-market/candles?symbol=US30&timeframe=15m", headers=h).json()
    assert empty_c["status"] == "unavailable" and empty_c["is_synthetic"] is False and empty_c["candles"] == []

    # Trade Replay uses REAL MT5 candles & verified MFE/MAE + tick note!
    t_row = client.post("/api/v1/trades", headers=h, json={
        "account_id": aid, "symbol": "XAUUSD+", "asset_class": "forex", "direction": "long",
        "entry_time": (t_base + timedelta(minutes=15 * 2)).isoformat(),
        "exit_time": (t_base + timedelta(minutes=15 * 10)).isoformat(),
        "entry_price": 2621.0, "exit_price": 2625.0, "quantity": 1.0,
    }).json()
    rep = client.get(f"/api/v1/replay/trade/{t_row['id']}?timeframe=15m", headers=h).json()
    assert rep["data_source"] == "mt5_broker"
    assert rep["is_synthetic"] is False
    assert rep["mfe_mae"]["is_synthetic"] is False
    assert rep["mfe_mae"]["mfe"] is not None
    assert "Verified MT5 terminal ticks" in rep["tick_replay_note"]

    # Backtesting creates immutable snapshot directly from user's real MT5 candles
    bt = client.post("/api/v1/backtesting/sessions", headers=h, json={
        "name": "MT5 Gold Replay", "symbol": "XAUUSD+", "asset_class": "forex",
        "timeframe": "15m", "data_source": "mt5_broker", "initial_balance": 10000.0,
    })
    assert bt.status_code == 201, bt.text
    assert bt.json()["session"]["total_bars"] == 20


def test_cross_user_isolation_and_sandbox_lockout():
    h1, _, _, bkey1 = _setup_user_mt5("p14.u1@example.com", login="82000001")
    h2, _, _, _ = _setup_user_mt5("p14.u2@example.com", login="82000002")

    now_iso = datetime.now(timezone.utc).isoformat()
    client.post("/api/v1/mt5-market/ingest/symbols", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "82000001", "server": "VantageMarkets-Live 15"},
        "symbols": [{"symbol": "SECRET_SYM+", "digits": 2, "bid": 100.0, "ask": 100.5, "quote_time": now_iso}],
    })
    # User 2 CANNOT see User 1's MT5 instruments, quotes, or candles!
    assert client.get("/api/v1/mt5-market/symbols?q=SECRET", headers=h2).json()["total"] == 0
    assert len(client.get("/api/v1/mt5-market/quotes?symbols=SECRET_SYM%2B", headers=h2).json()["quotes"]) == 0
    assert client.get("/api/v1/mt5-market/candles?symbol=SECRET_SYM%2B&timeframe=15m", headers=h2).json()["status"] == "unavailable"

    # Sandbox demo user blocked with HTTP 403 on mutations and unavailable on reads
    rs = client.post("/api/v1/auth/register", json={
        "email": "sandbox.demo@edgeledger.app", "password": "StrongPass123!", "full_name": "Sandbox",
    })
    hs = {"Authorization": f"Bearer {rs.json()['access_token']}"}
    db = _Session()
    u = db.query(User).filter(User.email == "sandbox.demo@edgeledger.app").first()
    u.role = "sandbox_demo"
    db.commit()
    db.close()

    assert client.post("/api/v1/mt5-market/request-history", headers=hs, json={"symbol": "XAUUSD+", "timeframe": "15m"}).status_code == 403
    assert client.post("/api/v1/mt5-market/watchlist", headers=hs, json={"symbols": ["XAUUSD+"]}).status_code == 403
    assert client.get("/api/v1/mt5-market/status", headers=hs).json()["feed_state"] == "unavailable"


def test_audit_connection_scoping_db_throttle_stale_recovery_and_sync_isolation():
    """Verify Audit Items #5, #6, #7, #8:
    - Two MT5 connections for the same user NEVER collide on identical symbols/candles.
    - High-frequency quote pushes throttle DB flushes (cache_only=True within 30s) while UI still gets fresh quotes.
    - Stale/disconnected feed recovers immediately to 'live' when fresh quote arrives.
    - Market-data failures never affect Phase 13 trade sync or account balances.
    """
    from app.core.cache import cache

    h, aid1, cid1, bkey1 = _setup_user_mt5("p14.audit@example.com", login="83000001", server="VantageMarkets-Live 15")
    c2 = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": "Vantage Secondary", "account_id": aid1,
        "credentials": {"server": "VantageMarkets-Live 15", "login": "83000002", "investor_password": "ReadOnly123"},
    })
    assert c2.status_code == 201
    cid2 = c2.json()["id"]
    bkey2 = client.post(f"/api/v1/brokers/connections/{cid2}/bridge-key", headers=h).json()["bridge_key"]

    now_iso = datetime.now(timezone.utc).isoformat()
    # Connection 1 gets EURUSD 1.06067/1.06081 (exact Vantage parity format)
    client.post("/api/v1/mt5-market/ingest/symbols", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "83000001", "server": "VantageMarkets-Live 15"},
        "symbols": [{"symbol": "EURUSD", "digits": 5, "contract_size": 100000, "bid": 1.06067, "ask": 1.06081, "spread_points": 14, "quote_time": now_iso}],
    })
    # Connection 2 gets EURUSD 1.07000/1.07020 — MUST NOT collide with Connection 1!
    client.post("/api/v1/mt5-market/ingest/symbols", headers={"X-Bridge-Key": bkey2}, json={
        "account_metrics": {"login": "83000002", "server": "VantageMarkets-Live 15"},
        "symbols": [{"symbol": "EURUSD", "digits": 5, "contract_size": 100000, "bid": 1.07000, "ask": 1.07020, "spread_points": 20, "quote_time": now_iso}],
    })
    q1 = client.get(f"/api/v1/mt5-market/quotes?symbols=EURUSD&connection_id={cid1}", headers=h).json()
    q2 = client.get(f"/api/v1/mt5-market/quotes?symbols=EURUSD&connection_id={cid2}", headers=h).json()
    assert q1["quotes"][0]["bid"] == 1.06067
    assert q2["quotes"][0]["bid"] == 1.07

    # High-frequency quote push #1 flushes DB; push #2 immediately after is cache-only (protects Neon!)
    p1 = client.post("/api/v1/mt5-market/ingest/quotes", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "83000001", "server": "VantageMarkets-Live 15"},
        "quotes": [{"symbol": "EURUSD", "bid": 1.06070, "ask": 1.06084, "spread_points": 14, "quote_time": now_iso}],
    })
    p2 = client.post("/api/v1/mt5-market/ingest/quotes", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "83000001", "server": "VantageMarkets-Live 15"},
        "quotes": [{"symbol": "EURUSD", "bid": 1.06075, "ask": 1.06089, "spread_points": 14, "quote_time": now_iso}],
    })
    assert p1.json()["db_flushed"] is True
    assert p2.json()["db_flushed"] is False and p2.json()["cache_only"] is True
    # UI still immediately receives fresh cached quote 1.06075!
    assert client.get(f"/api/v1/mt5-market/quotes?symbols=EURUSD&connection_id={cid1}", headers=h).json()["quotes"][0]["bid"] == 1.06075

    # Simulate stale/disconnected feed (>90s old) -> verify disconnected -> push fresh -> recovers to 'live'
    old_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    cache.set(f"mt5mkt:lastq:{cid1}", old_iso, ttl_seconds=120)
    stale_status = client.get(f"/api/v1/mt5-market/status?connection_id={cid1}", headers=h).json()
    assert stale_status["feed_state"] == "disconnected"
    client.post("/api/v1/mt5-market/ingest/quotes", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "83000001", "server": "VantageMarkets-Live 15"},
        "quotes": [{"symbol": "EURUSD", "bid": 1.06080, "ask": 1.06094, "spread_points": 14, "quote_time": datetime.now(timezone.utc).isoformat()}],
    })
    assert client.get(f"/api/v1/mt5-market/status?connection_id={cid1}", headers=h).json()["feed_state"] == "live"

    # Market failure (409 mismatch) cannot affect Phase 13 account balance or trade sync
    before_bal = next(a for a in client.get("/api/v1/accounts", headers=h).json() if a["id"] == aid1)["current_balance"]
    assert client.post("/api/v1/mt5-market/ingest/rates", headers={"X-Bridge-Key": bkey1}, json={
        "account_metrics": {"login": "WRONG", "server": "VantageMarkets-Live 15"},
        "symbol": "EURUSD", "timeframe": "15m", "rates": [],
    }).status_code == 409
    after_bal = next(a for a in client.get("/api/v1/accounts", headers=h).json() if a["id"] == aid1)["current_balance"]
    assert before_bal == after_bal


def test_redis_key_prefix_isolation_prod_vs_preview(monkeypatch):
    """Verify production and preview Redis keys are strictly namespaced."""
    from app.core.cache import _resolve_key_prefix

    monkeypatch.delenv("REDIS_KEY_PREFIX", raising=False)
    monkeypatch.setenv("VERCEL_ENV", "production")
    assert _resolve_key_prefix() == "el:production:"

    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.setenv("VERCEL_GIT_COMMIT_REF", "feat/mt5-market-data")
    assert _resolve_key_prefix() == "el:preview:feat-mt5-market-data:"

    monkeypatch.setenv("REDIS_KEY_PREFIX", "custom_env")
    assert _resolve_key_prefix() == "custom_env:"
