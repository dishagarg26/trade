# Phase 14 — Final Pre-Production Audit Report

**Branch:** `feat/mt5-market-data` (branched from `main` at `579a85b`; **NOT merged into `main`**)  
**Alembic Head (Preview `br-royal-butterfly-bni54wg8`):** `f64d0a3b2c19` (revises `e53c9f2a1b08`)  
**Alembic Head (Production `br-old-night-bn0o9f9n`):** `e53c9f2a1b08` (**untouched; `0` Phase 14 tables present**)  

> **Privacy Notice:** No account login IDs, passwords, bridge keys, or private account balance/P&L values are recorded in this document.

---

## 1. Live Vantage MT5 Terminal Parity Verification (Strictly Read-Only)

Verified directly against the live **`VantageMarkets-Live 15`** MT5 desktop terminal via the official `MetaTrader5` Python library (**1,476 symbols discovered**, **zero trades executed**):

| Exact Broker Symbol | Digits | Contract Size | Spread (pts) | Live Bid | Live Ask | `ask - bid` Parity | Timeframes Verified (`M1..MN1`) |
|---|---:|---:|---:|---:|---:|---:|---|
| `EURUSD` | `5` | `100,000.0` | `14` | `1.06067` | `1.06081` | `0.00014` (`14 pts` exact) | **21 / 21** real OHLCV bars |
| `XAUUSD` | `2` | `100.0` | `25` | `3536.83` | `3537.08` | `0.25` (`25 pts` exact) | **21 / 21** real OHLCV bars |
| `XAUUSD.crp` | `3` | `100.0` | `210` | `3536.85` | `3537.06` | `0.210` (`210 pts` exact) | Exact suffix & 3-digit precision preserved |
| `XAUUSD247` | `2` | `1.0` | `21` | `3536.85` | `3537.06` | `0.21` (`21 pts` exact) | Exact suffix & contract size `1.0` preserved |

---

## 2. All 10 Audit Items Verification Matrix

| # | Audit Requirement | Result | Evidence / Fix Applied |
|---|---|---|---|
| 1 | Live Vantage MT5 bid/ask/spread & historical candle parity (`XAUUSD`, `EURUSD`) | **PASS** | Direct read-only probe against `VantageMarkets-Live 15` matched exact bid, ask, spread, digits, contract sizes, suffixes, and **21/21** timeframes (`M1..MN1`). |
| 2 | Live chart updates without page refresh | **PASS** | Binance tab streams direct WSS `@kline_*` + `@ticker`; MT5 tab uses adaptive `2.5s` live quote polling (pausing when hidden) without page refresh. |
| 3 | All supported timeframe switches (`M1..MN1`) | **PASS** | Verified all 21 MT5 timeframes return real OHLCV bars on `EURUSD` and `XAUUSD`, plus normalized aliases `M1..MN1` in `test_timeframes_m1_to_mn1_and_asset_classification`. |
| 4 | Real-data Trade Replay & Backtesting | **PASS** | `replay.py` reads directly from collision-free `mt5_candles`, calculates verified MFE/MAE (`is_synthetic: false`), detects cached `mt5_ticks`, and `backtesting.py` freezes immutable snapshots from exact broker symbols. |
| 5 | Stale-feed detection & automatic recovery | **PASS** | Verified `live` (≤15s) → `stale` (>15s) → `disconnected` (>60s) → immediate recovery back to `live` on fresh quote in `test_audit_connection_scoping_db_throttle_stale_recovery_and_sync_isolation`. |
| 6 | Full `(user_id, connection_id, broker_server, symbol)` scoping | **FIXED & PASS** | Replaced 8-char `mt5:{user_id[:8]}` `market_candles` approach with dedicated **`mt5_candles`** table (`uq_mt5_candle_scope`) and added non-nullable `connection_id` + updated unique constraints (`uq_mt5_inst_scope`, `uq_mt5_tick_scope`) on `mt5_instruments` & `mt5_ticks`. Verified two connections for the **same user** storing `EURUSD` never collide. |
| 7 | Protect Neon storage & Vercel request limits | **FIXED & PASS** | Live 1.5–2s quotes update Redis/memory cache immediately; **PostgreSQL DB writes throttled to at most once per 30s per connection** (~95% fewer Neon writes). Added automatic retention caps (**5,000 ticks/symbol**, **10,000 bars/series**). Agent v4.0 caps initial symbol discovery to 500 priority/Market-Watch symbols and skips unchanged quote POSTs (10s keepalive). Frontend pauses polling when tab is hidden (`visibilitychange`). |
| 8 | Market data failures cannot interrupt trade sync | **PASS** | Separate `/api/v1/mt5-market/*` router, separate `mt5_*` tables, separate Agent v4.0 daemon thread (`_mt5_lock`), and regression test verifying HTTP `409` market failure leaves `trading_accounts.current_balance` untouched. |
| 9 | Desktop & mobile layouts | **PASS / VERIFIED** | Checked responsive grid layouts (`grid-cols-1 lg:grid-cols-4`, `grid-cols-2 sm:grid-cols-3 lg:grid-cols-6`, `overflow-x-auto`) + Next.js production build across all **`31 / 31` routes**. |
| 10 | Zero production data modifications | **PASS** | Verified `br-old-night-bn0o9f9n` remains at `alembic=e53c9f2a1b08`, `p14_tables=0`, `trades=1,203`, `execs=2,438`, `deals=2,357`, `txs=76`. |

---

## 3. Automated Checks Summary

- **Backend pytest (`pytest -q`):** **`71 / 71` passed**
- **Frontend `tsc --noEmit && next build`:** **`31 / 31` routes compiled cleanly**
- **Alembic SQLite rehearsal (`f64d0a3b2c19`):** `upgrade head → downgrade -1 → upgrade head` **passed**
- **Neon PG 18 preview rehearsal (`br-royal-butterfly-bni54wg8`):** `mt5_instruments`, `mt5_candles`, `mt5_ticks` created cleanly with all scoped unique constraints

---

## 4. Rollback Plan & Merge Hold

- **Production merge status:** **HELD** pending your explicit approval.
- **Rollback:** `alembic downgrade e53c9f2a1b08` cleanly drops only `mt5_ticks`, `mt5_candles`, and `mt5_instruments` with zero impact on Phase 1–13 financial data.
