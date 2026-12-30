"""Trade Target & Progress Planner — Comprehensive Regression Test Suite.

Covers all 13 requirements:
1. Presets (100, 200, 300, 400, 500, 1000, 2000, 5000) & custom target counts
2. Monthly, quarterly, yearly & custom date ranges
3. Metrics: total, completed, remaining, today, week, month, %, remaining trading days, pace, ETA
4. Future calendar planner (planned vs actual per day)
5. Automatic recalculation when new real trades are added / synced (e.g. from MT5)
6. Milestones, cumulative progress series & daily breakdown
7. Filters: account, symbol, strategy, date range
8. Anti-duplication: multiple executions / scale-ins / partial closes count as 1 trade
9. Strict separation: live vs demo (incl. synthetic demo) vs backtesting (SimulatedTrade)
10. Dashboard widget summary & customizable layout auto-merge
11. User timezone, custom trading days & market holidays
12. Lifecycle: pause, resume, edit, archive, reset, delete WITHOUT deleting historical trades
13. Tracking-only disclaimer & strict cross-user isolation (404)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models.entities import BacktestingSession, SimulatedTrade, Trade, TradeExecution, User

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


def _register(email: str) -> tuple[dict, str]:
    r = client.post("/api/v1/auth/register", json={"email": email, "password": "StrongPass123!", "full_name": "TT User"})
    assert r.status_code in (200, 201), r.text
    tok = r.json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    uid = client.get("/api/v1/auth/me", headers=h).json()["id"]
    return h, uid


def _acct(h: dict, name: str, acct_type: str = "live") -> str:
    r = client.post("/api/v1/accounts", headers=h, json={"name": name, "account_type": acct_type, "currency": "USD", "initial_balance": 10000})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_presets_and_disclaimer():
    h, _ = _register("tt_presets@example.com")
    r = client.get("/api/v1/targets/presets", headers=h)
    assert r.status_code == 200
    assert r.json()["presets"] == [100, 200, 300, 400, 500, 1000, 2000, 5000]
    assert "never a mandatory" in r.json()["disclaimer"].lower()


def test_anti_duplication_and_scope_separation():
    h, uid = _register("tt_scopes@example.com")
    live_acct = _acct(h, "Live Real", "live")
    demo_acct = _acct(h, "Paper Demo", "demo")
    today = date.today()
    s_d = (today - timedelta(days=5)).isoformat()
    e_d = (today + timedelta(days=20)).isoformat()

    # Create 1 LIVE trade with 4 execution fills (scale-in + partial close) -> MUST count as 1!
    t_live = client.post(
        "/api/v1/trades",
        headers=h,
        json={
            "account_id": live_acct,
            "symbol": "XAUUSD",
            "asset_class": "cfd",
            "direction": "long",
            "entry_time": f"{today.isoformat()}T09:00:00Z",
            "exit_time": f"{today.isoformat()}T11:00:00Z",
            "entry_price": 2600,
            "exit_price": 2610,
            "quantity": 2,
        },
    ).json()

    db = _Session()
    # Add 2 extra execution legs (scale-in + partial exit) + 1 synthetic demo trade + 1 backtest trade
    db.add_all([
        TradeExecution(
            user_id=uid, trade_id=t_live["id"], side="buy", execution_role="entry",
            executed_at=datetime.now(timezone.utc), price=Decimal("2601"), quantity=Decimal("1"),
        ),
        TradeExecution(
            user_id=uid, trade_id=t_live["id"], side="sell", execution_role="exit",
            executed_at=datetime.now(timezone.utc), price=Decimal("2608"), quantity=Decimal("1"),
        ),
        Trade(
            id=str(uuid.uuid4()), user_id=uid, account_id=live_acct, symbol="EURUSD",
            direction="long", status="closed", is_synthetic_demo=True,
            entry_time=datetime.now(timezone.utc), exit_time=datetime.now(timezone.utc),
            entry_price=Decimal("1.1"), exit_price=Decimal("1.11"), quantity=Decimal("1"),
            gross_pnl=Decimal("10"), net_pnl=Decimal("10"),
        ),
    ])
    bs = BacktestingSession(
        id=str(uuid.uuid4()), user_id=uid, name="BT Run", symbol="BTCUSDT",
        timeframe="1h", initial_balance=Decimal("10000"), current_balance=Decimal("10000"),
    )
    db.add(bs)
    db.flush()
    db.add(SimulatedTrade(
        id=str(uuid.uuid4()), user_id=uid, session_id=bs.id, symbol="BTCUSDT", direction="long",
        entry_time=datetime.now(timezone.utc), exit_time=datetime.now(timezone.utc),
        entry_price=Decimal("90000"), exit_price=Decimal("91000"), quantity=Decimal("0.1"),
        gross_pnl=Decimal("100"), net_pnl=Decimal("99"),
    ))
    db.commit()
    db.close()

    # Demo account trade
    client.post(
        "/api/v1/trades",
        headers=h,
        json={
            "account_id": demo_acct, "symbol": "AAPL", "direction": "long",
            "entry_time": f"{today.isoformat()}T14:00:00Z", "exit_time": f"{today.isoformat()}T15:00:00Z",
            "entry_price": 200, "exit_price": 205, "quantity": 1,
        },
    )

    tgt_live = client.post("/api/v1/targets", headers=h, json={
        "title": "Live 100", "target_count": 100, "period_type": "custom",
        "start_date": s_d, "end_date": e_d, "data_scope": "live",
    }).json()
    tgt_demo = client.post("/api/v1/targets", headers=h, json={
        "title": "Demo 100", "target_count": 100, "period_type": "custom",
        "start_date": s_d, "end_date": e_d, "data_scope": "demo",
    }).json()
    tgt_bt = client.post("/api/v1/targets", headers=h, json={
        "title": "BT 100", "target_count": 100, "period_type": "custom",
        "start_date": s_d, "end_date": e_d, "data_scope": "backtest",
    }).json()

    # Strictly 1 live (NOT 4 executions, NOT synthetic, NOT demo, NOT backtest!)
    assert tgt_live["completed_trades"] == 1
    assert tgt_live["remaining_trades"] == 99
    # Demo includes both demo account trade + synthetic demo trade = 2
    assert tgt_demo["completed_trades"] == 2
    # Backtest sees only SimulatedTrade = 1
    assert tgt_bt["completed_trades"] == 1

    # Simulate MT5 sync inserting a new live trade -> automatic recalculation!
    client.post(
        "/api/v1/trades",
        headers=h,
        json={
            "account_id": live_acct, "symbol": "GBPUSD", "direction": "short",
            "entry_time": f"{today.isoformat()}T12:00:00Z", "exit_time": f"{today.isoformat()}T12:30:00Z",
            "entry_price": 1.25, "exit_price": 1.24, "quantity": 1,
        },
    )
    refreshed = client.get(f"/api/v1/targets/{tgt_live['id']}", headers=h).json()
    assert refreshed["completed_trades"] == 2
    assert refreshed["remaining_trades"] == 98
    assert refreshed["today_trades"] == 2


def test_holidays_trading_days_planner_lifecycle_and_isolation():
    h_a, _ = _register("tt_owner@example.com")
    h_b, _ = _register("tt_other@example.com")
    acct = _acct(h_a, "Live A", "live")
    strat = client.post("/api/v1/strategies", headers=h_a, json={"name": "ORB"}).json()

    # Custom target with explicit holiday & Mon-Fri trading days
    t = client.post("/api/v1/targets", headers=h_a, json={
        "title": "Q1 Custom 77",
        "target_count": 77,
        "period_type": "quarterly",
        "start_date": "2026-12-28",
        "end_date": "2027-01-08",  # 2 weeks = 10 weekdays
        "data_scope": "live",
        "account_id": acct,
        "strategy_id": strat["id"],
        "symbol": "XAUUSD",
        "trading_days_json": [0, 1, 2, 3, 4],
        "holidays_json": ["2027-01-01"],  # 1 weekday holiday -> 9 trading days!
    }).json()
    assert t["total_trading_days"] == 9
    assert len(t["milestones"]) == 4
    assert t["milestones"][-1]["trade_threshold"] == 77

    # Future calendar planner update
    planned = client.put(
        f"/api/v1/targets/{t['id']}/plan",
        headers=h_a,
        json={"entries": {"2027-01-04": 5, "2027-01-05": 3}},
    ).json()
    assert planned["daily_plan"]["2027-01-04"] == 5
    day_04 = next(d for d in planned["calendar_days"] if d["date"] == "2027-01-04")
    assert day_04["planned"] == 5

    # Log 1 matching trade
    client.post("/api/v1/trades", headers=h_a, json={
        "account_id": acct, "strategy_id": strat["id"], "symbol": "XAUUSD",
        "direction": "long", "entry_time": "2026-12-29T10:00:00Z", "exit_time": "2026-12-29T11:00:00Z",
        "entry_price": 2600, "exit_price": 2610, "quantity": 1,
    })
    assert client.get(f"/api/v1/targets/{t['id']}", headers=h_a).json()["completed_trades"] == 1

    # Pause -> Resume -> Reset (MUST keep trade intact!) -> Archive
    assert client.post(f"/api/v1/targets/{t['id']}/action", headers=h_a, json={"action": "pause"}).json()["status"] == "paused"
    assert client.post(f"/api/v1/targets/{t['id']}/action", headers=h_a, json={"action": "resume"}).json()["status"] == "active"
    reset_res = client.post(f"/api/v1/targets/{t['id']}/action", headers=h_a, json={"action": "reset"}).json()
    assert reset_res["completed_trades"] == 0 and reset_res["reset_at"] is not None
    # Verify historical trade was NOT deleted
    assert len(client.get("/api/v1/trades", headers=h_a).json()["items"]) == 1
    assert client.post(f"/api/v1/targets/{t['id']}/action", headers=h_a, json={"action": "archive"}).json()["status"] == "archived"

    # Dashboard layout includes trade_targets widget by default
    lay = client.get("/api/v1/dashboard/layout", headers=h_a).json()
    assert any(w["id"] == "trade_targets" for w in lay["widgets"])
    # Widget summary endpoint works
    assert client.get("/api/v1/targets/widget/summary", headers=h_a).status_code == 200

    # Cross-user isolation (404)
    assert client.get(f"/api/v1/targets/{t['id']}", headers=h_b).status_code == 404
    assert client.patch(f"/api/v1/targets/{t['id']}", headers=h_b, json={"title": "Pwn"}).status_code == 404
    assert client.put(f"/api/v1/targets/{t['id']}/plan", headers=h_b, json={"entries": {"2027-01-04": 99}}).status_code == 404
    assert client.post(f"/api/v1/targets/{t['id']}/action", headers=h_b, json={"action": "archive"}).status_code == 404
    assert client.delete(f"/api/v1/targets/{t['id']}", headers=h_b).status_code == 404
    # Deleting target does NOT delete historical trade!
    assert client.delete(f"/api/v1/targets/{t['id']}", headers=h_a).status_code == 200
    assert len(client.get("/api/v1/trades", headers=h_a).json()["items"]) == 1


def test_2027_yearly_500_future_exclusion_reset_and_statuses():
    h, uid = _register("tt_audit@example.com")
    live_acct = _acct(h, "Audit Live", "live")
    strat = client.post("/api/v1/strategies", headers=h, json={"name": "Scalp"}).json()
    now_u = datetime.now(timezone.utc)
    past_t = now_u - timedelta(minutes=10)
    future_t = now_u + timedelta(hours=4)

    # 1. Create 500-trade yearly target for 2027 with 2 holidays
    t2027 = client.post("/api/v1/targets", headers=h, json={
        "title": "2027 Yearly 500",
        "target_count": 500,
        "period_type": "yearly",
        "start_date": "2027-01-01",
        "end_date": "2027-12-31",
        "data_scope": "live",
        "trading_days_json": [0, 1, 2, 3, 4],
        "holidays_json": ["2027-01-01", "2027-12-25"],  # 2027-12-25 is Sat; 2027-01-01 is Fri
    }).json()
    assert t2027["target_count"] == 500
    assert t2027["total_trading_days"] == 260  # 261 weekdays in 2027 minus Fri Jan 1
    assert t2027["remaining_trading_days"] == 260
    assert t2027["required_pace_per_day"] == pytest.approx(500 / 260, abs=0.02)
    assert len(t2027["calendar_days"]) == 365
    assert t2027["status"] == "active"

    # Insert 1 past-closed trade + 1 future-dated trade + 1 2027 future-dated trade directly in DB
    db = _Session()
    db.add_all([
        Trade(
            id=str(uuid.uuid4()), user_id=uid, account_id=live_acct, strategy_id=strat["id"],
            external_id="mt5-audit-pos-1", symbol="EURUSD", direction="long", status="closed",
            entry_time=past_t - timedelta(minutes=5), exit_time=past_t,
            entry_price=Decimal("1.10"), exit_price=Decimal("1.11"), quantity=Decimal("1"),
            gross_pnl=Decimal("10"), net_pnl=Decimal("9"),
        ),
        Trade(
            id=str(uuid.uuid4()), user_id=uid, account_id=live_acct, strategy_id=strat["id"],
            external_id="mt5-audit-pos-2", symbol="EURUSD", direction="long", status="closed",
            entry_time=now_u, exit_time=future_t,  # future-dated today -> MUST BE EXCLUDED!
            entry_price=Decimal("1.10"), exit_price=Decimal("1.12"), quantity=Decimal("1"),
            gross_pnl=Decimal("20"), net_pnl=Decimal("19"),
        ),
        Trade(
            id=str(uuid.uuid4()), user_id=uid, account_id=live_acct, strategy_id=strat["id"],
            symbol="XAUUSD", direction="long", status="closed",
            entry_time=datetime(2027, 1, 5, 10, 0, tzinfo=timezone.utc),
            exit_time=datetime(2027, 1, 5, 11, 0, tzinfo=timezone.utc),
            entry_price=Decimal("2600"), exit_price=Decimal("2610"), quantity=Decimal("1"),
            gross_pnl=Decimal("100"), net_pnl=Decimal("98"),
        ),
    ])
    db.commit()
    db.close()

    # Future-dated 2027 trade MUST NOT count as completed
    t2027_chk = client.get(f"/api/v1/targets/{t2027['id']}", headers=h).json()
    assert t2027_chk["completed_trades"] == 0
    assert t2027_chk["remaining_trades"] == 500

    # Active current-month target: only the 1 past-closed trade counts (NOT the future-dated one!)
    today = date.today()
    s_cur = (today - timedelta(days=5)).isoformat()
    e_cur = (today + timedelta(days=5)).isoformat()
    t_exact = client.post("/api/v1/targets", headers=h, json={
        "title": "Completed 1", "target_count": 1, "period_type": "custom",
        "start_date": s_cur, "end_date": e_cur, "data_scope": "live",
    }).json()
    assert t_exact["completed_trades"] == 1
    assert t_exact["status"] == "completed"
    assert t_exact["raw_progress_pct"] == 100.0

    # Add a 2nd past-closed trade -> t_exact becomes EXCEEDED (2/1 = 200%, exceeded_by = 1)!
    db = _Session()
    db.add(Trade(
        id=str(uuid.uuid4()), user_id=uid, account_id=live_acct, strategy_id=strat["id"],
        external_id="mt5-audit-pos-3", symbol="GBPUSD", direction="short", status="closed",
        entry_time=past_t - timedelta(minutes=8), exit_time=past_t - timedelta(minutes=2),
        entry_price=Decimal("1.25"), exit_price=Decimal("1.24"), quantity=Decimal("1"),
        gross_pnl=Decimal("10"), net_pnl=Decimal("9"),
    ))
    db.commit()
    db.close()

    t_exc = client.get(f"/api/v1/targets/{t_exact['id']}", headers=h).json()
    assert t_exc["status"] == "exceeded"
    assert t_exc["is_exceeded"] is True
    assert t_exc["exceeded_by"] == 1
    assert t_exc["raw_progress_pct"] == 200.0
    assert t_exc["progress_pct"] == 100.0

    # Expired target (ended in the past with 0 trades)
    t_exp = client.post("/api/v1/targets", headers=h, json={
        "title": "Past Expired", "target_count": 10, "period_type": "custom",
        "start_date": "2026-01-01", "end_date": "2026-01-31", "data_scope": "live",
    }).json()
    assert t_exp["status"] == "expired"

    # Status query filters work for virtual statuses exceeded & expired!
    assert len(client.get("/api/v1/targets?status=exceeded", headers=h).json()["targets"]) == 1
    assert len(client.get("/api/v1/targets?status=expired", headers=h).json()["targets"]) == 1

    # Reset MUST immediately yield completed_trades == 0 (even with future-dated trades present!)
    t_rst = client.post(f"/api/v1/targets/{t_exact['id']}/action", headers=h, json={"action": "reset"}).json()
    assert t_rst["completed_trades"] == 0
    assert t_rst["status"] == "active"
    # All 4 trades remain safely in DB
    assert client.get("/api/v1/trades", headers=h).json()["total"] == 4
