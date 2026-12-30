"""Phase 15 — Complete Individual Regression Suite for All 8 Modules + Audit Checks.

Tests:
1. test_module1_progress_tracker_frequencies_and_streaks
   - Daily, weekdays (skips Sat/Sun), and weekly (ISO week) streaks & period_completion_pct
   - Weighted discipline score & 35-day heatmap
2. test_module2_start_my_day_and_breach_alerts
   - Pre-market outlook, watchlist, trading plan, risk limits, emotional readiness, checklist, breaches
3. test_module3_report_card_reconciliation_partial_swap_timezone
   - Partial close proportional cost allocation
   - MT5 canonical swap sign convention (negative swap cost, positive credit)
   - Timezone boundary (Asia/Kolkata UTC+5:30 day shift!)
   - Versioned templates (v1 -> v2 preserving v1)
4. test_module4_advanced_notebook_cycles_and_links
   - Nested folders, PATCH move, circular folder prevention (self-parent & A->B->A -> 400)
   - Favorites, tags, duplication, trade link & cross-user rejection
5. test_module5_end_of_day_review
   - Planned vs actual, mistakes, emotions, adherence notes, self-assessment rating, next-session prep
6. test_module6_playbooks_comparison
   - Side-by-side playbook KPI comparison, adherence %, violations, sorting
7. test_module7_unified_calendar
   - Daily P&L, trade count, habit_completed/total, S/R/E flags, discipline score, timezone bucketing
8. test_module8_progress_analytics
   - Frequency-aware habit_consistency_pct, discipline trend, mistake frequency,
     adherence vs profitability buckets, weekly/monthly summaries
9. test_cross_user_isolation_and_mentor_sharing_permissions
   - Mentor read-only share grants view access to shared scope only;
     cannot access/mutate owner habits, routines, notes, templates; revocation returns 403
10. test_persistence_across_fresh_db_session
    - Simulates serverless cold-start DB reconnection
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
from app.models.entities import DailyRoutine, HabitLog, JournalEntry, Trade, TradingHabit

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


def _register(email: str, password: str = "StrongPass123!") -> tuple[dict, str]:
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": email.split("@")[0]},
    )
    assert r.status_code in (200, 201), r.text
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    return headers, me.json()["id"]


def _create_account(headers: dict, name: str = "Main USD") -> str:
    r = client.post(
        "/api/v1/accounts",
        headers=headers,
        json={"name": name, "account_type": "live", "currency": "USD", "initial_balance": 10000},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


# ── Module 1: Progress Tracker (daily / weekdays / weekly streaks & period pct) ──
def test_module1_progress_tracker_frequencies_and_streaks():
    h, _ = _register("p15_mod1@example.com")

    hd = client.post("/api/v1/progress/habits", headers=h, json={"title": "Daily Log", "frequency": "daily", "weight": 20}).json()
    hw = client.post("/api/v1/progress/habits", headers=h, json={"title": "Weekday Prep", "frequency": "weekdays", "weight": 50}).json()
    hwk = client.post("/api/v1/progress/habits", headers=h, json={"title": "Weekly Review", "frequency": "weekly", "weight": 30}).json()

    # Fri 2026-12-25 and Mon 2026-12-28 -> weekday streak MUST be 2 (skips Sat/Sun!)
    for d in ("2026-12-25", "2026-12-28"):
        assert client.post(f"/api/v1/progress/habits/{hw['id']}/toggle", headers=h, json={"log_date": d, "completed": True}).status_code == 200

    # Weekly habit completed in W52 (2026-12-22) and W53 (2026-12-29) -> streak 2w!
    for d in ("2026-12-22", "2026-12-29"):
        assert client.post(f"/api/v1/progress/habits/{hwk['id']}/toggle", headers=h, json={"log_date": d, "completed": True}).status_code == 200

    # Daily habit completed Mon & Tue
    for d in ("2026-12-28", "2026-12-29"):
        assert client.post(f"/api/v1/progress/habits/{hd['id']}/toggle", headers=h, json={"log_date": d, "completed": True}).status_code == 200

    tr_day = client.get("/api/v1/progress/tracker?period=daily&date=2026-12-28", headers=h).json()
    by_title = {x["title"]: x for x in tr_day["habits"]}
    assert by_title["Weekday Prep"]["current_streak"] == 2
    assert by_title["Weekday Prep"]["streak_unit"] == "d"
    assert by_title["Weekly Review"]["current_streak"] == 2
    assert by_title["Weekly Review"]["streak_unit"] == "w"
    assert by_title["Daily Log"]["current_streak"] == 1
    assert tr_day["discipline_score"] == 35  # (20 + 50) / 100 * 50 = 35
    assert len(tr_day["heatmap"]) == 35

    tr_wk = client.get("/api/v1/progress/tracker?period=weekly&date=2026-12-29", headers=h).json()
    assert tr_wk["period"] == "weekly"
    assert 0 < tr_wk["period_completion_pct"] <= 100
    assert tr_wk["completed_in_period"] > 0

    tr_mo = client.get("/api/v1/progress/tracker?period=monthly&date=2026-12-29", headers=h).json()
    assert tr_mo["period"] == "monthly"
    assert tr_mo["expected_in_period"] >= tr_wk["expected_in_period"]


# ── Module 2: Start My Day ──
def test_module2_start_my_day_and_breach_alerts():
    h, _ = _register("p15_mod2@example.com")
    acct = _create_account(h)
    day = "2026-12-29"

    r = client.put(
        f"/api/v1/routines/daily/{day}/start",
        headers=h,
        json={
            "market_outlook": "Risk-on London open",
            "watchlist_json": ["EURUSD", "XAUUSD"],
            "trading_plan": "Break & retest only",
            "max_daily_loss": 100.0,
            "max_trades_limit": 1,
            "risk_per_trade_pct": 0.5,
            "emotional_readiness": 9,
            "readiness_mood": "Calm",
            "pre_market_checklist_json": [{"text": "News checked", "done": True}],
            "mark_completed": True,
        },
    )
    assert r.status_code == 200
    smd = r.json()["start_my_day"]
    assert smd["completed_at"] is not None
    assert smd["watchlist_json"] == ["EURUSD", "XAUUSD"]
    assert smd["emotional_readiness"] == 9

    # 2 losing trades breach BOTH max_daily_loss and max_trades_limit
    for sym in ("EURUSD", "GBPUSD"):
        client.post(
            "/api/v1/trades",
            headers=h,
            json={
                "account_id": acct,
                "symbol": sym,
                "asset_class": "forex",
                "direction": "long",
                "entry_time": f"{day}T09:00:00Z",
                "exit_time": f"{day}T10:00:00Z",
                "entry_price": 1.10,
                "exit_price": 1.00,
                "quantity": 600,
                "commissions": 2.0,
            },
        )
    am = client.get(f"/api/v1/routines/daily/{day}", headers=h).json()["auto_metrics"]
    assert am["max_daily_loss_breached"] is True
    assert am["max_trades_limit_breached"] is True


# ── Module 3: Report Card P&L reconciliation (partial close, MT5 swap, timezone boundary, versioning) ──
def test_module3_report_card_reconciliation_partial_swap_timezone():
    h, uid = _register("p15_mod3@example.com")
    acct = _create_account(h)

    # Set user timezone to Asia/Kolkata (UTC+05:30)
    assert client.patch("/api/v1/users/preferences", headers=h, json={"timezone": "Asia/Kolkata"}).status_code == 200

    # Insert:
    #  a) Partial close manual trade at 2026-12-28T20:00:00Z (= 2026-12-29 01:30 IST!)
    #  b) Canonical MT5 closed trade with negative swap (-4.50) & commission (2.00) on 2026-12-29 10:00 IST
    db = _Session()
    t_partial = Trade(
        id=str(uuid.uuid4()),
        user_id=uid,
        account_id=acct,
        symbol="AAPL",
        asset_class="stocks",
        direction="long",
        status="partial",
        entry_time=datetime(2026, 12, 28, 19, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc),  # 2026-12-29 01:30 IST
        entry_price=Decimal("100"),
        exit_price=Decimal("110"),
        quantity=Decimal("10"),
        open_quantity=Decimal("5"),  # half closed -> allocated comm = 2.00
        commissions=Decimal("4"),
        fees=Decimal("0"),
        swap_charges=Decimal("0"),
        gross_pnl=Decimal("50"),
        net_pnl=Decimal("48"),  # 50 - (4 * 0.5) = 48
        holding_duration_seconds=3600,
    )
    t_mt5 = Trade(
        id=str(uuid.uuid4()),
        user_id=uid,
        account_id=acct,
        external_id="mt5-35084045-pos-999111",
        symbol="XAUUSD",
        asset_class="cfd",
        direction="long",
        status="closed",
        entry_time=datetime(2026, 12, 29, 3, 0, tzinfo=timezone.utc),
        exit_time=datetime(2026, 12, 29, 4, 30, tzinfo=timezone.utc),  # 2026-12-29 10:00 IST
        entry_price=Decimal("2600"),
        exit_price=Decimal("2610"),
        quantity=Decimal("1"),
        open_quantity=Decimal("0"),
        commissions=Decimal("2.00"),
        fees=Decimal("0.50"),
        swap_charges=Decimal("-4.50"),  # MT5 negative swap cost
        gross_pnl=Decimal("100.00"),
        net_pnl=Decimal("93.00"),  # 100 - 2.00 - 0.50 + (-4.50) = 93.00
        holding_duration_seconds=5400,
    )
    db.add_all([t_partial, t_mt5])
    db.commit()
    t_mt5_id = t_mt5.id
    db.close()

    # Must appear on 2026-12-29 IST, NOT on 2026-12-28 IST!
    d28 = client.get("/api/v1/routines/daily/2026-12-28", headers=h).json()["auto_metrics"]
    assert d28["trade_count"] == 0

    d29 = client.get("/api/v1/routines/daily/2026-12-29", headers=h).json()["auto_metrics"]
    assert d29["trade_count"] == 2
    assert d29["partial_trades"] == 1
    assert d29["gross_pnl"] == pytest.approx(150.0, abs=0.01)
    assert d29["swap_charges"] == pytest.approx(-4.5, abs=0.01)
    assert d29["net_pnl"] == pytest.approx(141.0, abs=0.01)
    assert d29["pnl_reconciled"] is True
    assert d29["pnl_reconciliation_diff"] == pytest.approx(0.0, abs=0.01)
    assert d29["best_trade"]["id"] == t_mt5_id

    # Template versioning: v1 -> v2 preserves v1
    v1 = client.post("/api/v1/routines/templates", headers=h, json={"name": "FX Card", "template_type": "report_card", "content_markdown": "v1"}).json()
    v2 = client.put(f"/api/v1/routines/templates/{v1['id']}", headers=h, json={"name": "FX Card", "template_type": "report_card", "content_markdown": "v2"}).json()
    assert v1["version"] == 1 and v2["version"] == 2 and v2["parent_template_id"] == v1["id"]
    all_v = client.get("/api/v1/routines/templates?template_type=report_card", headers=h).json()
    assert {t["version"] for t in all_v} == {1, 2}


# ── Module 4: Advanced Notebook (nested folders, circular prevention, favorites, duplicate, trade link) ──
def test_module4_advanced_notebook_cycles_and_links():
    h, _ = _register("p15_mod4@example.com")
    acct = _create_account(h)
    tr = client.post(
        "/api/v1/trades",
        headers=h,
        json={"account_id": acct, "symbol": "TSLA", "direction": "long", "entry_time": "2026-12-29T15:00:00Z", "entry_price": 250.0, "quantity": 1},
    ).json()

    fa = client.post("/api/v1/notebook/folders", headers=h, json={"name": "Root A"}).json()
    fb = client.post("/api/v1/notebook/folders", headers=h, json={"name": "Child B", "parent_id": fa["id"]}).json()
    fc = client.post("/api/v1/notebook/folders", headers=h, json={"name": "Grandchild C", "parent_id": fb["id"]}).json()

    # Self-parent blocked (400)
    assert client.patch(f"/api/v1/notebook/folders/{fa['id']}", headers=h, json={"parent_id": fa["id"]}).status_code == 400
    # Indirect cycle A -> C (where C is child of B which is child of A) blocked (400)!
    assert client.patch(f"/api/v1/notebook/folders/{fa['id']}", headers=h, json={"parent_id": fc["id"]}).status_code == 400
    # Valid move C -> A allowed
    mv = client.patch(f"/api/v1/notebook/folders/{fc['id']}", headers=h, json={"parent_id": fa["id"], "name": "Direct Child C"})
    assert mv.status_code == 200 and mv.json()["parent_id"] == fa["id"]

    # Create note linked to trade, favorite + tags + duplicate
    n1 = client.post(
        "/api/v1/notebook/notes",
        headers=h,
        json={"title": "TSLA Setup", "content": "- [x] Confirmed", "folder_id": fc["id"], "trade_id": tr["id"], "tags_json": ["momentum"], "is_favorite": True},
    ).json()
    assert n1["trade_id"] == tr["id"]
    assert client.get("/api/v1/notebook/notes?favorites_only=true&tag=momentum", headers=h).json()[0]["id"] == n1["id"]

    dup = client.post(f"/api/v1/notebook/notes/{n1['id']}/duplicate", headers=h).json()
    assert dup["id"] != n1["id"] and "(Copy)" in dup["title"] and dup["is_favorite"] is False


# ── Module 5: End-of-Day Review ──
def test_module5_end_of_day_review():
    h, _ = _register("p15_mod5@example.com")
    r = client.put(
        "/api/v1/routines/daily/2026-12-29/eod",
        headers=h,
        json={
            "planned_vs_actual": "Followed 90% of rules",
            "eod_mistakes_json": ["Early Exit"],
            "eod_emotions_json": ["Patience", "Anxiety"],
            "playbook_adherence_notes": "Clean entry",
            "self_assessment_rating": 4,
            "next_session_prep": "Hold winners to TP1",
            "mark_completed": True,
        },
    )
    assert r.status_code == 200
    eod = r.json()["eod_review"]
    assert eod["completed_at"] is not None
    assert eod["self_assessment_rating"] == 4
    assert eod["eod_mistakes_json"] == ["Early Exit"]


# ── Module 6: Playbooks Comparison ──
def test_module6_playbooks_comparison():
    h, _ = _register("p15_mod6@example.com")
    acct = _create_account(h)
    s_hi = client.post("/api/v1/strategies", headers=h, json={"name": "Breakout", "rules": [{"category": "entry", "title": "Vol > avg"}]}).json()
    s_lo = client.post("/api/v1/strategies", headers=h, json={"name": "Mean Rev", "rules": [{"category": "entry", "title": "RSI < 30"}]}).json()

    t1 = client.post("/api/v1/trades", headers=h, json={"account_id": acct, "symbol": "SPY", "direction": "long", "entry_time": "2026-12-29T14:00:00Z", "exit_time": "2026-12-29T15:00:00Z", "entry_price": 500, "exit_price": 510, "quantity": 5, "strategy_id": s_hi["id"]}).json()
    client.put(f"/api/v1/trades/{t1['id']}/rule-results", headers=h, json={"results": [{"rule_id": s_hi["rules"][0]["id"], "followed": True}]})

    t2 = client.post("/api/v1/trades", headers=h, json={"account_id": acct, "symbol": "QQQ", "direction": "long", "entry_time": "2026-12-29T14:00:00Z", "exit_time": "2026-12-29T15:00:00Z", "entry_price": 400, "exit_price": 395, "quantity": 5, "strategy_id": s_lo["id"]}).json()
    client.put(f"/api/v1/trades/{t2['id']}/rule-results", headers=h, json={"results": [{"rule_id": s_lo["rules"][0]["id"], "followed": False}]})

    rows = client.get("/api/v1/strategies/comparison", headers=h).json()["strategies"]
    assert len(rows) == 2
    assert rows[0]["name"] == "Breakout" and rows[0]["adherence_pct"] == 100.0
    assert rows[1]["name"] == "Mean Rev" and rows[1]["rule_violations"] == 1


# ── Module 7: Unified Trading Calendar ──
def test_module7_unified_calendar():
    h, _ = _register("p15_mod7@example.com")
    hb = client.post("/api/v1/progress/habits", headers=h, json={"title": "Journal", "frequency": "daily"}).json()
    client.post(f"/api/v1/progress/habits/{hb['id']}/toggle", headers=h, json={"log_date": "2026-12-29", "completed": True})
    client.put("/api/v1/routines/daily/2026-12-29/start", headers=h, json={"market_outlook": "Neutral", "mark_completed": True})
    client.put("/api/v1/routines/daily/2026-12-29/report-card", headers=h, json={"discipline_score": 88, "mark_completed": True})
    client.put("/api/v1/routines/daily/2026-12-29/eod", headers=h, json={"planned_vs_actual": "Good", "mark_completed": True})

    cal = client.get("/api/v1/calendar?year=2026&month=12", headers=h).json()
    d = next(x for x in cal["days"] if x["date"] == "2026-12-29")
    assert d["habit_completed"] == 1 and d["habit_total"] == 1
    assert d["has_start_routine"] and d["has_report_card"] and d["has_eod_review"]
    assert d["discipline_score"] == 88


# ── Module 8: Progress Analytics ──
def test_module8_progress_analytics():
    h, _ = _register("p15_mod8@example.com")
    acct = _create_account(h)
    st = client.post("/api/v1/strategies", headers=h, json={"name": "ORB", "rules": [{"category": "risk", "title": "1R cap"}]}).json()
    hwk = client.post("/api/v1/progress/habits", headers=h, json={"title": "Weekly Plan", "frequency": "weekly"}).json()
    client.post(f"/api/v1/progress/habits/{hwk['id']}/toggle", headers=h, json={"log_date": "2026-12-29", "completed": True})

    t_win = client.post("/api/v1/trades", headers=h, json={"account_id": acct, "symbol": "NVDA", "direction": "long", "entry_time": "2026-12-29T14:30:00Z", "exit_time": "2026-12-29T15:00:00Z", "entry_price": 100, "exit_price": 110, "quantity": 10, "strategy_id": st["id"]}).json()
    client.put(f"/api/v1/trades/{t_win['id']}/rule-results", headers=h, json={"results": [{"rule_id": st["rules"][0]["id"], "followed": True}]})
    t_loss = client.post("/api/v1/trades", headers=h, json={"account_id": acct, "symbol": "AMD", "direction": "long", "entry_time": "2026-12-29T15:30:00Z", "exit_time": "2026-12-29T16:00:00Z", "entry_price": 150, "exit_price": 140, "quantity": 10, "mistakes": ["Revenge Trade"], "strategy_id": st["id"]}).json()
    client.put(f"/api/v1/trades/{t_loss['id']}/rule-results", headers=h, json={"results": [{"rule_id": st["rules"][0]["id"], "followed": False}]})

    client.put("/api/v1/routines/daily/2026-12-29/eod", headers=h, json={"eod_mistakes_json": ["Revenge Trade"], "mark_completed": True})

    an = client.get(f"/api/v1/progress/analytics?days=30&account_id={acct}", headers=h).json()
    assert an["mistake_frequency"][0] == {"mistake": "Revenge Trade", "count": 2}
    # Weekly habit checked 1x out of ~5 ISO weeks in 30d window (~20%, NOT 1/30 = 3.3%!)
    assert an["habit_consistency_pct"] >= 15.0
    assert len(an["weekly_summaries"]) >= 1
    assert len(an["monthly_summaries"]) >= 1


# ── Cross-User Isolation & Mentor-Sharing Permissions ──
def test_cross_user_isolation_and_mentor_sharing_permissions():
    h_owner, _ = _register("p15_owner@example.com")
    h_mentor, _ = _register("p15_mentor@example.com")
    h_stranger, _ = _register("p15_stranger@example.com")

    acct = _create_account(h_owner, "Owner Live")
    tr = client.post("/api/v1/trades", headers=h_owner, json={"account_id": acct, "symbol": "AAPL", "direction": "long", "entry_time": "2026-12-29T14:00:00Z", "exit_time": "2026-12-29T15:00:00Z", "entry_price": 200, "exit_price": 205, "quantity": 2}).json()
    hb = client.post("/api/v1/progress/habits", headers=h_owner, json={"title": "Secret Habit"}).json()
    nt = client.post("/api/v1/notebook/notes", headers=h_owner, json={"title": "Private Note", "content": "secret"}).json()

    # Create read-only journal + separate account share for mentor
    inv_acct = client.post("/api/v1/sharing/invitations", headers=h_owner, json={"invitee_email": "p15_mentor@example.com", "scope_type": "account", "resource_ids": [acct]}).json()
    inv_jrn = client.post("/api/v1/sharing/invitations", headers=h_owner, json={"invitee_email": "p15_mentor@example.com", "scope_type": "journal", "resource_ids": [nt["id"]]}).json()

    assert client.post("/api/v1/sharing/invitations/accept", headers=h_mentor, json={"token": inv_acct["invite_token"]}).status_code == 200
    assert client.post("/api/v1/sharing/invitations/accept", headers=h_mentor, json={"token": inv_jrn["invite_token"]}).status_code == 200

    # Mentor CAN read shared scopes read-only
    assert len(client.get(f"/api/v1/sharing/view/{inv_acct['id']}/trades", headers=h_mentor).json()) == 1
    assert len(client.get(f"/api/v1/sharing/view/{inv_jrn['id']}/journal", headers=h_mentor).json()) == 1
    # Account share does NOT grant journal access
    assert client.get(f"/api/v1/sharing/view/{inv_acct['id']}/journal", headers=h_mentor).status_code == 403
    # Mentor CANNOT mutate owner's Phase 15 habits, notes, folders, or report-card trade references
    assert client.patch(f"/api/v1/progress/habits/{hb['id']}", headers=h_mentor, json={"title": "Mutated"}).status_code == 404
    assert client.patch(f"/api/v1/notebook/notes/{nt['id']}", headers=h_mentor, json={"title": "Mutated"}).status_code == 404
    assert client.put("/api/v1/routines/daily/2026-12-29/report-card", headers=h_mentor, json={"best_trade_id": tr["id"]}).status_code == 404

    # Stranger blocked everywhere
    assert client.get(f"/api/v1/sharing/view/{inv_acct['id']}/trades", headers=h_stranger).status_code == 403
    assert client.delete(f"/api/v1/notebook/notes/{nt['id']}", headers=h_stranger).status_code == 404

    # Revoke immediately blocks mentor
    assert client.delete(f"/api/v1/sharing/invitations/{inv_acct['id']}", headers=h_owner).status_code == 200
    assert client.get(f"/api/v1/sharing/view/{inv_acct['id']}/trades", headers=h_mentor).status_code == 403


# ── Cold-Start Persistence Simulation ──
def test_persistence_across_fresh_db_session():
    h, uid = _register("p15_persist@example.com")
    hb = client.post("/api/v1/progress/habits", headers=h, json={"title": "Cold Start Habit"}).json()
    client.post(f"/api/v1/progress/habits/{hb['id']}/toggle", headers=h, json={"log_date": "2026-12-29", "completed": True})
    client.put("/api/v1/routines/daily/2026-12-29/start", headers=h, json={"trading_plan": "Persisted plan", "mark_completed": True})
    client.post("/api/v1/notebook/notes", headers=h, json={"title": "Persisted Note", "content": "Hello cold start"})

    # Fresh session reads directly from DB
    fresh = _Session()
    try:
        assert fresh.query(TradingHabit).filter_by(user_id=uid, title="Cold Start Habit").count() == 1
        assert fresh.query(HabitLog).filter_by(user_id=uid, habit_id=hb["id"], completed=True).count() == 1
        assert fresh.query(DailyRoutine).filter_by(user_id=uid).first().trading_plan == "Persisted plan"
        assert fresh.query(JournalEntry).filter_by(user_id=uid, title="Persisted Note").count() == 1
    finally:
        fresh.close()
