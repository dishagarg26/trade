"""Clearly labeled synthetic demo data generator for testing & exploration.

STRICT ISOLATION:
- Demo trading accounts are flagged `is_synthetic_demo=True`.
- Demo trades are flagged `is_synthetic_demo=True`.
- Demo data is NEVER mixed into real user accounts unless the user explicitly clicks
  'Load Synthetic Demo Data' (which creates a dedicated clearly labeled demo account)
  and can be removed in one click.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.entities import (
    AccountTransaction,
    JournalEntry,
    JournalTemplate,
    NotebookFolder,
    Strategy,
    StrategyRule,
    Tag,
    Trade,
    TradeExecution,
    TradeRuleResult,
    TradeTag,
    TradingAccount,
    TradingChallenge,
    TradingGoal,
)
from app.services.math_engine import compute_single_trade_metrics


def create_default_templates_and_tags(db: Session, user_id: str) -> None:
    if db.query(JournalTemplate).filter(JournalTemplate.user_id == user_id).count() == 0:
        templates = [
            JournalTemplate(
                user_id=user_id,
                name="Daily Trading Plan & Review",
                template_type="daily",
                content_markdown=(
                    "## Pre-Market Plan\n- Market bias:\n- Key levels:\n- Max risk today:\n\n"
                    "## Daily Goals\n- [ ] Only take A+ playbook setups\n- [ ] Respect stop-loss\n\n"
                    "## Post-Market Review\n- What went well:\n- Mistakes to fix:\n"
                ),
                is_default=True,
            ),
            JournalTemplate(
                user_id=user_id,
                name="Weekly Performance Audit",
                template_type="weekly",
                content_markdown=(
                    "## Weekly Metrics Snapshot\n- Net P&L:\n- Win Rate:\n- Profit Factor:\n\n"
                    "## Top 3 Lessons\n1. \n2. \n3. \n\n"
                    "## Focus for Next Week\n- "
                ),
                is_default=False,
            ),
            JournalTemplate(
                user_id=user_id,
                name="Pre-Market Gameplan",
                template_type="pre_market",
                content_markdown="## Higher Timeframe Structure\n\n## Catalysts / News\n\n## Primary Watchlist\n",
                is_default=False,
            ),
        ]
        db.add_all(templates)

    if db.query(Tag).filter(Tag.user_id == user_id).count() == 0:
        defaults = [
            ("Breakout", "setup", "#3B82F6"),
            ("Pullback", "setup", "#6366F1"),
            ("Reversal", "setup", "#8B5CF6"),
            ("ORB", "setup", "#0EA5E9"),
            ("FOMO Entry", "mistake", "#EF4444"),
            ("Moved Stop", "mistake", "#F97316"),
            ("Overtrading", "mistake", "#DC2626"),
            ("Early Exit", "mistake", "#F59E0B"),
            ("Disciplined", "emotion", "#10B981"),
            ("Confident", "emotion", "#22C55E"),
            ("Anxious", "emotion", "#F59E0B"),
            ("Revenge", "emotion", "#EF4444"),
        ]
        for name, cat, color in defaults:
            db.add(Tag(user_id=user_id, name=name, category=cat, color=color))


def seed_synthetic_demo_workspace(db: Session, user_id: str, seed: int = 2025) -> dict:
    """Create a clearly labeled synthetic demo dataset isolated under a demo account."""
    existing = (
        db.query(TradingAccount)
        .filter(TradingAccount.user_id == user_id, TradingAccount.is_synthetic_demo.is_(True))
        .first()
    )
    if existing:
        return {"created": False, "message": "Synthetic demo account already exists.", "account_id": existing.id}

    create_default_templates_and_tags(db, user_id)
    db.flush()

    # Accounts (clearly labeled synthetic demo)
    acct_main = TradingAccount(
        user_id=user_id,
        name="[DEMO] Equities & Futures (Synthetic)",
        broker_name="Synthetic Demo Feed",
        account_type="demo",
        account_number_masked="DEMO-****-1001",
        currency="USD",
        initial_balance=Decimal("50000.00"),
        current_balance=Decimal("50000.00"),
        profit_target=Decimal("10000.00"),
        max_drawdown_limit=Decimal("4000.00"),
        daily_loss_limit=Decimal("1000.00"),
        is_synthetic_demo=True,
        color="#4F6EF7",
        notes="Clearly labeled synthetic dataset generated for demonstration and testing only.",
    )
    acct_prop = TradingAccount(
        user_id=user_id,
        name="[DEMO] Prop Eval $100K (Synthetic)",
        broker_name="Synthetic Demo Feed",
        account_type="prop_eval",
        account_number_masked="PROP-****-2048",
        currency="USD",
        initial_balance=Decimal("100000.00"),
        current_balance=Decimal("100000.00"),
        profit_target=Decimal("8000.00"),
        max_drawdown_limit=Decimal("10000.00"),
        daily_loss_limit=Decimal("5000.00"),
        is_synthetic_demo=True,
        color="#10B981",
        notes="Synthetic prop firm evaluation account for testing challenge rule tracking.",
    )
    db.add_all([acct_main, acct_prop])
    db.flush()

    # Sample deposit transaction
    db.add(AccountTransaction(
        user_id=user_id,
        account_id=acct_main.id,
        tx_type="deposit",
        amount=Decimal("2500.00"),
        currency="USD",
        occurred_at=datetime.now(timezone.utc) - timedelta(days=45),
        description="Synthetic demo top-up deposit",
    ))

    # Strategies + rules
    strat_orb = Strategy(
        user_id=user_id,
        name="Opening Range Breakout",
        description="Momentum continuation outside the first 15-minute high/low on elevated relative volume.",
        market_conditions="Trending days with high pre-market volume and clear catalyst.",
        entry_criteria="Break and 5m candle close outside 15m ORH/ORL with RVOL > 1.5.",
        exit_criteria="Scale 50% at 2R, trail remaining under 9 EMA.",
        stop_loss_rules="Opposite side of the opening range or 0.5x ATR.",
        target_rules="Minimum 2:1 R:R targeting prior day high/low.",
        risk_management_rules="Max 1% account risk per trade, max 2 attempts per ticker.",
        color="#4F6EF7",
        custom_tags=["ORB", "Momentum"],
    )
    strat_pullback = Strategy(
        user_id=user_id,
        name="VWAP Trend Pullback",
        description="Mean-reversion entry into VWAP + 20 EMA confluence in established intraday trends.",
        market_conditions="Clean higher-high/higher-low intraday structure above/below VWAP.",
        entry_criteria="Touch of VWAP followed by rejection wick and reclaim candle.",
        exit_criteria="Exit into prior swing extreme or 2.5R target.",
        stop_loss_rules="Below pullback swing low plus buffer.",
        target_rules="Prior HOD/LOD or fixed 2R.",
        risk_management_rules="0.75% risk per setup; no entries after 14:30 EST.",
        color="#10B981",
        custom_tags=["Pullback", "VWAP"],
    )
    strat_reversal = Strategy(
        user_id=user_id,
        name="Failed Breakdown Reversal",
        description="Liquidity sweep reversal back into range support with strong tape confirmation.",
        market_conditions="Extended selloff into major daily demand level.",
        entry_criteria="Sweep below support and rapid reclaim close inside range.",
        exit_criteria="Mid-range then range high.",
        stop_loss_rules="Hard stop below sweep wick.",
        target_rules="Range POC / opposing liquidity.",
        risk_management_rules="0.5% risk (counter-trend setup).",
        color="#F59E0B",
        custom_tags=["Reversal", "MeanReversion"],
    )
    db.add_all([strat_orb, strat_pullback, strat_reversal])
    db.flush()

    rules_data = [
        (strat_orb.id, "market", "RVOL > 1.5 at open", 1),
        (strat_orb.id, "entry", "5m candle close outside 15m range", 2),
        (strat_orb.id, "risk", "Position sized to <= 1% risk", 3),
        (strat_pullback.id, "market", "Price holding trend side of VWAP", 1),
        (strat_pullback.id, "entry", "Rejection wick at EMA/VWAP confluence", 2),
        (strat_pullback.id, "risk", "Stop placed beyond swing low/high", 3),
        (strat_reversal.id, "market", "Major daily level swept", 1),
        (strat_reversal.id, "entry", "Reclaim close confirmed", 2),
    ]
    rules_by_strat: dict[str, list[StrategyRule]] = {strat_orb.id: [], strat_pullback.id: [], strat_reversal.id: []}
    for sid, cat, title, order in rules_data:
        r = StrategyRule(strategy_id=sid, category=cat, title=title, sort_order=order)
        db.add(r)
        rules_by_strat[sid].append(r)
    db.flush()

    all_tags = {t.name: t for t in db.query(Tag).filter(Tag.user_id == user_id).all()}

    rng = random.Random(seed)
    instruments = [
        ("AAPL", "NASDAQ", "stocks", Decimal("1"), 192.0),
        ("NVDA", "NASDAQ", "stocks", Decimal("1"), 132.0),
        ("MSFT", "NASDAQ", "stocks", Decimal("1"), 428.0),
        ("TSLA", "NASDAQ", "stocks", Decimal("1"), 256.0),
        ("ES", "CME", "futures", Decimal("50"), 5880.0),
        ("EURUSD", "FX", "forex", Decimal("10000"), 1.0860),
        ("BTCUSDT", "BINANCE", "crypto", Decimal("1"), 94500.0),
        ("RELIANCE", "NSE", "indian_equity", Decimal("1"), 1295.0),
        ("NIFTY", "NSE", "indian_fno", Decimal("25"), 24150.0),
    ]
    strats = [strat_orb, strat_pullback, strat_reversal]
    sessions = ["new_york", "london", "asian", "indian_morning"]
    emotions_pool = ["disciplined", "confident", "anxious", "fomo", "revenge", "calm"]
    mistakes_pool = ["FOMO Entry", "Moved Stop", "Overtrading", "Early Exit"]

    now = datetime.now(timezone.utc)
    net_sum_main = Decimal("0")
    net_sum_prop = Decimal("0")

    for i in range(62):
        days_ago = rng.randint(0, 75)
        hour = rng.choice([3, 8, 9, 10, 11, 13, 14, 15, 16, 18, 19])
        minute = rng.randint(0, 59)
        entry_dt = (now - timedelta(days=days_ago)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        dur_min = rng.choice([12, 24, 42, 65, 95, 140, 210, 320])
        exit_dt = entry_dt + timedelta(minutes=dur_min)
        if exit_dt > now:
            exit_dt = now - timedelta(minutes=5)
            entry_dt = exit_dt - timedelta(minutes=dur_min)

        sym, exch, ac, mult, base_p = rng.choice(instruments)
        direction = rng.choice(["long", "short"])
        strat = rng.choices(strats, weights=[0.42, 0.38, 0.20])[0]
        acct = acct_main if i % 4 != 0 else acct_prop

        # Mild edge for disciplined trades, drag for mistakes
        emotional = rng.choices(emotions_pool, weights=[0.30, 0.24, 0.16, 0.14, 0.08, 0.08])[0]
        has_mistake = emotional in ("fomo", "revenge") or rng.random() < 0.22
        win_prob = 0.35 if has_mistake else (0.64 if strat.id == strat_orb.id else 0.58)
        is_win = rng.random() < win_prob

        entry_p = Decimal(str(round(base_p * rng.uniform(0.94, 1.06), 4 if ac == "forex" else 2)))
        risk_pct = Decimal("0.008") if ac != "forex" else Decimal("0.0025")
        if ac == "futures":
            risk_pct = Decimal("0.002")
        stop_dist = max(entry_p * risk_pct, Decimal("0.001"))

        if direction == "long":
            sl = (entry_p - stop_dist).quantize(Decimal("0.0001"))
            tp = (entry_p + stop_dist * Decimal("2.4")).quantize(Decimal("0.0001"))
            move_r = rng.uniform(0.9, 3.1) if is_win else -rng.uniform(0.45, 1.35)
            exit_p = (entry_p + stop_dist * Decimal(str(round(move_r, 2)))).quantize(Decimal("0.0001"))
        else:
            sl = (entry_p + stop_dist).quantize(Decimal("0.0001"))
            tp = (entry_p - stop_dist * Decimal("2.4")).quantize(Decimal("0.0001"))
            move_r = rng.uniform(0.9, 3.1) if is_win else -rng.uniform(0.45, 1.35)
            exit_p = (entry_p - stop_dist * Decimal(str(round(move_r, 2)))).quantize(Decimal("0.0001"))

        # Reasonable position size targeting ~$400-$650 risk
        target_risk = Decimal(str(rng.choice([300, 400, 500, 600])))
        denom = stop_dist * mult
        raw_qty = float(target_risk / denom) if denom > 0 else 10
        if ac == "crypto":
            qty = Decimal(str(round(max(0.01, raw_qty), 3)))
        elif ac in ("futures", "forex"):
            qty = Decimal(str(max(1, round(raw_qty))))
        else:
            qty = Decimal(str(max(1, round(raw_qty))))

        comm = Decimal(str(round(rng.uniform(1.5, 9.5), 2)))
        fee = Decimal(str(round(rng.uniform(0.4, 3.5), 2)))
        swap = Decimal("0.00")

        is_open = i >= 60
        m = compute_single_trade_metrics(
            direction=direction,
            entry_price=entry_p,
            exit_price=None if is_open else exit_p,
            quantity=qty,
            contract_multiplier=mult,
            stop_loss=sl,
            profit_target=tp,
            commissions=comm,
            fees=fee,
            swap_charges=swap,
            entry_time=entry_dt,
            exit_time=None if is_open else exit_dt,
            mark_price=(entry_p * Decimal("1.006")) if is_open else None,
        )

        mistakes = [rng.choice(mistakes_pool)] if has_mistake else []
        session = "indian_morning" if ac in ("indian_equity", "indian_fno") else rng.choice(sessions[:3])
        trade = Trade(
            user_id=user_id,
            account_id=acct.id,
            strategy_id=strat.id,
            symbol=sym,
            exchange=exch,
            asset_class=ac,
            direction=direction,
            status=str(m["status"]),
            review_status="reviewed" if (not is_open and i % 3 != 0) else "unreviewed",
            entry_time=entry_dt,
            exit_time=None if is_open else exit_dt,
            entry_price=entry_p,
            exit_price=None if is_open else exit_p,
            quantity=qty,
            open_quantity=m["open_quantity"],  # type: ignore[arg-type]
            contract_multiplier=mult,
            stop_loss=sl,
            profit_target=tp,
            initial_risk=m["initial_risk"],  # type: ignore[arg-type]
            commissions=comm,
            fees=fee,
            swap_charges=swap,
            gross_pnl=m["gross_pnl"],  # type: ignore[arg-type]
            net_pnl=m["net_pnl"],  # type: ignore[arg-type]
            unrealized_pnl=m["unrealized_pnl"],  # type: ignore[arg-type]
            roi_percent=m["roi_percent"],  # type: ignore[arg-type]
            planned_rr=m["planned_rr"],  # type: ignore[arg-type]
            r_multiple=m["r_multiple"],  # type: ignore[arg-type]
            holding_duration_seconds=m["holding_duration_seconds"],  # type: ignore[arg-type]
            trading_session=session,
            emotional_state=emotional,
            emotions=[emotional],
            mistakes=mistakes,
            trade_rating=rng.randint(3, 5) if not has_mistake else rng.randint(1, 3),
            notes=(
                f"[Synthetic Demo] {strat.name} setup on {sym}. "
                + ("Followed plan cleanly." if not has_mistake else f"Logged mistake: {mistakes[0]}.")
            ),
            is_synthetic_demo=True,
        )
        db.add(trade)
        db.flush()

        # Executions
        db.add(TradeExecution(
            user_id=user_id,
            trade_id=trade.id,
            side="buy" if direction == "long" else "sell",
            execution_role="entry",
            executed_at=entry_dt,
            price=entry_p,
            quantity=qty,
            commission=comm / 2,
            fee=fee / 2,
        ))
        if not is_open:
            db.add(TradeExecution(
                user_id=user_id,
                trade_id=trade.id,
                side="sell" if direction == "long" else "buy",
                execution_role="exit",
                executed_at=exit_dt,
                price=exit_p,
                quantity=qty,
                commission=comm / 2,
                fee=fee / 2,
            ))

        # Rule adherence results
        for rule in rules_by_strat[strat.id]:
            followed = not (has_mistake and rng.random() < 0.65)
            db.add(TradeRuleResult(user_id=user_id, trade_id=trade.id, rule_id=rule.id, followed=followed))

        # Link tags
        if strat.id == strat_orb.id and "ORB" in all_tags:
            db.add(TradeTag(trade_id=trade.id, tag_id=all_tags["ORB"].id))
        elif strat.id == strat_pullback.id and "Pullback" in all_tags:
            db.add(TradeTag(trade_id=trade.id, tag_id=all_tags["Pullback"].id))
        elif "Reversal" in all_tags:
            db.add(TradeTag(trade_id=trade.id, tag_id=all_tags["Reversal"].id))
        if mistakes and mistakes[0] in all_tags:
            db.add(TradeTag(trade_id=trade.id, tag_id=all_tags[mistakes[0]].id))

        if not is_open:
            if acct.id == acct_main.id:
                net_sum_main += m["net_pnl"]  # type: ignore[operator]
            else:
                net_sum_prop += m["net_pnl"]  # type: ignore[operator]

    acct_main.current_balance = acct_main.initial_balance + Decimal("2500.00") + net_sum_main
    acct_prop.current_balance = acct_prop.initial_balance + net_sum_prop

    # Notebook folder & sample notes
    folder_reviews = NotebookFolder(user_id=user_id, name="Weekly Reviews", color="#4F6EF7")
    folder_plans = NotebookFolder(user_id=user_id, name="Pre-Market Plans", color="#10B981")
    db.add_all([folder_reviews, folder_plans])
    db.flush()

    db.add_all([
        JournalEntry(
            user_id=user_id,
            folder_id=folder_reviews.id,
            entry_type="weekly",
            entry_date=date.today(),
            title="Weekly Synthesis — ORB vs Pullback Edge",
            content=(
                "## Observations\n- Opening Range Breakout continues to generate the cleanest 2R+ runners.\n"
                "- Late-session FOMO entries accounted for the majority of preventable drawdown.\n\n"
                "## Next Week Action Plan\n- [ ] Cap afternoon trades to 1 setup\n- [ ] Screenshot every entry before execution\n"
            ),
            mood="focused",
            emotions=["disciplined", "confident"],
            lessons_learned="Patience during the first 15 minutes dramatically reduces false breakouts.",
            adherence_score=84,
            tags_json=["review", "demo"],
            is_pinned=True,
        ),
        JournalEntry(
            user_id=user_id,
            folder_id=folder_plans.id,
            entry_type="daily",
            entry_date=date.today(),
            title=f"Daily Journal — {date.today().isoformat()}",
            pre_market_plan="Focus on NVDA and ES opening range levels. Wait for volume confirmation above prior day high.",
            daily_goals="Maximum 3 high-conviction trades. Risk capped at 0.75% per trade.",
            post_market_review="Respected initial stops and avoided chasing extended candles.",
            mood="calm",
            emotions=["calm", "disciplined"],
            lessons_learned="Smaller risk on counter-trend setups kept drawdown shallow.",
            adherence_score=90,
            tags_json=["daily"],
        ),
    ])

    # Goals & Prop Challenge
    db.add_all([
        TradingGoal(
            user_id=user_id,
            account_id=acct_main.id,
            title="Monthly Net Profit Target",
            metric="net_pnl",
            target_value=Decimal("5000.00"),
            current_value=net_sum_main,
            period="monthly",
            start_date=date.today().replace(day=1),
            status="active",
        ),
        TradingGoal(
            user_id=user_id,
            account_id=acct_main.id,
            title="Maintain 85% Playbook Adherence",
            metric="adherence",
            target_value=Decimal("85.0"),
            current_value=Decimal("78.0"),
            period="monthly",
            status="active",
        ),
        TradingChallenge(
            user_id=user_id,
            account_id=acct_prop.id,
            name="Apex-Style $100K Phase 1 Evaluation (Demo)",
            challenge_type="prop_eval",
            starting_balance=Decimal("100000.00"),
            profit_target=Decimal("8000.00"),
            max_total_drawdown=Decimal("10000.00"),
            max_daily_loss=Decimal("5000.00"),
            min_trading_days=5,
            start_date=date.today() - timedelta(days=30),
            status="in_progress",
            rules_notes="Demo tracking rulebook modeled after standard prop firm evaluation limits.",
        ),
    ])

    db.commit()
    return {
        "created": True,
        "message": "Synthetic demo workspace created in isolated [DEMO] accounts.",
        "accounts": [acct_main.id, acct_prop.id],
    }
