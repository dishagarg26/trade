"""Phase 10 Live Binance Market Data Tests (mocked outbound HTTPS; zero fabricated prices)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.cache import cache
from app.core.database import Base, get_db
from app.core.url_guard import APPROVED_MARKET_DATA_HOSTS
from app.main import app
from app.services.live_market_service import (
    fetch_live_klines,
    fetch_live_orderbook,
    fetch_live_tickers,
    normalize_ws_kline_message,
)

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


def _auth() -> dict:
    r = client.post("/api/v1/auth/register", json={"email": "p10.live@example.com", "password": "StrongPass123!", "full_name": "P10"})
    if r.status_code == 201:
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    r2 = client.post("/api/v1/auth/login", json={"email": "p10.live@example.com", "password": "StrongPass123!"})
    return {"Authorization": f"Bearer {r2.json()['access_token']}"}


def test_stream_host_allowlisted_and_auth_required():
    assert "stream.binance.com" in APPROVED_MARKET_DATA_HOSTS
    assert "data-api.binance.vision" in APPROVED_MARKET_DATA_HOSTS
    assert client.get("/api/v1/live/symbols").status_code == 401
    h = _auth()
    r = client.get("/api/v1/live/symbols", headers=h)
    assert r.status_code == 200
    assert r.json()["is_synthetic"] is False
    assert r.json()["provider"] == "binance_public"


def test_ws_kline_normalization_and_validation():
    good = {
        "e": "kline",
        "s": "BTCUSDT",
        "k": {"t": 1735200000000, "s": "BTCUSDT", "i": "1m", "o": "95000.0", "h": "95100.0", "l": "94950.0", "c": "95050.0", "v": "12.5", "x": False},
    }
    norm = normalize_ws_kline_message(good)
    assert norm is not None
    assert norm["symbol"] == "BTCUSDT"
    assert norm["candle"]["close"] == 95050.0
    assert norm["candle"]["data_source"] == "binance_public"

    # Invalid OHLC (high < close) must be dropped
    bad = {"k": {"t": 1735200000000, "s": "BTCUSDT", "i": "1m", "o": "95000.0", "h": "94000.0", "l": "94900.0", "c": "95050.0", "v": "1.0"}}
    assert normalize_ws_kline_message(bad) is None


def test_live_tickers_klines_orderbook_with_caching():
    cache.delete_prefix("live:")
    fake_ticker_resp = MagicMock(status_code=200)
    fake_ticker_resp.raise_for_status = lambda: None
    fake_ticker_resp.json.return_value = [{
        "symbol": "BTCUSDT", "lastPrice": "96123.45", "priceChange": "1200.00",
        "priceChangePercent": "1.26", "highPrice": "96500.00", "lowPrice": "94500.00",
        "volume": "15234.5", "quoteVolume": "1450000000", "openPrice": "94923.45",
        "bidPrice": "96123.00", "askPrice": "96124.00",
    }]

    fake_kline_resp = MagicMock(status_code=200)
    fake_kline_resp.raise_for_status = lambda: None
    fake_kline_resp.json.return_value = [
        [1735200000000, "96000", "96200", "95900", "96100", "10.2"],
    ]

    fake_depth_resp = MagicMock(status_code=200)
    fake_depth_resp.raise_for_status = lambda: None
    fake_depth_resp.json.return_value = {
        "bids": [["96120.00", "1.5"], ["96119.00", "2.0"]],
        "asks": [["96122.00", "0.8"], ["96125.00", "1.2"]],
    }

    with patch("app.services.live_market_service.httpx.Client") as mock_cli:
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.side_effect = [fake_ticker_resp, fake_kline_resp, fake_depth_resp]

        t1 = fetch_live_tickers(["BTCUSDT"])
        assert t1["cached"] is False and t1["is_synthetic"] is False and t1["tickers"][0]["last_price"] == 96123.45
        t2 = fetch_live_tickers(["BTCUSDT"])
        assert t2["cached"] is True

        k = fetch_live_klines("BTCUSDT", "1m", 50)
        assert k["is_synthetic"] is False and len(k["candles"]) == 1

        ob = fetch_live_orderbook("BTCUSDT", 5)
        assert ob["spread"] == 2.0 and ob["spread_bps"] > 0 and len(ob["bids"]) == 2


def test_live_market_never_fabricates_prices_on_upstream_error():
    cache.delete_prefix("live:")
    with patch("app.services.live_market_service.httpx.Client") as mock_cli:
        mock_cli.return_value.__enter__.return_value.get.side_effect = RuntimeError("network down")
        try:
            fetch_live_klines("ETHUSDT", "5m", 20)
            assert False, "Must raise instead of fabricating synthetic prices"
        except RuntimeError as exc:
            assert "unavailable" in str(exc).lower()


def test_live_crypto_unrealized_pnl_readonly_and_isolated():
    from app.models.entities import Trade, TradingAccount

    h1 = _auth()
    # Second user for isolation check
    r_b = client.post("/api/v1/auth/register", json={"email": "p10.other@example.com", "password": "StrongPass123!", "full_name": "Other"})
    h2 = {"Authorization": f"Bearer {r_b.json()['access_token']}"} if r_b.status_code == 201 else {
        "Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'email': 'p10.other@example.com', 'password': 'StrongPass123!'}).json()['access_token']}"
    }

    acct = client.post("/api/v1/accounts", headers=h1, json={
        "name": "Crypto Live", "broker_name": "Binance", "account_type": "live", "currency": "USD", "initial_balance": 50000,
    }).json()
    aid = acct["id"]

    # Open LONG BTC trade (entry 90000, qty 0.5)
    t_btc = client.post("/api/v1/trades", headers=h1, json={
        "account_id": aid, "symbol": "BTC/USDT", "asset_class": "crypto", "direction": "long",
        "entry_time": "2026-12-20T10:00:00Z", "entry_price": 90000, "quantity": 0.5,
    }).json()
    # Open stock trade (must be counted as unsupported, NOT guessed)
    client.post("/api/v1/trades", headers=h1, json={
        "account_id": aid, "symbol": "AAPL", "asset_class": "stocks", "direction": "long",
        "entry_time": "2026-12-20T10:00:00Z", "entry_price": 200, "quantity": 10,
    })

    fake_tickers = {
        "provider": "binance_public", "is_synthetic": False, "ws_base_url": "wss://stream.binance.com:9443",
        "updated_at": "2026-12-27T00:00:00Z", "cached": False,
        "tickers": [{"symbol": "BTCUSDT", "last_price": 95000.0}],
    }
    with patch("app.services.live_market_service.fetch_live_tickers", return_value=fake_tickers):
        res = client.get("/api/v1/live/positions-pnl", headers=h1)
        assert res.status_code == 200, res.text
        d = res.json()
        assert d["read_only"] is True
        assert d["supported_open_count"] == 1
        assert d["unsupported_open_count"] == 1
        assert d["total_live_unrealized_pnl"] == 2500.0  # (95000 - 90000) * 0.5
        assert d["recorded_realized_balance"] == 50000.0
        assert d["live_account_equity"] == 52500.0

        # Stored DB rows MUST remain untouched
        db = _Session()
        try:
            db_t = db.query(Trade).filter(Trade.id == t_btc["id"]).first()
            db_a = db.query(TradingAccount).filter(TradingAccount.id == aid).first()
            assert float(db_t.unrealized_pnl) == 0.0
            assert float(db_a.current_balance) == 50000.0
        finally:
            db.close()

        # Cross-user isolation: user B sees zero positions
        res_b = client.get("/api/v1/live/positions-pnl", headers=h2)
        assert res_b.status_code == 200 and res_b.json()["supported_open_count"] == 0


def test_usdt_quote_labeling_and_non_usd_fx_conversion():
    h_inr = {"Authorization": f"Bearer {client.post('/api/v1/auth/register', json={'email': 'p10.inr@example.com', 'password': 'StrongPass123!', 'full_name': 'INR User'}).json()['access_token']}"}
    acct_inr = client.post("/api/v1/accounts", headers=h_inr, json={
        "name": "INR Crypto Desk", "broker_name": "Binance", "account_type": "live", "currency": "INR", "initial_balance": 100000,
    }).json()
    client.post("/api/v1/trades", headers=h_inr, json={
        "account_id": acct_inr["id"], "symbol": "ETHUSDT", "asset_class": "crypto", "direction": "short",
        "entry_time": "2026-12-20T10:00:00Z", "entry_price": 2000, "quantity": 1,
    })
    fake_tickers = {
        "provider": "binance_public", "quote_currency": "USDT", "is_synthetic": False,
        "ws_base_url": "wss://stream.binance.com:9443", "updated_at": "2026-12-27T00:00:00Z", "cached": False,
        "tickers": [{"symbol": "ETHUSDT", "last_price": 2100.0}],
    }
    with patch("app.services.live_market_service.fetch_live_tickers", return_value=fake_tickers):
        res = client.get("/api/v1/live/positions-pnl", headers=h_inr)
        assert res.status_code == 200, res.text
        d = res.json()
        assert d["quote_currency"] == "USDT"
        assert d["reporting_currency"] == "INR"
        pos = d["positions"][0]
        assert pos["fx_converted"] is True
        assert pos["unrealized_pnl_usdt"] == -100.0  # short ETH rose $100
        assert pos["unrealized_pnl"] < -100.0  # converted USD/USDT -> INR (~-8350+)
