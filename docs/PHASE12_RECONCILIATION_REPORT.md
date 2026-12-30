# Phase 12 — Financial Integrity v2 Reconciliation & Security Audit Report

**Branch:** `feat/financial-integrity-v2` (isolated from `main` — production database untouched)  
**Alembic Migration:** `d42b8e1f9a04` (revises `c91a4f7e2b31`)  
**Status:** Ready for review & approval before merge/production rollout  

---

## 1. Defects Identified & Fixed (12/12)

| # | Area | Defect Found | Phase 12 Fix | Regression Test |
|---|---|---|---|---|
| 1 | **Canonical MT5 Execution Ledger** | Deals were pre-aggregated client-side; no canonical raw deal table existed, and balance/deposit/withdrawal/credit/charge/commission deals were silently skipped. | Added `broker_deals` table (`UniqueConstraint(account_id, broker_code, broker_deal_id)`) and `ingest_canonical_broker_deals()` storing all trading + cash-flow deals permanently. | `test_1_to_5_canonical_mt5_lifecycle_long_held_cashflow_and_reconciliation` |
| 2 | **Position Lifecycle Reconstruction** | Partial closes created duplicate separate rows with double-counted entry commissions; `INOUT` reversals dropped residual opposite legs; `OUT_BY` was unhandled. | Added `reconstruct_position_lifecycle()` handling open, scaling-in (weighted avg), partial close (FIFO + proportional commission/fee/swap allocation), full close, `OUT_BY`, and `INOUT` reversal splitting. | `test_1_to_5_...`, `test_2_inout_reversal_splits_into_close_and_opposite_open_segment` |
| 3 | **Idempotent Upserts & DB Dedup** | `trades.dedup_hash` was non-unique; `account_transactions` lacked `external_id`/`dedup_hash`; re-syncing could overwrite user notes/tags. | Added `UniqueConstraint` on `broker_deals`, `account_transactions`, `trades`, and `trade_executions` (migration `d42b8e1f9a04`). In-place upsert preserves `notes`, `strategy_id`, `emotions`, `mistakes`, `trade_rating`, and tags. | `test_3_db_level_unique_constraints_enforce_no_duplicates` |
| 4 | **Durable Incremental Sync** | Agent reset `last_since` to `now - 2d`, dropping closed trades opened > 2 days earlier (`if not ins: continue`). | Server persists canonical `broker_deals` permanently and returns `sync_cursor_at` + `oldest_open_position_at` on `/heartbeat` & `/ingest`. Agent v3.0 batches canonical deals (100/request) and sends heartbeat first. | `test_1_to_5_...` (40-day-old position closed incrementally with exit-only deal!) |
| 5 | **Cash-Flow & P&L Reconciliation** | Broker balance/deposit/withdrawal/credit/charge deals were ignored; `reports.py` & `calendar_journal.py` added signed `swap_charges` incorrectly to cost totals. | Cash-flow deals map idempotently into `account_transactions`. Added `GET /api/v1/brokers/connections/{conn_id}/reconcile` reconciling initial balance, deposits, withdrawals, fees, adjustments, commissions, swaps, broker-reported realized P&L, and broker balance drift. Fixed swap cost sign convention (`abs(comm) + abs(fee) - swap`). | `test_1_to_5_...` |
| 6 | **Strict MT5 Account Identity** | Bridge agent only logged a `[WARN]` if MT5 Desktop login/server differed, risking cross-account ledger pollution. | `/heartbeat` and `/ingest` validate reported `login`/`server` strictly against encrypted connection credentials and reject mismatches with **HTTP `409 Conflict`**. | `test_6_strict_mt5_account_identity_validation_rejects_mismatch` |
| 7 | **Calendar & Reports Timezone Logic** | Calendar grouped by UTC `entry_time` while daily journal used UTC `entry_time` vs `exit_time`; reports used naive UTC `hour`/`weekday`/`month`. | Centralized `to_local_dt` & `local_day_bounds_utc` helpers using `ZoneInfo(user.preferences.timezone)`. Calendar, daily journal, reports, and dashboard now consistently bucket realized P&L by **close date in user timezone**. | `test_7_and_8_timezone_calendar_reports_and_multicurrency_fx` |
| 8 | **Multi-Currency Portfolio Aggregation** | Dashboard, reports, and calendar summed raw balances/P&L across USD/INR/EUR accounts with zero FX conversion. | Shared module-level `REFERENCE_FX_RATES_TO_USD` converts `initial_balance`, cash flows, `gross_pnl`, `net_pnl`, costs, and unrealized P&L into `reporting_currency`, explicitly exposing `mixed_currencies` and `fx_rates_source: "reference_rates_usd"`. | `test_7_and_8_timezone_calendar_reports_and_multicurrency_fx` |
| 9 | **Backtesting Margin Reservations** | `place_order` checked only single-order margin against total balance, ignoring open positions and pending orders; `step_session` skipped fill-time buying-power checks. | Added `leverage` + `reserved_margin` columns on `simulated_orders` and `simulated_trades`, `compute_aggregate_reserved_margin()`, aggregate free-margin checks on `place_order`, and fill-time re-check (`rejected_margin`) in `step_session`. Exposes `used_margin`, `pending_order_margin`, `free_margin`, and `margin_level_pct`. | `test_9_backtesting_aggregate_margin_reservation` |
| 10 | **Replay Coverage & MFE/MAE Labeling** | `compute_mfe_mae` silently fell back to the closest unrelated bar (possibly years away) when real candles didn't cover the trade window. | Defaulted `allow_closest_fallback=False`; returns `mfe=None, mae=None, status="insufficient_coverage"` when real candles don't overlap `[entry_time, exit_time]`. Clearly labels `verified_ohlcv`, `partial_bar_estimate`, `synthetic_estimate`, or `insufficient_coverage` with `candle_coverage`. | `test_10_replay_candle_coverage_and_honest_mfe_mae` |
| 11 | **Bridge Key Security & MetaApi Isolation** | Live `el_br_...` keys could be passed in GET query strings (leaking to logs); shared `METAAPI_TOKEN` lookup matched by `(login, server)` across all tenants. | Blocked `el_br_...` in GET query strings (`HTTP 400`); added secure `POST /mt5-agent` & `POST /mt-ea` with `Cache-Control: no-store, private`; updated frontend to use POST. Added `bridge_key_prefix` lookup, MetaApi `EL:{tenant_id}:` scoping, and cross-tenant claim guard (`HTTP 403` on `PUT`). | `test_11_bridge_key_url_block_post_download_and_metaapi_tenant_isolation` |
| 12 | **Email Delivery & Auth Security** | SMTP env vars existed but zero emails were sent; password reset didn't revoke active refresh tokens; older unused tokens stayed valid. | Created `email_service.py` (STARTTLS/SSL, honest `sent`/`unconfigured`/`failed` status), wired into `register`, `resend-verification`, `forgot-password`, `reset-password`, and new `change-password`. Invalidates stale unused tokens and revokes **all active refresh tokens** on password reset/change. | `test_12_email_delivery_status_and_reset_revokes_refresh_tokens` |

---

## 2. Verification Summary

- **Backend tests:** `54/54` passing (`pytest -v`, including all 9 new Phase 12 regression tests).
- **Frontend verification:** `npm run typecheck && npm run build` passing (`31/31` routes, zero TS errors).
- **Alembic migration rehearsal (`d42b8e1f9a04`):** Tested `upgrade head → current → downgrade -1 → upgrade head` on an isolated temporary SQLite database.

---

## 3. External Credentials Required (Optional / Production)

- **SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`):** Required for live email verification and password reset delivery (currently honestly reported as `unconfigured`).
- **MetaApi Cloud (`METAAPI_TOKEN`):** Required only for Mode 1 zero-PC MT5 cloud sync.
- **Live FX Provider:** Multi-currency aggregation currently uses explicitly labeled `reference_rates_usd` (never disguised as a live FX feed).

---

## 4. Production Release Checklist (HOLD — Awaiting Approval)

1. Do **not** merge `feat/financial-integrity-v2` into `main` until approved.
2. Before production migration: create a fresh Neon safety backup branch.
3. Run `alembic upgrade head` (`c91a4f7e2b31 → d42b8e1f9a04`) against a cloned Neon preview branch first and verify zero constraint violations on existing `trades` / `account_transactions` / `trade_executions` rows.
4. Once preview checks pass and approval is granted, apply migration to production Neon and merge `feat/financial-integrity-v2` → `main`.
5. Run a read-only reconciliation check on existing accounts via `GET /api/v1/brokers/connections/{conn_id}/reconcile`.
6. Upgrade local Windows MT5 agent to v3.0 (via **Bridge & Setup → Download MT5 Python Agent**) to enable canonical raw deal & cash-flow syncing.
