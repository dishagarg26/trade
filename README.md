# EdgeLedger — AI-Powered Trading Journal & Quantitative Analytics SaaS

An original, full-stack, multi-asset trading journal, performance analytics, historical trade replay, backtesting simulator, and grounded AI coaching platform.

---

## Quick Start (Local Development)

### 1. Backend (FastAPI + SQLAlchemy 2.0 + Alembic)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
API docs available at `http://localhost:8000/docs`.

### 2. Frontend (Next.js 15 + TypeScript + Tailwind + Recharts + Lightweight Charts)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

### 3. Production Deployment (Docker Compose: PostgreSQL 16 + Redis 7 + Backend + Frontend)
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

## Architecture Highlights
- **Decimal-safe Trading Math Engine** (`backend/app/services/math_engine.py`): Exact FIFO execution reconstruction, partial closes, contract multipliers, FX conversion, cash flows, max/avg drawdown, Sharpe, Sortino, R-multiples, streaks, and holding durations.
- **Strict User-Level Data Isolation**: Every query is filtered by authenticated `user_id` (verified by cross-user isolation tests).
- **Grounded AI Assistant** (`backend/app/services/ai_service.py`): Computes all numerical answers from verified DB records before passing structured snapshots to an optional LLM (`LLM_PROVIDER=openai|anthropic|openai_compatible`). Works accurately offline via the deterministic statistical engine.
- **Honest External Integrations**: Broker adapters (MT4, MT5, IBKR, Binance, Bybit, Zerodha Kite, Upstox, Angel One) encrypt credentials with Fernet and never fabricate trade syncs. Market data for replay/backtesting supports OHLCV CSV uploads or clearly labeled `synthetic_demo` series.

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the System Architecture Diagram, ER Diagram, Metric Definitions, and Feature Completion Matrix.
