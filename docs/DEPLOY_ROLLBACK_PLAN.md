# EdgeLedger Deployment & Rollback Plan (`feat/phase1-8-hardening` → `main`)

## 1. Pre-Merge Verification Snapshot
- **Feature Branch:** `feat/phase1-8-hardening`
- **Preview Deployment:** `https://edgeledger-byym49ete-disha3.vercel.app`
- **Isolated Neon Preview Branch:** `preview/feat/phase1-8-hardening` (`br-broad-river-bnptmjun`)
- **Production Branch (`main`):** Untouched at `6f389ea` (`https://edgeledger-ruby.vercel.app`)
- **Production Neon Branch:** `production` (`br-old-night-bn0o9f9n`) — `alembic_version = bf228c7421fd`, 30 ORM tables + `alembic_version`, 0 missing tables/columns, demo user and 62 trades intact.

## 2. Deployment Steps (Execute Only After Approval)
1. **Create a Neon safety snapshot/branch** before merging:
   ```bash
   neon branches create --project-id rapid-king-87466782 --name backup-pre-hardening-2026-12-26
   ```
2. **Merge `feat/phase1-8-hardening` into `main`** via GitHub Pull Request or local merge:
   ```bash
   git checkout main
   git pull origin main
   git merge --no-ff feat/phase1-8-hardening
   git push origin main
   ```
3. **Wait for Vercel Production Deployment** to reach `READY` (~60s). Zero destructive DB migrations are required (`bf228c7421fd` matches all ORM models).
4. **Post-Deploy Smoke Test:**
   - `GET https://edgeledger-ruby.vercel.app/health` → confirm `{"status":"ok","database":"postgresql"}`
   - Sign in with the isolated synthetic demo account (`sandbox.demo@edgeledger.app`) and verify `/dashboard`, `/trades`, `/replay` (MFE/MAE), `/ai`, and `/accounts`.
   - Optionally call `POST /api/v1/accounts/{id}/reconcile/fix` on the two existing `[DEMO]` accounts to align the historical `$4.53`/`$5.56` open-trade cost offset in `current_balance` with realized-only accounting.
   - Verify `GET /api/v1/accounts/{id}/reconcile` reports `is_reconciled: true`.

## 3. Rollback Plan (< 2 Minutes)
1. **Instant Application Rollback (Vercel):**
   - Open Vercel → `edgeledger` → **Deployments** → select previous READY production deployment (`6f389ea`, `dpl_8oEnxApMAjCiFAH1rKeSRxweWo2N`) → **Promote to Production** (instant, zero rebuild).
2. **Git Revert (if reverting on `main`):**
   ```bash
   git checkout main
   git revert -m 1 HEAD
   git push origin main
   ```
3. **Database Rollback (only if ever mutated):**
   - Neon point-in-time restore or switch endpoint to `backup-pre-hardening-2026-12-26`.
