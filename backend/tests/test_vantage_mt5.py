"""Comprehensive tests for Vantage Markets MT5 integration (Mode 1: MetaApi Cloud & Mode 2: Windows Bridge)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import Base, get_db
from app.main import app
from app.models.entities import BrokerConnection
from app.services.broker_adapters import BROKER_REGISTRY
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


def _auth_and_account(email: str) -> tuple[dict, str]:
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPass123!", "full_name": "Vantage"})
    if r.status_code == 201:
        tok = r.json()["access_token"]
    else:
        tok = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPass123!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    a = client.post("/api/v1/accounts", headers=h, json={
        "name": "Vantage Demo", "broker_name": "Vantage MT5", "account_type": "demo", "currency": "USD", "initial_balance": 5000,
    }).json()
    return h, a["id"]


def test_metaapi_reuses_existing_account_no_duplicate():
    mt5_ad = BROKER_REGISTRY["mt5"]
    existing_list = MagicMock(status_code=200)
    existing_list.json.return_value = [
        {"_id": "meta-existing-42", "login": "12345678", "server": "VantageInternational-Demo", "platform": "mt5", "region": "london"}
    ]
    with patch.object(get_settings(), "METAAPI_TOKEN", "secret_tok_999"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli:
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.return_value = existing_list
        acc_id, region, err, st = mt5_ad.provision_cloud_account({
            "server": "VantageInternational-Demo",
            "login": "12345678",
            "investor_password": "InvPassword123",
        })
        assert acc_id == "meta-existing-42"
        assert region == "london"
        assert err == ""
        assert st == "connecting"
        inst.post.assert_not_called()


def test_metaapi_deploy_connecting_and_auth_failed():
    mt5_ad = BROKER_REGISTRY["mt5"]

    undeployed = MagicMock(status_code=200)
    undeployed.json.return_value = {"id": "acc-1", "state": "UNDEPLOYED", "connectionStatus": "DISCONNECTED", "region": "new-york"}
    deploy_ok = MagicMock(status_code=204)

    with patch.object(get_settings(), "METAAPI_TOKEN", "secret_tok_999"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli, patch.object(mt5_ad, "_try_local_mt5", return_value=None), patch(
        "app.services.broker_adapters.time.sleep", return_value=None
    ):
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.return_value = undeployed
        inst.post.return_value = deploy_ok
        res = mt5_ad.test_connection({
            "metaapi_account_id": "acc-1",
            "server": "VantageInternational-Demo",
            "login": "12345678",
            "investor_password": "InvPassword123",
        })
        assert res["ok"] is False
        assert res["status"] == "connecting"
        assert inst.post.called  # explicitly triggered /deploy

    auth_fail = MagicMock(status_code=200)
    auth_fail.json.return_value = {"id": "acc-1", "state": "DEPLOYED", "connectionStatus": "AUTHENTICATION_FAILED", "region": "new-york"}
    with patch.object(get_settings(), "METAAPI_TOKEN", "secret_tok_999"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli, patch.object(mt5_ad, "_try_local_mt5", return_value=None):
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.return_value = auth_fail
        res = mt5_ad.test_connection({
            "metaapi_account_id": "acc-1",
            "server": "VantageInternational-Demo",
            "login": "12345678",
            "investor_password": "WrongPassword99",
        })
        assert res["ok"] is False
        assert res["status"] == "auth_failed"
        assert "WrongPassword99" not in res["message"]
        assert "secret_tok_999" not in res["message"]


def test_metaapi_full_sync_metrics_positions_and_deals():
    mt5_ad = BROKER_REGISTRY["mt5"]
    acct_ready = MagicMock(status_code=200)
    acct_ready.json.return_value = {"id": "acc-9", "state": "DEPLOYED", "connectionStatus": "CONNECTED", "region": "london"}
    info_resp = MagicMock(status_code=200)
    info_resp.json.return_value = {
        "login": 55667788, "server": "VantageInternational-Demo", "currency": "USD",
        "balance": 5120.5, "equity": 5145.0, "margin": 100.0, "freeMargin": 5045.0, "leverage": 500, "tradeAllowed": False,
    }
    pos_resp = MagicMock(status_code=200)
    pos_resp.json.return_value = [
        {"id": "P100", "symbol": "EURUSD", "type": "POSITION_TYPE_BUY", "volume": 0.1, "openPrice": 1.0500, "currentPrice": 1.0525, "profit": 24.5, "swap": 0.0, "time": "2026-12-30T08:00:00Z"}
    ]
    deals_resp = MagicMock(status_code=200)
    deals_resp.json.return_value = [
        {"id": "D1", "positionId": "POS50", "symbol": "XAUUSD", "type": "DEAL_TYPE_BUY", "entryType": "DEAL_ENTRY_IN", "volume": 0.2, "price": 2610.0, "commission": -1.5, "swap": 0.0, "profit": 0.0, "time": "2026-12-29T09:00:00Z"},
        {"id": "D2", "positionId": "POS50", "symbol": "XAUUSD", "type": "DEAL_TYPE_SELL", "entryType": "DEAL_ENTRY_OUT", "volume": 0.2, "price": 2616.0, "commission": -1.5, "swap": -0.5, "profit": 120.0, "time": "2026-12-29T10:30:00Z"},
    ]

    with patch.object(get_settings(), "METAAPI_TOKEN", "secret_tok_999"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli, patch.object(mt5_ad, "_try_local_mt5", return_value=None):
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.side_effect = [acct_ready, info_resp, pos_resp, deals_resp]
        res = mt5_ad.sync_trades({"metaapi_account_id": "acc-9", "investor_password": "InvPass"})
        assert res["ok"] is True
        assert res["status"] == "verified"
        assert res["account_metrics"]["balance"] == 5120.5
        assert res["account_metrics"]["equity"] == 5145.0
        assert len(res["open_positions"]) == 1
        assert len(res["trades"]) == 1
        t = res["trades"][0]
        assert t["external_id"] == "mt5-deal-D2"
        assert float(t["commissions"]) == 3.0
        assert float(t["swap_charges"]) == -0.5
        assert float(t["gross_pnl"]) == 120.0
        assert float(t["net_pnl"]) == 116.5


def test_metaapi_secret_redaction_on_401():
    mt5_ad = BROKER_REGISTRY["mt5"]
    err_401 = MagicMock(status_code=401, text="Unauthorized secret_tok_xyz InvSecret42")
    with patch.object(get_settings(), "METAAPI_TOKEN", "secret_tok_xyz"), patch(
        "app.services.broker_adapters.httpx.Client"
    ) as mock_cli, patch.object(mt5_ad, "_try_local_mt5", return_value=None):
        inst = mock_cli.return_value.__enter__.return_value
        inst.get.return_value = MagicMock(status_code=200, json=lambda: [])
        inst.post.return_value = err_401
        res = mt5_ad.test_connection({
            "server": "VantageInternational-Demo",
            "login": "112233",
            "investor_password": "InvSecret42",
        })
        assert res["ok"] is False
        assert res["status"] == "auth_failed"
        assert "secret_tok_xyz" not in res["message"]
        assert "InvSecret42" not in res["message"]


def test_bridge_heartbeat_lifecycle_and_strict_bridge_active_rule():
    h, aid = _auth_and_account("vantage.hb@example.com")
    h2, _ = _auth_and_account("vantage.other@example.com")

    conn = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5",
        "display_name": "Vantage MT5 Demo",
        "account_id": aid,
        "credentials": {"server": "VantageInternational-Demo", "login": "88001122", "investor_password": "ReadOnly123"},
    })
    assert conn.status_code == 201
    cid = conn.json()["id"]

    # Cross-user isolation on /realtime
    assert client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h2).status_code == 404

    # Generate bridge key — BEFORE heartbeat, bridge_alive MUST be False!
    gk = client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h)
    bkey = gk.json()["bridge_key"]
    before = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert before["has_bridge_key"] is True
    assert before["bridge_alive"] is False
    assert before["last_heartbeat_at"] is None
    assert before["status"] == "configured"

    # Invalid bridge key rejected on /heartbeat
    assert client.post("/api/v1/brokers/heartbeat", json={}, headers={"X-Bridge-Key": "el_br_wrong"}).status_code == 401

    # Valid heartbeat flips bridge_alive -> True and status -> verified ("Connected and verified")
    hb = client.post(
        "/api/v1/brokers/heartbeat",
        headers={"X-Bridge-Key": bkey},
        json={
            "source": "mt5_python_agent",
            "agent_version": "2.0.0",
            "account_metrics": {"login": "88001122", "balance": 5000.0, "equity": 5022.5, "currency": "USD", "server": "VantageInternational-Demo", "open_positions_count": 1, "source": "windows_mt5_bridge"},
            "open_positions": [{"ticket": "9001", "symbol": "EURUSD", "direction": "long", "volume": 0.1, "unrealized_pnl": 22.5}],
        },
    )
    assert hb.status_code == 200 and hb.json()["bridge_alive"] is True
    after_hb = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert after_hb["bridge_alive"] is True
    assert after_hb["status"] == "verified"
    assert after_hb["status_label"] == "Connected and verified"
    assert after_hb["account_metrics"]["equity"] == 5022.5
    assert after_hb["agent_version"] == "2.0.0"

    # Ingest deduplication by broker deal ID + imported_trade_count
    deal = {
        "external_id": "mt5-deal-55501",
        "symbol": "EURUSD",
        "asset_class": "forex",
        "direction": "long",
        "status": "closed",
        "entry_time": "2026-12-30T07:00:00Z",
        "exit_time": "2026-12-30T08:00:00Z",
        "entry_price": "1.0500",
        "exit_price": "1.0520",
        "quantity": "1.0",
        "commissions": "6.0",
        "swap_charges": "0.0",
        "gross_pnl": "200.0",
        "net_pnl": "194.0",
    }
    mt5_id = {"login": "88001122", "server": "VantageInternational-Demo"}
    ing1 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={"source": "mt5_python_agent", "account_metrics": mt5_id, "trades": [deal]})
    assert ing1.status_code == 200 and ing1.json()["imported_count"] == 1 and ing1.json()["imported_trade_count"] == 1
    ing2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={"source": "mt5_python_agent", "account_metrics": mt5_id, "trades": [deal]})
    assert ing2.status_code == 200 and ing2.json()["imported_count"] == 0 and ing2.json()["skipped_duplicates"] == 1

    # Simulate stale heartbeat (> 60s old) -> bridge_alive False & status flips to "disconnected"
    db = _Session()
    row = db.query(BrokerConnection).filter(BrokerConnection.id == cid).first()
    merged = dict(row.settings_json or {})
    merged["last_heartbeat_at"] = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    row.settings_json = merged
    db.commit()
    db.close()

    stale = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert stale["bridge_alive"] is False
    assert stale["status"] == "disconnected"
    assert stale["status_label"] == "Disconnected"

    # Key rotation clears last_heartbeat_at
    client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h)
    rotated = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert rotated["bridge_alive"] is False
    assert rotated["last_heartbeat_at"] is None


def test_generated_mt5_agent_is_strictly_readonly_and_vantage_ready():
    code = generate_mt5_python_agent(
        ingest_url="https://edgeledger-ruby.vercel.app/api/v1/brokers/ingest",
        bridge_key="el_br_testkey",
        server_hint="VantageInternational-Demo",
        login_hint="12345678",
    )
    assert "history_deals_get" in code
    assert "positions_get" in code
    assert "account_info" in code
    assert "HEARTBEAT_URL" in code
    assert "MT5_TERMINAL_PATH" in code
    assert "Vantage International MT5" in code
    assert "--once" in code
    assert "order_send" not in code
    assert "order_check" not in code
    assert "TRADE_ACTION_DEAL" not in code
    assert "broker_deal_id" in code
    assert "sync_cursor_at" in code
    assert "BATCH_SIZE" in code
    # Ensure valid Python syntax
    compile(code, "edgeledger_mt5_agent.py", "exec")
