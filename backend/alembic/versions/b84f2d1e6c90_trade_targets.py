"""Trade Target & Progress Planner table (additive & idempotent).

Revision ID: b84f2d1e6c90
Revises: a75e1c4d3f20
Create Date: 2026-12-30 20:42:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b84f2d1e6c90"
down_revision = "a75e1c4d3f20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "trade_targets" not in tables:
        op.create_table(
            "trade_targets",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("account_id", sa.String(length=36), sa.ForeignKey("trading_accounts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("strategy_id", sa.String(length=36), sa.ForeignKey("strategies.id", ondelete="SET NULL"), nullable=True),
            sa.Column("symbol", sa.String(length=40), nullable=False, server_default=""),
            sa.Column("title", sa.String(length=160), nullable=False),
            sa.Column("target_count", sa.Integer(), nullable=False),
            sa.Column("period_type", sa.String(length=24), nullable=False, server_default="monthly"),
            sa.Column("start_date", sa.Date(), nullable=False),
            sa.Column("end_date", sa.Date(), nullable=False),
            sa.Column("data_scope", sa.String(length=24), nullable=False, server_default="live"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
            sa.Column("trading_days_json", sa.JSON(), nullable=False),
            sa.Column("holidays_json", sa.JSON(), nullable=False),
            sa.Column("daily_plan_json", sa.JSON(), nullable=False),
            sa.Column("milestones_json", sa.JSON(), nullable=False),
            sa.Column("reset_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_trade_targets_user_id", "trade_targets", ["user_id"])
        op.create_index("ix_trade_targets_account_id", "trade_targets", ["account_id"])
        op.create_index("ix_trade_targets_strategy_id", "trade_targets", ["strategy_id"])
        op.create_index("ix_trade_targets_status", "trade_targets", ["status"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "trade_targets" in set(insp.get_table_names()):
        op.drop_table("trade_targets")
