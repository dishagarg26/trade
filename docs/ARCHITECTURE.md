# EdgeLedger Architecture, ER Diagram & Feature Matrix

## 1. System Architecture

```mermaid
flowchart LR
    U[Trader Browser] --> FE["Next.js 15 + TypeScript + Tailwind"]
    FE -->|REST + JWT| API["FastAPI Backend (/api/v1)"]
    FE -->|WebSocket /ws/live| API
    API --> MATH["Decimal Math Engine & Indicators"]
    API --> IMP["CSV/XLSX Importer"]
    API --> BT["Anti-Look-Ahead Backtester"]
    API --> AI["Grounded AI Service (Stats + Optional LLM)"]
    API --> BR["Broker Adapter Registry (Fernet Encrypted)"]
    API --> DB[("PostgreSQL 16 (prod) / SQLite (dev)")]
    API --> REDIS[("Redis 7 Cache (Memory Fallback)")]
```

## 2. Database ER Diagram (Normalized Schema)

```mermaid
erDiagram
    users ||--|| user_preferences : has
    users ||--o{ trading_accounts : owns
    users ||--o{ trades : records
    users ||--o{ strategies : defines
    users ||--o{ tags : creates
    users ||--o{ journal_entries : writes
    users ||--o{ notebook_folders : organizes
    users ||--o{ broker_connections : configures
    users ||--o{ import_jobs : runs
    users ||--o{ backtesting_sessions : simulates
    users ||--o{ trading_goals : tracks
    users ||--o{ trading_challenges : monitors
    users ||--o{ ai_conversations : chats
    users ||--o{ dashboard_layouts : saves
    users ||--|| subscriptions : holds
    users ||--o{ audit_logs : logs

    trading_accounts ||--o{ account_transactions : cash_flows
    trading_accounts ||--o{ trades : contains
    trades ||--o{ trade_executions : reconstructed_from
    trades ||--o{ trade_attachments : attaches
    trades ||--o{ trade_rule_results : audited_by
    trades ||--o{ trade_tags : tagged_with
    tags ||--o{ trade_tags : links
    strategies ||--o{ strategy_rules : has
    strategies ||--o{ trades : classifies
    strategy_rules ||--o{ trade_rule_results : evaluated_in
    backtesting_sessions ||--o{ simulated_orders : queues
    backtesting_sessions ||--o{ simulated_trades : journals
    ai_conversations ||--o{ ai_messages : stores
```

## 3. Core Metric Definitions
- **Net P&L** = `Gross P&L - (Commissions + Fees + Swap Charges)`
- **Win Rate (%)** = `Winning Closed Trades / Total Closed Trades × 100`
- **Profit Factor** = `Sum(Winning Trade Net P&L) / |Sum(Losing Trade Net P&L)|` (reported as `∞` when Gross Loss is 0 and Gross Profit > 0)
- **Expectancy** = `Sum(Net P&L of Closed Trades) / Total Closed Trades`
- **Initial Risk** = `|Entry Price - Stop Loss| × Quantity × Contract Multiplier × FX Rate`
- **R-Multiple** = `Realized Net P&L / Initial Risk`
- **Max Drawdown** = Largest peak-to-trough decline in cash-flow-adjusted account equity
- **Sharpe / Sortino** = Annualized (`× √252`) mean daily return over standard deviation / downside deviation

## 4. Feature Completion Matrix

| Feature Area | Status | External Credentials / Notes |
|---|---|---|
| Auth (Register/Login/Refresh/Reset/Verify/Onboarding) | Implemented & Tested | Google OAuth & SMTP require env keys |
| Multi-Account + Deposits/Withdrawals + Prop Rules | Implemented & Tested | Fully persistent |
| Trade CRUD + Scaling Executions + Merge/Split + Export | Implemented & Tested | Supports Stocks, Futures, Forex, Options, Crypto, CFD, NSE/BSE |
| Decimal-Safe Trading Math Engine | Implemented & Tested | Full unit test coverage |
| CSV/Excel Importer (Auto-detect, Mapping, Dedup, TZ) | Implemented & Tested | Sample CSVs in `sample_data/` |
| Customizable Dashboard (13 Widgets + 8 Filters + Layout Save) | Implemented | Recharts + persisted layouts |
| Interactive Trading Calendar & Daily Journal | Implemented | Templates & auto-linked trades |
| Rich Markdown Notebook (Folders, Search, Pinning) | Implemented | Tables & checklists supported |
| 16 Analytics Reports & Scatter/Cost Breakdown | Implemented | CSV export included |
| Strategies & Playbooks + Rule Adherence Audit | Implemented | Per-rule follow/violation counts |
| Trade Replay (Lightweight Charts + Indicators) | Implemented | Real tape requires CSV upload or licensed provider; labeled `synthetic_demo` available |
| Backtesting Simulator (Anti-look-ahead, SL/TP Policy) | Implemented & Tested | Isolated from real trading records |
| AI Trading Assistant & Performance Insights | Implemented & Tested | Works offline via verified stats; optional LLM via `LLM_PROVIDER` & `LLM_API_KEY` |
| Trading Psychology & Mistake Cost Analysis | Implemented | Emotion trends & adherence correlation |
| Goals & Prop Challenges Monitor | Implemented | Live drawdown & target tracking |
| Broker Adapters (MT4, MT5, IBKR, Binance, Bybit, Zerodha, Upstox, Angel One) | Modular Framework Ready | Fernet-encrypted creds; live sync requires authorized broker API keys/subscriptions (Binance live HTTP test implemented) |
| Subscriptions | Local Tier Management | Live payment charging requires Stripe keys |
| Docker Compose + Alembic + GitHub Actions CI | Ready | PostgreSQL 16 + Redis 7 in Compose |
