"""Grant 30-day grace trial to admin-owned non-workspace orgs skipped by KAM-531.

KAM-532 (consistency with KAM-531 grace trial migration a7b8c9d0e1f2).
Migration a7b8c9d0e1f2 excluded any non-workspace organization with an active
`COACH` `OrganizationAccess`, assuming those organizations billed through the
coach's workspace. Under KAM-532, organizations that have their own non-superadmin
`ADMIN` owner always bill on their own — even when a guest coach has
`OrganizationAccess`. Without this follow-up migration, an existing company with
an owning `ADMIN` and a guest coach (still on `subscription_status = 'free'`,
`trial_ends_at IS NULL`, `billing_customer_id IS NULL`) would immediately hit
the 3-profile Free cap on deploy.

Scope:
- Non-workspace organizations (`is_workspace = false`) currently on
  `subscription_status = 'free'`, with `trial_ends_at IS NULL` and
  `billing_customer_id IS NULL`, that have at least one non-superadmin user
  with `role = 'ADMIN'`.
- Coach-created client organizations (no non-superadmin `ADMIN`) remain untouched
  and continue billing against the coach's workspace.

Bounded + idempotent:
- Re-running `upgrade()` is a no-op because updated rows move to
  `subscription_status = 'trialing'` and non-null `trial_ends_at` (and orgs
  without a guest coach already received `trialing` in `a7b8c9d0e1f2`).
- `trial_ends_at` is computed once in Python (`datetime.now(timezone.utc) +
  timedelta(days=30)`) and bound as a literal parameter.

downgrade():
- Reverts rows matching `is_workspace = false AND subscription_status = 'trialing'
  AND billing_customer_id IS NULL` that have a non-superadmin `ADMIN` back to
  `subscription_status = 'free'` and `trial_ends_at = NULL`.
- Caveat (same as y4z5a6b7c8d9 / a7b8c9d0e1f2): any admin-owned non-workspace
  organization whose trial was granted via registration, `a7b8c9d0e1f2`, or the
  admin panel (which also lacks `billing_customer_id`) would be reverted if still
  `trialing` when `downgrade()` runs. Meant strictly as an immediate-rollback
  safety net for this deploy.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-09
"""
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


TRIAL_DAYS = 30

# Lightweight, migration-local table references (not ORM models).
organizations = sa.table(
    "organizations",
    sa.column("id", sa.Integer),
    sa.column("is_workspace", sa.Boolean),
    sa.column("subscription_status", sa.String),
    sa.column("trial_ends_at", sa.DateTime(timezone=True)),
    sa.column("billing_customer_id", sa.String),
)

users = sa.table(
    "users",
    sa.column("id", sa.Integer),
    sa.column("role", sa.String),
    sa.column("is_superadmin", sa.Boolean),
    sa.column("organization_id", sa.Integer),
)


def _admin_owner_exists():
    return sa.exists(
        sa.select(sa.literal(1))
        .select_from(users)
        .where(users.c.organization_id == organizations.c.id)
        .where(users.c.role == "ADMIN")
        .where(users.c.is_superadmin.is_(False))
    )


def upgrade():
    bind = op.get_bind()
    trial_ends_at = datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS)

    bind.execute(
        organizations.update()
        .where(organizations.c.is_workspace.is_(False))
        .where(organizations.c.subscription_status == "free")
        .where(organizations.c.trial_ends_at.is_(None))
        .where(organizations.c.billing_customer_id.is_(None))
        .where(_admin_owner_exists())
        .values(subscription_status="trialing", trial_ends_at=trial_ends_at)
    )


def downgrade():
    bind = op.get_bind()

    bind.execute(
        organizations.update()
        .where(organizations.c.is_workspace.is_(False))
        .where(organizations.c.subscription_status == "trialing")
        .where(organizations.c.billing_customer_id.is_(None))
        .where(_admin_owner_exists())
        .values(subscription_status="free", trial_ends_at=None)
    )
