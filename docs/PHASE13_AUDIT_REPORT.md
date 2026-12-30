# Phase 13 — Financial Integrity, Security & Broker Synchronization Hardening Audit

**Branch:** `feat/phase13-reliability` (branched from `main` at `26fddac`; **NOT merged into `main`**)  
**Alembic Head (Preview):** `e53c9f2a1b08` (revises `d42b8e1f9a04`)  
**Alembic Head (Production):** `d42b8e1f9a04` (untouched)  

> **Privacy notice:** Private account identifiers, broker login IDs, account names, and private balance/P&L figures are intentionally excluded from this public repository document.

---

## 1. Summary of All 10 Phase 13 Fixes

| # | Requirement | Root Cause / Change Implemented | Files |
|---|---|---|---|
| 1 | Prevent double-counting `initial_balance` with historical MT5 deposits | Added `effective_initial_balance(db, account)` returning `0` when canonical broker cash-flow deposit deals (`tx_type='deposit'`, `source LIKE '%_deal'`) exist, without mutating stored `initial_balance`. Wired into `recalculate_account_balance`, `get_initial_balance_and_flows`, and `build_broker_reconciliation_report`. | [helpers.py](../backend/app/api/v1/helpers.py), [mt5_ledger_service.py](../backend/app/services/mt5_ledger_service.py) |
| 2 | Replace wall-clock sync cursors with committed broker-deal timestamps & ticket IDs; resumable batches | `ingest_canonical_broker_deals` queries DB `broker_deals` ordered by `(executed_at DESC, broker_deal_id DESC)` and returns `last_committed_deal_at` / `last_committed_deal_id`. Bridge Agent **v3.1** fetches from committed cursor minus 5-minute overlap (or `oldest_open_position_at - 1d`), sends `sync_run_id` / `batch_index` / `batch_total` / `is_final_batch`, and retries transient failures with exponential backoff. | [mt5_ledger_service.py](../backend/app/services/mt5_ledger_service.py), [brokers.py](../backend/app/api/v1/brokers.py), [mt_bridge_service.py](../backend/app/services/mt_bridge_service.py) |
| 3 | Never report sync success when any batch failed | Server rejects marking `last_sync_at` or `ok=True` when `had_batch_failures=True` or `is_final_batch=False`; records `partial` / `in_progress` sync log and retains `pending_sync_run`. Agent v3.1 prints `[ERROR] Sync incomplete` and exits non-zero on `--once`. | [brokers.py](../backend/app/api/v1/brokers.py), [mt_bridge_service.py](../backend/app/services/mt_bridge_service.py) |
| 4 | Mandatory MT5 `login` & `server` identity validation | `_validate_mt5_account_identity(..., require_identity=True)` returns **HTTP `422`** when `account_metrics`, `login`, or `server` is missing on MT5 `/heartbeat` or `/ingest`, and **HTTP `409`** when connection credentials are unbound or mismatched. | [brokers.py](../backend/app/api/v1/brokers.py) |
| 5 | Immediate access AND refresh token revocation on password changes/resets | Added `users.token_version` & `users.password_changed_at`. Embedded `tv` claim in both access and refresh tokens. Incremented `token_version` and revoked all active `auth_tokens` on `/change-password`, `/reset-password`, and new `/logout-all`. `get_current_user` rejects stale `tv` or `iat < password_changed_at` immediately with **HTTP `401`**. | [entities.py](../backend/app/models/entities.py), [security.py](../backend/app/core/security.py), [deps.py](../backend/app/core/deps.py), [auth.py](../backend/app/api/v1/auth.py) |
| 6 | Open & partial position commissions, fees, and swaps deducted from broker balance | Added `compute_open_position_costs(db, account_id, trades)` summing `abs(comm) + abs(fee) - swap` for canonical `open` positions (while keeping realized `net_pnl = 0`) and unallocated remaining-leg costs for `partial` canonical positions from `broker_deals`. Reconciled identically in both `recalculate_account_balance` and `build_broker_reconciliation_report`. | [helpers.py](../backend/app/api/v1/helpers.py), [mt5_ledger_service.py](../backend/app/services/mt5_ledger_service.py) |
| 7 | Execution deduplication scoped to `(account_id, broker_code, external_exec_id)` | Added `account_id` (FK, indexed) and `broker_code` to `trade_executions`. Replaced `uq_trade_exec_user_ext` with `uq_trade_exec_scope (account_id, broker_code, external_exec_id)`. Updated canonical upsert and legacy bridge lookups to scope by `(account_id, broker_code, external_exec_id)`. | [entities.py](../backend/app/models/entities.py), [e53c9f2a1b08_phase13_reliability_hardening.py](../backend/alembic/versions/e53c9f2a1b08_phase13_reliability_hardening.py), [mt5_ledger_service.py](../backend/app/services/mt5_ledger_service.py), [brokers.py](../backend/app/api/v1/brokers.py) |
| 8 | Scrub private financial info & account identifiers from public docs | Redacted private account label, login ID, and financial amounts from `docs/PHASE12_RECONCILIATION_REPORT.md` and verified zero leaks across `docs/` and `README.md`. | [PHASE12_RECONCILIATION_REPORT.md](PHASE12_RECONCILIATION_REPORT.md) |
| 9 | Block public synthetic sandbox from real brokerage connections | Added `is_sandbox_demo_user(user)` and enforced **HTTP `403`** across `POST /connections`, `PUT /connections/{id}`, `bridge-key`, `import-statement`, `test`, `sync`, and `refresh-token`. | [deps.py](../backend/app/core/deps.py), [brokers.py](../backend/app/api/v1/brokers.py) |
| 10 | Reconciliation verification without fabricated adjustments | Read-only production inspection confirmed canonical broker deals (`75` cash-flow deals, `48` canonical deposit deals) plus realized closed P&L reconcile cleanly once `effective_initial_balance` eliminates the manual baseline double-count. **No fabricated adjustments, no lost journal notes, and zero duplicate executions.** Final live balance sign-off stays pending until v3.1 deployment and user approval. | [mt5_ledger_service.py](../backend/app/services/mt5_ledger_service.py) |

---

## 2. Verification Results

- **Backend Automated Tests (`pytest -q`):** **`64 / 64` passed** (all 55 prior tests + 9 new Phase 13 regression test functions in `tests/test_phase13_reliability.py`, covering all 10 items).
- **Two Existing Tests Updated for Strict MT5 Identity:** `test_realtime_brokers.py` and `test_vantage_mt5.py` now supply matching `account_metrics.login` / `server`, reflecting mandatory Phase 13 identity enforcement.
- **Bug Caught During Test Run & Fixed:** `build_broker_reconciliation_report` previously summed open-position entry commissions inside `broker_realized_net`, creating a false `pnl_drift` equal to `open_position_costs`. Fixed by adding `open_position_costs` back to obtain true `broker_realized_net` (`pnl_drift = 0.00`).
- **Alembic Rehearsal (SQLite):** `upgrade head (e53c9f2a1b08) → downgrade -1 (d42b8e1f9a04) → upgrade head (e53c9f2a1b08)` passed cleanly.
- **Isolated Neon PostgreSQL 18 Rehearsal:** Reused existing preview branch `preview/feat/financial-integrity-v2` (`br-royal-butterfly-bni54wg8`, because the Neon Free plan is at its 10/10 branch limit; production `br-old-night-bn0o9f9n` and backup `backup-pre-phase12-2026-12-30` were NOT modified):
  - `alembic_version = e53c9f2a1b08`
  - `null_acct_execs = 0` (`2,018` execution rows backfilled cleanly)
  - `pg_constraint`: `uq_trade_exec_scope` active, `uq_trade_exec_user_ext` dropped
  - Production read-only pre-flight scan: **`0` duplicate groups** under `(account_id, broker_code, external_exec_id)`, **`0` orphan executions**.
- **Public Docs Leak Scan:** `git grep` confirmed zero exposed account IDs, login IDs, or private P&L/balance values across `docs/` and `README.md`.

---

## 3. Rollback Plan (After Future Approval)

1. **Application rollback:** Revert Vercel production deployment to the prior commit (`26fddac`). Schema changes in `e53c9f2a1b08` are additive/non-destructive for user data.
2. **Schema rollback (only if required):** Run `alembic downgrade d42b8e1f9a04` (drops `uq_trade_exec_scope`, restores `uq_trade_exec_user_ext`, drops `ix_trade_executions_account_id`, `account_id`, `broker_code`, `password_changed_at`, and `token_version` without affecting `trades`, `broker_deals`, `account_transactions`, or journal notes).

---

## 4. Pending User Approval

Production (`main` and Neon `br-old-night-bn0o9f9n`) has **NOT** been modified. Awaiting your approval to:
1. Run `e53c9f2a1b08` on production Neon (`br-old-night-bn0o9f9n`).
2. Merge `feat/phase13-reliability` into `main` and deploy to Vercel production.
3. Verify production `/brokers/connections/{conn_id}/reconcile` shows `initial_balance_double_count_prevented: true`, `is_reconciled: true`, and `balance_drift: 0.00`.
4. Download **Bridge Agent v3.1** (adds per-batch retry, committed deal cursors, and strict failure reporting) for ongoing live sync.
