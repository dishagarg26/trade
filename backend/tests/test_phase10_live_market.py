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
