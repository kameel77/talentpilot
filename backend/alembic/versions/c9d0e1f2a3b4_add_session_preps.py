"""Add session preparation invites and their send log.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-22

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md
"""
from alembic import op
import sqlalchemy as sa


revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_preps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("participant_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("session_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("language", sa.String(length=10), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("upload_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("report_uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_name_mismatch", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_session_preps_id", "session_preps", ["id"])
    op.create_index("ix_session_preps_participant_id", "session_preps", ["participant_id"])
    op.create_index("ix_session_preps_coach_id", "session_preps", ["coach_id"])

    op.create_table(
        "session_prep_sends",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), nullable=False),
        sa.Column("recipient_hash", sa.String(length=64), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_session_prep_sends_id", "session_prep_sends", ["id"])
    op.create_index("ix_session_prep_sends_coach_id", "session_prep_sends", ["coach_id"])
    op.create_index("ix_session_prep_sends_recipient_hash", "session_prep_sends", ["recipient_hash"])
    op.create_index("ix_session_prep_sends_sent_at", "session_prep_sends", ["sent_at"])


def downgrade() -> None:
    op.drop_table("session_prep_sends")
    op.drop_table("session_preps")
