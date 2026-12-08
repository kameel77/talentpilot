"""Deduplicate user_teams and enforce uniqueness on (user_id, team_id).

Revision ID: h8c9d0e1f2a3
Revises: g7b8c9d0e1f2
Create Date: 2026-12-08 15:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "h8c9d0e1f2a3"
down_revision: Union[str, None] = "g7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CONSTRAINT_NAME = "uq_user_teams_user_team"


def upgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        # Prevent concurrent inserts between deduplication and ADD CONSTRAINT.
        op.execute("LOCK TABLE user_teams IN SHARE ROW EXCLUSIVE MODE")

    # Remove malformed rows lacking either foreign key before enforcing NOT NULL.
    op.execute("DELETE FROM user_teams WHERE user_id IS NULL OR team_id IS NULL")

    if bind.dialect.name == "postgresql":
        op.execute(
            """
            DELETE FROM user_teams
            WHERE ctid IN (
                SELECT ctid
                FROM (
                    SELECT ctid,
                           ROW_NUMBER() OVER (
                               PARTITION BY user_id, team_id
                               ORDER BY ctid
                           ) AS rn
                    FROM user_teams
                ) dedup
                WHERE dedup.rn > 1
            )
            """
        )
    else:
        op.execute(
            """
            DELETE FROM user_teams
            WHERE rowid NOT IN (
                SELECT MIN(rowid)
                FROM user_teams
                GROUP BY user_id, team_id
            )
            """
        )

    with op.batch_alter_table("user_teams") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("team_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_unique_constraint(_CONSTRAINT_NAME, ["user_id", "team_id"])


def downgrade() -> None:
    with op.batch_alter_table("user_teams") as batch_op:
        batch_op.drop_constraint(_CONSTRAINT_NAME, type_="unique")
        batch_op.alter_column("team_id", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("user_id", existing_type=sa.Integer(), nullable=True)
