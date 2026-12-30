"""Phase 11 Real-Time Broker Integration Tests (MT4/MT5 Bridge, MetaApi, Angel One, Binance auto-discovery, Statement upload)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.services.broker_adapters import AngelOneAdapter, BinanceAdapter, MetaTraderAdapter
from app.services.mt_bridge_service import parse_mt_html_statement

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


def _auth_and_account(email: str = "rt.broker@example.com") -> tuple[dict, str]:
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPass123!", "full_name": "RT"})
    if r.status_code == 201:
        tok = r.json()["access_token"]
    else:
        tok = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass123!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    a = client.post("/api/v1/accounts", headers=h, json={
        "name": "MT5 Live", "broker_name": "MT5", "account_type": "live", "currency": "USD", "initial_balance": 10000,
    }).json()
    return h, a["id"]


def test_mt5_realtime_bridge_ingest_dedup_and_balance():
    h, aid = _auth_and_account("rt.mt5@example.com")
    conn = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5",
        "display_name": "My MT5",
        "account_id": aid,
        "credentials": {"server": "ICMarkets-Live", "login": "123456"},
    })
    assert conn.status_code == 201, conn.text
    cid = conn.json()["id"]

    # Generate bridge key (raw key returned once; GET never leaks it)
    gk = client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h)
    assert gk.status_code == 200 and gk.json()["bridge_key"].startswith("el_br_")
    bkey = gk.json()["bridge_key"]
    listed = client.get("/api/v1/brokers/connections", headers=h).json()
    assert listed[0]["has_bridge_key"] is True
    assert bkey not in str(listed)

    # Download Python agent & MQL5 EA
    py_agent = client.get(f"/api/v1/brokers/connections/{cid}/mt5-agent.py", headers=h)
    assert py_agent.status_code == 200 and "MetaTrader5" in py_agent.text
    ea = client.get(f"/api/v1/brokers/connections/{cid}/mt-ea", headers=h)
    assert ea.status_code == 200 and "WebRequest" in ea.text

    # Invalid key rejected
    assert client.post("/api/v1/brokers/ingest", json={"trades": []}, headers={"X-Bridge-Key": "el_br_invalid"}).status_code == 401

    # Valid real-time deal push creates CLOSED trade & updates account balance!
    deal = {
        "external_id": "mt5-pos-777",
        "symbol": "EURUSD",
        "asset_class": "forex",
        "direction": "long",
        "status": "closed",
        "entry_time": "2026-12-29T10:00:00Z",
        "exit_time": "2026-12-29T11:30:00Z",
        "entry_price": "1.05000",
        "exit_price": "1.05500",
        "quantity": "1.0",
        "commissions": "7.0",
        "swap_charges": "-1.5",
        "gross_pnl": "500.0",
        "net_pnl": "491.5",
    }
    mt5_id = {"login": "123456", "server": "ICMarkets-Live"}
    p1 = client.post("/api/v1/brokers/ingest", json={"source": "mt5_python_agent", "account_metrics": mt5_id, "trades": [deal]}, headers={"X-Bridge-Key": bkey})
    assert p1.status_code == 200 and p1.json()["imported_count"] == 1
    # Duplicate push skipped
    p2 = client.post("/api/v1/brokers/ingest", json={"source": "mt5_python_agent", "account_metrics": mt5_id, "trades": [deal]}, headers={"X-Bridge-Key": bkey})
    assert p2.status_code == 200 and p2.json()["imported_count"] == 0 and p2.json()["skipped_duplicates"] == 1

    # Account balance reflects closed net P&L (10000 + 491.5 = 10491.5)
    accts = client.get("/api/v1/accounts", headers=h).json()
    my_acct = next(a for a in accts if a["id"] == aid)
    assert abs(float(my_acct["current_balance"]) - 10491.5) < 0.01


def test_mt_html_statement_parser_and_upload():
    html = """
    <table>
      <tr>
        <td>2026.12.28 09:00:00</td><td>99123</td><td>XAUUSD</td><td>buy</td><td>0.50</td>
        <td>2620.00</td><td>2610.00</td><td>2640.00</td><td>2026.12.28 10:15:00</td>
        <td>2630.00</td><td>-3.50</td><td>0.00</td><td>500.00</td>
      </tr>
    </table>
    """
    parsed = parse_mt_html_statement(html)
    assert len(parsed) == 1 and parsed[0]["symbol"] == "XAUUSD" and parsed[0]["status"] == "closed"

    h, aid = _auth_and_account("rt.stmt@example.com")
    cid = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt4", "display_name": "MT4 Stmt", "account_id": aid,
        "credentials": {"server": "Demo", "login": "555"},
    }).json()["id"]
    up = client.post(
        f"/api/v1/brokers/connections/{cid}/import-statement",
        headers=h,
        files={"file": ("DetailedStatement.html", html.encode("utf-8"), "text/html")},
    )
    assert up.status_code == 200 and up.json()["imported_count"] == 1


def test_edit_unlinked_warning_and_angel_one_adapter():
    h, aid = _auth_and_account("rt.edit@example.com")
    cid = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": "Unlinked MT5", "account_id": None,
        "credentials": {"server": "S1", "login": "111"},
    }).json()["id"]
    upd = client.put(f"/api/v1/brokers/connections/{cid}", headers=h, json={
        "account_id": aid, "credentials": {"metaapi_token": "tok_test", "metaapi_account_id": "acc_test"},
    })
    assert upd.status_code == 200 and upd.json()["account_id"] == aid

    # MetaApi Cloud mocked test & sync
    ad = MetaTraderAdapter(client.get("/api/v1/brokers/catalog").json()[1] if False else __import__("app.services.broker_adapters", fromlist=["BROKER_REGISTRY"]).BROKER_REGISTRY["mt5"].spec)
    fake_info = MagicMock(status_code=200)
    fake_info.json.return_value = {"balance": 12500.5, "currency": "USD"}
    with patch("app.services.broker_adapters.httpx.Client") as mock_cli:
        mock_cli.return_value.__enter__.return_value.get.return_value = fake_info
        tr = ad.test_connection({"metaapi_token": "t", "metaapi_account_id": "a"})
        assert tr["ok"] is True and tr["status"] == "verified"

    # Angel One SmartAPI mocked test & sync
    ao = __import__("app.services.broker_adapters", fromlist=["BROKER_REGISTRY"]).BROKER_REGISTRY["angel_one"]
    assert isinstance(ao, AngelOneAdapter)
    fake_ao = MagicMock(status_code=200)
    fake_ao.json.return_value = {"status": True, "data": [{"tradeid": "AO1", "tradingsymbol": "RELIANCE-EQ", "transactiontype": "BUY", "fillprice": "2500", "fillsize": "2", "exchange": "NSE", "filltime": "10:15:00"}]}
    with patch("app.services.broker_adapters.httpx.Client") as mock_cli:
        mock_cli.return_value.__enter__.return_value.get.return_value = fake_ao
        assert ao.test_connection({"api_key": "k", "client_code": "c", "jwt_token": "j"})["ok"] is True
        sr = ao.sync_trades({"api_key": "k", "client_code": "c", "jwt_token": "j"})
        assert sr["ok"] is True and len(sr["trades"]) == 1


def test_binance_auto_symbol_discovery():
    bn = __import__("app.services.broker_adapters", fromlist=["BROKER_REGISTRY"]).BROKER_REGISTRY["binance"]
    assert isinstance(bn, BinanceAdapter)
    acc_resp = MagicMock(status_code=200)
    acc_resp.json.return_value = {"balances": [{"asset": "BTC", "free": "0.1", "locked": "0"}, {"asset": "USDT", "free": "500", "locked": "0"}]}
    trades_resp = MagicMock(status_code=200)
    trades_resp.json.return_value = [{"id": 1001, "symbol": "BTCUSDT", "isBuyer": True, "time": 1735200000000, "price": "95000", "qty": "0.05", "commission": "0.5"}]
    with patch("app.services.broker_adapters.httpx.Client") as mock_cli:
        mock_cli.return_value.__enter__.return_value.get.side_effect = [acc_resp, trades_resp]
        res = bn.sync_trades({"api_key": "k1234", "api_secret": "s5678"}, symbol=None)
        assert res["ok"] is True and len(res["trades"]) == 1 and res["trades"][0]["symbol"] == "BTCUSDT"


def test_mt5_direct_cloud_auto_provisioning_from_login_password_server():
    from app.core.config import get_settings

    mt5_ad = __import__("app.services.broker_adapters", fromlist=["BROKER_REGISTRY"]).BROKER_REGISTRY["mt5"]
    prov_resp = MagicMock(status_code=201)
    prov_resp.json.return_value = {"id": "meta-auto-123", "region": "london"}
    info_resp = MagicMock(status_code=200)
    info_resp.json.return_value = {"balance": 5400.25, "currency": "USD"}

    with patch.object(get_settings(), "METAAPI_TOKEN", "srv_metaapi_token_test"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli, patch.object(mt5_ad, "_try_local_mt5", return_value=None):
        inst = mock_cli.return_value.__enter__.return_value
        inst.post.return_value = prov_resp
        inst.get.return_value = info_resp
        res = mt5_ad.test_connection({
            "server": "VantageInternational-Live 15",
            "login": "99887766",
            "investor_password": "ReadOnlyPass123",
        })
        assert res["ok"] is True
        assert res["status"] == "verified"
        assert res["provisioned_account_id"] == "meta-auto-123"
        assert res["provisioned_region"] == "london"
