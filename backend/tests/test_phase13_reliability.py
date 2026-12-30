"""Phase 13 — Financial Integrity, Security and Broker Synchronization Hardening Regression Suite.

Covers all 10 required Phase 13 fixes:
1. Prevent double-counting initial account balances when importing historical MT5 deposits.
2. Replace wall-clock sync cursors with committed broker-deal timestamps & ticket IDs; resumable batches.
3. Never report successful synchronization when any import batch has failed.
4. Enforce mandatory MT5 login and server identity validation (422 missing, 409 mismatch).
5. Immediately invalidate existing access AND refresh tokens after password changes, resets, and logout-all.
6. Correct broker balance accounting for commissions, fees, and swaps charged on open & partial positions.
7. Scope execution deduplication to (account_id, broker_code, external_exec_id).
8. Remove private financial information and account identifiers from public documentation.
9. Verify public synthetic sandbox cannot connect to real brokerage accounts (HTTP 403).
10. Full reconciliation with deposits, withdrawals, open-position costs, closed trades, zero duplicates,
    preserved journal notes, and zero fabricated adjustments.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import User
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


def _register_and_account(email: str, init_bal: float = 0.0, acct_name: str = "MT5 Live"):
    r = client.post("/api/v1/auth/register", json={
        "email": email, "password": "StrongPass123!", "full_name": "P13", "timezone": "UTC", "base_currency": "USD",
    })
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    a = client.post("/api/v1/accounts", headers=h, json={
        "name": acct_name, "broker_name": "Vantage MT5", "account_type": "live",
        "currency": "USD", "initial_balance": init_bal,
    }).json()
    return h, a["id"], r.json()


def _create_mt5_conn(h: dict, aid: str, login: str = "44001122", server: str = "VantageMarkets-Live 15") -> tuple[str, str]:
    c = client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": f"MT5 {login}", "account_id": aid,
        "credentials": {"server": server, "login": login, "investor_password": "InvReadOnly123"},
    })
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    gk = client.post(f"/api/v1/brokers/connections/{cid}/bridge-key", headers=h)
    return cid, gk.json()["bridge_key"]


def test_item1_no_double_count_initial_balance_with_mt5_deposits():
    """Configured initial_balance=500 + canonical MT5 deposit=500 MUST equal 500, NOT 1000."""
    h, aid, _ = _register_and_account("p13.nodedup@example.com", init_bal=500.0)
    cid, bkey = _create_mt5_conn(h, aid, login="51000001")
    t_dep = "2026-10-01T10:00:00+00:00"
    r = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "51000001", "server": "VantageMarkets-Live 15", "balance": 500.0, "equity": 500.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "10", "deal_type": 2, "entry_type": 0, "executed_at": t_dep, "profit": "500.0", "comment": "Initial deposit"},
        ],
    })
    assert r.status_code == 200 and r.json()["ok"] is True

    accts = client.get("/api/v1/accounts", headers=h).json()
    my_acct = next(a for a in accts if a["id"] == aid)
    assert abs(float(my_acct["current_balance"]) - 500.0) < 0.01

    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert rec["configured_initial_balance"] == 500.0
    assert rec["effective_initial_balance"] == 0.0
    assert rec["initial_balance_double_count_prevented"] is True
    assert rec["balance_basis"] == "broker_cash_flow_deals"
    assert rec["is_reconciled"] is True
    assert abs(rec["balance_drift"]) < 0.01


def test_item2_and_3_committed_deal_cursor_and_failed_batch_honesty():
    """Cursor advances strictly to committed broker-deal timestamp+ticket (NEVER wall clock),
    and failed/partial batches return ok=False without advancing last_sync_at."""
    h, aid, _ = _register_and_account("p13.cursor@example.com", init_bal=0.0)
    cid, bkey = _create_mt5_conn(h, aid, login="51000002")

    historical_ts = "2026-11-15T14:22:33+00:00"
    r1 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "sync_run_id": "run-abc",
        "batch_index": 1,
        "batch_total": 2,
        "is_final_batch": False,
        "account_metrics": {"login": "51000002", "server": "VantageMarkets-Live 15", "balance": 1000.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "7001", "deal_type": 2, "entry_type": 0, "executed_at": historical_ts, "profit": "1000.0"},
        ],
    })
    assert r1.status_code == 200 and r1.json()["ok"] is True
    # Cursor MUST equal committed deal timestamp (2026-11-15...), NOT today's wall clock!
    assert r1.json()["sync_cursor_at"].startswith("2026-11-15T14:22:33")
    assert r1.json()["last_committed_deal_id"] == "7001"
    # Non-final batch MUST NOT advance last_sync_at yet
    rt1 = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert rt1["last_sync_at"] is None
    assert rt1["settings"]["pending_sync_run"]["sync_run_id"] == "run-abc"

    # Simulated batch failure report: ok MUST be False, last_sync_at MUST remain None!
    r_fail = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "sync_run_id": "run-abc",
        "batch_index": 2,
        "batch_total": 2,
        "is_final_batch": True,
        "had_batch_failures": True,
        "account_metrics": {"login": "51000002", "server": "VantageMarkets-Live 15", "balance": 1000.0, "currency": "USD"},
        "deals": [],
    })
    assert r_fail.status_code == 200
    assert r_fail.json()["ok"] is False
    assert r_fail.json()["log_status"] == "partial"
    rt_fail = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert rt_fail["last_sync_at"] is None

    # Clean retry final batch commits deal 7002 and clears pending_sync_run + updates last_sync_at
    ts2 = "2026-11-16T08:05:00+00:00"
    r_ok = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "sync_run_id": "run-abc",
        "batch_index": 2,
        "batch_total": 2,
        "is_final_batch": True,
        "had_batch_failures": False,
        "account_metrics": {"login": "51000002", "server": "VantageMarkets-Live 15", "balance": 1000.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "7002", "deal_type": 2, "entry_type": 0, "executed_at": ts2, "profit": "0.0"},
        ],
    })
    assert r_ok.status_code == 200 and r_ok.json()["ok"] is True
    assert r_ok.json()["last_committed_deal_id"] == "7002"
    assert r_ok.json()["sync_cursor_at"].startswith("2026-11-16T08:05:00")
    rt_ok = client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()
    assert rt_ok["last_sync_at"] is not None
    assert "pending_sync_run" not in rt_ok["settings"]

    # Check generated v3.1+ agent has retries, non-zero exit on failure, and committed cursor usage
    code = generate_mt5_python_agent("https://example.com/api/v1/brokers/ingest", "el_br_x")
    compile(code, "agent_v3_1.py", "exec")
    assert ('AGENT_VERSION = "3.1.0"' in code) or ('AGENT_VERSION = "4.0.0"' in code)
    assert "MAX_BATCH_RETRIES" in code
    assert "last_committed_deal_at" in code
    assert "had_batch_failures" in code
    assert "Sync incomplete" in code


def test_item4_mandatory_mt5_identity_422_missing_409_mismatch():
    """Missing account_metrics/login/server MUST return 422; mismatched login/server MUST return 409."""
    h, aid, _ = _register_and_account("p13.id@example.com")
    _, bkey = _create_mt5_conn(h, aid, login="51000004", server="VantageMarkets-Live 15")

    assert client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={}).status_code == 422
    assert client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "51000004"},
    }).status_code == 422
    assert client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"server": "VantageMarkets-Live 15"},
        "deals": [],
    }).status_code == 422
    assert client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "99999999", "server": "VantageMarkets-Live 15"},
        "deals": [],
    }).status_code == 409
    assert client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={
        "account_metrics": {"login": "51000004", "server": "WrongBroker-Live"},
    }).status_code == 409


def test_item5_immediate_access_and_refresh_token_revocation():
    """Existing access AND refresh tokens MUST fail with 401 immediately after change-password, reset-password, and logout-all."""
    _, _, reg = _register_and_account("p13.tok@example.com")
    old_access = reg["access_token"]
    old_refresh = reg["refresh_token"]
    h = {"Authorization": f"Bearer {old_access}"}
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200

    # 1. change-password immediately kills old access AND old refresh tokens
    cp = client.post("/api/v1/auth/change-password", headers=h, json={
        "current_password": "StrongPass123!", "new_password": "NewPassword456!",
    })
    assert cp.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401

    # 2. Re-login and test logout-all kills access AND refresh immediately
    l1 = client.post("/api/v1/auth/login", json={"email": "p13.tok@example.com", "password": "NewPassword456!"}).json()
    h1 = {"Authorization": f"Bearer {l1['access_token']}"}
    assert client.post("/api/v1/auth/logout-all", headers=h1).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h1).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": l1["refresh_token"]}).status_code == 401

    # 3. Re-login and test reset-password kills access AND refresh immediately
    l2 = client.post("/api/v1/auth/login", json={"email": "p13.tok@example.com", "password": "NewPassword456!"}).json()
    h2 = {"Authorization": f"Bearer {l2['access_token']}"}
    fp = client.post("/api/v1/auth/forgot-password", json={"email": "p13.tok@example.com"}).json()
    rr = client.post("/api/v1/auth/reset-password", json={"token": fp["dev_reset_token"], "new_password": "FinalPassword789!"})
    assert rr.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": l2["refresh_token"]}).status_code == 401


def test_item6_open_and_partial_position_costs_reconcile_broker_balance():
    """Commissions, fees, and swaps charged on open positions MUST reduce broker balance immediately
    while keeping realized net_pnl == 0."""
    h, aid, _ = _register_and_account("p13.opencost@example.com", init_bal=0.0)
    cid, bkey = _create_mt5_conn(h, aid, login="51000006")
    t0 = "2026-12-01T10:00:00+00:00"
    r = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "51000006", "server": "VantageMarkets-Live 15", "balance": 993.0, "equity": 993.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "8001", "deal_type": 2, "entry_type": 0, "executed_at": t0, "profit": "1000.0"},
            {"broker_deal_id": "8002", "position_id": "OPEN_COST_1", "symbol": "XAUUSD", "deal_type": 0, "entry_type": 0, "executed_at": t0, "price": "2600.0", "volume": "1.0", "commission": "-4.0", "fee": "-1.0", "swap": "-2.0"},
        ],
    })
    assert r.status_code == 200 and r.json()["ok"] is True

    # Realized net_pnl on open trade MUST still be 0.0
    trade = client.get("/api/v1/trades", headers=h).json()["items"][0]
    assert trade["status"] == "open"
    assert trade["net_pnl"] == 0.0

    # Account balance MUST be 1000 - (4 + 1 + 2) = 993.00 (exact match with broker!)
    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert abs(rec["open_position_costs"] - 7.0) < 0.01
    assert abs(rec["ledger_expected_balance"] - 993.0) < 0.01
    assert abs(rec["recorded_account_balance"] - 993.0) < 0.01
    assert rec["is_reconciled"] is True
    assert abs(rec["balance_drift"]) < 0.01

    # Partial close of 0.5 lots with profit +50, exit comm -2 -> remaining open leg still holds half entry cost (3.50)
    t1 = "2026-12-02T10:00:00+00:00"
    # Total broker cash: 1000 + 50 - 4(in) - 1(in) - 2(in) - 2(out) = 1041.00
    r2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "51000006", "server": "VantageMarkets-Live 15", "balance": 1041.0, "equity": 1041.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "8003", "position_id": "OPEN_COST_1", "symbol": "XAUUSD", "deal_type": 1, "entry_type": 1, "executed_at": t1, "price": "2650.0", "volume": "0.5", "commission": "-2.0", "fee": "0.0", "swap": "0.0", "profit": "50.0"},
        ],
    })
    assert r2.status_code == 200
    rec2 = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert abs(rec2["open_position_costs"] - 3.5) < 0.01
    assert abs(rec2["recorded_account_balance"] - 1041.0) < 0.01
    assert rec2["is_reconciled"] is True
    assert abs(rec2["balance_drift"]) < 0.01


def test_item7_execution_dedup_scoped_by_account_and_broker():
    """Same user with TWO MT5 accounts sharing identical deal ticket ID '1001' MUST store BOTH executions."""
    h, aid1, _ = _register_and_account("p13.scope@example.com", init_bal=0.0, acct_name="MT5 Acct A")
    aid2 = client.post("/api/v1/accounts", headers=h, json={
        "name": "MT5 Acct B", "broker_name": "Vantage MT5", "account_type": "live", "currency": "USD", "initial_balance": 0.0,
    }).json()["id"]
    _, bkey1 = _create_mt5_conn(h, aid1, login="61000001")
    _, bkey2 = _create_mt5_conn(h, aid2, login="61000002")

    ts_in = "2026-12-05T10:00:00+00:00"
    ts_out = "2026-12-05T11:00:00+00:00"
    for bkey, login in ((bkey1, "61000001"), (bkey2, "61000002")):
        r = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
            "source": "mt5_python_agent",
            "account_metrics": {"login": login, "server": "VantageMarkets-Live 15", "balance": 100.0},
            "deals": [
                {"broker_deal_id": "1001", "position_id": "SHARED_POS", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": ts_in, "price": "1.0500", "volume": "0.1"},
                {"broker_deal_id": "1002", "position_id": "SHARED_POS", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": ts_out, "price": "1.0600", "volume": "0.1", "profit": "100.0"},
            ],
        })
        assert r.status_code == 200 and r.json()["trades_created"] == 1

    items = client.get("/api/v1/trades", headers=h).json()["items"]
    assert len(items) == 2
    for t in items:
        td = client.get(f"/api/v1/trades/{t['id']}", headers=h).json()
        assert len(td["executions"]) == 2


def test_item8_no_private_identifiers_in_public_docs():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "PHASE12_RECONCILIATION_REPORT.md").read_text(encoding="utf-8")
    for sensitive in ("35084045", "711.82", "1,211.82", "1,210.81", "1.01 USD", "(`D2`)", "`D2` ·"):
        assert sensitive not in doc, f"Sensitive identifier leaked in public doc: {sensitive}"


def test_item9_sandbox_demo_blocked_from_real_broker_endpoints():
    """Public synthetic sandbox account MUST receive HTTP 403 on all real broker mutation endpoints."""
    _, _, reg = _register_and_account("sandbox.demo@edgeledger.app")
    h = {"Authorization": f"Bearer {reg['access_token']}"}
    db = _Session()
    u = db.query(User).filter(User.email == "sandbox.demo@edgeledger.app").first()
    u.role = "sandbox_demo"
    db.commit()
    db.close()

    assert client.post("/api/v1/brokers/connections", headers=h, json={
        "broker_code": "mt5", "display_name": "Blocked", "credentials": {"server": "VantageMarkets-Live 15", "login": "123456"},
    }).status_code == 403
    assert client.put("/api/v1/brokers/connections/fake", headers=h, json={"display_name": "X"}).status_code == 403
    assert client.post("/api/v1/brokers/connections/fake/bridge-key", headers=h).status_code == 403
    assert client.post("/api/v1/brokers/connections/fake/test", headers=h).status_code == 403
    assert client.post("/api/v1/brokers/connections/fake/sync", headers=h).status_code == 403
    assert client.post("/api/v1/brokers/connections/fake/refresh-token", headers=h).status_code == 403


def test_item10_full_v2_to_v3_1_reconciliation_zero_drift_preserves_notes():
    """End-to-end reconciliation: legacy v2.0 trade with user notes + v3.1 canonical deals
    (deposit, withdrawal, closed trade, open position w/ costs) -> $0.00 drift, 0 duplicates."""
    h, aid, _ = _register_and_account("p13.recon@example.com", init_bal=500.0)
    cid, bkey = _create_mt5_conn(h, aid, login="71000010", server="VantageMarkets-Live 15")

    # 1. Legacy v2.0 trade
    r_v2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "2.0.0",
        "account_metrics": {"login": "71000010", "server": "VantageMarkets-Live 15", "balance": 550.0},
        "trades": [{
            "external_id": "mt5-deal-9002",
            "symbol": "EURUSD", "asset_class": "forex", "direction": "long", "status": "closed",
            "entry_time": "2026-10-10T09:00:00Z", "exit_time": "2026-10-10T10:00:00Z",
            "entry_price": "1.1000", "exit_price": "1.1050", "quantity": "1.0",
            "commissions": "0", "fees": "0", "swap_charges": "0", "gross_pnl": "50.0", "net_pnl": "50.0",
            "notes": "MT5 position #POS900 (deals: 9001,9002)",
        }],
    })
    assert r_v2.status_code == 200
    tid = client.get("/api/v1/trades", headers=h).json()["items"][0]["id"]
    client.patch(f"/api/v1/trades/{tid}", headers=h, json={"notes": "Important journal lesson!"})

    # 2. v3.1 full canonical deal replay: deposit 500 - withdrawal 100 + closed (+50 - 5 comm) + open (-3 comm) = 442.00
    r_v3 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "71000010", "server": "VantageMarkets-Live 15", "balance": 442.0, "equity": 442.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "9000", "deal_type": 2, "entry_type": 0, "executed_at": "2026-10-01T00:00:00Z", "profit": "500.0"},
            {"broker_deal_id": "9001", "position_id": "POS900", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-10-10T09:00:00Z", "price": "1.1000", "volume": "1.0", "commission": "-2.5"},
            {"broker_deal_id": "9002", "position_id": "POS900", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": "2026-10-10T10:00:00Z", "price": "1.1050", "volume": "1.0", "commission": "-2.5", "profit": "50.0"},
            {"broker_deal_id": "9003", "deal_type": 2, "entry_type": 0, "executed_at": "2026-10-12T00:00:00Z", "profit": "-100.0"},
            {"broker_deal_id": "9004", "position_id": "POS901", "symbol": "GBPUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-10-15T09:00:00Z", "price": "1.2600", "volume": "0.5", "commission": "-3.0"},
        ],
    })
    assert r_v3.status_code == 200 and r_v3.json()["ok"] is True
    assert r_v3.json()["trades_created"] == 1  # only POS901 created; POS900 upgraded in place!
    assert r_v3.json()["trades_updated"] == 1

    # Preserved journal note on upgraded trade
    assert client.get(f"/api/v1/trades/{tid}", headers=h).json()["notes"] == "Important journal lesson!"
    assert len(client.get("/api/v1/trades", headers=h).json()["items"]) == 2

    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert rec["initial_balance_double_count_prevented"] is True
    assert abs(rec["open_position_costs"] - 3.0) < 0.01
    assert abs(rec["ledger_expected_balance"] - 442.0) < 0.01
    assert abs(rec["recorded_account_balance"] - 442.0) < 0.01
    assert rec["is_reconciled"] is True
    assert rec["reconciliation_status"] == "verified"
    assert abs(rec["balance_drift"]) < 0.01
    assert abs(rec["pnl_drift"]) < 0.01


def test_safety_check2_initial_and_subsequent_deposits_accounting():
    """Verify both full history (initial + subsequent deposits) and subsequent-only deposits."""
    # Case A: Opening deposit (500) + trade + subsequent deposit (200) -> 700 (no double-count)
    h1, aid1, _ = _register_and_account("p13.dep.full@example.com", init_bal=500.0)
    cid1, bkey1 = _create_mt5_conn(h1, aid1, login="72000001")
    r1 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey1}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "72000001", "server": "VantageMarkets-Live 15", "balance": 700.0, "equity": 700.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "100", "deal_type": 2, "entry_type": 0, "executed_at": "2026-09-07T11:12:00Z", "profit": "500.0"},
            {"broker_deal_id": "101", "position_id": "P1", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-09-07T11:13:00Z", "price": "1.1000", "volume": "0.1"},
            {"broker_deal_id": "102", "position_id": "P1", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": "2026-09-07T11:14:00Z", "price": "1.1000", "volume": "0.1", "profit": "0.0"},
            {"broker_deal_id": "103", "deal_type": 2, "entry_type": 0, "executed_at": "2026-09-10T10:00:00Z", "profit": "200.0"},
        ],
    })
    assert r1.status_code == 200 and r1.json()["ok"] is True
    rec1 = client.get(f"/api/v1/brokers/connections/{cid1}/reconcile", headers=h1).json()
    assert rec1["effective_initial_balance"] == 0.0
    assert rec1["initial_balance_double_count_prevented"] is True
    assert abs(rec1["recorded_account_balance"] - 700.0) < 0.01
    assert rec1["is_reconciled"] is True

    # Case B: Opening capital (500) configured manually, trade precedes ONLY subsequent deposit (200) -> 700
    h2, aid2, _ = _register_and_account("p13.dep.sub@example.com", init_bal=500.0)
    cid2, bkey2 = _create_mt5_conn(h2, aid2, login="72000002")
    r2 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey2}, json={
        "source": "mt5_python_agent",
        "agent_version": "3.1.0",
        "account_metrics": {"login": "72000002", "server": "VantageMarkets-Live 15", "balance": 700.0, "equity": 700.0, "currency": "USD"},
        "deals": [
            {"broker_deal_id": "201", "position_id": "P2", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-09-07T11:13:00Z", "price": "1.1000", "volume": "0.1"},
            {"broker_deal_id": "202", "position_id": "P2", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": "2026-09-07T11:14:00Z", "price": "1.1000", "volume": "0.1", "profit": "0.0"},
            {"broker_deal_id": "203", "deal_type": 2, "entry_type": 0, "executed_at": "2026-09-10T10:00:00Z", "profit": "200.0"},
        ],
    })
    assert r2.status_code == 200 and r2.json()["ok"] is True
    rec2 = client.get(f"/api/v1/brokers/connections/{cid2}/reconcile", headers=h2).json()
    assert rec2["effective_initial_balance"] == 500.0
    assert rec2["initial_balance_double_count_prevented"] is False
    assert abs(rec2["recorded_account_balance"] - 700.0) < 0.01
    assert rec2["is_reconciled"] is True


def test_safety_check4_interrupted_sync_resumes_without_missing_deals():
    """Simulate batch 1 committing deals, batch 2 failing while a new deal arrives, then resuming from committed cursor."""
    h, aid, _ = _register_and_account("p13.resume@example.com", init_bal=0.0)
    cid, bkey = _create_mt5_conn(h, aid, login="72000004")

    # Batch 1 commits deposit (1) + opening trade (2)
    b1 = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.1.0",
        "sync_run_id": "run-int", "batch_index": 1, "batch_total": 2, "is_final_batch": False,
        "account_metrics": {"login": "72000004", "server": "VantageMarkets-Live 15", "balance": 1000.0},
        "deals": [
            {"broker_deal_id": "1", "deal_type": 2, "entry_type": 0, "executed_at": "2026-12-01T10:00:00Z", "profit": "1000.0"},
            {"broker_deal_id": "2", "position_id": "PR1", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-12-01T10:05:00Z", "price": "1.1000", "volume": "0.1"},
        ],
    })
    assert b1.status_code == 200 and b1.json()["ok"] is True
    assert b1.json()["last_committed_deal_id"] == "2"

    # Batch 2 fails mid-sync -> cursor stays at deal 2, last_sync_at NOT updated
    bf = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.1.0",
        "sync_run_id": "run-int", "batch_index": 2, "batch_total": 2, "is_final_batch": True,
        "had_batch_failures": True,
        "account_metrics": {"login": "72000004", "server": "VantageMarkets-Live 15", "balance": 1000.0},
        "deals": [],
    })
    assert bf.status_code == 200 and bf.json()["ok"] is False
    assert client.get(f"/api/v1/brokers/connections/{cid}/realtime", headers=h).json()["last_sync_at"] is None

    # Resume queries heartbeat cursor (deal 2 @ 10:05:00Z), re-sends overlap deal 2 + missed deal 3 + newly arrived deal 4
    hb = client.post("/api/v1/brokers/heartbeat", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.1.0",
        "account_metrics": {"login": "72000004", "server": "VantageMarkets-Live 15", "balance": 1045.0},
    }).json()
    assert hb["last_committed_deal_id"] == "2"
    assert hb["last_committed_deal_at"].startswith("2026-12-01T10:05:00")

    b_res = client.post("/api/v1/brokers/ingest", headers={"X-Bridge-Key": bkey}, json={
        "source": "mt5_python_agent", "agent_version": "3.1.0",
        "sync_run_id": "run-resume", "batch_index": 1, "batch_total": 1, "is_final_batch": True,
        "account_metrics": {"login": "72000004", "server": "VantageMarkets-Live 15", "balance": 1045.0},
        "deals": [
            {"broker_deal_id": "2", "position_id": "PR1", "symbol": "EURUSD", "deal_type": 0, "entry_type": 0, "executed_at": "2026-12-01T10:05:00Z", "price": "1.1000", "volume": "0.1"},
            {"broker_deal_id": "3", "position_id": "PR1", "symbol": "EURUSD", "deal_type": 1, "entry_type": 1, "executed_at": "2026-12-01T10:10:00Z", "price": "1.1050", "volume": "0.1", "profit": "50.0"},
            {"broker_deal_id": "4", "deal_type": 2, "entry_type": 0, "executed_at": "2026-12-01T10:11:00Z", "profit": "-5.0"},
        ],
    })
    assert b_res.status_code == 200 and b_res.json()["ok"] is True
    assert b_res.json()["deals_skipped"] == 1
    assert b_res.json()["deals_inserted"] == 2
    assert b_res.json()["last_committed_deal_id"] == "4"
    rec = client.get(f"/api/v1/brokers/connections/{cid}/reconcile", headers=h).json()
    assert rec["broker_deals_count"] == 4
    assert rec["is_reconciled"] is True
    assert abs(rec["balance_drift"]) < 0.01
