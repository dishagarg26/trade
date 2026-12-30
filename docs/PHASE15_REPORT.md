# Phase 15 — Advanced Trading Journal, Progress Tracker & Trader Development System

**Branch:** `feat/advanced-trading-journal` (branched from `main` at `019a63d`)  
**Status:** Ready for Preview Review & Approval (**NOT merged into `main`**; production database untouched)  
**Alembic Revision:** `a75e1c4d3f20` (revises `f64d0a3b2c19`)

---

## 1. Modules Implemented

| # | Module | Backend Endpoints | Frontend Routes / Upgrades |
|---|--------|-------------------|----------------------------|
| 1 | **Progress Tracker** | `GET/POST/PATCH/DELETE /api/v1/progress/habits`, `POST /api/v1/progress/habits/{id}/toggle`, `GET /api/v1/progress/tracker` | `/progress` (Tracker tab: daily/weekly/monthly toggle, custom habits CRUD, weighted discipline score, streaks, 35-day heatmap calendar) |
| 2 | **Start My Day** | `PUT /api/v1/routines/daily/{YYYY-MM-DD}/start` | `/routines` (Start My Day tab: outlook, watchlist chips, trading plan, personal risk limits, 1–10 emotional readiness, mood chips, editable checklist) |
| 3 | **Daily Report Cards** | `GET /api/v1/routines/daily/{YYYY-MM-DD}`, `PUT /api/v1/routines/daily/{YYYY-MM-DD}/report-card`, `GET/POST/PUT /api/v1/routines/templates` | `/routines` (Daily Report Card tab: auto-populated real net/gross P&L, trades W/L, win rate, commissions & fees, duration, rule adherence %, risk breach alerts, best/worst trade links, versioned templates) |
| 4 | **Advanced Notebook** | `GET/POST/DELETE /api/v1/notebook/folders`, `GET/POST/PATCH/DELETE /api/v1/notebook/notes`, `POST /api/v1/notebook/notes/{id}/duplicate` | `/notebook` (nested folder tree with `parent_id`, favorites star/filter, tag chips/filter, duplication, versioned template starter, linked trade ID, 1.5s debounced autosave, safe `react-markdown` + `remark-gfm` rendering) |
| 5 | **End-of-Day Review** | `PUT /api/v1/routines/daily/{YYYY-MM-DD}/eod` | `/routines` (End-of-Day Review tab: planned vs actual, mistake & emotion chips, playbook adherence notes, 1–5 self-assessment stars, next-session prep) |
| 6 | **Advanced Playbooks** | `GET /api/v1/strategies/comparison` | `/strategies` (Setup Performance & Adherence Comparison bar chart + summary table alongside rule checklists & equity curves) |
| 7 | **Unified Trading Calendar** | `GET /api/v1/calendar` (enriched) | `/calendar` (habit count `X/Y`, `S`/`R`/`E` ritual completion pills, `D##` discipline score badge, clicks open `/routines?date=YYYY-MM-DD`) |
| 8 | **Progress Analytics** | `GET /api/v1/progress/analytics` | `/progress` (Analytics tab: discipline & habit trend line, mistake frequency bar chart, rule adherence vs profitability buckets, weekly/monthly summaries, timezone & `account_id` filters) |

---

## 2. Database Schema & Migration (`a75e1c4d3f20`)

Additive and idempotent — **zero destructive edits** to existing tables or MT5 reconciliation data:
- Added `journal_templates.version` (`INTEGER DEFAULT 1`) and `journal_templates.parent_template_id` (`VARCHAR(36)` nullable)
- Added `journal_entries.is_favorite` (`BOOLEAN DEFAULT false`)
- Created `trading_habits` (`ix_trading_habits_user_id`)
- Created `habit_logs` (`uq_habit_log_date`, `ix_habit_logs_user_date`)
- Created `daily_routines` (`uq_daily_routine_date`, FKs to `journal_templates` and `trades` with `ON DELETE SET NULL`)

### Verification Results
- **Backend pytest suite:** `73 passed, 1 warning` (all 72 prior tests + `backend/tests/test_phase15_journal.py`)
- **Frontend typecheck & build:** `tsc --noEmit` PASS, `next build` PASS (**33 / 33 routes**, including `/progress` and `/routines`)
- **SQLite Alembic rehearsal:** `upgrade head` (`a75e1c4d3f20`) → `downgrade -1` (`f64d0a3b2c19`) → `upgrade head` (`a75e1c4d3f20`) PASS
- **Neon PostgreSQL 18 Preview rehearsal (`br-royal-butterfly-bni54wg8`):**
  - Applied `a75e1c4d3f20` cleanly in a single transaction
  - Existing records preserved: `1,009 trades`, `2 journal_entries`, `3 journal_templates`
  - New tables live: `trading_habits`, `habit_logs`, `daily_routines`
- **Production Database (`br-old-night-bn0o9f9n`):** Verified **untouched** at `f64d0a3b2c19`
- **MT5 Sync & Phase 13 Reconciliation:** Zero files modified

---

## 3. Security & Data Isolation

- Every Phase 15 endpoint is gated by `get_current_user` and scoped strictly by `user_id`.
- Cross-user links rejected with HTTP `404` on:
  - Habit update/toggle/delete
  - Report-card `best_trade_id`, `worst_trade_id`, `report_template_id`
  - Notebook `parent_id`, `folder_id`, `trade_id`, `strategy_id`, `account_id`, `template_id`, and note duplicate/update/delete
- Rich-text Markdown is rendered exclusively through `react-markdown` + `remark-gfm` (zero `dangerouslySetInnerHTML` XSS exposure).
- Note: Private file attachments in production continue to honor existing Vercel Blob / S3 permanent-storage checks; unconfigured external services remain honestly labeled.

---

## 4. Rollback Plan

If needed after an approved production release:
1. Roll back application deployment in Vercel to `019a63d`.
2. Run `alembic downgrade f64d0a3b2c19` (cleanly drops `daily_routines`, `habit_logs`, `trading_habits`, `journal_entries.is_favorite`, `journal_templates.parent_template_id`, `journal_templates.version`).
3. No existing trading, broker, journal, or strategy records are altered during downgrade.

---

## 5. Production Merge Checklist (Awaiting Approval)

1. Confirm Vercel preview build for `feat/advanced-trading-journal` is `READY` and visually inspect `/progress`, `/routines`, `/calendar`, `/notebook`, and `/strategies`.
2. Upon explicit user approval:
   - Apply Alembic revision `a75e1c4d3f20` to production Neon `br-old-night-bn0o9f9n`.
   - Merge `feat/advanced-trading-journal` into `main` and push.
   - Verify production deployment `READY`, `/health`, and unchanged reconciliation (`balance_drift = 0.0000`).
