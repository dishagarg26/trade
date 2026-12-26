# Phase 9 Application & Database Rollback Plan (Zero Data Loss)

## Strategy: Expand-and-Contract (Strictly Additive Schema)

Phase 9 migration `c91a4f7e2b31` (`revises: bf228c7421fd`) is **100% additive**:
- Adds two columns to `trade_attachments` with safe defaults (`storage_provider DEFAULT 'local'`, `storage_key DEFAULT ''`).
- Adds four brand-new tables (`background_jobs`, `broker_sync_logs`, `stripe_webhook_events`, `share_invitations`).
- Drops, renames, or alters **zero** existing columns or rows.

**Key guarantee:** The previous production application (`main` @ `3c62edc`, Vercel deployment `dpl_HUN3oGtmed2cWjmhzS6XijXoNb6S`) continues to run cleanly **against the migrated `c91a4f7e2b31` schema** without rolling back the database or losing any new users, trades, attachments, or payments created after launch!

## Rollback Scenario 1 — Application Regression (PREFERRED, Zero Data Loss)

Use this for any UI bug, API regression, latency spike, or unexpected 5xx error after deploying Phase 9:

1. In Vercel (`edgeledger` project `prj_8PMSgup7ptCjOuLybyjcYtZNiWnj`), **Promote / Instant Rollback** to the previous `READY` production deployment:
   - `dpl_HUN3oGtmed2cWjmhzS6XijXoNb6S` (commit `3c62edc`).
2. **Do NOT drop tables or restore the Neon branch.** Leaving `c91a4f7e2b31` in place preserves 100% of:
   - Newly registered users & accounts
   - Newly logged / imported trades & executions
   - Any attachments, Stripe webhook events, broker sync logs, and share invitations created post-deploy
3. Verify health & login:
   - `GET https://edgeledger-ruby.vercel.app/health` → `200`, `database: "postgresql"`
   - Sign in and confirm dashboard KPIs and new records appear intact.
4. Revert on Git `main` (`git revert -m 1 <merge_sha>`) when ready so future pushes stay aligned with the rolled-back release.

## Rollback Scenario 2 — Migration Failure During Rollout

Because `c91a4f7e2b31` runs inside PostgreSQL transactional DDL, any failure during `alembic upgrade head` **automatically rolls back cleanly** with zero partial schema changes.

If manual cleanup is ever required **before** Phase 9 traffic writes new rows:
1. Confirm `SELECT count(*) FROM background_jobs`, `broker_sync_logs`, `stripe_webhook_events`, `share_invitations` are all `0`.
2. Run `alembic downgrade bf228c7421fd` **only if zero rows exist** in the new tables.

## Rollback Scenario 3 — Catastrophic Data Corruption (Last Resort)

1. Take a safety snapshot/branch of the **current** `production` branch first (for forensics and exporting any post-deploy user records via `pg_dump` or Neon SQL).
2. Restore/point-in-time recover from the pre-Phase-9 Neon backup branch created immediately prior to merge (e.g. `backup-pre-phase9-<date>`).
3. Replay/merge any legitimate post-deploy `users` / `trades` / `account_transactions` exported in step 1 so zero customer records are lost.

## Pre-Merge Production Checklist (When Approved)

1. Create fresh Neon backup branch: `neon branches create --project-id rapid-king-87466782 --name backup-pre-phase9-YYYY-MM-DD --parent production`
2. Run `alembic upgrade head` against `production` **before** merging/promoting Phase 9 traffic (`AUTO_CREATE_SCHEMA` is `false` in production).
3. Verify `alembic_version == ['c91a4f7e2b31']` and existing row counts match.
4. Merge `feat/production-integrations` into `main` and verify Vercel production `READY`.
5. Run read-only smoke tests (health, login, dashboard, reconciliation, replay, `/sharing`, `/system/integrations`).
