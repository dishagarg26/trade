# Phase 12 — Isolated Pre-Production Verification & Reconciliation Report

**Branch:** `feat/financial-integrity-v2` (isolated from `main` — production untouched)  
**Alembic Head (Preview):** `d42b8e1f9a04` (revises `c91a4f7e2b31`)  
**Alembic Head (Production):** `c91a4f7e2b31` (unchanged; `broker_deals` absent)  

---

## 1. Neon Branches & Backup Verification

| Role | Branch Name | Branch ID | State | Notes |
|---|---|---|---|---|
| **Production (untouched)** | `production` | `br-old-night-bn0o9f9n` | `ready` | `alembic=c91a4f7e2b31`, `trades=1,009`, `broker_deals=ABSENT` |
| **Fresh Backup Snapshot** | `backup-pre-phase12-2026-12-30` | `br-dawn-band-bn7tyau6` | `ready` | Created at `parent_lsn: 0/24FAEC0` (`no_compute: true`) |
| **Preview Rehearsal Branch** | `preview/feat/financial-integrity-v2` | `br-royal-butterfly-bni54wg8` | `ready` | Migrated to `d42b8e1f9a04` with all 4 PostgreSQL unique constraints |

> **Honest plan limitation note:** Calling Neon `update_branch(..., protected=true)` returned `HTTP 422: Protected branches aren't available on your current plan`. Both branches are isolated from production, and no destructive commands were run.

---

## 2. Critical Bug Caught & Fixed During Preview Audit (v2.0 → v3.0 Upgrade Dedup)

Auditing the real 1,009 historical MT5 rows on `preview/feat/financial-integrity-v2` revealed:
- **1,009 / 1,009 (100%)** existing trades were imported by Bridge Agent **v2.0** with `external_id = "mt5-deal-<exit_ticket>"` (and `notes = "MT5 position #<pos_id> (deals: <in>,<out>)"`).
- Without an upgrade bridge, Bridge Agent **v3.0** (which keys canonical positions as `"mt5-pos-<pos_id>"`) would have computed different `dedup_hash` values and **duplicated all 1,009 trades** (doubling realized P&L) and doubled `trade_executions` (`2,018` → `4,036`).

### Fix Applied (on `feat/financial-integrity-v2`)
1. **`mt5_ledger_service.py`:** Before inserting a canonical `mt5-pos-<pos_id>` trade, checks existing `(account_id, user_id)` rows for legacy `mt5-deal-<deal_id>`, `mt5-open-<pos_id>`, or `MT5 position #<pos_id> ` in `notes`. Upgrades the row **in place** to canonical `external_id`/`dedup_hash`, **preserves** user notes/strategy/tags/emotions/mistakes/ratings, and replaces legacy synthetic `:in`/`:out` `trade_executions` with canonical `mt5:deal:<deal_id>` rows.
2. **`brokers.py` (v2.0 Coexistence):** In legacy `_persist_normalized_trades`, if an old v2.0 agent re-sends `mt5-deal-<ticket>` for a trade already upgraded to canonical `mt5:deal:<ticket>`, it skips it as a duplicate (`imported_count=0, skipped_duplicates=1`).
3. **Regression Test Added:** `test_v2_to_v3_upgrade_and_coexistence_zero_duplicates_preserves_metadata` verifies zero trade duplication, exact execution count (2, not 4), preserved strategy/tag/note/rating, no double-counted balance, and v2.0 post-upgrade coexistence.

---

## 3. Preview Migration & Existing Data Preservation Results

| Table | Before Migration | After Migration (`d42b8e1f9a04`) | Preserved? |
|---|---|---|---|
| `users` | `1` | `1` | YES |
| `trading_accounts` | `1` (`[REDACTED_ACCOUNT]`) | `1` (`[REDACTED_ACCOUNT]`) | YES |
| `trades` | `1,009` | `1,009` | YES |
| `trade_executions` | `2,018` | `2,018` | YES |
| `strategies` | `3` | `3` | YES |
| `tags` | `12` | `12` | YES |
| `journal_entries` | `2` | `2` | YES |
| `broker_connections` | `1` | `1` | YES |
| `broker_deals` (new) | N/A | `0` (ready for v3.0 canonical ingest) | YES |

### PostgreSQL Unique Constraints Verified on Preview Clone
- `uq_broker_deal_identity` on `broker_deals` (`account_id, broker_code, broker_deal_id`)
- `uq_account_tx_account_dedup` on `account_transactions` (`account_id, dedup_hash`)
- `uq_trades_account_dedup` on `trades` (`account_id, dedup_hash`)
- `uq_trade_exec_user_ext` on `trade_executions` (`user_id, external_exec_id`)
- Pre-migration duplicate scan: **`0` duplicate trades**, **`0` duplicate executions**.

---

## 4. Broker Statement Reconciliation Audit (Private Values Redacted)

| Metric | Value | Source / Audit Explanation |
|---|---|---|
| Account / Broker | `[REDACTED_ACCOUNT]` · `VantageMarkets-Live 15` (login `[REDACTED_LOGIN]`, USD) | Live snapshot from Bridge Agent v2.0 |
| Historical Trades (Oct 1 – Dec 21, 2026) | `1,009` closed (`0` open, `0` partial) | 100% carry `MT5 position #<id>` for seamless v2→v3 upgrade |
| Realized Gross P&L | `[REDACTED_AMOUNT]` | Sum of `gross_pnl` across 1,009 closed trades |
| Commissions / Fees / Swaps | `[REDACTED_AMOUNT]` | Verify against broker statement when canonical raw deals import |
| Realized Net P&L | `[REDACTED_AMOUNT]` | Exact match with `gross_pnl` (`$0.00` drift) |
| Initial Balance (Configured Baseline) | `[REDACTED_AMOUNT]` | Manually configured account baseline |
| Recorded `current_balance` | `[REDACTED_AMOUNT]` | Configured baseline + realized net P&L |
| `account_transactions` (Cash Flows) | `0` rows | **Gap:** Agent v2.0 ignored `DEAL_TYPE_BALANCE=2` deposits/withdrawals |
| Broker-Reported Balance / Equity | **`[REDACTED_AMOUNT]`** | Reported by MT5 `account_info()` (0 open positions) |
| **Explained Balance Drift** | **`[REDACTED_AMOUNT]`** | Caused by unimported MT5 deposits/withdrawals (and any deals older than 90d window) — **reconciles only once full canonical deal history imports** |

---

## 5. Verification Suite & Rollback Compatibility

- **Backend Tests:** **`55/55` passed** (`pytest -v`, including all 10 Phase 12 regression tests and `test_v2_to_v3_upgrade_and_coexistence_zero_duplicates_preserves_metadata`).
- **Frontend Build:** `npm run typecheck && npm run build` passed across all **`31/31` routes** (zero frontend changes needed after last build).
- **Rollback Compatibility:** Verified clean `upgrade head → downgrade -1 (c91a4f7e2b31) → upgrade head (d42b8e1f9a04)` on isolated SQLite rehearsal DB (including dropping `ix_account_transactions_dedup_hash` before `dedup_hash`). Also verified production app on `main` (`c91a4f7e2b31`) stays backward-compatible with additive columns/tables if a rollback of application code is ever needed while keeping new schema tables intact.

---

## 6. Pending Approval for Production Release

Production has **not** been modified (`alembic_version` still `c91a4f7e2b31`). Upon your approval:
1. Run `d42b8e1f9a04` migration on production Neon (`br-old-night-bn0o9f9n`).
2. Merge `feat/financial-integrity-v2` into `main` and deploy to Vercel.
3. Verify production `/health`, `/brokers`, and `GET /api/v1/brokers/connections/{conn_id}/reconcile`.
4. Download **Bridge Agent v3.0** and run `python edgeledger_mt5_agent.py --once` to confirm:
   - `trades_created=0` (zero duplicates on all 1,009 historical trades!)
   - `cash_flows_imported > 0` (imports historical MT5 deposits/withdrawals!)
   - `balance_drift` converges to `$0.00` against Vantage statement.
