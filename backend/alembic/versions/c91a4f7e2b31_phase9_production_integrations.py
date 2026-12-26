"""Phase 9: additive idempotent migration for background jobs, broker sync logs, Stripe webhooks, mentor sharing, and attachment storage metadata.

Revision ID: c91a4f7e2b31
Revises: bf228c7421fd
Create Date: 2026-12-26 23:25:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c91a4f7e2b31"
down_revision = "bf228c7421fd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())
    att_cols = {c["name"] for c in insp.get_columns("trade_attachments")} if "trade_attachments" in existing_tables else set()

    # Additive columns on trade_attachments (idempotent & backward compatible)
    if "storage_provider" not in att_cols:
        op.add_column(
            "trade_attachments",
            sa.Column("storage_provider", sa.String(length=24), nullable=False, server_default="local"),
        )
    if "storage_key" not in att_cols:
        op.add_column(
            "trade_attachments",
            sa.Column("storage_key", sa.String(length=500), nullable=False, server_default=""),
        )

    if "background_jobs" not in existing_tables:
        op.create_table(
            "background_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("job_type", sa.String(length=48), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False),
            sa.Column("max_attempts", sa.Integer(), nullable=False),
            sa.Column("result_json", sa.JSON(), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=False),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_background_jobs_user_id", "background_jobs", ["user_id"])
        op.create_index("ix_background_jobs_job_type", "background_jobs", ["job_type"])
        op.create_index("ix_background_jobs_status", "background_jobs", ["status"])
        op.create_index("ix_background_jobs_created_at", "background_jobs", ["created_at"])

    if "broker_sync_logs" not in existing_tables:
        op.create_table(
            "broker_sync_logs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("connection_id", sa.String(length=36), nullable=False),
            sa.Column("broker_code", sa.String(length=40), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("symbol", sa.String(length=40), nullable=False),
            sa.Column("sync_mode", sa.String(length=32), nullable=False),
            sa.Column("fetched_count", sa.Integer(), nullable=False),
            sa.Column("imported_count", sa.Integer(), nullable=False),
            sa.Column("skipped_duplicates", sa.Integer(), nullable=False),
            sa.Column("error_message", sa.Text(), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["connection_id"], ["broker_connections.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_broker_sync_logs_user_id", "broker_sync_logs", ["user_id"])
        op.create_index("ix_broker_sync_logs_connection_id", "broker_sync_logs", ["connection_id"])

    if "stripe_webhook_events" not in existing_tables:
        op.create_table(
            "stripe_webhook_events",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("event_id", sa.String(length=128), nullable=False),
            sa.Column("event_type", sa.String(length=80), nullable=False),
            sa.Column("payload_summary_json", sa.JSON(), nullable=False),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("event_id"),
        )
        op.create_index("ix_stripe_webhook_events_event_id", "stripe_webhook_events", ["event_id"], unique=True)

    if "share_invitations" not in existing_tables:
        op.create_table(
            "share_invitations",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("owner_user_id", sa.String(length=36), nullable=False),
            sa.Column("invitee_email", sa.String(length=255), nullable=False),
            sa.Column("invitee_user_id", sa.String(length=36), nullable=True),
            sa.Column("token_hash", sa.String(length=128), nullable=False),
            sa.Column("scope_type", sa.String(length=32), nullable=False),
            sa.Column("resource_ids_json", sa.JSON(), nullable=False),
            sa.Column("permissions", sa.String(length=24), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False),
            sa.Column("message", sa.String(length=500), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["invitee_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash"),
        )
        op.create_index("ix_share_invitations_owner_user_id", "share_invitations", ["owner_user_id"])
        op.create_index("ix_share_invitations_invitee_email", "share_invitations", ["invitee_email"])
        op.create_index("ix_share_invitations_invitee_user_id", "share_invitations", ["invitee_user_id"])
        op.create_index("ix_share_invitations_token_hash", "share_invitations", ["token_hash"], unique=True)
        op.create_index("ix_share_invitations_status", "share_invitations", ["status"])


def downgrade() -> None:
    op.drop_table("share_invitations")
    op.drop_table("stripe_webhook_events")
    op.drop_table("broker_sync_logs")
    op.drop_table("background_jobs")
    op.drop_column("trade_attachments", "storage_key")
    op.drop_column("trade_attachments", "storage_provider")
