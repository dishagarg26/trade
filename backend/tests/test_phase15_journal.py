"""Phase 15 — Advanced Trading Journal, Progress Tracker & Trader Development Test Suite.

Covers all 8 Phase 15 modules:
1. Progress Tracker (CRUD, toggle, daily/weekly/monthly periods, streaks, discipline score, 35-day heatmap)
2. Start My Day (pre-market prep, watchlist, risk limits, readiness, checklist, breach alerts)
3. Daily Report Cards (auto-populated real trade P&L, win rate, commissions, duration, best/worst, rule adherence %, account & timezone filters)
4. Advanced Notebook (nested folders, favorites, tags, duplication, trade linking, cross-user link rejection)
5. End-of-Day Review (planned vs actual, mistakes, emotions, self-rating, next-session prep)
6. Versioned Templates (POST v1 -> PUT v2 preserving v1)
7. Unified Trading Calendar enrichment (habits, S/R/E indicators, discipline score)
8. Playbooks Comparison & Progress Analytics (adherence vs profitability, mistake frequency, weekly/monthly summaries)
9. Strict cross-user data isolation (HTTP 404 on foreign resources)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app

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


def test_phase15_end_to_end_journal_and_isolation():
    h_a, _ = _register("phase15_a@example.com")
    h_b, _ = _register("phase15_b@example.com")
    acct_a1 = _create_account(h_a, "Live A1")
    acct_a2 = _create_account(h_a, "Live A2")

    # ── 1. Habits CRUD, streaks, weighted discipline score, heatmap ──
    hb1 = client.post(
        "/api/v1/progress/habits",
        headers=h_a,
        json={"title": "Review HTF levels", "category": "pre_market", "frequency": "daily", "weight": 60, "color": "#10B981"},
    )
    assert hb1.status_code == 201, hb1.text
    hb1_id = hb1.json()["id"]

    hb2 = client.post(
        "/api/v1/progress/habits",
        headers=h_a,
        json={"title": "Log EOD emotions", "category": "review", "frequency": "weekdays", "weight": 40, "color": "#6366F1"},
    )
    assert hb2.status_code == 201, hb2.text
    hb2_id = hb2.json()["id"]

    today = date(2026, 12, 29)
    yday = today - timedelta(days=1)

    for d in (yday, today):
        t = client.post(f"/api/v1/progress/habits/{hb1_id}/toggle", headers=h_a, json={"log_date": d.isoformat(), "completed": True})
        assert t.status_code == 200 and t.json()["completed"] is True

    tracker = client.get(f"/api/v1/progress/tracker?period=daily&date={today.isoformat()}", headers=h_a)
    assert tracker.status_code == 200
    td = tracker.json()
    assert td["total_habits"] == 2
    assert td["completed_today"] == 1
    assert td["daily_completion_pct"] == 50.0
    assert td["consistency_streak"] >= 2
    assert len(td["heatmap"]) == 35
    # Weighted habits 60/(60+40) * 50 = 30
    assert td["discipline_score"] == 30

    # Weekly & monthly views work cleanly
    for p in ("weekly", "monthly"):
        rp = client.get(f"/api/v1/progress/tracker?period={p}&date={today.isoformat()}", headers=h_a)
        assert rp.status_code == 200
        assert rp.json()["period"] == p

    # Cross-user habit isolation
    assert client.patch(f"/api/v1/progress/habits/{hb1_id}", headers=h_b, json={"title": "Hacked"}).status_code == 404
    assert client.post(f"/api/v1/progress/habits/{hb1_id}/toggle", headers=h_b, json={"log_date": today.isoformat()}).status_code == 404
    assert client.delete(f"/api/v1/progress/habits/{hb1_id}", headers=h_b).status_code == 404

    # ── 2. Strategy & real trades (including rule results & mistakes) ──
    s1 = client.post(
        "/api/v1/strategies",
        headers=h_a,
        json={
            "name": "ORB Momentum",
            "color": "#10B981",
            "rules": [{"category": "entry", "title": "Volume spike"}, {"category": "risk", "title": "Max 1% risk"}],
        },
    )
    assert s1.status_code == 201, s1.text
    strat_id = s1.json()["id"]
    r1_id, r2_id = s1.json()["rules"][0]["id"], s1.json()["rules"][1]["id"]

    t1 = client.post(
        "/api/v1/trades",
        headers=h_a,
        json={
            "account_id": acct_a1,
            "symbol": "AAPL",
            "asset_class": "stocks",
            "direction": "long",
            "entry_time": "2026-12-29T14:30:00Z",
            "exit_time": "2026-12-29T15:30:00Z",
            "entry_price": 200.0,
            "exit_price": 210.0,
            "quantity": 10,
            "commissions": 2.0,
            "fees": 1.0,
            "strategy_id": strat_id,
        },
    )
    assert t1.status_code in (200, 201), t1.text
    t1_id = t1.json()["id"]
    rr1 = client.put(
        f"/api/v1/trades/{t1_id}/rule-results",
        headers=h_a,
        json={"results": [{"rule_id": r1_id, "followed": True}, {"rule_id": r2_id, "followed": True}]},
    )
    assert rr1.status_code == 200, rr1.text

    t2 = client.post(
        "/api/v1/trades",
        headers=h_a,
        json={
            "account_id": acct_a1,
            "symbol": "MSFT",
            "asset_class": "stocks",
            "direction": "long",
            "entry_time": "2026-12-29T16:00:00Z",
            "exit_time": "2026-12-29T16:30:00Z",
            "entry_price": 400.0,
            "exit_price": 380.0,
            "quantity": 10,
            "commissions": 3.0,
            "fees": 0.0,
            "strategy_id": strat_id,
            "mistakes": ["FOMO Entry"],
        },
    )
    assert t2.status_code in (200, 201), t2.text
    t2_id = t2.json()["id"]
    rr2 = client.put(
        f"/api/v1/trades/{t2_id}/rule-results",
        headers=h_a,
        json={"results": [{"rule_id": r1_id, "followed": False}, {"rule_id": r2_id, "followed": True}]},
    )
    assert rr2.status_code == 200, rr2.text

    # Trade on second account to verify account_id filtering
    t3 = client.post(
        "/api/v1/trades",
        headers=h_a,
        json={
            "account_id": acct_a2,
            "symbol": "NVDA",
            "asset_class": "stocks",
            "direction": "long",
            "entry_time": "2026-12-29T17:00:00Z",
            "exit_time": "2026-12-29T17:15:00Z",
            "entry_price": 100.0,
            "exit_price": 120.0,
            "quantity": 5,
            "commissions": 1.0,
        },
    )
    assert t3.status_code in (200, 201), t3.text

    # ── 3. Start My Day + breach flags ──
    smd = client.put(
        f"/api/v1/routines/daily/{today.isoformat()}/start",
        headers=h_a,
        json={
            "market_outlook": "Bullish tech open",
            "watchlist_json": ["AAPL", "MSFT", "NVDA"],
            "trading_plan": "ORB only after 9:45",
            "max_daily_loss": 50.0,
            "max_trades_limit": 2,
            "risk_per_trade_pct": 1.0,
            "emotional_readiness": 8,
            "readiness_mood": "Focused",
            "pre_market_checklist_json": [{"text": "News checked", "done": True}],
            "mark_completed": True,
        },
    )
    assert smd.status_code == 200
    assert smd.json()["start_my_day"]["completed_at"] is not None

    # ── 4. Daily Report Card auto-populated metrics & account filter ──
    # All accounts: AAPL (+97 net) + MSFT (-203 net) + NVDA (+99 net) = -7 net
    rc_all = client.get(f"/api/v1/routines/daily/{today.isoformat()}", headers=h_a)
    assert rc_all.status_code == 200
    am = rc_all.json()["auto_metrics"]
    assert am["trade_count"] == 3
    assert am["wins"] == 2 and am["losses"] == 1
    assert am["net_pnl"] == pytest.approx(-7.0, abs=0.05)
    assert am["commissions_and_fees"] == pytest.approx(7.0, abs=0.05)
    assert am["max_trades_limit_breached"] is True
    assert am["max_daily_loss_breached"] is False
    assert am["rule_adherence_pct"] == pytest.approx(75.0, abs=0.2)
    assert am["best_trade"]["id"] == t3.json()["id"]
    assert am["worst_trade"]["id"] == t2_id

    # Filtered to acct_a1: AAPL (+97) + MSFT (-203) = -106 net -> max_daily_loss breached!
    rc_a1 = client.get(f"/api/v1/routines/daily/{today.isoformat()}?account_id={acct_a1}", headers=h_a)
    am1 = rc_a1.json()["auto_metrics"]
    assert am1["trade_count"] == 2
    assert am1["net_pnl"] == pytest.approx(-106.0, abs=0.05)
    assert am1["max_daily_loss_breached"] is True
    assert am1["max_trades_limit_breached"] is False

    # ── 5. Versioned templates ──
    tv1 = client.post(
        "/api/v1/routines/templates",
        headers=h_a,
        json={"name": "Pro Report Card", "template_type": "report_card", "content_markdown": "v1 body"},
    )
    assert tv1.status_code == 201 and tv1.json()["version"] == 1
    tv1_id = tv1.json()["id"]

    tv2 = client.put(
        f"/api/v1/routines/templates/{tv1_id}",
        headers=h_a,
        json={"name": "Pro Report Card", "template_type": "report_card", "content_markdown": "v2 body"},
    )
    assert tv2.status_code == 200 and tv2.json()["version"] == 2
    assert tv2.json()["parent_template_id"] == tv1_id
    # Both versions retained
    all_tpls = client.get("/api/v1/routines/templates?template_type=report_card", headers=h_a).json()
    assert {t["version"] for t in all_tpls} == {1, 2}

    # Save report card referencing v2 template and real best/worst trade
    save_rc = client.put(
        f"/api/v1/routines/daily/{today.isoformat()}/report-card",
        headers=h_a,
        json={
            "report_template_id": tv2.json()["id"],
            "discipline_score": 82,
            "best_trade_id": t1_id,
            "worst_trade_id": t2_id,
            "lessons_learned": "Respect first stop",
            "improvement_goals": "Wait for volume confirmation",
            "mark_completed": True,
        },
    )
    assert save_rc.status_code == 200
    assert save_rc.json()["report_card"]["discipline_score"] == 82

    # Cross-user trade/template reference blocked on report card
    assert client.put(
        f"/api/v1/routines/daily/{today.isoformat()}/report-card",
        headers=h_b,
        json={"best_trade_id": t1_id},
    ).status_code == 404
    assert client.put(
        f"/api/v1/routines/daily/{today.isoformat()}/report-card",
        headers=h_b,
        json={"report_template_id": tv1_id},
    ).status_code == 404

    # ── 6. End-of-Day Review ──
    eod = client.put(
        f"/api/v1/routines/daily/{today.isoformat()}/eod",
        headers=h_a,
        json={
            "planned_vs_actual": "Took one chase trade on MSFT",
            "eod_mistakes_json": ["FOMO Entry", "Overtrading"],
            "eod_emotions_json": ["Discipline", "FOMO"],
            "playbook_adherence_notes": "3/4 rules followed",
            "self_assessment_rating": 4,
            "next_session_prep": "Stick to 2 max trades",
            "mark_completed": True,
        },
    )
    assert eod.status_code == 200
    assert eod.json()["eod_review"]["completed_at"] is not None
    assert eod.json()["eod_review"]["self_assessment_rating"] == 4

    # ── 7. Advanced Notebook (nested folders, favorites, tags, duplicate, isolation) ──
    f_root = client.post("/api/v1/notebook/folders", headers=h_a, json={"name": "Playbooks"}).json()
    f_sub = client.post("/api/v1/notebook/folders", headers=h_a, json={"name": "ORB", "parent_id": f_root["id"]})
    assert f_sub.status_code == 201 and f_sub.json()["parent_id"] == f_root["id"]
    # Cross-user parent folder rejected
    assert client.post("/api/v1/notebook/folders", headers=h_b, json={"name": "Evil", "parent_id": f_root["id"]}).status_code == 404

    n1 = client.post(
        "/api/v1/notebook/notes",
        headers=h_a,
        json={
            "title": "AAPL Breakdown",
            "content": "| Col | Val |\n|---|---|\n| R | +2 |",
            "folder_id": f_sub.json()["id"],
            "trade_id": t1_id,
            "tags_json": ["orb", "winner"],
            "is_favorite": True,
        },
    )
    assert n1.status_code == 201, n1.text
    n1_id = n1.json()["id"]

    # Cross-user trade link rejected
    assert client.post("/api/v1/notebook/notes", headers=h_b, json={"title": "Sneak", "trade_id": t1_id}).status_code == 404

    favs = client.get("/api/v1/notebook/notes?favorites_only=true&tag=orb", headers=h_a).json()
    assert len(favs) == 1 and favs[0]["id"] == n1_id

    dup = client.post(f"/api/v1/notebook/notes/{n1_id}/duplicate", headers=h_a)
    assert dup.status_code == 201
    assert "(Copy)" in dup.json()["title"]
    assert dup.json()["is_favorite"] is False

    # Cross-user duplicate/update/delete blocked
    assert client.post(f"/api/v1/notebook/notes/{n1_id}/duplicate", headers=h_b).status_code == 404
    assert client.patch(f"/api/v1/notebook/notes/{n1_id}", headers=h_b, json={"title": "Pwn"}).status_code == 404

    # ── 8. Unified Calendar Enrichment ──
    cal = client.get("/api/v1/calendar?year=2026&month=12", headers=h_a)
    assert cal.status_code == 200
    day_29 = next(d for d in cal.json()["days"] if d["date"] == "2026-12-29")
    assert day_29["habit_completed"] == 1
    assert day_29["habit_total"] == 2
    assert day_29["has_start_routine"] is True
    assert day_29["has_report_card"] is True
    assert day_29["has_eod_review"] is True
    assert day_29["discipline_score"] == 82

    # ── 9. Playbooks Comparison ──
    comp = client.get("/api/v1/strategies/comparison", headers=h_a)
    assert comp.status_code == 200
    rows = comp.json()["strategies"]
    assert len(rows) == 1
    assert rows[0]["name"] == "ORB Momentum"
    assert rows[0]["adherence_pct"] == pytest.approx(75.0, abs=0.2)
    assert rows[0]["rule_violations"] == 1

    # ── 10. Progress Analytics ──
    an = client.get(f"/api/v1/progress/analytics?days=90&account_id={acct_a1}", headers=h_a)
    assert an.status_code == 200
    ad = an.json()
    assert ad["mistake_frequency"][0]["mistake"] == "FOMO Entry"
    assert ad["mistake_frequency"][0]["count"] == 2  # trade + EOD
    assert len(ad["adherence_vs_profitability"]) == 4
    high_b = next(b for b in ad["adherence_vs_profitability"] if "High" in b["bucket"])
    partial_b = next(b for b in ad["adherence_vs_profitability"] if "Partial" in b["bucket"])
    assert high_b["trades"] == 1 and high_b["net_pnl"] > 0
    assert partial_b["trades"] == 1 and partial_b["net_pnl"] < 0
    assert len(ad["weekly_summaries"]) >= 1
    assert len(ad["monthly_summaries"]) >= 1
