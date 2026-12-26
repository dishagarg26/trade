# EdgeLedger Feature Gap Matrix & Upgrade Plan

> Audited against existing repository commit `6f389ea` (`https://github.com/dishagarg26/trade`).
> Baseline tests: `7/7 passed` (`backend/tests/test_all.py`).

| Phase | Area | Gap / Issue Found in Audit | Fix Implemented | Status |
|---|---|---|---|---|
| **1** | **Financial Accuracy** | Partial-close commissions charged 100% immediately instead of proportional allocation | Allocate entry costs proportionally by `closed_qty / total_entry_qty` in FIFO reconstructor | Done & Tested |
| **1** | **Financial Accuracy** | Oversized exit / position reversal silently discarded excess qty | Track `reversal_qty`, `reversal_side`, `over_exit_detected` cleanly without dropping fills | Done & Tested |
| **1** | **Financial Accuracy** | Drawdown computed on raw cash-flow-adjusted equity (withdrawals looked like drawdowns!) | Compute true drawdown on cash-flow-neutral **unitized NAV / TWR index** AND cumulative trade P&L curve | Done & Tested |
| **1** | **Financial Accuracy** | Sharpe & Sortino lacked Modified Dietz cash-flow return adjustment | Add Modified Dietz daily return, TWR %, zero-loss handling, and trading-day annualization | Done & Tested |
| **1** | **Financial Accuracy** | Day bucketing hardcoded to UTC; no timezone-aware calendar/day-win-rate | Add `display_tz` parameter (ZoneInfo) to portfolio & dashboard calculations | Done & Tested |
| **1** | **Financial Accuracy** | No multi-currency decimal converter or account balance reconciliation audit | Add `convert_currency()` and `reconcile_account_balance()` + `/accounts/{id}/reconcile` API | Done & Tested |
| **2** | **Security & Isolation** | `MarketCandle` queries/deletes in `replay.py` lacked `owner_user_id` scoping | Scope all uploaded/user candles to `owner_user_id == user.id`; forbid deleting other users' candles | Done & Tested |
| **2** | **Security & Isolation** | CSV OHLCV upload lacked size/row/OHLC/finite/timestamp validation | Enforce max bytes, max rows, `high >= max(o,c)`, `low <= min(o,c)`, positive prices, valid UTC timestamps | Done & Tested |
| **2** | **Security & Isolation** | Backtest sessions re-queried mutable `MarketCandle` rows on every step | Freeze immutable snapshot series (`bt_snap:<id>`) owned by user at session start | Done & Tested |
| **2** | **Security & Isolation** | `BinanceAdapter` allowed arbitrary `base_url` (SSRF risk) | Add strict HTTPS domain allowlist + private/link-local IP blocking (`url_guard.py`) | Done & Tested |
| **3** | **Real Market Data** | No modular `MarketDataProvider` interface, provenance, or gap detection | Add `market_data.py` providers (Binance public REST, Alpha Vantage, Polygon, CSV, labeled Synthetic) + gap detection + DB caching | Done & Tested |
| **4** | **Advanced Replay** | Single-trade replay only; no MFE/MAE, date range, multi-trade, or saved chart configs/drawings | Add MFE/MAE from candles, multi-trade date-range replay (`/multi`), execution-leg markers, saved configs API (`/configs`) | Done & Tested |
| **5** | **Advanced Backtesting** | No order cancel, partial close, gap-aware SL fill, margin check, or contract multiplier | Add cancel pending order, partial close, gap-aware SL (`bar_open`), margin validation, multipliers, session analytics | Done & Tested |
| **6** | **Real Broker Sync** | Only Binance `test_connection`; no pagination, incremental sync, dedup, or sync logs | Upgraded Binance, Bybit, Zerodha, Upstox, IBKR with allowlists, redaction, pagination (`Binance /myTrades`), honest status reports | Done & Tested |
| **7** | **AI Intelligence** | No date/account filters, user-defined auto-tag rules, or pre-market planner | Add custom auto-tagging rules CRUD + apply (`/auto-tag-rules`) and grounded pre-market planner (`/pre-market-plan`) | Done & Tested |
| **8** | **Production Readiness** | No server-side entitlement checks | Add `entitlements.py` server-side enforcement + comprehensive regression test suite (`test_audit_upgrades.py`) | Done & Tested |
