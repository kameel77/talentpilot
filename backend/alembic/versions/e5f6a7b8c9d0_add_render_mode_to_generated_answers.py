"""Add render_mode column to generated_answers.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-08 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "generated_answers",
        sa.Column(
            "render_mode",
            sa.String(length=32),
            nullable=False,
            server_default="structured",
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("generated_answers") as batch_op:
        batch_op.drop_column("render_mode")
