"""Phase 14: Add isolated mt5_instruments, mt5_candles, and mt5_ticks tables with full
(user_id, connection_id, broker_server, symbol) collision-free scoping.

Revision ID: f64d0a3b2c19
Revises: e53c9f2a1b08
Create Date: 2026-12-30 17:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f64d0a3b2c19"
down_revision = "e53c9f2a1b08"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "mt5_instruments" not in tables:
        op.create_table(
            "mt5_instruments",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("connection_id", sa.String(length=36), sa.ForeignKey("broker_connections.id", ondelete="CASCADE"), nullable=False, server_default=""),
            sa.Column("broker_server", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("symbol", sa.String(length=64), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("path", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("asset_class", sa.String(length=32), nullable=False, server_default="other"),
            sa.Column("base_currency", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("profit_currency", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("margin_currency", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("digits", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("point", sa.Numeric(20, 10), nullable=False, server_default="0.00001"),
            sa.Column("tick_size", sa.Numeric(20, 10), nullable=False, server_default="0.00001"),
            sa.Column("tick_value", sa.Numeric(20, 8), nullable=False, server_default="0"),
            sa.Column("contract_size", sa.Numeric(20, 6), nullable=False, server_default="1"),
            sa.Column("volume_min", sa.Numeric(20, 6), nullable=False, server_default="0.01"),
            sa.Column("volume_max", sa.Numeric(20, 6), nullable=False, server_default="100"),
            sa.Column("volume_step", sa.Numeric(20, 6), nullable=False, server_default="0.01"),
            sa.Column("spread_points", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("trade_mode", sa.Integer(), nullable=False, server_default="4"),
            sa.Column("is_selected", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("market_open", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("bid", sa.Numeric(20, 8), nullable=True),
            sa.Column("ask", sa.Numeric(20, 8), nullable=True),
            sa.Column("last", sa.Numeric(20, 8), nullable=True),
            sa.Column("volume", sa.Numeric(24, 4), nullable=False, server_default="0"),
            sa.Column("quote_time", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", name="uq_mt5_inst_scope"),
        )
        op.create_index("ix_mt5_instruments_user_id", "mt5_instruments", ["user_id"])
        op.create_index("ix_mt5_instruments_connection_id", "mt5_instruments", ["connection_id"])
        op.create_index("ix_mt5_instruments_broker_server", "mt5_instruments", ["broker_server"])
        op.create_index("ix_mt5_instruments_symbol", "mt5_instruments", ["symbol"])
        op.create_index("ix_mt5_instruments_asset_class", "mt5_instruments", ["asset_class"])
        op.create_index("ix_mt5_inst_user_asset", "mt5_instruments", ["user_id", "asset_class"])

    if "mt5_candles" not in tables:
        op.create_table(
            "mt5_candles",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("connection_id", sa.String(length=36), sa.ForeignKey("broker_connections.id", ondelete="CASCADE"), nullable=False),
            sa.Column("broker_server", sa.String(length=120), nullable=False),
            sa.Column("symbol", sa.String(length=64), nullable=False),
            sa.Column("timeframe", sa.String(length=12), nullable=False),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.Column("open", sa.Numeric(20, 8), nullable=False),
            sa.Column("high", sa.Numeric(20, 8), nullable=False),
            sa.Column("low", sa.Numeric(20, 8), nullable=False),
            sa.Column("close", sa.Numeric(20, 8), nullable=False),
            sa.Column("volume", sa.Numeric(24, 4), nullable=False, server_default="0"),
            sa.Column("spread", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", "timeframe", "timestamp", name="uq_mt5_candle_scope"),
        )
        op.create_index("ix_mt5_candles_user_id", "mt5_candles", ["user_id"])
        op.create_index("ix_mt5_candles_connection_id", "mt5_candles", ["connection_id"])
        op.create_index("ix_mt5_candles_broker_server", "mt5_candles", ["broker_server"])
        op.create_index("ix_mt5_candles_symbol", "mt5_candles", ["symbol"])
        op.create_index("ix_mt5_candles_timeframe", "mt5_candles", ["timeframe"])
        op.create_index("ix_mt5_candles_timestamp", "mt5_candles", ["timestamp"])
        op.create_index("ix_mt5_candles_lookup", "mt5_candles", ["user_id", "symbol", "timeframe", "timestamp"])

    if "mt5_ticks" not in tables:
        op.create_table(
            "mt5_ticks",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("connection_id", sa.String(length=36), sa.ForeignKey("broker_connections.id", ondelete="CASCADE"), nullable=False, server_default=""),
            sa.Column("broker_server", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("symbol", sa.String(length=64), nullable=False),
            sa.Column("tick_time_msc", sa.BigInteger(), nullable=False),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
            sa.Column("bid", sa.Numeric(20, 8), nullable=False),
            sa.Column("ask", sa.Numeric(20, 8), nullable=False),
            sa.Column("last", sa.Numeric(20, 8), nullable=False, server_default="0"),
            sa.Column("volume", sa.Numeric(24, 4), nullable=False, server_default="0"),
            sa.Column("flags", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "connection_id", "broker_server", "symbol", "tick_time_msc", name="uq_mt5_tick_scope"),
        )
        op.create_index("ix_mt5_ticks_user_id", "mt5_ticks", ["user_id"])
        op.create_index("ix_mt5_ticks_connection_id", "mt5_ticks", ["connection_id"])
        op.create_index("ix_mt5_ticks_symbol", "mt5_ticks", ["symbol"])
        op.create_index("ix_mt5_ticks_tick_time_msc", "mt5_ticks", ["tick_time_msc"])
        op.create_index("ix_mt5_ticks_timestamp", "mt5_ticks", ["timestamp"])
        op.create_index("ix_mt5_ticks_user_sym_ts", "mt5_ticks", ["user_id", "symbol", "tick_time_msc"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "mt5_ticks" in tables:
        op.drop_table("mt5_ticks")
    if "mt5_candles" in tables:
        op.drop_table("mt5_candles")
    if "mt5_instruments" in tables:
        op.drop_table("mt5_instruments")
