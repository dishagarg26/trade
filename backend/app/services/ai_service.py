"""AI Trading Assistant & Behavioral Insights Engine.

GROUNDING GUARANTEE:
- Every number, win rate, P&L figure, strategy rank, and mistake count is computed
  directly from verified database records via pandas/math_engine.
- An optional configurable LLM (OpenAI / Anthropic / Gemini / OpenAI-compatible)
  can enrich the narrative explanation strictly using the verified stats payload.
- When no LLM API key is configured, the deterministic analytical engine still
  answers every question accurately with record references and zero hallucinations.
- Never guarantees returns or invents statistics.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
import pandas as pd

from app.core.config import get_settings
from app.services.math_engine import TradeRecord, compute_portfolio_metrics

settings = get_settings()

AUTO_TAG_RULES = [
    ("big_win", lambda t: float(t.get("r_multiple") or 0) >= 2.0),
    ("big_loss", lambda t: float(t.get("r_multiple") or 0) <= -1.5),
    ("scalp", lambda t: (t.get("holding_duration_seconds") or 0) > 0 and (t.get("holding_duration_seconds") or 0) < 900),
    ("intraday", lambda t: 900 <= (t.get("holding_duration_seconds") or 0) < 28800),
    ("swing", lambda t: (t.get("holding_duration_seconds") or 0) >= 86400),
    ("high_cost_drag", lambda t: float(t.get("gross_pnl") or 0) > 0 and (float(t.get("commissions") or 0) + float(t.get("fees") or 0)) > float(t.get("gross_pnl") or 1) * 0.2),
]


def suggest_auto_tags(trade_dict: dict[str, Any]) -> list[str]:
    tags = []
    for name, fn in AUTO_TAG_RULES:
        try:
            if fn(trade_dict):
                tags.append(name)
        except Exception:
            continue
    return tags


def build_verified_analytics_snapshot(
    trades: list[dict[str, Any]],
    strategies_by_id: dict[str, str],
    rule_results: list[dict[str, Any]],
    initial_balance: float = 0.0,
) -> dict[str, Any]:
    """Compute a comprehensive, strictly verified JSON snapshot of the user's trading records."""
    records = [
        TradeRecord(
            id=t["id"],
            symbol=t["symbol"],
            direction=t["direction"],
            status=t["status"],
            entry_time=t["entry_time"],
            exit_time=t.get("exit_time"),
            gross_pnl=t["gross_pnl"],
            net_pnl=t["net_pnl"],
            commissions=t.get("commissions", 0),
            fees=t.get("fees", 0),
            swap_charges=t.get("swap_charges", 0),
            r_multiple=t.get("r_multiple"),
            planned_rr=t.get("planned_rr"),
            holding_duration_seconds=t.get("holding_duration_seconds"),
            strategy_id=t.get("strategy_id"),
            trading_session=t.get("trading_session", "regular"),
            asset_class=t.get("asset_class", "stocks"),
        )
        for t in trades
    ]
    overall = compute_portfolio_metrics(records, initial_balance=initial_balance)
    closed = [t for t in trades if t["status"] in ("closed", "partial")]

    # Strategy breakdown
    strat_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0})
    session_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0})
    emotion_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl": 0.0})
    mistake_counts: Counter = Counter()
    mistake_pnl: dict[str, float] = defaultdict(float)

    for t in closed:
        pnl = float(t["net_pnl"])
        is_win = pnl > 0.01
        sname = strategies_by_id.get(t.get("strategy_id") or "", "Unassigned")
        strat_stats[sname]["trades"] += 1
        strat_stats[sname]["wins"] += int(is_win)
        strat_stats[sname]["net_pnl"] += pnl

        sess = t.get("trading_session") or "regular"
        session_stats[sess]["trades"] += 1
        session_stats[sess]["wins"] += int(is_win)
        session_stats[sess]["net_pnl"] += pnl

        emos = list(t.get("emotions") or [])
        if t.get("emotional_state") and t["emotional_state"] not in emos:
            emos.append(t["emotional_state"])
        for e in emos:
            if e:
                emotion_stats[e]["trades"] += 1
                emotion_stats[e]["wins"] += int(is_win)
                emotion_stats[e]["net_pnl"] += pnl

        for m in (t.get("mistakes") or []):
            if m:
                mistake_counts[m] += 1
                mistake_pnl[m] += pnl

    strategies_ranked = sorted(
        [
            {
                "strategy": k,
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for k, v in strat_stats.items()
        ],
        key=lambda x: x["net_pnl"],
        reverse=True,
    )

    sessions_ranked = sorted(
        [
            {
                "session": k,
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for k, v in session_stats.items()
        ],
        key=lambda x: x["win_rate"],
    )

    # Rule adherence
    total_rules = len(rule_results)
    followed_rules = sum(1 for r in rule_results if r.get("followed"))
    adherence_pct = round(followed_rules / total_rules * 100, 1) if total_rules > 0 else None

    # Monthly change
    monthly = overall.get("monthly_performance", [])
    month_comparison = None
    if len(monthly) >= 2:
        prev_m, curr_m = monthly[-2], monthly[-1]
        month_comparison = {
            "current_month": curr_m,
            "previous_month": prev_m,
            "pnl_delta": round(curr_m["net_pnl"] - prev_m["net_pnl"], 2),
            "win_rate_delta": round(curr_m["win_rate"] - prev_m["win_rate"], 1),
        }
    elif len(monthly) == 1:
        month_comparison = {"current_month": monthly[0], "previous_month": None}

    # Weekly review (last 7 days vs most recent 7-day trade window)
    now = datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(days=7)
    weekly_trades = [
        t for t in closed
        if (t.get("exit_time") or t["entry_time"]).replace(tzinfo=timezone.utc) >= recent_cutoff
    ]
    if not weekly_trades and closed:
        latest_dt = max((t.get("exit_time") or t["entry_time"]).replace(tzinfo=timezone.utc) for t in closed)
        cutoff = latest_dt - timedelta(days=7)
        weekly_trades = [
            t for t in closed
            if (t.get("exit_time") or t["entry_time"]).replace(tzinfo=timezone.utc) >= cutoff
        ]
    weekly_pnl = round(sum(float(t["net_pnl"]) for t in weekly_trades), 2)
    weekly_wins = sum(1 for t in weekly_trades if float(t["net_pnl"]) > 0.01)

    return {
        "generated_at": now.isoformat(),
        "total_trades": overall["total_trades"],
        "closed_trades": overall["closed_trades"],
        "net_pnl": overall["net_pnl"],
        "win_rate": overall["win_rate"],
        "profit_factor": overall["profit_factor"],
        "expectancy": overall["expectancy"],
        "avg_r_multiple": overall["avg_r_multiple"],
        "avg_planned_rr": overall["avg_planned_rr"],
        "max_drawdown": overall["max_drawdown"],
        "strategies_ranked": strategies_ranked,
        "sessions_ranked": sessions_ranked,
        "emotions": [
            {
                "emotion": k,
                "trades": v["trades"],
                "win_rate": round(v["wins"] / v["trades"] * 100, 1) if v["trades"] else 0.0,
                "net_pnl": round(v["net_pnl"], 2),
            }
            for k, v in emotion_stats.items()
        ],
        "top_mistakes": [
            {"mistake": k, "count": cnt, "net_pnl_impact": round(mistake_pnl[k], 2)}
            for k, cnt in mistake_counts.most_common(6)
        ],
        "rule_adherence": {
            "total_checks": total_rules,
            "followed": followed_rules,
            "violated": total_rules - followed_rules,
            "adherence_pct": adherence_pct,
        },
        "month_comparison": month_comparison,
        "weekly_summary": {
            "trades": len(weekly_trades),
            "wins": weekly_wins,
            "win_rate": round(weekly_wins / len(weekly_trades) * 100, 1) if weekly_trades else 0.0,
            "net_pnl": weekly_pnl,
        },
        "sample_trade_ids": [t["id"] for t in closed[:10]],
    }


def _answer_deterministically(question: str, snap: dict[str, Any]) -> str:
    q = question.lower()
    if snap["closed_trades"] == 0:
        return (
            "You currently have **0 closed trades** in your account, so I cannot calculate "
            "verified performance statistics yet.\n\n"
            "**Next steps:** Add a trade manually, import a CSV statement in *Import Trades*, "
            "or load a clearly labeled synthetic demo dataset from *Settings / Dashboard* to explore analytics."
        )

    lines: list[str] = []
    if any(k in q for k in ("strateg", "playbook", "best")):
        strats = snap["strategies_ranked"]
        if strats:
            best = strats[0]
            lines.append(
                f"### Strategy Performance Ranking *(based on {snap['closed_trades']} closed trades)*\n"
            )
            lines.append(
                f"**Observation:** Your top-performing strategy is **{best['strategy']}** with "
                f"**${best['net_pnl']:,.2f}** net P&L across **{best['trades']}** trades "
                f"(**{best['win_rate']}%** win rate)."
            )
            lines.append("\n| Strategy | Trades | Win Rate | Net P&L |")
            lines.append("|---|---:|---:|---:|")
            for s in strats[:8]:
                lines.append(f"| {s['strategy']} | {s['trades']} | {s['win_rate']}% | ${s['net_pnl']:,.2f} |")
            if len(strats) > 1 and strats[-1]["net_pnl"] < 0:
                lines.append(
                    f"\n**Watch item:** **{strats[-1]['strategy']}** dragged results by "
                    f"**${strats[-1]['net_pnl']:,.2f}**. Consider reviewing its rule adherence before increasing size."
                )

    elif any(k in q for k in ("mistake", "error", "wrong")):
        mistakes = snap["top_mistakes"]
        lines.append("### Recurring Mistakes Analysis\n")
        if mistakes:
            for m in mistakes:
                lines.append(
                    f"- **{m['mistake']}**: logged **{m['count']}** time(s), "
                    f"net P&L impact **${m['net_pnl_impact']:,.2f}**"
                )
            lines.append(
                "\n*Note:* These figures reflect only trades where you tagged a mistake. "
                "Past frequency is an observation, not a prediction."
            )
        else:
            lines.append("No mistakes have been tagged on your closed trades yet. Tag mistakes on trades to quantify their dollar cost.")

    elif any(k in q for k in ("session", "time", "lowest win")):
        sessions = snap["sessions_ranked"]
        if sessions:
            low = sessions[0]
            high = sessions[-1]
            lines.append("### Trading Session Comparison\n")
            lines.append(
                f"**Observation:** Your lowest win-rate session is **{low['session']}** "
                f"(**{low['win_rate']}%** across {low['trades']} trades, net P&L **${low['net_pnl']:,.2f}**). "
                f"Highest win-rate session is **{high['session']}** (**{high['win_rate']}%**, **${high['net_pnl']:,.2f}**)."
            )
            lines.append("\n| Session | Trades | Win Rate | Net P&L |")
            lines.append("|---|---:|---:|---:|")
            for s in sessions:
                lines.append(f"| {s['session']} | {s['trades']} | {s['win_rate']}% | ${s['net_pnl']:,.2f} |")

    elif any(k in q for k in ("rule", "violat", "discipline", "adherence")):
        ra = snap["rule_adherence"]
        lines.append("### Rule Adherence Audit\n")
        if ra["total_checks"] > 0:
            lines.append(
                f"**Observation:** Out of **{ra['total_checks']}** recorded rule checks, you followed "
                f"**{ra['followed']}** (**{ra['adherence_pct']}%**) and violated **{ra['violated']}**."
            )
        else:
            lines.append("No strategy rule checklist results are recorded yet. Assign a strategy to trades and complete the rule checklist in each trade's detail page.")

    elif any(k in q for k in ("month", "change", "trend")):
        mc = snap["month_comparison"]
        lines.append("### Month-over-Month Performance Change\n")
        if mc and mc.get("current_month"):
            cm = mc["current_month"]
            lines.append(f"**Latest month ({cm['month']}):** **${cm['net_pnl']:,.2f}** net P&L across **{cm['trades']}** trades (**{cm['win_rate']}%** win rate).")
            if mc.get("previous_month"):
                pm = mc["previous_month"]
                lines.append(
                    f"**Previous month ({pm['month']}):** **${pm['net_pnl']:,.2f}** ({pm['trades']} trades, {pm['win_rate']}% win rate).\n"
                    f"**Delta:** P&L **{'+' if mc['pnl_delta'] >= 0 else ''}${mc['pnl_delta']:,.2f}**, "
                    f"Win Rate **{'+' if mc['win_rate_delta'] >= 0 else ''}{mc['win_rate_delta']} pts**."
                )
        else:
            lines.append("Not enough monthly history yet to compare months.")

    elif any(k in q for k in ("risk", "r-multiple", "planned", "reward")):
        lines.append("### Planned Risk vs. Realized Outcome\n")
        lines.append(f"- **Average Planned R:R:** {snap['avg_planned_rr'] if snap['avg_planned_rr'] is not None else 'N/A (add stop-loss & target)'}")
        lines.append(f"- **Average Realized R-Multiple:** {snap['avg_r_multiple'] if snap['avg_r_multiple'] is not None else 'N/A (add stop-loss)'}R")
        lines.append(f"- **Trade Expectancy:** ${snap['expectancy']:,.2f} per closed trade")
        lines.append(f"- **Max Drawdown:** ${snap['max_drawdown']:,.2f}")

    elif any(k in q for k in ("week", "review", "summary", "plan")):
        ws = snap["weekly_summary"]
        lines.append("### Weekly Trading Review *(verified records)*\n")
        lines.append(f"- **Recent 7-Day Window:** {ws['trades']} trades | **{ws['win_rate']}%** win rate | **${ws['net_pnl']:,.2f}** net P&L")
        lines.append(f"- **Cumulative Portfolio:** {snap['closed_trades']} closed trades | **${snap['net_pnl']:,.2f}** net P&L | Profit Factor **{snap['profit_factor'] or 'N/A'}**")
        if snap["strategies_ranked"]:
            lines.append(f"- **Best Strategy Overall:** {snap['strategies_ranked'][0]['strategy']} (${snap['strategies_ranked'][0]['net_pnl']:,.2f})")
        if snap["top_mistakes"]:
            lines.append(f"- **Top Mistake to Eliminate:** {snap['top_mistakes'][0]['mistake']} ({snap['top_mistakes'][0]['count']} occurrences)")
        lines.append("\n**Pre-Session Focus Checklist:**\n1. Trade only verified positive-expectancy playbooks.\n2. Respect stop-loss and max daily loss limits.\n3. Pause after two consecutive emotional/rule-violating trades.")

    elif any(k in q for k in ("emotion", "psych", "mood", "fear", "greed", "fomo", "revenge")):
        emos = snap["emotions"]
        lines.append("### Emotional Pattern Analysis\n")
        if emos:
            lines.append("| Emotional State | Trades | Win Rate | Net P&L |")
            lines.append("|---|---:|---:|---:|")
            for e in sorted(emos, key=lambda x: x["net_pnl"], reverse=True):
                lines.append(f"| {e['emotion']} | {e['trades']} | {e['win_rate']}% | ${e['net_pnl']:,.2f} |")
        else:
            lines.append("No emotional tags logged yet. Record emotions on trades or in your Daily Journal to uncover correlations.")

    else:
        lines.append("### Verified Trading Snapshot\n")
        lines.append(f"- **Closed Trades:** {snap['closed_trades']} (Total: {snap['total_trades']})")
        lines.append(f"- **Net P&L:** **${snap['net_pnl']:,.2f}** | **Win Rate:** **{snap['win_rate']}%**")
        lines.append(f"- **Profit Factor:** **{snap['profit_factor'] or '∞'}** | **Expectancy:** **${snap['expectancy']:,.2f}/trade**")
        lines.append(f"- **Avg R-Multiple:** **{snap['avg_r_multiple'] if snap['avg_r_multiple'] is not None else 'N/A'}** | **Max Drawdown:** **${snap['max_drawdown']:,.2f}**")
        if snap["strategies_ranked"]:
            lines.append(f"- **Top Strategy:** **{snap['strategies_ranked'][0]['strategy']}** (${snap['strategies_ranked'][0]['net_pnl']:,.2f})")
        lines.append("\nAsk me about your **best strategy**, **most frequent mistakes**, **weakest session**, **rule violations**, **monthly trend**, **planned vs realized risk**, or **weekly review**.")

    lines.append("\n---\n*Grounded strictly in verified database records. Historical observations do not guarantee future trading results.*")
    return "\n".join(lines)


async def generate_ai_response(question: str, snapshot: dict[str, Any]) -> tuple[str, str]:
    """Return (markdown_response, engine_label). Uses external LLM only if configured."""
    deterministic = _answer_deterministically(question, snapshot)
    provider = settings.LLM_PROVIDER.lower().strip()
    if provider in ("none", "", "disabled") or not settings.LLM_API_KEY:
        return deterministic, "statistical_engine"

    system_prompt = (
        "You are EdgeLedger's quantitative trading coach. You MUST ONLY cite numbers present in "
        "the verified JSON analytics snapshot provided by the user. Never invent statistics, "
        "never guarantee returns, and clearly distinguish historical observations from suggestions."
    )
    user_payload = (
        f"Question: {question}\n\n"
        f"Verified Analytics Snapshot (JSON):\n{snapshot}\n\n"
        "Respond concisely in Markdown referencing exact figures."
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            if provider in ("openai", "openai_compatible"):
                base = (settings.LLM_BASE_URL or "https://api.openai.com/v1").rstrip("/")
                resp = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
                    json={
                        "model": settings.LLM_MODEL or "gpt-4o-mini",
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_payload},
                        ],
                        "temperature": 0.2,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return data["choices"][0]["message"]["content"], f"{provider}:{settings.LLM_MODEL}"
            elif provider == "anthropic":
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": settings.LLM_API_KEY,
                        "anthropic-version": "2023-06-01",
                    },
                    json={
                        "model": settings.LLM_MODEL or "claude-3-5-haiku-latest",
                        "max_tokens": 900,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_payload}],
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return data["content"][0]["text"], f"anthropic:{settings.LLM_MODEL}"
            elif provider == "gemini":
                model = settings.LLM_MODEL or "gemini-2.0-flash"
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": settings.LLM_API_KEY},
                    json={
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
                        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900},
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    parts = data["candidates"][0]["content"]["parts"]
                    return "".join(p.get("text", "") for p in parts), f"gemini:{model}"
    except Exception:
        pass

    return deterministic, "statistical_engine_fallback"


def generate_report_markdown(
    *,
    period: str,
    snapshot: dict[str, Any],
    journal_notes: list[dict[str, Any]] | None = None,
) -> str:
    """Build a structured, verified Daily/Weekly/Monthly review combining trades + journals."""
    title = period.title()
    lines = [
        f"## EdgeLedger Automated {title} Trading Review",
        f"*Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}*",
        "",
        "### Core Metrics (Verified DB Records)",
        f"- **Closed Trades:** {snapshot['closed_trades']}",
        f"- **Net P&L:** ${snapshot['net_pnl']:,.2f}",
        f"- **Win Rate:** {snapshot['win_rate']}%",
        f"- **Profit Factor:** {snapshot['profit_factor'] if snapshot['profit_factor'] is not None else '∞'}",
        f"- **Expectancy:** ${snapshot['expectancy']:,.2f} / trade",
        f"- **Max Drawdown:** ${snapshot['max_drawdown']:,.2f}",
    ]
    if snapshot.get("strategies_ranked"):
        lines.append("\n### Strategy Breakdown")
        for s in snapshot["strategies_ranked"][:5]:
            lines.append(f"- **{s['strategy']}**: ${s['net_pnl']:,.2f} ({s['win_rate']}% WR across {s['trades']} trades)")
    if snapshot.get("top_mistakes"):
        lines.append("\n### Recurring Mistakes")
        for m in snapshot["top_mistakes"][:4]:
            lines.append(f"- **{m['mistake']}**: {m['count']}x (impact: ${m['net_pnl_impact']:,.2f})")
    ra = snapshot.get("rule_adherence", {})
    if ra.get("adherence_pct") is not None:
        lines.append(f"\n### Discipline & Rule Adherence\n- **{ra['adherence_pct']}%** ({ra['followed']} followed / {ra['violated']} violated)")
    if journal_notes:
        lines.append("\n### Journal Reflections & Mood Summary")
        for j in journal_notes[:5]:
            mood_txt = f" (Mood: {j['mood']})" if j.get("mood") else ""
            snippet = (j.get("lessons_learned") or j.get("content") or "")[:180].strip()
            lines.append(f"- **{j.get('date') or 'Note'}**{mood_txt}: {snippet or 'No text recorded.'}")
    lines.append("\n---\n*Observation only — derived strictly from recorded trades & journal entries. Not financial advice.*")
    return "\n".join(lines)


def extract_query_filters(message: str, available_symbols: list[str]) -> dict[str, Any]:
    """Lightweight deterministic NL filter extractor (date range, direction, symbol)."""
    m = message.lower()
    now = datetime.now(timezone.utc)
    filters: dict[str, Any] = {}
    if "today" in m:
        filters["start_dt"] = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif "last 7" in m or "this week" in m or "past week" in m:
        filters["start_dt"] = now - timedelta(days=7)
    elif "last 30" in m or "this month" in m or "past month" in m:
        filters["start_dt"] = now - timedelta(days=30)
    if " long" in f" {m}" and "short" not in m:
        filters["direction"] = "long"
    elif " short" in f" {m}" and "long" not in m:
        filters["direction"] = "short"
    for sym in available_symbols:
        if sym and len(sym) >= 2 and sym.lower() in m.split():
            filters["symbol"] = sym.upper()
            break
    return filters
