"""Add the conversation kind to Q&A threads.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-12-23

docs/superpowers/specs/2026-12-23-situation-conversations-design.md
"""
from alembic import op
import sqlalchemy as sa


revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_threads", sa.Column("kind", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("conversation_threads", "kind")
