"""Plan limit enforcement for the billing domain (Phase 1 + KAM-506).

See docs/BRIEF_BILLING_TRIAL.md §8. This module is the single place that
knows about plan limits — routers call `assert_within_limit` and nowhere
else re-implements the counting logic.

Billing lives on the owning workspace/account Organization (`is_workspace=True`
for coaches, or the organization itself for direct personal/company accounts,
see §4 and KAM-506), never on a coach's client organization. Every call to
`assert_within_limit` must pass that billing organization — resolved via
`resolve_billing_organization` — even though the resource being counted
(a client org, a profile) may live elsewhere.

Enforcement is write-only (§8: "nie limitować odczytu"): call this only from
the write paths listed in the brief, never from a GET/list endpoint.
"""
from fastapi import HTTPException, status
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from config import settings
from models import Organization, OrganizationAccess, PlanTier, SubscriptionStatus, User, UserRole
from services.billing.trial import is_trial_active

# Free is what an account lands on when the trial runs out: client
# organizations are a paid capability outright, profiles are capped at
# three so the product stays usable (and demoable) without a card.
# See docs/BRIEF_BILLING_TRIAL.md §8 and KAM-506.
PLAN_LIMITS = {
    PlanTier.FREE: {"client_orgs": 0, "profiles": 3},
    PlanTier.PRO: {"client_orgs": None, "profiles": None},
    PlanTier.STUDIO: {"client_orgs": None, "profiles": None},
}


def owning_coach(db: Session, organization: Organization) -> User | None:
    """The coach whose personal workspace `organization` is.

    Today's architecture (see backend/routers/auth.py `register_coach`)
    creates exactly one coach per personal workspace organization, so this
    lookup is unambiguous in practice.
    """
    return (
        db.query(User)
        .filter(User.organization_id == organization.id, User.role == UserRole.COACH)
        .first()
    )


def coach_has_org_access(db: Session, coach: User, organization_id: int) -> bool:
    """True when `organization_id` is `coach`'s workspace or granted via OrganizationAccess."""
    if coach.organization_id == organization_id:
        return True
    return (
        db.query(OrganizationAccess.id)
        .filter(
            OrganizationAccess.user_id == coach.id,
            OrganizationAccess.organization_id == organization_id,
        )
        .first()
        is not None
    )


def _primary_coach_access_query(db: Session):
    """Base query mapping OrganizationAccess rows to eligible active coaches."""
    return (
        db.query(OrganizationAccess.organization_id, User)
        .join(User, User.id == OrganizationAccess.user_id)
        .filter(
            User.role == UserRole.COACH,
            User.is_active.is_(True),
            User.organization_id.isnot(None),
        )
    )


def primary_coach(db: Session, organization: Organization) -> User | None:
    """Primary guest coach for `organization` (earliest active COACH OrganizationAccess)."""
    row = (
        _primary_coach_access_query(db)
        .filter(OrganizationAccess.organization_id == organization.id)
        .order_by(OrganizationAccess.id.asc())
        .first()
    )
    return row[1] if row is not None else None


def _coach_counted_org_ids(db: Session, coach: User) -> set[int]:
    """All organization IDs whose members count toward `coach`'s profile limit.

    Includes `coach`'s own workspace plus accessible non-workspace organizations
    that do not have their own non-superadmin ADMIN owner or owning COACH and
    for which `coach` is the primary coach (`primary_coach`, earliest active
    COACH `OrganizationAccess.id`).
    """
    org_ids: set[int] = set()
    if coach.organization_id is not None:
        org_ids.add(coach.organization_id)

    candidate_ids = [
        org_id
        for (org_id,) in db.query(Organization.id)
        .join(OrganizationAccess, OrganizationAccess.organization_id == Organization.id)
        .filter(
            OrganizationAccess.user_id == coach.id,
            Organization.is_workspace.is_(False),
        )
        .all()
    ]
    if candidate_ids:
        non_client_org_ids = {
            org_id
            for (org_id,) in db.query(User.organization_id)
            .filter(
                User.organization_id.in_(candidate_ids),
                or_(
                    and_(User.role == UserRole.ADMIN, User.is_superadmin.is_(False)),
                    User.role == UserRole.COACH,
                ),
            )
            .distinct()
            .all()
        }
        remaining_ids = [oid for oid in candidate_ids if oid not in non_client_org_ids]
        if remaining_ids:
            rows = (
                _primary_coach_access_query(db)
                .filter(OrganizationAccess.organization_id.in_(remaining_ids))
                .order_by(
                    OrganizationAccess.organization_id.asc(),
                    OrganizationAccess.id.asc(),
                )
                .all()
            )
            primary_by_org: dict[int, int] = {}
            for org_id, coach_user in rows:
                primary_by_org.setdefault(org_id, coach_user.id)
            org_ids.update(
                oid for oid in remaining_ids if primary_by_org.get(oid) == coach.id
            )

    return org_ids


def _owning_admin(db: Session, organization: Organization) -> User | None:
    """The primary account owner (earliest non-superadmin ADMIN) for a non-coach org.

    Matches coach accounting: the account owner who registered the workspace
    does not consume one of the 3 Free profile slots, while any subsequent
    members (including later-promoted admins) do count toward the limit.
    """
    return (
        db.query(User)
        .filter(
            User.organization_id == organization.id,
            User.role == UserRole.ADMIN,
            User.is_superadmin.is_(False),
        )
        .order_by(User.id.asc())
        .first()
    )


def has_owning_admin(db: Session, organization: Organization) -> bool:
    """True when `organization` has at least one non-superadmin ADMIN owner."""
    return _owning_admin(db, organization) is not None


def has_own_paid_plan(organization: Organization) -> bool:
    """True when `organization` carries its own paid subscription."""
    return (
        organization.plan != PlanTier.FREE
        or organization.subscription_status == SubscriptionStatus.ACTIVE
    )


def has_own_paid_or_trial(organization: Organization) -> bool:
    """True when `organization` carries its own paid plan or active trial."""
    return has_own_paid_plan(organization) or is_trial_active(organization)


def is_coach_client_org_candidate(db: Session, organization: Organization) -> bool:
    """True when `organization` is eligible to bill via a coach's workspace.

    Coach-managed client organizations are non-workspace orgs without an own
    paid subscription, without an owning non-superadmin ADMIN, and without an
    owning COACH. Independent company orgs with an ADMIN owner always bill on
    their own regardless of trial state or guest coach access (KAM-532).
    """
    return (
        not organization.is_workspace
        and not has_own_paid_plan(organization)
        and _owning_admin(db, organization) is None
        and owning_coach(db, organization) is None
    )


def resolve_billing_organization_for_org(
    db: Session,
    organization: Organization,
) -> Organization:
    """Resolve the effective billing Organization for a target `organization`."""
    if is_coach_client_org_candidate(db, organization):
        guest_coach = primary_coach(db, organization)
        if guest_coach is not None and guest_coach.organization is not None:
            return guest_coach.organization

    return organization


def resolve_billing_organization(
    db: Session,
    user: User,
    target_org_id: int | None = None,
) -> Organization | None:
    """Resolve the billing Organization for `user` (or `None` when exempt).

    - Superadmins bypass plan limits (`None`).
    - Coaches bill against their own workspace (`user.organization`), or against
      `resolve_billing_organization_for_org(target_org)` when acting on a
      different `target_org_id` (so a guest coach cannot bypass an independent
      company's Free limit; a secondary coach acting on another coach's client
      org bills new profiles against the primary coach's workspace returned by
      `primary_coach`, matching `_coach_counted_org_ids`).
    - Non-coach roles (`ADMIN`, `MANAGER`) bill against the primary coach's
      workspace if `target_org_id` (or `user.organization_id`) is a coach-managed
      client organization (no own ADMIN, no own paid plan) with an active coach
      `OrganizationAccess`; otherwise they bill against the organization itself.
    """
    if user.is_superadmin:
        return None

    if user.role == UserRole.COACH:
        if target_org_id is not None and target_org_id != user.organization_id:
            target_org = db.query(Organization).filter(Organization.id == target_org_id).first()
            if target_org is not None:
                return resolve_billing_organization_for_org(db, target_org)
        return user.organization

    org_id = target_org_id if target_org_id is not None else user.organization_id
    if org_id is None:
        return None

    target_org = (
        user.organization
        if (user.organization is not None and user.organization_id == org_id)
        else db.query(Organization).filter(Organization.id == org_id).first()
    )
    if target_org is None:
        return None

    return resolve_billing_organization_for_org(db, target_org)


def _count_client_orgs(db: Session, organization: Organization) -> int:
    """Client orgs = organizations a coach has been granted access to via
    OrganizationAccess, excluding their own workspace (is_workspace=True).

    Non-coach organizations cannot own client organizations (returns 0).
    """
    coach = owning_coach(db, organization)
    if coach is None:
        return 0
    return (
        db.query(OrganizationAccess)
        .join(Organization, Organization.id == OrganizationAccess.organization_id)
        .filter(
            OrganizationAccess.user_id == coach.id,
            Organization.is_workspace.is_(False),
        )
        .count()
    )


def _count_profiles(db: Session, organization: Organization) -> int:
    """Profiles = managed users (ghost or activated), excluding the account owner.

    - For a coach workspace: counts users in the coach's workspace plus every
      accessible client organization without its own ADMIN/COACH owner where
      `coach` is the primary coach (`_coach_counted_org_ids`), excluding the
      coach's own account and platform superadmins.
    - For a non-coach organization: counts users in `organization`, excluding
      the primary owning admin (if any) and platform superadmins.
    """
    coach = owning_coach(db, organization)
    if coach is not None:
        org_ids = _coach_counted_org_ids(db, coach)

        if not org_ids:
            return 0

        return (
            db.query(User)
            .filter(
                User.organization_id.in_(org_ids),
                User.id != coach.id,
                User.is_superadmin.is_(False),
            )
            .count()
        )

    owner = _owning_admin(db, organization)
    query = db.query(User).filter(
        User.organization_id == organization.id,
        User.is_superadmin.is_(False),
    )
    if owner is not None:
        query = query.filter(User.id != owner.id)
    return query.count()


def is_profile_counted_in_billing_org(
    db: Session,
    billing_org: Organization,
    user: User,
) -> bool:
    """True when `user` is already counted toward `billing_org`'s profile limit."""
    if user.is_superadmin:
        return False

    coach = owning_coach(db, billing_org)
    if coach is not None:
        return user.id != coach.id and user.organization_id in _coach_counted_org_ids(db, coach)

    owner = _owning_admin(db, billing_org)
    return (
        user.organization_id == billing_org.id
        and (owner is None or user.id != owner.id)
    )


_COUNTERS = {
    "client_orgs": _count_client_orgs,
    "profiles": _count_profiles,
}


def _limits_apply(coach: User | None) -> bool:
    return settings.billing_provider != "disabled" or coach is not None


def are_limits_enforced(db: Session, organization: Organization) -> bool:
    """Return True when plan limits apply to `organization` under current billing config.

    Mirrors `check_within_limit`: non-coach organizations are exempt while
    `BILLING_PROVIDER=disabled` (KAM-531), whereas coach workspaces remain
    subject to plan limits regardless of billing provider.
    """
    if settings.billing_provider != "disabled":
        return True
    return _limits_apply(owning_coach(db, organization))


def check_within_limit(db: Session, organization: Organization, resource: str, count: int = 1) -> dict:
    """Check if `organization` is within plan limit for `resource` when requesting `count` items.

    Returns a dict with `allowed: bool` and metadata (limit, current, remaining, requested, plan, code).
    Does not raise HTTPException.
    """
    if resource not in _COUNTERS:
        raise ValueError(f"Unknown plan-limited resource: {resource!r}")

    if is_trial_active(organization):
        return {"allowed": True, "resource": resource, "limit": None, "current": 0, "remaining": None, "requested": count}

    coach_owner = owning_coach(db, organization)

    # Non-coach organizations are not capped while billing is disabled on this
    # instance (KAM-531): users cannot upgrade via /checkout when
    # BILLING_PROVIDER=disabled. Coach workspaces keep their existing Free limits.
    if not _limits_apply(coach_owner):
        return {"allowed": True, "resource": resource, "limit": None, "current": 0, "remaining": None, "requested": count}

    # Client organizations are a coach-only capability; non-coach orgs are not
    # subject to a `client_orgs` cap (preserves unscoped / company external provisioning).
    if resource == "client_orgs" and coach_owner is None:
        return {"allowed": True, "resource": resource, "limit": None, "current": 0, "remaining": None, "requested": count}

    limit = PLAN_LIMITS.get(organization.plan, {}).get(resource)
    if limit is None:
        return {"allowed": True, "resource": resource, "limit": None, "current": 0, "remaining": None, "requested": count}

    current = _COUNTERS[resource](db, organization)
    remaining = max(0, limit - current)
    if current + count > limit:
        return {
            "allowed": False,
            "code": "plan_limit_exceeded",
            "resource": resource,
            "limit": limit,
            "current": current,
            "remaining": remaining,
            "requested": count,
            "plan": organization.plan.value if organization.plan else "free",
        }
    return {
        "allowed": True,
        "resource": resource,
        "limit": limit,
        "current": current,
        "remaining": remaining,
        "requested": count,
    }


def assert_within_limit(db: Session, organization: Organization, resource: str, count: int = 1) -> None:
    """Raise HTTP 402 if `organization` exceeds plan limit for `resource` when adding `count` items.

    `organization` must be the *billing* organization — never a coach's
    client organization. Pass `resource` as either "client_orgs" or "profiles".
    """
    check = check_within_limit(db, organization, resource, count=count)
    if not check["allowed"]:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail={
                "code": "plan_limit_exceeded",
                "resource": check["resource"],
                "limit": check["limit"],
                "current": check["current"],
            },
        )
