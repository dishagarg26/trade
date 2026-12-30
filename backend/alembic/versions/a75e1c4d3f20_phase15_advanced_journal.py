"""Phase 15: Advanced Trading Journal, Progress Tracker, Habits, Start My Day, Report Cards & EOD Review.

Revision ID: a75e1c4d3f20
Revises: f64d0a3b2c19
Create Date: 2026-12-30 18:45:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a75e1c4d3f20"
down_revision = "f64d0a3b2c19"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "journal_templates" in tables:
        jt_cols = {c["name"] for c in insp.get_columns("journal_templates")}
        if "version" not in jt_cols:
            op.add_column("journal_templates", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        if "parent_template_id" not in jt_cols:
            op.add_column("journal_templates", sa.Column("parent_template_id", sa.String(length=36), nullable=True))

    if "journal_entries" in tables:
        je_cols = {c["name"] for c in insp.get_columns("journal_entries")}
        if "is_favorite" not in je_cols:
            op.add_column("journal_entries", sa.Column("is_favorite", sa.Boolean(), nullable=False, server_default=sa.text("false")))

    if "trading_habits" not in tables:
        op.create_table(
            "trading_habits",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(length=160), nullable=False),
            sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
            sa.Column("category", sa.String(length=32), nullable=False, server_default="discipline"),
            sa.Column("frequency", sa.String(length=24), nullable=False, server_default="daily"),
            sa.Column("target_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("weight", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("color", sa.String(length=16), nullable=False, server_default="#6366F1"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_trading_habits_user_id", "trading_habits", ["user_id"])

    if "habit_logs" not in tables:
        op.create_table(
            "habit_logs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("habit_id", sa.String(length=36), sa.ForeignKey("trading_habits.id", ondelete="CASCADE"), nullable=False),
            sa.Column("log_date", sa.Date(), nullable=False),
            sa.Column("completed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("notes", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("habit_id", "log_date", name="uq_habit_log_date"),
        )
        op.create_index("ix_habit_logs_user_id", "habit_logs", ["user_id"])
        op.create_index("ix_habit_logs_habit_id", "habit_logs", ["habit_id"])
        op.create_index("ix_habit_logs_log_date", "habit_logs", ["log_date"])
        op.create_index("ix_habit_logs_user_date", "habit_logs", ["user_id", "log_date"])

    if "daily_routines" not in tables:
        op.create_table(
            "daily_routines",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("routine_date", sa.Date(), nullable=False),
            sa.Column("market_outlook", sa.Text(), nullable=False, server_default=""),
            sa.Column("watchlist_json", sa.JSON(), nullable=False),
            sa.Column("trading_plan", sa.Text(), nullable=False, server_default=""),
            sa.Column("max_daily_loss", sa.Numeric(20, 4), nullable=True),
            sa.Column("max_trades_limit", sa.Integer(), nullable=True),
            sa.Column("risk_per_trade_pct", sa.Numeric(8, 2), nullable=True),
            sa.Column("emotional_readiness", sa.Integer(), nullable=True),
            sa.Column("readiness_mood", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("pre_market_checklist_json", sa.JSON(), nullable=False),
            sa.Column("start_completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("report_template_id", sa.String(length=36), sa.ForeignKey("journal_templates.id", ondelete="SET NULL"), nullable=True),
            sa.Column("discipline_score", sa.Integer(), nullable=True),
            sa.Column("best_trade_id", sa.String(length=36), sa.ForeignKey("trades.id", ondelete="SET NULL"), nullable=True),
            sa.Column("worst_trade_id", sa.String(length=36), sa.ForeignKey("trades.id", ondelete="SET NULL"), nullable=True),
            sa.Column("lessons_learned", sa.Text(), nullable=False, server_default=""),
            sa.Column("improvement_goals", sa.Text(), nullable=False, server_default=""),
            sa.Column("report_card_json", sa.JSON(), nullable=False),
            sa.Column("report_completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("planned_vs_actual", sa.Text(), nullable=False, server_default=""),
            sa.Column("eod_mistakes_json", sa.JSON(), nullable=False),
            sa.Column("eod_emotions_json", sa.JSON(), nullable=False),
            sa.Column("playbook_adherence_notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("self_assessment_rating", sa.Integer(), nullable=True),
            sa.Column("next_session_prep", sa.Text(), nullable=False, server_default=""),
            sa.Column("eod_completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", "routine_date", name="uq_daily_routine_date"),
        )
        op.create_index("ix_daily_routines_user_id", "daily_routines", ["user_id"])
        op.create_index("ix_daily_routines_routine_date", "daily_routines", ["routine_date"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    if "daily_routines" in tables:
        op.drop_table("daily_routines")
    if "habit_logs" in tables:
        op.drop_table("habit_logs")
    if "trading_habits" in tables:
        op.drop_table("trading_habits")
    if "journal_entries" in tables:
        je_cols = {c["name"] for c in insp.get_columns("journal_entries")}
        if "is_favorite" in je_cols:
            op.drop_column("journal_entries", "is_favorite")
    if "journal_templates" in tables:
        jt_cols = {c["name"] for c in insp.get_columns("journal_templates")}
        if "parent_template_id" in jt_cols:
            op.drop_column("journal_templates", "parent_template_id")
        if "version" in jt_cols:
            op.drop_column("journal_templates", "version")
