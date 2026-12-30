"""Normalized relational database schema for EdgeLedger (PostgreSQL + SQLite portable)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 1. Users, Preferences, Auth Tokens
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    avatar_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="trader", nullable=False)
    oauth_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    oauth_subject: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    preferences: Mapped[Optional["UserPreference"]] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    accounts: Mapped[list["TradingAccount"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserPreference(Base):
    __tablename__ = "user_preferences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    base_currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    theme: Mapped[str] = mapped_column(String(16), default="dark", nullable=False)
    experience_level: Mapped[str] = mapped_column(String(32), default="intermediate", nullable=False)
    trading_style: Mapped[str] = mapped_column(String(64), default="day_trading", nullable=False)
    primary_markets: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    default_risk_percent: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("1.0"), nullable=False)
    breakeven_threshold: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0.01"), nullable=False)
    preferred_broker: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    date_format: Mapped[str] = mapped_column(String(32), default="YYYY-MM-DD", nullable=False)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="preferences")


class AuthToken(Base):
    __tablename__ = "auth_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    token_type: Mapped[str] = mapped_column(String(32), nullable=False)  # verify_email | reset_password | refresh
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 2. Trading Accounts & Cash Flows & Instruments
# ---------------------------------------------------------------------------
class TradingAccount(Base):
    __tablename__ = "trading_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    broker_name: Mapped[str] = mapped_column(String(80), default="Manual", nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), default="live", nullable=False)  # live | demo | paper | funded | prop_eval
    account_number_masked: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    initial_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    current_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    profit_target: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    max_drawdown_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    daily_loss_limit: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    color: Mapped[str] = mapped_column(String(16), default="#4F6EF7", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="accounts")
    transactions: Mapped[list["AccountTransaction"]] = relationship(back_populates="account", cascade="all, delete-orphan")


class AccountTransaction(Base):
    __tablename__ = "account_transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    tx_type: Mapped[str] = mapped_column(String(24), nullable=False)  # deposit | withdrawal | adjustment | fee
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    external_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    dedup_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    source: Mapped[str] = mapped_column(String(40), default="manual", server_default="manual", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    account: Mapped["TradingAccount"] = relationship(back_populates="transactions")

    __table_args__ = (
        UniqueConstraint("account_id", "dedup_hash", name="uq_account_tx_account_dedup"),
    )


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    symbol: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    asset_class: Mapped[str] = mapped_column(String(32), default="stocks", nullable=False)  # stocks | forex | futures | options | crypto | cfd | indian_equity | indian_fno
    contract_multiplier: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("1"), nullable=False)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0.01"), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("symbol", "exchange", name="uq_instruments_symbol_exchange"),)


# ---------------------------------------------------------------------------
# 3. Strategies & Rules
# ---------------------------------------------------------------------------
class Strategy(Base):
    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    market_conditions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    entry_criteria: Mapped[str] = mapped_column(Text, default="", nullable=False)
    exit_criteria: Mapped[str] = mapped_column(Text, default="", nullable=False)
    stop_loss_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    risk_management_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reference_images: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    custom_tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    color: Mapped[str] = mapped_column(String(16), default="#6366F1", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    rules: Mapped[list["StrategyRule"]] = relationship(
        back_populates="strategy", cascade="all, delete-orphan", order_by="StrategyRule.sort_order"
    )


class StrategyRule(Base):
    __tablename__ = "strategy_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    strategy_id: Mapped[str] = mapped_column(String(36), ForeignKey("strategies.id", ondelete="CASCADE"), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="entry", nullable=False)  # market | entry | exit | risk | psychology
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    strategy: Mapped["Strategy"] = relationship(back_populates="rules")


# ---------------------------------------------------------------------------
# 4. Tags
# ---------------------------------------------------------------------------
class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="setup", nullable=False)  # setup | mistake | emotion | session | custom
    color: Mapped[str] = mapped_column(String(16), default="#64748B", nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_tags_user_name"),)


# ---------------------------------------------------------------------------
# 5. Trades, Executions, Attachments, Rule Results, Trade Tags
# ---------------------------------------------------------------------------
class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    instrument_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True)
    strategy_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("strategies.id", ondelete="SET NULL"), index=True, nullable=True)
    import_job_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("import_jobs.id", ondelete="SET NULL"), nullable=True)

    symbol: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    asset_class: Mapped[str] = mapped_column(String(32), default="stocks", index=True, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)  # long | short
    status: Mapped[str] = mapped_column(String(16), default="closed", index=True, nullable=False)  # open | closed | partial
    review_status: Mapped[str] = mapped_column(String(24), default="unreviewed", nullable=False)  # unreviewed | in_review | reviewed

    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    exit_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    exit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    open_quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    contract_multiplier: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("1"), nullable=False)
    fx_rate_to_account: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("1"), nullable=False)

    stop_loss: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    profit_target: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    initial_risk: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)

    commissions: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    swap_charges: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)

    gross_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    net_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    unrealized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    roi_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4), nullable=True)
    planned_rr: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4), nullable=True)
    r_multiple: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4), nullable=True)
    holding_duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mfe: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    mae: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)

    trading_session: Mapped[str] = mapped_column(String(32), default="regular", nullable=False)  # asian | london | new_york | pre_market | regular | post_market | indian_morning | indian_afternoon
    emotional_state: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    emotions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    mistakes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    trade_rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    external_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    dedup_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    is_synthetic_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    executions: Mapped[list["TradeExecution"]] = relationship(
        back_populates="trade", cascade="all, delete-orphan", order_by="TradeExecution.executed_at"
    )
    attachments: Mapped[list["TradeAttachment"]] = relationship(
        back_populates="trade", cascade="all, delete-orphan"
    )
    rule_results: Mapped[list["TradeRuleResult"]] = relationship(
        back_populates="trade", cascade="all, delete-orphan"
    )
    tag_links: Mapped[list["TradeTag"]] = relationship(
        back_populates="trade", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("direction IN ('long', 'short')", name="ck_trades_direction"),
        CheckConstraint("status IN ('open', 'closed', 'partial')", name="ck_trades_status"),
        UniqueConstraint("account_id", "dedup_hash", name="uq_trades_account_dedup"),
        Index("ix_trades_user_entry", "user_id", "entry_time"),
        Index("ix_trades_user_account_status", "user_id", "account_id", "status"),
    )


class TradeExecution(Base):
    __tablename__ = "trade_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True, nullable=True)
    broker_code: Mapped[str] = mapped_column(String(32), default="", server_default="", nullable=False)
    trade_id: Mapped[str] = mapped_column(String(36), ForeignKey("trades.id", ondelete="CASCADE"), index=True, nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)  # buy | sell
    execution_role: Mapped[str] = mapped_column(String(16), default="entry", nullable=False)  # entry | exit
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    commission: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    swap: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    external_exec_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notes: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    trade: Mapped["Trade"] = relationship(back_populates="executions")

    __table_args__ = (
        UniqueConstraint("account_id", "broker_code", "external_exec_id", name="uq_trade_exec_scope"),
    )


class BrokerDeal(Base):
    """Canonical immutable broker deal / ledger record (MT5, MT4, and future brokers).

    Stores every raw broker deal including BUY/SELL executions AND cash-flow events
    (balance, deposit, withdrawal, credit, charge, correction, commission adjustments)
    with strict DB-level deduplication per (account_id, broker_code, broker_deal_id).
    """
    __tablename__ = "broker_deals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("broker_connections.id", ondelete="SET NULL"), index=True, nullable=True)
    broker_code: Mapped[str] = mapped_column(String(32), default="mt5", nullable=False)
    broker_deal_id: Mapped[str] = mapped_column(String(128), nullable=False)
    position_id: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    order_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    symbol: Mapped[str] = mapped_column(String(40), default="", index=True, nullable=False)
    deal_type: Mapped[str] = mapped_column(String(24), nullable=False)  # buy | sell | balance | credit | charge | correction | bonus | commission | other
    entry_type: Mapped[str] = mapped_column(String(16), default="", nullable=False)  # in | out | inout | out_by | ""
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    commission: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    swap: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    profit: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    contract_multiplier: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("1"), nullable=False)
    comment: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    is_cash_flow: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    raw_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("account_id", "broker_code", "broker_deal_id", name="uq_broker_deal_identity"),
        Index("ix_broker_deals_acct_pos", "account_id", "position_id"),
    )


class TradeAttachment(Base):
    __tablename__ = "trade_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    trade_id: Mapped[str] = mapped_column(String(36), ForeignKey("trades.id", ondelete="CASCADE"), index=True, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_provider: Mapped[str] = mapped_column(String(24), default="local", server_default="local", nullable=False)  # local | s3 | vercel_blob
    storage_key: Mapped[str] = mapped_column(String(500), default="", server_default="", nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="image/png", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    caption: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    trade: Mapped["Trade"] = relationship(back_populates="attachments")


class TradeRuleResult(Base):
    __tablename__ = "trade_rule_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    trade_id: Mapped[str] = mapped_column(String(36), ForeignKey("trades.id", ondelete="CASCADE"), index=True, nullable=False)
    rule_id: Mapped[str] = mapped_column(String(36), ForeignKey("strategy_rules.id", ondelete="CASCADE"), index=True, nullable=False)
    followed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    trade: Mapped["Trade"] = relationship(back_populates="rule_results")

    __table_args__ = (UniqueConstraint("trade_id", "rule_id", name="uq_trade_rule"),)


class TradeTag(Base):
    __tablename__ = "trade_tags"

    trade_id: Mapped[str] = mapped_column(String(36), ForeignKey("trades.id", ondelete="CASCADE"), primary_key=True)
    tag_id: Mapped[str] = mapped_column(String(36), ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)
    assigned_by: Mapped[str] = mapped_column(String(16), default="user", nullable=False)  # user | auto_rule
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    trade: Mapped["Trade"] = relationship(back_populates="tag_links")
    tag: Mapped["Tag"] = relationship()


# ---------------------------------------------------------------------------
# 6. Notebook, Folders, Journal Templates & Daily Journal Entries
# ---------------------------------------------------------------------------
class NotebookFolder(Base):
    __tablename__ = "notebook_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("notebook_folders.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    color: Mapped[str] = mapped_column(String(16), default="#6366F1", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class JournalTemplate(Base):
    __tablename__ = "journal_templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    template_type: Mapped[str] = mapped_column(String(32), default="daily", nullable=False)  # daily | pre_market | weekly | monthly | trade | backtest | note
    content_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sections_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    parent_template_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    folder_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("notebook_folders.id", ondelete="SET NULL"), nullable=True)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True)
    strategy_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("strategies.id", ondelete="SET NULL"), nullable=True)
    trade_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    template_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("journal_templates.id", ondelete="SET NULL"), nullable=True)

    entry_type: Mapped[str] = mapped_column(String(32), default="note", index=True, nullable=False)  # daily | note | pre_market | weekly | monthly | backtest | replay
    entry_date: Mapped[Optional[datetime]] = mapped_column(Date, index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(200), default="Untitled Note", nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pre_market_plan: Mapped[str] = mapped_column(Text, default="", nullable=False)
    daily_goals: Mapped[str] = mapped_column(Text, default="", nullable=False)
    post_market_review: Mapped[str] = mapped_column(Text, default="", nullable=False)
    mood: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    emotions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    mistakes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    lessons_learned: Mapped[str] = mapped_column(Text, default="", nullable=False)
    adherence_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    checklist_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    attachments_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    tags_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 7. Broker Connections & Import Jobs
# ---------------------------------------------------------------------------
class BrokerConnection(Base):
    __tablename__ = "broker_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True)
    broker_code: Mapped[str] = mapped_column(String(40), nullable=False)  # mt4 | mt5 | ibkr | binance | bybit | zerodha | upstox | angel_one
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="disconnected", nullable=False)  # disconnected | pending_credentials | configured | error | verified
    encrypted_credentials: Mapped[str] = mapped_column(Text, default="", nullable=False)
    read_only_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    settings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class ImportJob(Base):
    __tablename__ = "import_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(40), default="csv", nullable=False)  # csv | xlsx | broker_sync
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)  # pending | processing | completed | failed | partial
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_trades: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_executions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_duplicates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    column_mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    errors_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    timezone_used: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 8. Market Candles, Backtesting Sessions, Simulated Orders & Trades
# ---------------------------------------------------------------------------
class MarketCandle(Base):
    __tablename__ = "market_candles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    symbol: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(12), index=True, nullable=False)  # 1m | 5m | 15m | 1h | 4h | 1d
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 4), default=Decimal("0"), nullable=False)
    data_source: Mapped[str] = mapped_column(String(40), default="csv_upload", nullable=False)  # csv_upload | binance_public | alpha_vantage | polygon | synthetic_demo
    owner_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)

    __table_args__ = (
        UniqueConstraint("symbol", "timeframe", "timestamp", "data_source", name="uq_market_candles_key"),
        Index("ix_candles_sym_tf_ts", "symbol", "timeframe", "timestamp"),
    )


class BacktestingSession(Base):
    __tablename__ = "backtesting_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    strategy_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("strategies.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    asset_class: Mapped[str] = mapped_column(String(32), default="stocks", nullable=False)
    timeframe: Mapped[str] = mapped_column(String(12), default="1h", nullable=False)
    data_source: Mapped[str] = mapped_column(String(40), default="synthetic_demo", nullable=False)
    start_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    end_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    initial_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("10000"), nullable=False)
    current_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("10000"), nullable=False)
    current_bar_index: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    total_bars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    commission_per_unit: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=Decimal("0.01"), nullable=False)
    spread_bps: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("1.0"), nullable=False)
    slippage_bps: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("0.5"), nullable=False)
    fill_policy: Mapped[str] = mapped_column(String(32), default="conservative_sl_first", nullable=False)  # conservative_sl_first | tp_first
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)  # active | paused | completed
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class SimulatedOrder(Base):
    __tablename__ = "simulated_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("backtesting_sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)  # buy | sell
    order_type: Mapped[str] = mapped_column(String(12), nullable=False)  # market | limit | stop
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    limit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    stop_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    take_profit: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    leverage: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("10"), server_default="10", nullable=False)
    reserved_margin: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), server_default="0", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)  # pending | filled | cancelled | rejected_margin
    created_bar_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    filled_bar_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    filled_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    filled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class SimulatedTrade(Base):
    __tablename__ = "simulated_trades"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), ForeignKey("backtesting_sessions.id", ondelete="CASCADE"), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)  # long | short
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    exit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    take_profit: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    entry_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exit_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    entry_bar_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    exit_bar_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    commission: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    slippage_cost: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    leverage: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("10"), server_default="10", nullable=False)
    reserved_margin: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), server_default="0", nullable=False)
    gross_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    net_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    r_multiple: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4), nullable=True)
    exit_reason: Mapped[str] = mapped_column(String(32), default="", nullable=False)  # manual | stop_loss | take_profit | sl_tp_ambiguous_sl | sl_tp_ambiguous_tp
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open | closed
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 9. Goals & Challenges
# ---------------------------------------------------------------------------
class TradingGoal(Base):
    __tablename__ = "trading_goals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    metric: Mapped[str] = mapped_column(String(40), nullable=False)  # net_pnl | win_rate | profit_factor | trade_count | max_drawdown | adherence | avg_r
    target_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    current_value: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("0"), nullable=False)
    period: Mapped[str] = mapped_column(String(24), default="monthly", nullable=False)  # daily | weekly | monthly | quarterly | yearly | custom
    start_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)  # active | achieved | missed | paused
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class TradingChallenge(Base):
    __tablename__ = "trading_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    challenge_type: Mapped[str] = mapped_column(String(32), default="prop_eval", nullable=False)  # prop_eval | funded | discipline | custom
    starting_balance: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("100000"), nullable=False)
    profit_target: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("8000"), nullable=False)
    max_total_drawdown: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("10000"), nullable=False)
    max_daily_loss: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=Decimal("5000"), nullable=False)
    min_trading_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    start_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="in_progress", nullable=False)  # in_progress | passed | failed
    rules_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 10. AI Conversations, Dashboard Layouts, Subscriptions, Audit Logs
# ---------------------------------------------------------------------------
class AIConversation(Base):
    __tablename__ = "ai_conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), default="Trading Review", nullable=False)
    context_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    messages: Mapped[list["AIMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="AIMessage.created_at"
    )


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(String(36), ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant | system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    llm_used: Mapped[str] = mapped_column(String(64), default="statistical_engine", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    conversation: Mapped["AIConversation"] = relationship(back_populates="messages")


class DashboardLayout(Base):
    __tablename__ = "dashboard_layouts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), default="Default Layout", nullable=False)
    widgets_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    plan_code: Mapped[str] = mapped_column(String(32), default="starter", nullable=False)  # starter | pro | institutional
    billing_cycle: Mapped[str] = mapped_column(String(16), default="monthly", nullable=False)  # monthly | yearly
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)  # active | trialing | past_due | cancelled
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    external_customer_id: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    external_subscription_id: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    action: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ip_address: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True, nullable=False)


# ---------------------------------------------------------------------------
# 11. Phase 9: Background Jobs, Broker Sync Logs, Stripe Events, Sharing
# ---------------------------------------------------------------------------
class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    job_type: Mapped[str] = mapped_column(String(48), index=True, nullable=False)  # broker_sync | market_data_fetch | scheduled_report | import_reconcile
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True, nullable=False)  # queued | running | retrying | succeeded | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    result_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class BrokerSyncLog(Base):
    __tablename__ = "broker_sync_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("broker_connections.id", ondelete="CASCADE"), index=True, nullable=False)
    broker_code: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="completed", nullable=False)  # completed | partial | failed | not_configured
    symbol: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    sync_mode: Mapped[str] = mapped_column(String(32), default="live_api", nullable=False)
    fetched_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_duplicates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class StripeWebhookEvent(Base):
    __tablename__ = "stripe_webhook_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    event_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ShareInvitation(Base):
    __tablename__ = "share_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    invitee_email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    invitee_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    scope_type: Mapped[str] = mapped_column(String(32), default="account", nullable=False)  # full_readonly | account | trades | journal
    resource_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    permissions: Mapped[str] = mapped_column(String(24), default="read_only", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True, nullable=False)  # pending | accepted | revoked | expired
    message: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 11. Phase 14 — Isolated MT5 Multi-Asset Market Data (Strictly Read-Only)
# ---------------------------------------------------------------------------
class Mt5Instrument(Base):
    """User-isolated broker symbol catalog & latest live quote metadata from MT5.

    Scoped strictly by full `(user_id, connection_id, broker_server, symbol)`.
    Preserves exact broker symbol names, suffixes, contract sizes, currencies,
    and price precision (`digits`) without affecting trade reconciliation tables.
    """
    __tablename__ = "mt5_instruments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("broker_connections.id", ondelete="CASCADE"), index=True, nullable=False, default="", server_default="")
    broker_server: Mapped[str] = mapped_column(String(120), default="", index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), index=True, nullable=False)  # Exact broker symbol (preserves suffixes e.g. XAUUSD.crp, EURUSD)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    path: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # MT5 group path e.g. Forex\Majors
    asset_class: Mapped[str] = mapped_column(String(32), default="other", index=True, nullable=False)  # forex | metals | indices | commodities | crypto | cfd | stocks | other
    base_currency: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    profit_currency: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    margin_currency: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    digits: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    point: Mapped[Decimal] = mapped_column(Numeric(20, 10), default=Decimal("0.00001"), nullable=False)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(20, 10), default=Decimal("0.00001"), nullable=False)
    tick_value: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    contract_size: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("1"), nullable=False)
    volume_min: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0.01"), nullable=False)
    volume_max: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("100"), nullable=False)
    volume_step: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0.01"), nullable=False)
    spread_points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    trade_mode: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    market_open: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bid: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    ask: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    last: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8), nullable=True)
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 4), default=Decimal("0"), nullable=False)
    quote_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", name="uq_mt5_inst_scope"),
        Index("ix_mt5_inst_user_asset", "user_id", "asset_class"),
    )


class Mt5Candle(Base):
    """Dedicated user/connection/server/symbol-isolated MT5 OHLCV candle store.

    Guarantees ZERO 8-char truncation collisions across users, broker connections,
    servers, or exact broker symbol suffixes (e.g. `XAUUSD` vs `XAUUSD.crp`).
    """
    __tablename__ = "mt5_candles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("broker_connections.id", ondelete="CASCADE"), index=True, nullable=False)
    broker_server: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    timeframe: Mapped[str] = mapped_column(String(12), index=True, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 4), default=Decimal("0"), nullable=False)
    spread: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", "timeframe", "timestamp", name="uq_mt5_candle_scope"),
        Index("ix_mt5_candles_lookup", "user_id", "symbol", "timeframe", "timestamp"),
    )


class Mt5Tick(Base):
    """User/connection/server/symbol-isolated historical MT5 tick snapshots from `copy_ticks_range()`."""
    __tablename__ = "mt5_ticks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("broker_connections.id", ondelete="CASCADE"), index=True, nullable=False, default="", server_default="")
    broker_server: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tick_time_msc: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    bid: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    ask: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    last: Mapped[Decimal] = mapped_column(Numeric(20, 8), default=Decimal("0"), nullable=False)
    volume: Mapped[Decimal] = mapped_column(Numeric(24, 4), default=Decimal("0"), nullable=False)
    flags: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", "tick_time_msc", name="uq_mt5_tick_scope"),
        Index("ix_mt5_ticks_user_sym_ts", "user_id", "symbol", "tick_time_msc"),
    )


# ---------------------------------------------------------------------------
# 12. Phase 15 — Progress Tracker, Habits, Start My Day, Report Cards & EOD
# ---------------------------------------------------------------------------
class TradingHabit(Base):
    __tablename__ = "trading_habits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="discipline", nullable=False)  # pre_market | execution | risk | review | mindset | discipline
    frequency: Mapped[str] = mapped_column(String(24), default="daily", nullable=False)  # daily | weekdays | weekly
    target_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    weight: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    color: Mapped[str] = mapped_column(String(16), default="#6366F1", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class HabitLog(Base):
    __tablename__ = "habit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    habit_id: Mapped[str] = mapped_column(String(36), ForeignKey("trading_habits.id", ondelete="CASCADE"), index=True, nullable=False)
    log_date: Mapped[datetime] = mapped_column(Date, index=True, nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("habit_id", "log_date", name="uq_habit_log_date"),
        Index("ix_habit_logs_user_date", "user_id", "log_date"),
    )


class DailyRoutine(Base):
    """Stores Start My Day, Daily Report Card, and End-of-Day Review per (user_id, routine_date)."""
    __tablename__ = "daily_routines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    routine_date: Mapped[datetime] = mapped_column(Date, index=True, nullable=False)

    # Start My Day
    market_outlook: Mapped[str] = mapped_column(Text, default="", nullable=False)
    watchlist_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    trading_plan: Mapped[str] = mapped_column(Text, default="", nullable=False)
    max_daily_loss: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 4), nullable=True)
    max_trades_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    risk_per_trade_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2), nullable=True)
    emotional_readiness: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 1-10
    readiness_mood: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    pre_market_checklist_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    start_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Daily Report Card
    report_template_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("journal_templates.id", ondelete="SET NULL"), nullable=True)
    discipline_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 0-100
    best_trade_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    worst_trade_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trades.id", ondelete="SET NULL"), nullable=True)
    lessons_learned: Mapped[str] = mapped_column(Text, default="", nullable=False)
    improvement_goals: Mapped[str] = mapped_column(Text, default="", nullable=False)
    report_card_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    report_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # End-of-Day Review
    planned_vs_actual: Mapped[str] = mapped_column(Text, default="", nullable=False)
    eod_mistakes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    eod_emotions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    playbook_adherence_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    self_assessment_rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 1-5
    next_session_prep: Mapped[str] = mapped_column(Text, default="", nullable=False)
    eod_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "routine_date", name="uq_daily_routine_date"),
    )


# ---------------------------------------------------------------------------
# 13. Trade Target & Progress Planner (Tracking Goals Only)
# ---------------------------------------------------------------------------
class TradeTarget(Base):
    """Customizable trade-count tracking targets separated by live / demo / backtest scope.

    Never deletes historical trades on reset/archive/delete. Counts canonical distinct
    trades (not individual execution fills, scale-ins, or partial close legs).
    """
    __tablename__ = "trade_targets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("trading_accounts.id", ondelete="SET NULL"), index=True, nullable=True)
    strategy_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("strategies.id", ondelete="SET NULL"), index=True, nullable=True)
    symbol: Mapped[str] = mapped_column(String(40), default="", nullable=False)

    title: Mapped[str] = mapped_column(String(160), nullable=False)
    target_count: Mapped[int] = mapped_column(Integer, nullable=False)
    period_type: Mapped[str] = mapped_column(String(24), default="monthly", nullable=False)  # monthly | quarterly | yearly | custom
    start_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    end_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    data_scope: Mapped[str] = mapped_column(String(24), default="live", nullable=False)  # live | demo | backtest
    status: Mapped[str] = mapped_column(String(24), default="active", index=True, nullable=False)  # active | paused | archived | completed

    trading_days_json: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4], nullable=False)  # 0=Mon..6=Sun
    holidays_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)  # ["YYYY-MM-DD", ...]
    daily_plan_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)  # {"YYYY-MM-DD": int}
    milestones_json: Mapped[list] = mapped_column(JSON, default=lambda: [25, 50, 75, 100], nullable=False)

    reset_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
