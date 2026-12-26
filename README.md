# EdgeLedger — AI-Powered Trading Journal & Quantitative Analytics SaaS

An original, full-stack, multi-asset trading journal, performance analytics, historical trade replay, backtesting simulator, and grounded AI coaching platform.

---

## Live Deployment & Links

| Resource | URL |
|---|---|
| **Live Web App (Production)** | https://edgeledger-ruby.vercel.app |
| **API Health Check** | https://edgeledger-ruby.vercel.app/health |
| **API Interactive Docs (Swagger)** | https://edgeledger-ruby.vercel.app/docs |
| **GitHub Repository** | https://github.com/dishagarg26/trade |
| **Vercel Project Dashboard** | https://vercel.com/disha3/edgeledger |
| **Neon PostgreSQL Console** | https://console.neon.tech/app/projects/rapid-king-87466782/ |
| **Architecture & ER Diagram** | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |

### Live Demo Workspace
Anyone can register a private account at [`/register`](https://edgeledger-ruby.vercel.app/register), or explore immediately using the seeded synthetic demo account:
- **Email:** `demo.verify@example.com`
- **Password:** `DemoPassword123!`

> **Note:** Demo accounts and trades are flagged `is_synthetic_demo=true` and kept strictly isolated from real user accounts.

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

---

## Key Capabilities
- **Decimal-safe Trading Math Engine** (`backend/app/services/math_engine.py`): Exact FIFO execution reconstruction, partial closes, contract multipliers, FX conversion, cash flows, max/avg drawdown, Sharpe, Sortino, R-multiples, streaks, and holding durations.
- **Strict User-Level Data Isolation**: Every query is filtered by authenticated `user_id` (verified by cross-user isolation tests).
- **Grounded AI Assistant** (`backend/app/services/ai_service.py`): Computes all numerical answers from verified DB records before passing structured snapshots to an optional LLM (`LLM_PROVIDER=openai|anthropic|openai_compatible`). Works accurately without an LLM key via the deterministic statistical engine.
- **Trade Replay & Anti-Look-Ahead Backtesting**: TradingView Lightweight Charts candlestick replay (`SMA`, `EMA`, `RSI`, `MACD`, `Bollinger Bands`, `VWAP`, `ATR`) and bar-by-bar simulation with explicit ambiguous same-bar SL/TP policy.
- **Honest External Integrations**: Broker adapters (`MT4`, `MT5`, `IBKR`, `Binance`, `Bybit`, `Zerodha Kite`, `Upstox`, `Angel One`) encrypt credentials with Fernet and never fabricate trade syncs. Sample CSVs are provided in [`sample_data/`](sample_data/).
- **Multi-Branch Database Config**: Neon infrastructure policy is declared in [`neon.ts`](neon.ts).

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the System Architecture Diagram, ER Diagram, Metric Definitions, and Feature Completion Matrix.
