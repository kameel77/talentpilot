"""Grant existing non-coach organizations a 30-day grace trial.

KAM-531 (transitional period before enforcing KAM-506 non-coach Free limits).
Migration y4z5a6b7c8d9 granted a 90-day trial only to coach workspaces
(`organizations.is_workspace = true`). Direct company / personal organizations
(`is_workspace = false`) created before trial-on-registration or by superadmin
still have `subscription_status = 'free'`, `trial_ends_at IS NULL`, and
`billing_customer_id IS NULL`. Without a grace period, deploying KAM-506 would
immediately cap those existing organizations at 3 profiles (HTTP 402 on writes).

Scope:
- Non-workspace organizations (`is_workspace = false`) currently on
  `subscription_status = 'free'`, with `trial_ends_at IS NULL` and
  `billing_customer_id IS NULL`.
- Excludes coach client organizations — i.e., any organization referenced by an
  `organization_access` row belonging to an active user with `role = 'COACH'`
  and a non-null `organization_id` (matching
  `plan_limits.resolve_billing_organization_for_org`). A coach's client
  organization bills against the coach's workspace (`plan_limits`), and setting
  `trialing` on the client org itself would switch `has_own_paid_or_trial` and
  `managed_by_coach` UI behavior. Conversely, if a company's only guest coach
  is deactivated (`is_active = false`), the company bills on its own and must
  still receive the grace trial.

Bounded + idempotent:
- Only rows matching `is_workspace = false AND subscription_status = 'free' AND
  trial_ends_at IS NULL AND billing_customer_id IS NULL` (and without coach
  `OrganizationAccess`) are updated. Re-running `upgrade()` is a no-op because
  updated rows move to `subscription_status = 'trialing'` and non-null
  `trial_ends_at`.
- `trial_ends_at` is computed once in Python (`datetime.now(timezone.utc) +
  timedelta(days=30)`) and bound as a literal parameter — no dialect-specific
  interval SQL.

downgrade():
- Reverts rows matching `is_workspace = false AND subscription_status = 'trialing'
  AND billing_customer_id IS NULL` back to `subscription_status = 'free'` and
  `trial_ends_at = NULL`.
- Caveat (same as y4z5a6b7c8d9): any non-workspace organization whose trial was
  granted via registration or manually via the admin panel (which also lacks a
  `billing_customer_id`) would be reverted too if still `trialing` when
  downgrade runs. `downgrade()` is meant as an immediate-rollback safety net
  for this specific deploy, not a general "undo every ungated trial" tool — if
  that distinction ever matters in practice, it needs its own tracking column,
  not a downgrade heuristic.

Revision ID: a7b8c9d0e1f2
Revises: h8c9d0e1f2a3
Create Date: 2026-12-08
"""
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "h8c9d0e1f2a3"
branch_labels = None
depends_on = None


TRIAL_DAYS = 30

# Lightweight, migration-local table references (not ORM models) — keeps this
# migration decoupled from future model shape changes.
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
    sa.column("is_active", sa.Boolean),
    sa.column("organization_id", sa.Integer),
)


def upgrade():
    bind = op.get_bind()
    trial_ends_at = datetime.now(timezone.utc) + timedelta(days=TRIAL_DAYS)

    coach_client_exists = sa.exists(
        sa.select(sa.literal(1))
        .select_from(
            organization_access.join(users, users.c.id == organization_access.c.user_id)
        )
        .where(organization_access.c.organization_id == organizations.c.id)
        .where(users.c.role == "COACH")
        .where(users.c.is_active.is_(True))
        .where(users.c.organization_id.isnot(None))
    )

    bind.execute(
        organizations.update()
        .where(organizations.c.is_workspace.is_(False))
        .where(organizations.c.subscription_status == "free")
        .where(organizations.c.trial_ends_at.is_(None))
        .where(organizations.c.billing_customer_id.is_(None))
        .where(~coach_client_exists)
        .values(subscription_status="trialing", trial_ends_at=trial_ends_at)
    )


def downgrade():
    bind = op.get_bind()

    bind.execute(
        organizations.update()
        .where(organizations.c.is_workspace.is_(False))
        .where(organizations.c.subscription_status == "trialing")
        .where(organizations.c.billing_customer_id.is_(None))
        .values(subscription_status="free", trial_ends_at=None)
    )
