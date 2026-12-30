"""Phase 13: token_version & password_changed_at for immediate JWT revocation, plus account/broker-scoped trade_executions dedup constraint.

Revision ID: e53c9f2a1b08
Revises: d42b8e1f9a04
Create Date: 2026-12-30 16:50:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e53c9f2a1b08"
down_revision = "d42b8e1f9a04"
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

    if "users" in tables:
        u_cols = {c["name"] for c in insp.get_columns("users")}
        if "token_version" not in u_cols:
            op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
        if "password_changed_at" not in u_cols:
            op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))

    if "trade_executions" in tables:
        ex_cols = {c["name"] for c in insp.get_columns("trade_executions")}
        if "account_id" not in ex_cols:
            op.add_column("trade_executions", sa.Column("account_id", sa.String(length=36), nullable=True))
            op.create_index("ix_trade_executions_account_id", "trade_executions", ["account_id"])
        if "broker_code" not in ex_cols:
            op.add_column("trade_executions", sa.Column("broker_code", sa.String(length=32), nullable=False, server_default=""))

        # Backfill account_id & broker_code from parent trades (safe, non-destructive)
        if not is_sqlite:
            bind.execute(sa.text(
                "UPDATE trade_executions te "
                "SET account_id = t.account_id, "
                "    broker_code = COALESCE(NULLIF(LOWER(t.exchange), ''), '') "
                "FROM trades t "
                "WHERE te.trade_id = t.id AND (te.account_id IS NULL OR te.broker_code = '')"
            ))
            uqs = _unique_names(insp, "trade_executions")
            if "uq_trade_exec_user_ext" in uqs:
                op.drop_constraint("uq_trade_exec_user_ext", "trade_executions", type_="unique")
            if "uq_trade_exec_scope" not in uqs:
                op.create_unique_constraint(
                    "uq_trade_exec_scope", "trade_executions", ["account_id", "broker_code", "external_exec_id"]
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())
    is_sqlite = bind.dialect.name == "sqlite"

    if "trade_executions" in tables:
        if not is_sqlite:
            uqs = _unique_names(insp, "trade_executions")
            if "uq_trade_exec_scope" in uqs:
                op.drop_constraint("uq_trade_exec_scope", "trade_executions", type_="unique")
            if "uq_trade_exec_user_ext" not in uqs:
                op.create_unique_constraint(
                    "uq_trade_exec_user_ext", "trade_executions", ["user_id", "external_exec_id"]
                )
        ex_cols = {c["name"] for c in insp.get_columns("trade_executions")}
        if "broker_code" in ex_cols:
            op.drop_column("trade_executions", "broker_code")
        if "account_id" in ex_cols:
            existing_ix = {i["name"] for i in insp.get_indexes("trade_executions") if i.get("name")}
            if "ix_trade_executions_account_id" in existing_ix:
                op.drop_index("ix_trade_executions_account_id", table_name="trade_executions")
            op.drop_column("trade_executions", "account_id")

    if "users" in tables:
        u_cols = {c["name"] for c in insp.get_columns("users")}
        if "password_changed_at" in u_cols:
            op.drop_column("users", "password_changed_at")
        if "token_version" in u_cols:
            op.drop_column("users", "token_version")
