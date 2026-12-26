"""Trading Psychology & Behavioral Correlation Analysis API."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.entities import JournalEntry, Trade, TradeRuleResult, User

router = APIRouter(prefix="/psychology", tags=["Trading Psychology"])

TRACKED_EMOTIONS = [
    "fear", "greed", "fomo", "confidence", "confident",
    "stress", "anxious", "revenge", "overtrading",
    "impulsive", "discipline", "disciplined", "calm", "focused",
]


@router.get("/overview")
def psychology_overview(
    account_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    tq = db.query(Trade).filter(Trade.user_id == user.id)
    if account_id:
        tq = tq.filter(Trade.account_id == account_id)
    trades = tq.all()
    closed = [t for t in trades if t.status in ("closed", "partial")]

    emotion_map: dict[str, dict] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0, "r_vals": []})
    mistake_map: dict[str, dict] = defaultdict(lambda: {"count": 0, "net_pnl": 0.0, "wins": 0})
    trend_map: dict[str, dict] = defaultdict(lambda: Counter())

    for t in closed:
        pnl = float(t.net_pnl)
        is_win = 1 if pnl > 0.01 else 0
        emos = {e.lower().strip() for e in (t.emotions or []) if e}
        if t.emotional_state:
            emos.add(t.emotional_state.lower().strip())
        if not emos:
            emos.add("untagged")
        week_key = t.entry_time.strftime("%Y-W%W")
        for e in emos:
            emotion_map[e]["trades"] += 1
            emotion_map[e]["wins"] += is_win
            emotion_map[e]["net_pnl"] += pnl
            if t.r_multiple is not None:
                emotion_map[e]["r_vals"].append(float(t.r_multiple))
            trend_map[week_key][e] += 1

        for m in (t.mistakes or []):
            if m:
                mistake_map[m]["count"] += 1
                mistake_map[m]["net_pnl"] += pnl
                mistake_map[m]["wins"] += is_win

    # Adherence vs outcome correlation
    trade_ids = [t.id for t in closed]
    rr_map: dict[str, list[bool]] = defaultdict(list)
    if trade_ids:
        for rr in db.query(TradeRuleResult).filter(TradeRuleResult.trade_id.in_(trade_ids)).all():
            rr_map[rr.trade_id].append(rr.followed)

    high_adh = {"trades": 0, "wins": 0, "net_pnl": 0.0}
    low_adh = {"trades": 0, "wins": 0, "net_pnl": 0.0}
    for t in closed:
        checks = rr_map.get(t.id)
        if not checks:
            continue
        ratio = sum(1 for c in checks if c) / len(checks)
        bucket = high_adh if ratio >= 0.99 else low_adh
        bucket["trades"] += 1
        bucket["wins"] += 1 if float(t.net_pnl) > 0.01 else 0
        bucket["net_pnl"] += float(t.net_pnl)

    journal_moods = Counter()
    journals = db.query(JournalEntry).filter(JournalEntry.user_id == user.id, JournalEntry.entry_type == "daily").all()
    for j in journals:
        if j.mood:
            journal_moods[j.mood.lower().strip()] += 1

    emotions_table = sorted(
        [
            {
                "emotion": k.title(),
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
                "avg_pnl": round(v["net_pnl"] / v["trades"], 2) if v["trades"] else 0.0,
                "avg_r": round(sum(v["r_vals"]) / len(v["r_vals"]), 2) if v["r_vals"] else None,
            }
            for k, v in emotion_map.items()
        ],
        key=lambda x: x["net_pnl"],
        reverse=True,
    )

    mistakes_table = sorted(
        [
            {
                "mistake": k,
                "count": v["count"],
                "win_rate": round(v["wins"] / v["count"] * 100, 1) if v["count"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for k, v in mistake_map.items()
        ],
        key=lambda x: x["count"],
        reverse=True,
    )

    emotion_trends = [
        {
            "week": wk,
            "disciplined": cnt.get("disciplined", 0) + cnt.get("calm", 0) + cnt.get("focused", 0),
            "confident": cnt.get("confident", 0) + cnt.get("confidence", 0),
            "anxious_stress": cnt.get("anxious", 0) + cnt.get("stress", 0) + cnt.get("fear", 0),
            "fomo_revenge": cnt.get("fomo", 0) + cnt.get("revenge", 0) + cnt.get("greed", 0) + cnt.get("impulsive", 0),
        }
        for wk, cnt in sorted(trend_map.items())
    ]

    return {
        "emotions": emotions_table,
        "mistakes": mistakes_table,
        "emotion_trends": emotion_trends,
        "adherence_comparison": [
            {
                "label": "100% Rule Adherence",
                "trades": high_adh["trades"],
                "win_rate": round(high_adh["wins"] / high_adh["trades"] * 100, 1) if high_adh["trades"] else 0.0,
                "net_pnl": round(high_adh["net_pnl"], 2),
            },
            {
                "label": "Rule Violation(s)",
                "trades": low_adh["trades"],
                "win_rate": round(low_adh["wins"] / low_adh["trades"] * 100, 1) if low_adh["trades"] else 0.0,
                "net_pnl": round(low_adh["net_pnl"], 2),
            },
        ],
        "journal_moods": [{"mood": m.title(), "count": c} for m, c in journal_moods.most_common()],
    }
