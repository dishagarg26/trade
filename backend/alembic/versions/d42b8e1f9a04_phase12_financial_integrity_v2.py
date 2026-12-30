"""Phase 12: Canonical broker deals ledger, DB-level deduplication constraints, account transaction external IDs, and backtesting margin reservations.

Revision ID: d42b8e1f9a04
Revises: c91a4f7e2b31
Create Date: 2026-12-30 15:05:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d42b8e1f9a04"
down_revision = "c91a4f7e2b31"
branch_labels = None
depends_on = None


def _unique_names(insp, table: str) -> set[str]:
    try:
        return {u["name"] for u in insp.get_unique_constraints(table) if u.get("name")}
    except Exception:
        return set()


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    is_sqlite = bind.dialect.name == "sqlite"

    # 1. Canonical broker_deals execution & cash-flow ledger table
    if "broker_deals" not in tables:
        op.create_table(
            "broker_deals",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("account_id", sa.String(length=36), nullable=False),
            sa.Column("connection_id", sa.String(length=36), nullable=True),
            sa.Column("broker_code", sa.String(length=32), nullable=False, server_default="mt5"),
            sa.Column("broker_deal_id", sa.String(length=128), nullable=False),
            sa.Column("position_id", sa.String(length=128), nullable=True),
            sa.Column("order_id", sa.String(length=128), nullable=True),
            sa.Column("symbol", sa.String(length=40), nullable=False, server_default=""),
            sa.Column("deal_type", sa.String(length=24), nullable=False),
            sa.Column("entry_type", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("price", sa.Numeric(precision=20, scale=8), nullable=False, server_default="0"),
            sa.Column("volume", sa.Numeric(precision=20, scale=8), nullable=False, server_default="0"),
            sa.Column("commission", sa.Numeric(precision=20, scale=4), nullable=False, server_default="0"),
            sa.Column("fee", sa.Numeric(precision=20, scale=4), nullable=False, server_default="0"),
            sa.Column("swap", sa.Numeric(precision=20, scale=4), nullable=False, server_default="0"),
            sa.Column("profit", sa.Numeric(precision=20, scale=4), nullable=False, server_default="0"),
            sa.Column("contract_multiplier", sa.Numeric(precision=20, scale=6), nullable=False, server_default="1"),
            sa.Column("comment", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("is_cash_flow", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("raw_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["account_id"], ["trading_accounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["connection_id"], ["broker_connections.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("account_id", "broker_code", "broker_deal_id", name="uq_broker_deal_identity"),
        )
        op.create_index("ix_broker_deals_user_id", "broker_deals", ["user_id"])
        op.create_index("ix_broker_deals_account_id", "broker_deals", ["account_id"])
        op.create_index("ix_broker_deals_connection_id", "broker_deals", ["connection_id"])
        op.create_index("ix_broker_deals_position_id", "broker_deals", ["position_id"])
        op.create_index("ix_broker_deals_symbol", "broker_deals", ["symbol"])
        op.create_index("ix_broker_deals_executed_at", "broker_deals", ["executed_at"])
        op.create_index("ix_broker_deals_acct_pos", "broker_deals", ["account_id", "position_id"])

    # 2. Additive columns on account_transactions for broker cash-flow idempotency
    if "account_transactions" in tables:
        tx_cols = {c["name"] for c in insp.get_columns("account_transactions")}
        if "external_id" not in tx_cols:
            op.add_column("account_transactions", sa.Column("external_id", sa.String(length=128), nullable=True))
        if "dedup_hash" not in tx_cols:
            op.add_column("account_transactions", sa.Column("dedup_hash", sa.String(length=64), nullable=True))
            op.create_index("ix_account_transactions_dedup_hash", "account_transactions", ["dedup_hash"])
        if "source" not in tx_cols:
            op.add_column(
                "account_transactions",
                sa.Column("source", sa.String(length=40), nullable=False, server_default="manual"),
            )
        if not is_sqlite and "uq_account_tx_account_dedup" not in _unique_names(insp, "account_transactions"):
            op.create_unique_constraint(
                "uq_account_tx_account_dedup", "account_transactions", ["account_id", "dedup_hash"]
            )

    # 3. DB-level dedup unique constraints on trades and trade_executions (PostgreSQL)
    if not is_sqlite:
        if "trades" in tables and "uq_trades_account_dedup" not in _unique_names(insp, "trades"):
            op.create_unique_constraint("uq_trades_account_dedup", "trades", ["account_id", "dedup_hash"])
        if "trade_executions" in tables and "uq_trade_exec_user_ext" not in _unique_names(insp, "trade_executions"):
            op.create_unique_constraint("uq_trade_exec_user_ext", "trade_executions", ["user_id", "external_exec_id"])

    # 4. Margin reservation columns on simulated_orders & simulated_trades
    for tbl in ("simulated_orders", "simulated_trades"):
        if tbl in tables:
            cols = {c["name"] for c in insp.get_columns(tbl)}
            if "leverage" not in cols:
                op.add_column(tbl, sa.Column("leverage", sa.Numeric(precision=10, scale=2), nullable=False, server_default="10"))
            if "reserved_margin" not in cols:
                op.add_column(tbl, sa.Column("reserved_margin", sa.Numeric(precision=20, scale=4), nullable=False, server_default="0"))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    is_sqlite = bind.dialect.name == "sqlite"

    for tbl in ("simulated_trades", "simulated_orders"):
        if tbl in tables:
            cols = {c["name"] for c in insp.get_columns(tbl)}
            if "reserved_margin" in cols:
                op.drop_column(tbl, "reserved_margin")
            if "leverage" in cols:
                op.drop_column(tbl, "leverage")

    if not is_sqlite:
        if "trade_executions" in tables and "uq_trade_exec_user_ext" in _unique_names(insp, "trade_executions"):
            op.drop_constraint("uq_trade_exec_user_ext", "trade_executions", type_="unique")
        if "trades" in tables and "uq_trades_account_dedup" in _unique_names(insp, "trades"):
            op.drop_constraint("uq_trades_account_dedup", "trades", type_="unique")
        if "account_transactions" in tables and "uq_account_tx_account_dedup" in _unique_names(insp, "account_transactions"):
            op.drop_constraint("uq_account_tx_account_dedup", "account_transactions", type_="unique")

    if "account_transactions" in tables:
        tx_cols = {c["name"] for c in insp.get_columns("account_transactions")}
        if "source" in tx_cols:
            op.drop_column("account_transactions", "source")
        if "dedup_hash" in tx_cols:
            existing_ix = {i["name"] for i in insp.get_indexes("account_transactions") if i.get("name")}
            if "ix_account_transactions_dedup_hash" in existing_ix:
                op.drop_index("ix_account_transactions_dedup_hash", table_name="account_transactions")
            op.drop_column("account_transactions", "dedup_hash")
        if "external_id" in tx_cols:
            op.drop_column("account_transactions", "external_id")

    if "broker_deals" in tables:
        op.drop_table("broker_deals")
