"""Grant 30-day grace trial to admin-owned non-workspace orgs skipped by KAM-531.

KAM-532 (consistency with KAM-531 grace trial migration a7b8c9d0e1f2).
Migration a7b8c9d0e1f2 excluded any non-workspace organization with an active
`COACH` `OrganizationAccess`, assuming those organizations billed through the
coach's workspace. Under KAM-532, organizations that have their own non-superadmin
`ADMIN` owner always bill on their own — even when a guest coach has
`OrganizationAccess`. Without this follow-up migration, an existing company with
an owning `ADMIN` and an active guest coach (still on
`subscription_status = 'free'`, `trial_ends_at IS NULL`,
`billing_customer_id IS NULL`) would immediately hit the 3-profile Free cap on
deploy.

Scope (exact complement of a7b8c9d0e1f2 for admin-owned companies):
- Non-workspace organizations (`is_workspace = false`) currently on
  `subscription_status = 'free'`, with `trial_ends_at IS NULL` and
  `billing_customer_id IS NULL`, that have:
  1) at least one non-superadmin user with `role = 'ADMIN'`, AND
  2) at least one active `COACH` (`is_active = true`, `organization_id IS NOT NULL`)
     in `organization_access` (the exact `coach_client_exists` predicate skipped
     by `a7b8c9d0e1f2`).
- Admin-owned organizations without an active guest coach (already migrated by
  `a7b8c9d0e1f2` or created afterwards by superadmin) and coach-created client
  organizations (no non-superadmin `ADMIN`) remain untouched.

Bounded + idempotent:
- Re-running `upgrade()` is a no-op because updated rows move to
  `subscription_status = 'trialing'` and non-null `trial_ends_at`.
- `trial_ends_at` is computed once in Python (`datetime.now(timezone.utc) +
  timedelta(days=30)`) and bound as a literal parameter.

downgrade():
- Reverts rows matching `is_workspace = false AND subscription_status = 'trialing'
  AND billing_customer_id IS NULL` that have both a non-superadmin `ADMIN` and
  an active guest `COACH` `OrganizationAccess` back to
  `subscription_status = 'free'` and `trial_ends_at = NULL`.
- Caveat (same as y4z5a6b7c8d9 / a7b8c9d0e1f2): any admin-owned non-workspace
  organization with an active guest coach whose trial was granted via
  registration or the admin panel (which also lacks `billing_customer_id`) would
  be reverted if still `trialing` when `downgrade()` runs. Meant strictly as an
  immediate-rollback safety net for this deploy.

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

organization_access = sa.table(
    "organization_access",
    sa.column("organization_id", sa.Integer),
    sa.column("user_id", sa.Integer),
)

users = sa.table(
    "users",
    sa.column("id", sa.Integer),
    sa.column("role", sa.String),
    sa.column("is_superadmin", sa.Boolean),
    sa.column("is_active", sa.Boolean),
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


def _active_guest_coach_exists():
    return sa.exists(
        sa.select(sa.literal(1))
        .select_from(
            organization_access.join(users, users.c.id == organization_access.c.user_id)
        )
        .where(organization_access.c.organization_id == organizations.c.id)
        .where(users.c.role == "COACH")
        .where(users.c.is_active.is_(True))
        .where(users.c.organization_id.isnot(None))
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
        .where(_active_guest_coach_exists())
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
        .where(_active_guest_coach_exists())
        .values(subscription_status="free", trial_ends_at=None)
    )
