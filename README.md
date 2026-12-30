# EdgeLedger — AI-Powered Trading Journal & Quantitative Analytics SaaS

An original, full-stack, multi-asset trading journal, performance analytics, historical trade replay, backtesting simulator, and grounded AI coaching platform.

---

## Live Deployment & Links

| Resource | URL |
|---|---|
| **Live Web App (Production)** | https://edgeledger-ruby.vercel.app |
| **API Health Check** | https://edgeledger-ruby.vercel.app/health |
| **API Interactive Docs (Swagger)** | https://edgeledger-ruby.vercel.app/docs |
| **Broker Integrations (MT5 Bridge)** | https://edgeledger-ruby.vercel.app/brokers |
| **Live Market (Binance WS)** | https://edgeledger-ruby.vercel.app/live-market |
| **Mentor Sharing** | https://edgeledger-ruby.vercel.app/sharing |
| **GitHub Repository** | https://github.com/dishagarg26/trade |
| **Vercel Project Dashboard** | https://vercel.com/disha3/edgeledger |
| **Neon PostgreSQL Console** | https://console.neon.tech/app/projects/rapid-king-87466782/ |
| **Architecture & ER Diagram** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| **Phase 9 Integrations Guide** | [docs/PHASE9_INTEGRATIONS.md](docs/PHASE9_INTEGRATIONS.md) |
| **Phase 9 Rollback Plan** | [docs/PHASE9_ROLLBACK_PLAN.md](docs/PHASE9_ROLLBACK_PLAN.md) |
| **Phase 12 Reconciliation Report** | [docs/PHASE12_RECONCILIATION_REPORT.md](docs/PHASE12_RECONCILIATION_REPORT.md) |
| **Feature Gap Matrix** | [docs/GAP_MATRIX.md](docs/GAP_MATRIX.md) |

### Live Demo Workspace (Synthetic Data Only)
Anyone can register a private account at [`/register`](https://edgeledger-ruby.vercel.app/register), or explore immediately using the isolated **synthetic-only** sandbox account (zero real broker connections):
- **Email:** `sandbox.demo@edgeledger.app`
- **Password:** `SandboxDemo!2026`

> **Note:** Demo accounts and trades are flagged `is_synthetic_demo=true`, contain no real broker integrations, and are strictly isolated from private user workspaces.

---

## Production Stack
- **Frontend:** Next.js 15, TypeScript, Tailwind CSS, Recharts, Lightweight Charts, TanStack Table & Query, Zustand
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic, Pandas, NumPy
- **Database:** Neon Serverless PostgreSQL 16 (production) · SQLite (local development fallback)
- **Hosting:** Vercel Services (Beta) — unified Next.js + FastAPI deployment with automatic deploys from `main`
- **CI/CD & Containers:** GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), Docker Compose ([`docker-compose.yml`](docker-compose.yml)), Render Blueprint ([`render.yaml`](render.yaml))

---

## Quick Start (Local Development)

### 1. Backend (FastAPI + SQLAlchemy 2.0 + Alembic)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
API docs available at `http://localhost:8000/docs`.

### 2. Frontend (Next.js 15 + TypeScript)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

### 3. Docker Compose (PostgreSQL 16 + Redis 7 + Backend + Frontend)
```bash
cp .env.example .env
# Set strong SECRET_KEY, ENCRYPTION_KEY, POSTGRES_PASSWORD, and optional API keys
docker compose up --build -d
```

---

## Running Tests
```bash
cd backend
.venv/Scripts/python -m pytest -v
```
Current suite: **55/55 backend tests passing** (Phases 1–12, including math engine, cross-user isolation, storage security, job locking/retries, Stripe HMAC webhooks, IBKR Flex XML, mentor sharing, live Binance market data, canonical MT5 `broker_deals` ledger, `v2.0 → v3.0` zero-duplicate upgrade, aggregate backtesting margin reservations, candle-coverage-validated MFE/MAE, strict MT5 account identity validation, timezone/multi-currency reports, and SMTP email delivery status).

Frontend verification:
```bash
cd frontend
npm run typecheck && npm run build
```
Current build: **31/31 Next.js routes compiling cleanly** with zero TypeScript errors.

---

## Key Capabilities (Phases 1–12)
- **Aurora Quant High-Contrast UI**: Dark & light themes with layered aurora surfaces, solid high-contrast form controls (`--bg-input` + `color-scheme` + autofill overrides), color-coded sidebar sections, gradient KPI accent stripes, and multi-stop Recharts visuals.
- **Decimal-safe Trading Math Engine** (`backend/app/services/math_engine.py`): Exact FIFO execution reconstruction, partial closes, proportional commission allocation, position reversals, contract multipliers, FX conversion, cash-flow-neutral drawdown, Sharpe, Sortino, MFE/MAE, R-multiples, streaks, and holding durations.
- **Strict User-Level Data Isolation**: Every query is filtered by authenticated `user_id` (verified by cross-user isolation tests), plus SSRF URL allowlists (`backend/app/core/url_guard.py`).
- **Permanent Private Object Storage** (`backend/app/services/storage_service.py`): S3-compatible (AWS S3 / R2 / Neon Object Storage via pure stdlib SigV4) and Vercel Blob backends, magic-byte validation, private authenticated streaming, and automatic `HTTP 503` blocking of ephemeral `/tmp` writes in serverless production.
- **Redis Caching & Background Jobs** (`backend/app/core/cache.py`, `backend/app/services/job_queue.py`): Redis-accelerated caching, atomic rate limiting, persistent `background_jobs` queue with atomic concurrent claiming and exponential backoff retries (`scheduled_report`, `broker_sync`, `market_data_fetch`, `import_reconcile`).
- **Real-Time Live Market Dashboard** (`/live-market`, `backend/app/services/live_market_service.py`): Direct browser Binance Public Spot WebSocket (`wss://stream.binance.com:9443`) with stale-feed detection (`>15s`), automatic REST polling fallback, reconnect controls, Top-12 order book with exact spread bps, explicit `USDT` quote labeling, and read-only real-time unrealized P&L & live equity for open crypto positions (never mutating stored realized balances).
- **Grounded AI Assistant** (`backend/app/services/ai_service.py`): Computes all numerical answers from verified DB records before passing structured snapshots to an optional LLM (`LLM_PROVIDER=openai|anthropic|gemini|openai_compatible`). Includes NL filter extraction, clickable trade-level evidence chips, personalized daily/weekly/monthly review generation, and deterministic statistical fallback.
- **Trade Replay & Anti-Look-Ahead Backtesting**: TradingView Lightweight Charts candlestick replay (`SMA`, `EMA`, `RSI`, `MACD`, `Bollinger Bands`, `VWAP`, `ATR`), MFE/MAE markers, real-only market data fallback, symbol search, immutable backtest snapshots, gap-aware stop-loss execution, and margin checks.
- **Real-Time Broker Integrations & MT5 Bridge** (`/brokers`, `backend/app/services/broker_adapters/`, `backend/app/services/mt_bridge_service.py`): Strictly read-only, Fernet-encrypted adapters (`MT4`, `MT5`, `IBKR` Flex Web Service XML, `Binance` auto-symbol discovery, `Bybit V5`, `Zerodha Kite`, `Upstox v2`, `Angel One`), persistent `BrokerSyncLog` history, and MT4/MT5 Detailed HTML Statement upload. **MetaTrader 5 (Vantage Markets)** supports two read-only modes:
  - **Mode 1 — MetaApi Cloud:** Uses server-side `METAAPI_TOKEN` to reuse/provision, deploy, wait for sync, and fetch balance, equity, open positions, historical deals, commissions, swaps, and realized P&L.
  - **Mode 2 — Self-Hosted Windows / VPS MT5 Bridge (`edgeledger_mt5_agent.py` v3.0):** Strictly read-only (`account_info()`, `positions_get()`, `history_deals_get()`) streaming canonical raw deals (trading + deposit/withdrawal/adjustment/charge/commission cash flows) in safe batches of 100, durable server-returned `sync_cursor_at` / `oldest_open_position_at` incremental sync, strict MT5 login/server identity checks (`HTTP 409` on mismatch), secure `POST` agent download (live keys blocked in GET URLs), live heartbeats (`POST /api/v1/brokers/heartbeat`), `GET /api/v1/brokers/connections/{id}/reconcile`, and strict status badges (**`Bridge Active`** shown only when a valid heartbeat `< 60s` old exists). Sample CSVs are provided in [`sample_data/`](sample_data/).
- **Canonical Execution Ledger & Idempotent Lifecycle (`backend/app/services/mt5_ledger_service.py`)**: Persists raw broker deals in `broker_deals` with DB-level unique constraints (`uq_broker_deal_identity`, `uq_account_tx_account_dedup`, `uq_trades_account_dedup`, `uq_trade_exec_user_ext`), handles open/scaling/partial-close/full-close/`OUT_BY`/`INOUT` reversal splitting, upgrades legacy `v2.0` rows in place without duplicating trades or overwriting user notes/strategies/tags, and imports cash flows into `account_transactions`.
- **Consistent Timezone & Multi-Currency Analytics**: Unified `ZoneInfo` local-day/close-date bucketing across Calendar, Daily Journal, Dashboard, and Reports, plus explicit `REFERENCE_FX_RATES_TO_USD` multi-currency portfolio aggregation (`mixed_currencies`, `fx_rates_source`).
- **Email Delivery & Auth Session Security (`backend/app/services/email_service.py`)**: STARTTLS/SSL SMTP delivery for verification, password reset, and password-changed notices with honest `sent` / `unconfigured` / `failed` statuses, stale token invalidation, `POST /change-password`, and full refresh-token revocation on password reset/change.
- **Stripe Billing & Entitlements** (`backend/app/services/stripe_service.py`): Test/live Checkout & Customer Portal REST integration, HMAC-SHA256 verified idempotent webhooks (`stripe_webhook_events`), and server-side plan limits. Real payments remain disabled until Stripe keys are configured.
- **Collaboration & Mentor Sharing** (`/sharing`, `backend/app/api/v1/sharing.py`): 256-bit invitation tokens stored only as SHA-256 hashes, scoped read-only views (`account`, `trades`, `journal`, `full_readonly`), and immediate access revocation.
- **Alembic-Managed Production Schema**: Automatic `create_all()` is disabled on production PostgreSQL; all schema changes flow through idempotent Alembic migrations (head: `d42b8e1f9a04`). Neon infrastructure policy is declared in [`neon.ts`](neon.ts).

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the System Architecture Diagram, ER Diagram, Metric Definitions, and Feature Completion Matrix.
