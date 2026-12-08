"""Tests for backend/services/plan_limits.py and its enforcement points.

Covers docs/BRIEF_BILLING_TRIAL.md §8 DoD items 2, 3, 6 for Phase 1
(provider-agnostic domain — no Stripe involved).
"""
from datetime import datetime, timedelta, timezone

import pytest

import config
from models import Organization, PlanTier, SubscriptionStatus, User, UserRole


def _register_coach(client, db_session, email="coach@example.com", full_name="Anna Kowalska"):
    """Register a coach via the self-serve endpoint, return (headers, coach_id)."""
    response = client.post(
        "/api/auth/register-coach",
        json={"email": email, "password": "password123", "full_name": full_name},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    coach = db_session.query(User).filter(User.email == email).first()
    return {"Authorization": f"Bearer {data['access_token']}"}, coach.id


def _create_client_org(client, headers, name):
    return client.post("/api/organizations", json={"name": name}, headers=headers)


def _create_ghost(client, headers, organization_id, full_name):
    return client.post(
        "/api/invitations/ghost",
        json={"full_name": full_name, "organization_id": organization_id},
        headers=headers,
    )


def _get_coach_org(db_session, coach_id):
    coach = db_session.query(User).filter(User.id == coach_id).first()
    return db_session.query(Organization).filter(Organization.id == coach.organization_id).first()


def _end_trial(db_session, coach_id):
    """Drop a freshly registered coach onto Free.

    Registration grants a product-led trial (docs §3), which is unlimited
    — every Free-limit assertion below has to get past it first. Mirrors
    what the SUBSCRIPTION_DELETED webhook does when a trial lapses.
    """
    org = _get_coach_org(db_session, coach_id)
    org.plan = PlanTier.FREE
    org.subscription_status = SubscriptionStatus.FREE
    org.trial_ends_at = None
    db_session.commit()
    return org


# ---------------------------------------------------------------------------
# client_orgs limit
# ---------------------------------------------------------------------------

def test_free_org_cannot_create_any_client_org(client, db_session):
    """Client organizations are a paid capability outright on Free."""
    headers, coach_id = _register_coach(client, db_session)
    _end_trial(db_session, coach_id)

    response = _create_client_org(client, headers, "Acme")
    assert response.status_code == 402, response.text
    assert response.json()["detail"] == {
        "code": "plan_limit_exceeded",
        "resource": "client_orgs",
        "limit": 0,
        "current": 0,
    }


def test_trial_granted_at_registration_allows_client_orgs(client, db_session):
    """The trial from registration is unlimited — no card, no 402."""
    headers, coach_id = _register_coach(client, db_session)
    org = _get_coach_org(db_session, coach_id)
    assert org.subscription_status == SubscriptionStatus.TRIALING
    assert org.trial_ends_at is not None

    for name in ("Acme", "Beta"):
        response = _create_client_org(client, headers, name)
        assert response.status_code == 201, response.text


# ---------------------------------------------------------------------------
# profiles limit
# ---------------------------------------------------------------------------

def test_free_org_at_profiles_limit_returns_402(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    for i in range(3):
        response = _create_ghost(client, headers, org_id, f"Member {i}")
        assert response.status_code == 201, response.text

    fourth = _create_ghost(client, headers, org_id, "Member 3")
    assert fourth.status_code == 402, fourth.text
    assert fourth.json()["detail"] == {
        "code": "plan_limit_exceeded",
        "resource": "profiles",
        "limit": 3,
        "current": 3,
    }


def test_bulk_import_at_boundary_leaves_no_partial_state(client, db_session):
    """3 sequential creates succeed, the 4th 402s, and the DB ends up with
    exactly 3 profiles — no partially written state from the failed 4th call.
    """
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    for i in range(3):
        response = _create_ghost(client, headers, org_id, f"Import {i}")
        assert response.status_code == 201, response.text

    fourth = _create_ghost(client, headers, org_id, "Import 3")
    assert fourth.status_code == 402, fourth.text

    db_session.expire_all()
    profile_count = (
        db_session.query(User)
        .filter(User.organization_id == org_id, User.id != coach_id)
        .count()
    )
    assert profile_count == 3


# ---------------------------------------------------------------------------
# PRO plan — unlimited
# ---------------------------------------------------------------------------

def test_pro_org_raises_no_limit_for_either_resource(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    org = _get_coach_org(db_session, coach_id)
    org.plan = PlanTier.PRO
    db_session.commit()

    for i in range(3):
        response = _create_client_org(client, headers, f"Client {i}")
        assert response.status_code == 201, response.text

    for i in range(7):
        response = _create_ghost(client, headers, org.id, f"Profile {i}")
        assert response.status_code == 201, response.text


# ---------------------------------------------------------------------------
# Trialing
# ---------------------------------------------------------------------------

def test_trialing_org_with_future_trial_end_is_unlimited(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    org = _get_coach_org(db_session, coach_id)
    org.subscription_status = SubscriptionStatus.TRIALING
    org.trial_ends_at = datetime.now(timezone.utc) + timedelta(days=30)
    db_session.commit()

    first = _create_client_org(client, headers, "Acme")
    assert first.status_code == 201, first.text
    second = _create_client_org(client, headers, "Beta")
    assert second.status_code == 201, second.text


def test_trialing_org_with_past_trial_end_falls_back_to_plan_limit(client, db_session):
    """An expired trial nobody downgraded yet must not stay unlimited."""
    headers, coach_id = _register_coach(client, db_session)
    org = _get_coach_org(db_session, coach_id)
    org.subscription_status = SubscriptionStatus.TRIALING
    org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    response = _create_client_org(client, headers, "Acme")
    assert response.status_code == 402, response.text


# ---------------------------------------------------------------------------
# Reads are never limited
# ---------------------------------------------------------------------------

def test_reads_still_work_for_over_limit_org(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    for i in range(3):
        assert _create_ghost(client, headers, org_id, f"Member {i}").status_code == 201
    assert _create_ghost(client, headers, org_id, "Member 3").status_code == 402

    users_response = client.get("/api/users", headers=headers)
    assert users_response.status_code == 200
    assert len(users_response.json()) == 4  # 3 ghosts + the coach

    orgs_response = client.get("/api/organizations", headers=headers)
    assert orgs_response.status_code == 200


# ---------------------------------------------------------------------------
# Admin override
# ---------------------------------------------------------------------------

def test_admin_override_sets_trial_ends_at_and_is_not_clobbered(client, db_session, auth_headers_admin):
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id

    trial_ends_at = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    response = client.patch(
        f"/api/admin/organizations/{org_id}/billing",
        json={"trial_ends_at": trial_ends_at},
        headers=auth_headers_admin,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["subscription_status"] == "trialing"
    assert data["trial_ends_at"] is not None

    # An unrelated update to the organization must not clobber the override.
    rename = client.patch(
        f"/api/organizations/{org_id}",
        json={"name": "Renamed Workspace"},
        headers=headers,
    )
    assert rename.status_code == 200, rename.text

    db_session.expire_all()
    org = db_session.query(Organization).filter(Organization.id == org_id).first()
    assert org.trial_ends_at is not None
    assert org.subscription_status == SubscriptionStatus.TRIALING


def test_admin_override_requires_admin_role(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()

    response = client.patch(
        f"/api/admin/organizations/{coach.organization_id}/billing",
        json={"plan": "pro"},
        headers=headers,
    )
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# GET /api/billing/check-limit & parse-pdf intent guard
# ---------------------------------------------------------------------------

def test_check_limit_endpoint_profiles_and_client_orgs(client, db_session):
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    # Free coach starts with 0 profiles (the coach themselves does not count against the 3 ghost profiles limit)
    res = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["allowed"] is True
    assert data["resource"] == "profiles"
    assert data["limit"] == 3
    assert data["current"] == 0

    # Add 3 members to reach the limit
    for i in range(3):
        assert _create_ghost(client, headers, org_id, f"Member {i}").status_code == 201

    # Now profiles limit is reached
    res = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["allowed"] is False
    assert data["code"] == "plan_limit_exceeded"
    assert data["current"] == 3

    # Client orgs is 0 on Free plan
    res = client.get("/api/billing/check-limit?resource=client_orgs", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["allowed"] is False
    assert data["limit"] == 0


from unittest.mock import patch
from services.gallup_pdf_parser import GallupPersonInfo

@patch("routers.gallup.extract_gallup_rankings")
def test_parse_pdf_intent_guard_only_blocks_new_profile(mock_extract, client, db_session):
    mock_extract.return_value = ({"achiever": 1}, 5, GallupPersonInfo())
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    # Fill 3 profiles to hit limit
    for i in range(3):
        assert _create_ghost(client, headers, org_id, f"Member {i}").status_code == 201

    pdf_content = b"%PDF-1.4 test content"

    # intent=new_profile should be blocked with 402
    res_new = client.post(
        "/api/gallup/parse-pdf?intent=new_profile",
        files={"file": ("test.pdf", pdf_content, "application/pdf")},
        headers=headers,
    )
    assert res_new.status_code == 402, res_new.text
    assert res_new.json()["detail"]["code"] == "plan_limit_exceeded"

    # intent=existing (updating existing member / own talents) must be allowed
    res_existing = client.post(
        "/api/gallup/parse-pdf?intent=existing",
        files={"file": ("test.pdf", pdf_content, "application/pdf")},
        headers=headers,
    )
    assert res_existing.status_code == 200, res_existing.text
    assert res_existing.json()["rankings"]["achiever"] == 1

    # Default (no query param) defaults to existing -> allowed
    res_default = client.post(
        "/api/gallup/parse-pdf",
        files={"file": ("test.pdf", pdf_content, "application/pdf")},
        headers=headers,
    )
    assert res_default.status_code == 200, res_default.text


def test_check_limit_with_batch_count(client, db_session):
    """Test batch pre-check: a coach with 2/3 profiles can add 1, but not 2 or 5."""
    headers, coach_id = _register_coach(client, db_session)
    coach = db_session.query(User).filter(User.id == coach_id).first()
    org_id = coach.organization_id
    _end_trial(db_session, coach_id)

    # Add 2 members (current = 2 / 3)
    for i in range(2):
        assert _create_ghost(client, headers, org_id, f"Member {i}").status_code == 201

    # count=1 is within remaining limit (2 + 1 = 3 <= 3)
    res_1 = client.get("/api/billing/check-limit?resource=profiles&count=1", headers=headers)
    assert res_1.status_code == 200
    data_1 = res_1.json()
    assert data_1["allowed"] is True
    assert data_1["current"] == 2
    assert data_1["remaining"] == 1
    assert data_1["requested"] == 1

    # count=2 exceeds limit (2 + 2 = 4 > 3)
    res_2 = client.get("/api/billing/check-limit?resource=profiles&count=2", headers=headers)
    assert res_2.status_code == 200
    data_2 = res_2.json()
    assert data_2["allowed"] is False
    assert data_2["code"] == "plan_limit_exceeded"
    assert data_2["current"] == 2
    assert data_2["remaining"] == 1
    assert data_2["requested"] == 2

    # count=5 (uploading 5 PDFs when only 1 spot left) is immediately rejected
    res_5 = client.get("/api/billing/check-limit?resource=profiles&count=5", headers=headers)
    assert res_5.status_code == 200
    data_5 = res_5.json()
    assert data_5["allowed"] is False
    assert data_5["remaining"] == 1
    assert data_5["requested"] == 5


# ---------------------------------------------------------------------------
# Non-coach (personal / company ADMIN & MANAGER) Free limits — KAM-506
# ---------------------------------------------------------------------------

def _register_personal_admin(client, db_session, email="leader@example.com", full_name="Jan Lider"):
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "password123", "full_name": full_name},
    )
    assert response.status_code == 201, response.text
    admin = db_session.query(User).filter(User.email == email).first()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}, admin.id


def _create_direct_user(client, headers, email, full_name, role="user"):
    return client.post(
        "/api/users",
        json={
            "email": email,
            "password": "password123",
            "full_name": full_name,
            "role": role,
        },
        headers=headers,
    )


def test_non_coach_registration_trial_allows_more_than_3_profiles(client, db_session):
    """During the 14-day trial from POST /api/auth/register, profiles are unlimited."""
    headers, admin_id = _register_personal_admin(client, db_session)
    org = _get_coach_org(db_session, admin_id)
    assert org.subscription_status == SubscriptionStatus.TRIALING
    assert org.trial_ends_at is not None

    for i in range(5):
        res = _create_ghost(client, headers, org.id, f"Trial Member {i}")
        assert res.status_code == 201, res.text


def test_non_coach_expired_trial_enforces_free_profile_limit(client, db_session, monkeypatch):
    """Once the 14-day trial expires (even before webhook flips status to FREE),
    non-coach orgs are capped at 3 managed profiles across ghost & user creation
    when billing is enabled.
    """
    monkeypatch.setattr(config.settings, "billing_provider", "fake")
    headers, admin_id = _register_personal_admin(client, db_session)
    org = _get_coach_org(db_session, admin_id)
    # Simulate natural 14-day trial expiry without webhook mutation
    org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    check_start = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert check_start.status_code == 200, check_start.text
    assert check_start.json()["allowed"] is True
    assert check_start.json()["limit"] == 3
    assert check_start.json()["current"] == 0
    assert check_start.json()["remaining"] == 3

    # Create 2 ghosts + 1 direct user = 3 managed profiles
    assert _create_ghost(client, headers, org.id, "Teammate 1").status_code == 201
    assert _create_ghost(client, headers, org.id, "Teammate 2").status_code == 201
    third = _create_direct_user(client, headers, "teammate3@example.com", "Teammate 3")
    assert third.status_code == 201, third.text
    third_id = third.json()["id"]

    # Promoting a member to ADMIN must NOT free up a profile slot
    promote = client.patch(f"/api/users/{third_id}/role", json={"role": "admin"}, headers=headers)
    assert promote.status_code == 200, promote.text

    check_full = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert check_full.status_code == 200, check_full.text
    assert check_full.json()["allowed"] is False
    assert check_full.json()["code"] == "plan_limit_exceeded"
    assert check_full.json()["limit"] == 3
    assert check_full.json()["current"] == 3
    assert check_full.json()["remaining"] == 0

    fourth_ghost = _create_ghost(client, headers, org.id, "Teammate 4")
    assert fourth_ghost.status_code == 402, fourth_ghost.text
    assert fourth_ghost.json()["detail"] == {
        "code": "plan_limit_exceeded",
        "resource": "profiles",
        "limit": 3,
        "current": 3,
    }

    fourth_user = _create_direct_user(client, headers, "teammate4@example.com", "Teammate 4")
    assert fourth_user.status_code == 402, fourth_user.text
    assert fourth_user.json()["detail"]["code"] == "plan_limit_exceeded"


@patch("routers.gallup.extract_gallup_rankings")
def test_non_coach_expired_trial_blocks_parse_pdf_new_profile_only(mock_extract, client, db_session, monkeypatch):
    monkeypatch.setattr(config.settings, "billing_provider", "fake")
    mock_extract.return_value = ({"achiever": 1}, 5, GallupPersonInfo())
    headers, admin_id = _register_personal_admin(client, db_session, email="pdf-leader@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    for i in range(3):
        assert _create_ghost(client, headers, org.id, f"Member {i}").status_code == 201

    pdf_content = b"%PDF-1.4 test content"
    res_new = client.post(
        "/api/gallup/parse-pdf?intent=new_profile",
        files={"file": ("test.pdf", pdf_content, "application/pdf")},
        headers=headers,
    )
    assert res_new.status_code == 402, res_new.text
    assert res_new.json()["detail"]["code"] == "plan_limit_exceeded"

    res_existing = client.post(
        "/api/gallup/parse-pdf?intent=existing",
        files={"file": ("test.pdf", pdf_content, "application/pdf")},
        headers=headers,
    )
    assert res_existing.status_code == 200, res_existing.text


def test_non_coach_pro_plan_removes_profile_limit(client, db_session):
    headers, admin_id = _register_personal_admin(client, db_session, email="pro-leader@example.com")
    org = _get_coach_org(db_session, admin_id)
    org.plan = PlanTier.PRO
    org.subscription_status = SubscriptionStatus.ACTIVE
    org.trial_ends_at = None
    db_session.commit()

    for i in range(5):
        assert _create_ghost(client, headers, org.id, f"Pro Member {i}").status_code == 201


def test_manager_in_non_coach_free_org_is_subject_to_profile_limit(client, db_session, monkeypatch):
    from auth import create_access_token

    monkeypatch.setattr(config.settings, "billing_provider", "fake")
    headers, admin_id = _register_personal_admin(client, db_session, email="owner-mgr@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    mgr_res = _create_direct_user(client, headers, "mgr@example.com", "Manager User", role="manager")
    assert mgr_res.status_code == 201, mgr_res.text
    mgr_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(mgr_res.json()['id'])})}"}

    # Manager + 2 ghosts = 3 managed profiles (owner excluded)
    assert _create_ghost(client, mgr_headers, org.id, "Member A").status_code == 201
    assert _create_ghost(client, mgr_headers, org.id, "Member B").status_code == 201

    check_res = client.get("/api/billing/check-limit?resource=profiles", headers=mgr_headers)
    assert check_res.status_code == 200
    assert check_res.json()["allowed"] is False
    assert check_res.json()["current"] == 3

    fourth = _create_ghost(client, mgr_headers, org.id, "Member C")
    assert fourth.status_code == 402, fourth.text


def test_manager_in_coach_client_org_resolves_to_coach_billing_org(client, db_session):
    from auth import create_access_token

    coach_headers, coach_id = _register_coach(client, db_session, email="pro-coach@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    coach_org.plan = PlanTier.PRO
    coach_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_org.trial_ends_at = None
    db_session.commit()

    client_org_res = _create_client_org(client, coach_headers, "Client Co")
    assert client_org_res.status_code == 201, client_org_res.text
    client_org_id = client_org_res.json()["id"]

    # Create a Manager inside the client org (client_org.plan is FREE, but coach is PRO)
    mgr_res = client.post(
        "/api/users",
        json={
            "email": "client-mgr@example.com",
            "password": "password123",
            "full_name": "Client Manager",
            "role": "manager",
        },
        headers={**coach_headers, "X-Organization-Id": str(client_org_id)},
    )
    assert mgr_res.status_code == 201, mgr_res.text
    mgr_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(mgr_res.json()['id'])})}"}

    # Client manager is NOT blocked by client_org's default FREE row because coach is PRO
    for i in range(4):
        assert _create_ghost(client, mgr_headers, client_org_id, f"Client Member {i}").status_code == 201

    # When the coach drops back to FREE, the client manager is capped by the coach's quota
    _end_trial(db_session, coach_id)
    check_res = client.get("/api/billing/check-limit?resource=profiles", headers=mgr_headers)
    assert check_res.status_code == 200
    assert check_res.json()["allowed"] is False
    assert _create_ghost(client, mgr_headers, client_org_id, "Over Limit").status_code == 402


def test_superadmin_bypasses_plan_limits(client, db_session, auth_headers_admin):
    _, admin_id = _register_personal_admin(client, db_session, email="sa-target@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    sa_headers = {**auth_headers_admin, "X-Organization-Id": str(org.id)}
    for i in range(4):
        res = _create_direct_user(client, sa_headers, f"sa-user-{i}@example.com", f"SA User {i}")
        assert res.status_code == 201, res.text


def test_check_within_limit_non_coach_client_orgs_allowed_on_free(db_session):
    from services.plan_limits import check_within_limit

    org = Organization(
        name="Direct Free Org",
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
        trial_ends_at=None,
    )
    db_session.add(org)
    db_session.commit()

    res = check_within_limit(db_session, org, "client_orgs")
    assert res["allowed"] is True
    assert res["limit"] is None


def test_company_registration_with_org_name_enforces_free_limit_after_trial(client, db_session, monkeypatch):
    """Non-coach company registration (is_workspace=False) follows the same trial -> Free 3-profile cap."""
    monkeypatch.setattr(config.settings, "billing_provider", "fake")
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "company-owner@example.com",
            "password": "password123",
            "full_name": "Company Owner",
            "organization_name": "Acme Sp. z o.o.",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    owner = db_session.query(User).filter(User.email == "company-owner@example.com").first()
    org = _get_coach_org(db_session, owner.id)
    assert org.is_workspace is False
    assert org.subscription_status == SubscriptionStatus.TRIALING

    # Expire the 14-day trial
    org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.commit()

    for i in range(3):
        assert _create_ghost(client, headers, org.id, f"Employee {i}").status_code == 201

    fourth = _create_ghost(client, headers, org.id, "Employee 3")
    assert fourth.status_code == 402, fourth.text
    assert fourth.json()["detail"]["code"] == "plan_limit_exceeded"


def test_billing_status_and_checkout_for_coach_client_org(client, db_session):
    """Client org manager sees coach's effective plan/status without coach's card details or checkout access."""
    from auth import create_access_token

    coach_headers, coach_id = _register_coach(client, db_session, email="billing-coach@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    coach_org.plan = PlanTier.PRO
    coach_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_org.trial_ends_at = None
    coach_org.payment_method_last4 = "4242"
    coach_org.current_period_end = datetime.now(timezone.utc) + timedelta(days=30)
    db_session.commit()

    client_org = _create_client_org(client, coach_headers, "Managed Client").json()
    mgr_res = client.post(
        "/api/users",
        json={
            "email": "managed-mgr@example.com",
            "password": "password123",
            "full_name": "Managed Manager",
            "role": "manager",
        },
        headers={**coach_headers, "X-Organization-Id": str(client_org["id"])},
    )
    assert mgr_res.status_code == 201, mgr_res.text
    mgr_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(mgr_res.json()['id'])})}"}

    status_res = client.get("/api/billing/status", headers=mgr_headers)
    assert status_res.status_code == 200, status_res.text
    data = status_res.json()
    assert data["plan"] == "pro"
    assert data["subscription_status"] == "active"
    assert data["enabled"] is False
    assert data["managed_by_coach"] is True
    assert data["plans"] == []
    assert data["payment_method_last4"] is None
    assert data["current_period_end"] is None

    coach_status = client.get("/api/billing/status", headers=coach_headers).json()
    assert coach_status["managed_by_coach"] is False

    checkout_res = client.post("/api/billing/checkout", json={"plan": "pro"}, headers=mgr_headers)
    assert checkout_res.status_code == 403
    portal_res = client.get("/api/billing/portal", headers=mgr_headers)
    assert portal_res.status_code == 403


def test_guest_free_coach_access_does_not_override_company_pro_or_trial(client, db_session):
    """A guest FREE coach added via OrganizationAccess cannot restrict an independent PRO/trialing company;
    inactive coaches are ignored in favor of active coaches."""
    from models import OrganizationAccess

    # 1. Independent company on active trial with guest FREE coach -> stays unlimited
    company_headers, company_admin_id = _register_personal_admin(
        client, db_session, email="indie-trial@example.com"
    )
    company_org = _get_coach_org(db_session, company_admin_id)

    _, free_coach_id = _register_coach(client, db_session, email="guest-free-coach@example.com")
    _end_trial(db_session, free_coach_id)
    db_session.add(OrganizationAccess(user_id=free_coach_id, organization_id=company_org.id))
    db_session.commit()

    for i in range(4):
        assert _create_ghost(client, company_headers, company_org.id, f"Trial Staff {i}").status_code == 201

    # 2. Same company moves to PRO after trial expiry -> guest FREE coach still cannot block it
    company_org.plan = PlanTier.PRO
    company_org.subscription_status = SubscriptionStatus.ACTIVE
    company_org.trial_ends_at = None
    db_session.commit()
    assert _create_ghost(client, company_headers, company_org.id, "Pro Staff 5").status_code == 201

    # 3. Inactive FREE coach on a coach client org is skipped in favor of active PRO coach
    pro_headers, pro_coach_id = _register_coach(client, db_session, email="active-pro-coach@example.com")
    pro_org = _get_coach_org(db_session, pro_coach_id)
    pro_org.plan = PlanTier.PRO
    pro_org.subscription_status = SubscriptionStatus.ACTIVE
    pro_org.trial_ends_at = None

    free_coach = db_session.query(User).filter(User.id == free_coach_id).first()
    free_coach.is_active = False

    client_org = Organization(name="Shared Client", is_workspace=False)
    db_session.add(client_org)
    db_session.flush()
    db_session.add(OrganizationAccess(user_id=free_coach_id, organization_id=client_org.id))
    db_session.add(OrganizationAccess(user_id=pro_coach_id, organization_id=client_org.id))
    db_session.commit()

    from services.plan_limits import resolve_billing_organization

    client_mgr = User(
        email="shared-mgr@example.com",
        hashed_password="x",
        full_name="Shared Mgr",
        role=UserRole.MANAGER,
        organization_id=client_org.id,
    )
    db_session.add(client_mgr)
    db_session.commit()
    resolved = resolve_billing_organization(db_session, client_mgr)
    assert resolved is not None
    assert resolved.id == pro_org.id


def test_billing_endpoints_reject_regular_user_with_403(client, db_session):
    """Regular USER members cannot access billing status, checkout, portal, or callback."""
    from auth import create_access_token

    headers, admin_id = _register_personal_admin(client, db_session, email="rbac-owner@example.com")
    org = _get_coach_org(db_session, admin_id)
    member_res = _create_direct_user(client, headers, "regular-emp@example.com", "Regular Employee", role="user")
    assert member_res.status_code == 201, member_res.text
    user_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(member_res.json()['id'])})}"}

    assert client.get("/api/billing/status", headers=user_headers).status_code == 403
    assert client.post("/api/billing/checkout", json={"plan": "pro"}, headers=user_headers).status_code == 403
    assert client.get("/api/billing/portal", headers=user_headers).status_code == 403
    assert (
        client.post(
            "/api/billing/checkout/callback",
            json={"organization_id": org.id, "session_id": "fake_1", "outcome": "success"},
            headers=user_headers,
        ).status_code
        == 403
    )


@patch("routers.gallup.extract_gallup_rankings")
def test_parse_pdf_new_profile_for_regular_user_not_blocked_by_402(mock_extract, client, db_session):
    """Regular USER calling parse-pdf?intent=new_profile should not get 402 even when org is at limit."""
    from auth import create_access_token

    mock_extract.return_value = ({"achiever": 1}, 5, GallupPersonInfo())
    headers, admin_id = _register_personal_admin(client, db_session, email="pdf-user-owner@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    emp = _create_direct_user(client, headers, "pdf-emp@example.com", "Employee", role="user")
    assert emp.status_code == 201
    for i in range(2):
        assert _create_ghost(client, headers, org.id, f"Ghost {i}").status_code == 201

    user_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(emp.json()['id'])})}"}
    res = client.post(
        "/api/gallup/parse-pdf?intent=new_profile",
        files={"file": ("test.pdf", b"%PDF-1.4 test", "application/pdf")},
        headers=user_headers,
    )
    assert res.status_code == 200, res.text


def test_external_provision_org_team_with_non_coach_free_key_succeeds(client, db_session):
    """Non-coach Free org API key must not be blocked by client_orgs=0 on provision/org-team."""
    from models import ApiKey

    _, admin_id = _register_personal_admin(client, db_session, email="ext-company@example.com")
    company_org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    key = ApiKey(key="ext_company_free_key", name="Company Team App", is_active=True, organization_id=company_org.id)
    db_session.add(key)
    db_session.commit()

    res = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Provisioned Child Org", "team_name": "Core Team"},
        headers={"X-API-Key": key.key},
    )
    assert res.status_code == 200, res.text
    assert res.json()["org_created"] is True
    assert res.json()["team_created"] is True


def test_external_provision_org_team_then_users_for_pro_and_trial_and_free_keys(client, db_session, monkeypatch):
    """External provisioning via `org-team` -> `users`:
    - PRO key -> all 5 users created;
    - active trial key -> all 5 users created;
    - Free post-trial key provisioning directly into own org -> 3 created, 4th errors (402);
    - Free post-trial key provisioning into child org from org-team -> falls back to key_org (created=5 when key_org has 0 profiles; blocked when key_org is at 3/3, see KAM-533).
    """
    from models import ApiKey, Team

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    # 1. PRO key -> org-team -> users (5 emails -> all 5 created)
    _, pro_admin_id = _register_personal_admin(client, db_session, email="ext-pro@example.com")
    pro_org = _get_coach_org(db_session, pro_admin_id)
    pro_org.plan = PlanTier.PRO
    pro_org.subscription_status = SubscriptionStatus.ACTIVE
    pro_org.trial_ends_at = None
    db_session.add(ApiKey(key="ext_pro_key", name="PRO App", is_active=True, organization_id=pro_org.id))
    db_session.commit()

    pro_ot = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "PRO Child Org", "team_name": "PRO Team"},
        headers={"X-API-Key": "ext_pro_key"},
    )
    assert pro_ot.status_code == 200, pro_ot.text

    with patch("routers.external.send_invitation_email"):
        pro_users = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": pro_ot.json()["org_id"],
                "team_id": pro_ot.json()["team_id"],
                "users": [
                    {"email": f"pro-ext-{i}@example.com", "full_name": f"PRO Ext {i}"}
                    for i in range(5)
                ],
            },
            headers={"X-API-Key": "ext_pro_key"},
        )
    assert pro_users.status_code == 200, pro_users.text
    assert pro_users.json()["created"] == 5
    assert pro_users.json()["errors"] == 0

    # 2. Active trial key -> org-team -> users (5 emails -> all 5 created)
    _, trial_admin_id = _register_personal_admin(client, db_session, email="ext-trial@example.com")
    trial_org = _get_coach_org(db_session, trial_admin_id)
    db_session.add(ApiKey(key="ext_trial_key", name="Trial App", is_active=True, organization_id=trial_org.id))
    db_session.commit()

    trial_ot = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Trial Child Org", "team_name": "Trial Team"},
        headers={"X-API-Key": "ext_trial_key"},
    )
    assert trial_ot.status_code == 200, trial_ot.text

    with patch("routers.external.send_invitation_email"):
        trial_users = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": trial_ot.json()["org_id"],
                "team_id": trial_ot.json()["team_id"],
                "users": [
                    {"email": f"trial-ext-{i}@example.com", "full_name": f"Trial Ext {i}"}
                    for i in range(5)
                ],
            },
            headers={"X-API-Key": "ext_trial_key"},
        )
    assert trial_users.status_code == 200, trial_users.text
    assert trial_users.json()["created"] == 5
    assert trial_users.json()["errors"] == 0

    # 3. Free post-trial key -> direct org provisioning capped at 3, child org reflects key_org count
    _, free_admin_id = _register_personal_admin(client, db_session, email="ext-free@example.com")
    free_org = _get_coach_org(db_session, free_admin_id)
    free_org.is_workspace = False
    _end_trial(db_session, free_admin_id)
    free_team = Team(name="Free Own Team", organization_id=free_org.id)
    db_session.add_all([
        free_team,
        ApiKey(key="ext_free_key", name="Free App", is_active=True, organization_id=free_org.id),
    ])
    db_session.commit()

    # 3a. Provisioning into child org while free_org has 0 profiles falls back to key_org (KAM-533)
    free_child_ot = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Free Child Org", "team_name": "Free Child Team"},
        headers={"X-API-Key": "ext_free_key"},
    )
    assert free_child_ot.status_code == 200, free_child_ot.text
    with patch("routers.external.send_invitation_email"):
        free_child_users = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": free_child_ot.json()["org_id"],
                "team_id": free_child_ot.json()["team_id"],
                "users": [
                    {"email": f"free-child-{i}@example.com", "full_name": f"Free Child {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_free_key"},
        )
    assert free_child_users.status_code == 200, free_child_users.text
    assert free_child_users.json()["created"] == 4
    assert free_child_users.json()["errors"] == 0

    # 3b. Provisioning directly into free_org caps at 3 profiles and 4th errors (402)
    with patch("routers.external.send_invitation_email"):
        free_own_users = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": free_org.id,
                "team_id": free_team.id,
                "users": [
                    {"email": f"free-own-{i}@example.com", "full_name": f"Free Own {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_free_key"},
        )
    assert free_own_users.status_code == 200, free_own_users.text
    body = free_own_users.json()
    assert body["created"] == 3
    assert body["errors"] == 1
    assert "402" in body["results"][3]["error"] or "plan_limit_exceeded" in body["results"][3]["error"]


def test_move_user_organization_enforces_target_billing_limit(client, db_session):
    """Moving a user into a different billing org on Free enforces its 3-profile cap;
    moving within the same coach billing org does not double-count."""
    from models import OrganizationAccess

    # 1. Coach moves individual client into Coach's own client org (same billing org) -> allowed even on Free
    coach_headers, coach_id = _register_coach(client, db_session, email="move-coach@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    client_org = _create_client_org(client, coach_headers, "Coach Client Org").json()
    _end_trial(db_session, coach_id)

    g1 = _create_ghost(client, coach_headers, coach_org.id, "Client 1")
    g2 = _create_ghost(client, coach_headers, coach_org.id, "Client 2")
    g3 = _create_ghost(client, coach_headers, coach_org.id, "Client 3")
    assert g1.status_code == 201 and g2.status_code == 201 and g3.status_code == 201

    same_billing_move = client.post(
        f"/api/users/{g1.json()['user_id']}/move-organization",
        json={"organization_id": client_org["id"]},
        headers=coach_headers,
    )
    assert same_billing_move.status_code == 200, same_billing_move.text

    # 2. Moving into a target org billed to a different FREE org at 3/3 limit -> 402
    coach_a_headers, coach_a_id = _register_coach(client, db_session, email="move-coach-a@example.com")
    coach_a_org = _get_coach_org(db_session, coach_a_id)
    coach_a_org.plan = PlanTier.PRO
    coach_a_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_a_org.trial_ends_at = None
    db_session.commit()

    user_from_a = _create_ghost(client, coach_a_headers, coach_a_org.id, "From Coach A")
    assert user_from_a.status_code == 201

    # Coach's client_org is billed to `coach_org` (FREE, already at 3/3 profiles from step 1)
    # Grant coach_a secondary access to client_org; primary billing owner remains `coach_org`.
    db_session.add(OrganizationAccess(user_id=coach_a_id, organization_id=client_org["id"]))
    db_session.commit()

    cross_billing_move = client.post(
        f"/api/users/{user_from_a.json()['user_id']}/move-organization",
        json={"organization_id": client_org["id"]},
        headers=coach_a_headers,
    )
    assert cross_billing_move.status_code == 402, cross_billing_move.text
    assert cross_billing_move.json()["detail"]["code"] == "plan_limit_exceeded"


# ---------------------------------------------------------------------------
# KAM-531: Billing provider gate for non-coach Free limits
# ---------------------------------------------------------------------------

def test_non_coach_free_with_billing_disabled_bypasses_profile_limit(client, db_session, monkeypatch):
    """When BILLING_PROVIDER=disabled, non-coach Free orgs are not capped at 3 profiles."""
    monkeypatch.setattr(config.settings, "billing_provider", "disabled")
    headers, admin_id = _register_personal_admin(client, db_session, email="disabled-noncoach@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    for i in range(4):
        res = _create_ghost(client, headers, org.id, f"Ghost {i}")
        assert res.status_code == 201, res.text

    user_res = _create_direct_user(client, headers, "direct5@example.com", "Direct Member 5")
    assert user_res.status_code == 201, user_res.text

    check_res = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert check_res.status_code == 200, check_res.text
    data = check_res.json()
    assert data["allowed"] is True
    assert data["limit"] is None


@pytest.mark.parametrize("provider", ["fake", "stripe"])
def test_non_coach_free_with_billing_enabled_enforces_402(client, db_session, monkeypatch, provider):
    """With billing enabled (fake or stripe), non-coach Free orgs hit 402 above 3 profiles."""
    monkeypatch.setattr(config.settings, "billing_provider", provider)
    headers, admin_id = _register_personal_admin(client, db_session, email=f"enabled-{provider}@example.com")
    org = _get_coach_org(db_session, admin_id)
    _end_trial(db_session, admin_id)

    for i in range(3):
        assert _create_ghost(client, headers, org.id, f"Member {i}").status_code == 201

    check_res = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert check_res.status_code == 200, check_res.text
    assert check_res.json()["allowed"] is False
    assert check_res.json()["limit"] == 3

    fourth_ghost = _create_ghost(client, headers, org.id, "Member 3")
    assert fourth_ghost.status_code == 402, fourth_ghost.text
    assert fourth_ghost.json()["detail"]["code"] == "plan_limit_exceeded"

    fourth_user = _create_direct_user(client, headers, f"u4-{provider}@example.com", "Member 4")
    assert fourth_user.status_code == 402, fourth_user.text
    assert fourth_user.json()["detail"]["code"] == "plan_limit_exceeded"


def test_coach_free_with_billing_disabled_still_enforces_limits(client, db_session, monkeypatch):
    """Coach workspaces keep Free limits even when BILLING_PROVIDER=disabled (no regression)."""
    monkeypatch.setattr(config.settings, "billing_provider", "disabled")
    headers, coach_id = _register_coach(client, db_session, email="disabled-coach@example.com")
    org = _get_coach_org(db_session, coach_id)
    _end_trial(db_session, coach_id)

    client_org_res = _create_client_org(client, headers, "Blocked Client")
    assert client_org_res.status_code == 402, client_org_res.text
    assert client_org_res.json()["detail"]["resource"] == "client_orgs"

    check_orgs = client.get("/api/billing/check-limit?resource=client_orgs", headers=headers)
    assert check_orgs.status_code == 200
    assert check_orgs.json()["allowed"] is False
    assert check_orgs.json()["limit"] == 0

    for i in range(3):
        assert _create_ghost(client, headers, org.id, f"Coach Client {i}").status_code == 201

    check_profiles = client.get("/api/billing/check-limit?resource=profiles", headers=headers)
    assert check_profiles.status_code == 200
    assert check_profiles.json()["allowed"] is False
    assert check_profiles.json()["limit"] == 3

    fourth = _create_ghost(client, headers, org.id, "Coach Client 3")
    assert fourth.status_code == 402, fourth.text
    assert fourth.json()["detail"]["code"] == "plan_limit_exceeded"
