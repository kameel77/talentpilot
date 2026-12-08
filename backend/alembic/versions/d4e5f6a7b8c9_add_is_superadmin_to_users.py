"""Add is_superadmin flag to users (platform superadmin separation from org admin).

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-07 15:00:00.000000
"""
import os
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from utils import parse_superadmin_emails


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    dupes = bind.execute(
        sa.text(
            "SELECT lower(email) AS norm_email, count(*) AS cnt "
            "FROM users GROUP BY lower(email) HAVING count(*) > 1"
        )
    ).fetchall()
    if dupes:
        formatted = ", ".join(f"{row[0]} ({row[1]}x)" for row in dupes[:10])
        raise RuntimeError(
            "Cannot create uq_users_email_lower: case-insensitive duplicate emails exist in users: "
            f"{formatted}. Deduplicate or merge these rows before re-running migration."
        )

    op.add_column(
        "users",
        sa.Column("is_superadmin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index(
        "uq_users_email_lower",
        "users",
        [sa.text("lower(email)")],
        unique=True,
    )

    # Deliberately NO wholesale promotion of UserRole.ADMIN rows — public
    # `/api/auth/register` created accounts with role=ADMIN for personal/org
    # workspaces. Only explicit active non-ghost emails from SUPERADMIN_EMAILS are promoted.
    emails = sorted(parse_superadmin_emails(os.getenv("SUPERADMIN_EMAILS", "")))
    if emails:
        users_table = sa.table(
            "users",
            sa.column("email", sa.String()),
            sa.column("is_active", sa.Boolean()),
            sa.column("is_ghost", sa.Boolean()),
            sa.column("is_superadmin", sa.Boolean()),
        )
        op.execute(
            users_table.update()
            .where(sa.func.lower(sa.func.trim(users_table.c.email)).in_(emails))
            .where(users_table.c.is_active.is_(True))
            .where(users_table.c.is_ghost.is_(False))
            .values(is_superadmin=True)
        )


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("is_superadmin")
