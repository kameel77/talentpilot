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
    - Free post-trial non-coach key provisioning into child org from org-team -> exempt from Free profile limit even when key_org is already at 3/3 (KAM-533).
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

    # 3c. Even after free_org hits 3/3 profiles, provisioning into a child org from org-team stays unlimited (KAM-533)
    free_child_after_cap_ot = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Free Child Org After Cap", "team_name": "Free Child Team 2"},
        headers={"X-API-Key": "ext_free_key"},
    )
    assert free_child_after_cap_ot.status_code == 200, free_child_after_cap_ot.text
    with patch("routers.external.send_invitation_email"):
        free_child_after_cap_users = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": free_child_after_cap_ot.json()["org_id"],
                "team_id": free_child_after_cap_ot.json()["team_id"],
                "users": [
                    {"email": f"free-child-after-{i}@example.com", "full_name": f"Free Child After {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_free_key"},
        )
    assert free_child_after_cap_users.status_code == 200, free_child_after_cap_users.text
    assert free_child_after_cap_users.json()["created"] == 4
    assert free_child_after_cap_users.json()["errors"] == 0


def test_external_coach_free_key_rejects_unrelated_org_and_caps_own_client_org(client, db_session):
    """KAM-533 Case 1: Coach API key rejects unrelated orgs with 403 and enforces coach's Free cap on accessible client orgs."""
    from models import ApiKey, OrganizationAccess, Team

    coach_headers, coach_id = _register_coach(client, db_session, email="ext-coach1@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    client_org = _create_client_org(client, coach_headers, "Coach Own Client").json()
    client_team = Team(name="Client Team", organization_id=client_org["id"])

    unrelated_org = Organization(name="Unrelated Org", is_workspace=False)
    db_session.add_all([client_team, unrelated_org])
    db_session.flush()
    unrelated_team = Team(name="Unrelated Team", organization_id=unrelated_org.id)
    db_session.add(unrelated_team)
    db_session.add(ApiKey(key="ext_coach1_key", name="Coach1 App", is_active=True, organization_id=coach_org.id))
    db_session.commit()

    _end_trial(db_session, coach_id)

    # Unrelated org is rejected with 403 on both provision/org-team and provision/users
    ot_denied = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_id": unrelated_org.id, "org_name": "Unrelated Org", "team_name": "Blocked Team"},
        headers={"X-API-Key": "ext_coach1_key"},
    )
    assert ot_denied.status_code == 403, ot_denied.text

    with patch("routers.external.send_invitation_email"):
        users_denied = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": unrelated_org.id,
                "team_id": unrelated_team.id,
                "users": [
                    {"email": f"unrelated-{i}@example.com", "full_name": f"Unrelated {i}"}
                    for i in range(6)
                ],
            },
            headers={"X-API-Key": "ext_coach1_key"},
        )
    assert users_denied.status_code == 403, users_denied.text
    assert db_session.query(User).filter(User.organization_id == unrelated_org.id).count() == 0

    # Accessible client org enforces the Free coach's 3-profile cap
    with patch("routers.external.send_invitation_email"):
        client_res = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": client_org["id"],
                "team_id": client_team.id,
                "users": [
                    {"email": f"coach1-client-{i}@example.com", "full_name": f"Coach1 Client {i}"}
                    for i in range(5)
                ],
            },
            headers={"X-API-Key": "ext_coach1_key"},
        )
    assert client_res.status_code == 200, client_res.text
    assert client_res.json()["created"] == 3
    assert client_res.json()["errors"] == 2

    # PRO coach creating org via provision/org-team gets OrganizationAccess automatically
    coach_org.plan = PlanTier.PRO
    coach_org.subscription_status = SubscriptionStatus.ACTIVE
    db_session.commit()
    pro_ot = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Coach PRO OrgTeam", "team_name": "Coach PRO Team"},
        headers={"X-API-Key": "ext_coach1_key"},
    )
    assert pro_ot.status_code == 200, pro_ot.text
    access = (
        db_session.query(OrganizationAccess)
        .filter(
            OrganizationAccess.user_id == coach_id,
            OrganizationAccess.organization_id == pro_ot.json()["org_id"],
        )
        .first()
    )
    assert access is not None


def test_external_coach_org_team_then_users_counts_toward_coach_limit(client, db_session):
    """KAM-533: After provision/org-team with a coach key, provision/users into that org
    succeeds and increments the coach's profile counter (enforcing Free 3-profile cap once trial ends)."""
    from models import ApiKey

    coach_headers, coach_id = _register_coach(client, db_session, email="ext-coach-ot@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    db_session.add(ApiKey(key="ext_coach_ot_key", name="Coach OT App", is_active=True, organization_id=coach_org.id))
    db_session.commit()

    # Provision client org + team while coach is in trial
    ot_res = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Coach OT Client", "team_name": "Coach OT Team"},
        headers={"X-API-Key": "ext_coach_ot_key"},
    )
    assert ot_res.status_code == 200, ot_res.text
    ot_org_id = ot_res.json()["org_id"]
    ot_team_id = ot_res.json()["team_id"]

    # Trial ends -> coach lands on Free
    _end_trial(db_session, coach_id)

    # New org creation is now blocked (client_orgs=0), while provisioning users into the existing org counts toward coach
    ot_blocked = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Blocked Second Org", "team_name": "Blocked Team"},
        headers={"X-API-Key": "ext_coach_ot_key"},
    )
    assert ot_blocked.status_code == 402, ot_blocked.text

    with patch("routers.external.send_invitation_email"):
        first_batch = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": ot_org_id,
                "team_id": ot_team_id,
                "users": [
                    {"email": f"ot-u{i}@example.com", "full_name": f"OT User {i}"}
                    for i in range(2)
                ],
            },
            headers={"X-API-Key": "ext_coach_ot_key"},
        )
    assert first_batch.status_code == 200, first_batch.text
    assert first_batch.json()["created"] == 2
    assert first_batch.json()["errors"] == 0

    check_mid = client.get("/api/billing/check-limit?resource=profiles", headers=coach_headers)
    assert check_mid.status_code == 200
    assert check_mid.json()["current"] == 2
    assert check_mid.json()["remaining"] == 1

    with patch("routers.external.send_invitation_email"):
        second_batch = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": ot_org_id,
                "team_id": ot_team_id,
                "users": [
                    {"email": f"ot-u{i}@example.com", "full_name": f"OT User {i}"}
                    for i in range(2, 4)
                ],
            },
            headers={"X-API-Key": "ext_coach_ot_key"},
        )
    assert second_batch.status_code == 200, second_batch.text
    assert second_batch.json()["created"] == 1
    assert second_batch.json()["errors"] == 1
    assert "402" in second_batch.json()["results"][1]["error"] or "plan_limit_exceeded" in second_batch.json()["results"][1]["error"]

    check_full = client.get("/api/billing/check-limit?resource=profiles", headers=coach_headers)
    assert check_full.status_code == 200
    assert check_full.json()["current"] == 3
    assert check_full.json()["allowed"] is False


def test_external_coach_free_key_on_paid_or_trial_target_org_hits_coach_limit(client, db_session):
    """KAM-533 Case 2: Free coach API key provisioning into an accessible target org with its own
    PRO or active trial plan still bills against the coach's Free workspace (4th user -> 402)."""
    from models import ApiKey, OrganizationAccess, Team

    _, coach_id = _register_coach(client, db_session, email="ext-coach-paid-target@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    _end_trial(db_session, coach_id)

    paid_target = Organization(
        name="Own PRO Target Org",
        is_workspace=False,
        plan=PlanTier.PRO,
        subscription_status=SubscriptionStatus.ACTIVE,
        trial_ends_at=None,
    )
    db_session.add(paid_target)
    db_session.flush()
    paid_team = Team(name="Paid Target Team", organization_id=paid_target.id)
    db_session.add_all([
        paid_team,
        OrganizationAccess(user_id=coach_id, organization_id=paid_target.id),
        ApiKey(key="ext_coach_paid_target_key", name="Coach Paid Target App", is_active=True, organization_id=coach_org.id),
    ])
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res_paid = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": paid_target.id,
                "team_id": paid_team.id,
                "users": [
                    {"email": f"paid-target-{i}@example.com", "full_name": f"Paid Target {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_coach_paid_target_key"},
        )
    assert res_paid.status_code == 200, res_paid.text
    assert res_paid.json()["created"] == 3
    assert res_paid.json()["errors"] == 1
    assert "402" in res_paid.json()["results"][3]["error"] or "plan_limit_exceeded" in res_paid.json()["results"][3]["error"]

    # Active trial target org is also capped by the Free coach's workspace (already at 3/3)
    trial_target = Organization(
        name="Own Trial Target Org",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.TRIALING,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=14),
    )
    db_session.add(trial_target)
    db_session.flush()
    trial_team = Team(name="Trial Target Team", organization_id=trial_target.id)
    db_session.add_all([
        trial_team,
        OrganizationAccess(user_id=coach_id, organization_id=trial_target.id),
    ])
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res_trial = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": trial_target.id,
                "team_id": trial_team.id,
                "users": [{"email": "trial-target-0@example.com", "full_name": "Trial Target 0"}],
            },
            headers={"X-API-Key": "ext_coach_paid_target_key"},
        )
    assert res_trial.status_code == 200, res_trial.text
    assert res_trial.json()["created"] == 0
    assert res_trial.json()["errors"] == 1
    assert "402" in res_trial.json()["results"][0]["error"] or "plan_limit_exceeded" in res_trial.json()["results"][0]["error"]


def test_external_secondary_coach_key_bills_primary_coach_workspace(client, db_session):
    """KAM-611 + KAM-533: For admin-less orgs, External API bills to the primary coach's
    workspace (earliest active COACH OrganizationAccess), matching `_coach_counted_org_ids`."""
    from models import ApiKey, OrganizationAccess, Team
    from services.plan_limits import _count_profiles

    coach_b_headers, coach_b_id = _register_coach(client, db_session, email="ext-coach-b@example.com")
    coach_b_org = _get_coach_org(db_session, coach_b_id)
    coach_b_org.plan = PlanTier.PRO
    coach_b_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_b_org.trial_ends_at = None

    coach_a_headers, coach_a_id = _register_coach(client, db_session, email="ext-coach-a@example.com")
    coach_a_org = _get_coach_org(db_session, coach_a_id)
    _end_trial(db_session, coach_a_id)

    # Shared client org: Coach B (PRO) has older OrganizationAccess, Coach A (FREE) has newer access
    shared_org = Organization(name="Shared Client Org", is_workspace=False)
    db_session.add(shared_org)
    db_session.flush()
    shared_team = Team(name="Shared Team", organization_id=shared_org.id)
    db_session.add_all([
        shared_team,
        OrganizationAccess(user_id=coach_b_id, organization_id=shared_org.id),
        OrganizationAccess(user_id=coach_a_id, organization_id=shared_org.id),
        ApiKey(key="ext_coach_a_key", name="Coach A App", is_active=True, organization_id=coach_a_org.id),
        ApiKey(key="ext_coach_b_key", name="Coach B App", is_active=True, organization_id=coach_b_org.id),
    ])
    db_session.commit()

    # Coach A (FREE, secondary) provisions 4 users into shared_org -> bills to primary Coach B (PRO):
    # all 4 succeed, Coach A's own counter stays 0, Coach B's counted profiles move 0 -> 4.
    assert _count_profiles(db_session, coach_b_org) == 0
    with patch("routers.external.send_invitation_email"):
        res_a = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": shared_org.id,
                "team_id": shared_team.id,
                "users": [
                    {"email": f"shared-a-{i}@example.com", "full_name": f"Shared A {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_coach_a_key"},
        )
    assert res_a.status_code == 200, res_a.text
    assert res_a.json()["created"] == 4
    assert res_a.json()["errors"] == 0

    check_a_after_shared = client.get("/api/billing/check-limit?resource=profiles", headers=coach_a_headers)
    assert check_a_after_shared.status_code == 200
    assert check_a_after_shared.json()["current"] == 0
    assert check_a_after_shared.json()["allowed"] is True

    # On PRO, /check-limit short-circuits before counting (limit=None, current=0),
    # so verify B's real profile counter via _count_profiles directly.
    check_b_after_shared = client.get("/api/billing/check-limit?resource=profiles", headers=coach_b_headers)
    assert check_b_after_shared.status_code == 200
    assert check_b_after_shared.json()["limit"] is None
    assert _count_profiles(db_session, coach_b_org) == 4

    # Reverse: Coach A (FREE) has oldest OrganizationAccess, Coach B (PRO) has newer access ->
    # provisioning via Coach B's PRO key bills against Coach A's 3-profile Free cap (4th -> 402).
    org_a_first = Organization(name="Coach A First Client", is_workspace=False)
    db_session.add(org_a_first)
    db_session.flush()
    team_a_first = Team(name="Shared Team 2", organization_id=org_a_first.id)
    db_session.add_all([
        team_a_first,
        OrganizationAccess(user_id=coach_a_id, organization_id=org_a_first.id),
        OrganizationAccess(user_id=coach_b_id, organization_id=org_a_first.id),
    ])
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res_b = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": org_a_first.id,
                "team_id": team_a_first.id,
                "users": [
                    {"email": f"shared-b-{i}@example.com", "full_name": f"Shared B {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_coach_b_key"},
        )
    assert res_b.status_code == 200, res_b.text
    assert res_b.json()["created"] == 3
    assert res_b.json()["errors"] == 1
    assert "402" in res_b.json()["results"][3]["error"] or "plan_limit_exceeded" in res_b.json()["results"][3]["error"]

    check_a_after_org_a = client.get("/api/billing/check-limit?resource=profiles", headers=coach_a_headers)
    assert check_a_after_org_a.status_code == 200
    assert check_a_after_org_a.json()["current"] == 3
    assert check_a_after_org_a.json()["allowed"] is False

    check_b_after_org_a = client.get("/api/billing/check-limit?resource=profiles", headers=coach_b_headers)
    assert check_b_after_org_a.status_code == 200
    assert check_b_after_org_a.json()["allowed"] is True
    assert _count_profiles(db_session, coach_b_org) == 4

    # Coach A without OrganizationAccess to Coach B's private client org -> 403
    private_b_org = Organization(name="Private B Client", is_workspace=False)
    db_session.add(private_b_org)
    db_session.flush()
    private_b_team = Team(name="Private B Team", organization_id=private_b_org.id)
    db_session.add_all([
        private_b_team,
        OrganizationAccess(user_id=coach_b_id, organization_id=private_b_org.id),
    ])
    db_session.commit()

    res_denied = client.post(
        "/api/external/v1/provision/users",
        json={
            "org_id": private_b_org.id,
            "team_id": private_b_team.id,
            "users": [{"email": "intruder@example.com", "full_name": "Intruder"}],
        },
        headers={"X-API-Key": "ext_coach_a_key"},
    )
    assert res_denied.status_code == 403, res_denied.text


def test_external_non_coach_key_into_coach_client_org_respects_coach_limit(client, db_session, monkeypatch):
    """Non-coach API key targeting a coach's client org (not a child org) still respects that coach's Free cap."""
    from models import ApiKey, OrganizationAccess, Team

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    _, coach_id = _register_coach(client, db_session, email="ext-nc-coach@example.com")
    _end_trial(db_session, coach_id)
    _, admin_id = _register_personal_admin(client, db_session, email="ext-nc-admin@example.com")
    company_org = _get_coach_org(db_session, admin_id)

    coach_client_org = Organization(name="Coach Client Target", is_workspace=False)
    db_session.add(coach_client_org)
    db_session.flush()
    coach_client_team = Team(name="Coach Client Team", organization_id=coach_client_org.id)
    db_session.add_all([
        coach_client_team,
        OrganizationAccess(user_id=coach_id, organization_id=coach_client_org.id),
        ApiKey(key="ext_nc_key", name="Company Key", is_active=True, organization_id=company_org.id),
    ])
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": coach_client_org.id,
                "team_id": coach_client_team.id,
                "users": [
                    {"email": f"nc-coach-client-{i}@example.com", "full_name": f"NC Client {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_nc_key"},
        )
    assert res.status_code == 200, res.text
    assert res.json()["created"] == 3
    assert res.json()["errors"] == 1
    assert "402" in res.json()["results"][3]["error"] or "plan_limit_exceeded" in res.json()["results"][3]["error"]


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


def test_move_user_organization_allows_user_already_counted_in_coach_workspace_from_paid_org(client, db_session):
    """KAM-533 Case 4: Moving a user from a paid/trial org (where Coach A has OrganizationAccess)
    into Coach A's client org at 3/3 must succeed because the user is already counted in Coach A's workspace."""
    from models import OrganizationAccess

    coach_headers, coach_id = _register_coach(client, db_session, email="move-case4-coach@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    client_org = _create_client_org(client, coach_headers, "Coach A Client Org").json()
    _end_trial(db_session, coach_id)

    # Paid org with own PRO subscription + OrganizationAccess for Coach A
    paid_org = Organization(
        name="Paid Org With Coach Access",
        is_workspace=False,
        plan=PlanTier.PRO,
        subscription_status=SubscriptionStatus.ACTIVE,
        trial_ends_at=None,
    )
    db_session.add(paid_org)
    db_session.flush()
    db_session.add(OrganizationAccess(user_id=coach_id, organization_id=paid_org.id))
    db_session.commit()

    # 2 profiles in coach's workspace + 1 profile in paid_org = 3/3 profiles counted for Coach A
    g1 = _create_ghost(client, coach_headers, coach_org.id, "Workspace Member 1")
    g2 = _create_ghost(client, coach_headers, coach_org.id, "Workspace Member 2")
    paid_member = _create_ghost(client, coach_headers, paid_org.id, "Paid Org Member")
    assert g1.status_code == 201 and g2.status_code == 201 and paid_member.status_code == 201

    limit_check = client.get("/api/billing/check-limit?resource=profiles", headers=coach_headers)
    assert limit_check.status_code == 200
    assert limit_check.json()["allowed"] is False
    assert limit_check.json()["current"] == 3

    # Moving paid_member into Coach A's client_org must NOT fail with false 402
    move_res = client.post(
        f"/api/users/{paid_member.json()['user_id']}/move-organization",
        json={"organization_id": client_org["id"]},
        headers=coach_headers,
    )
    assert move_res.status_code == 200, move_res.text

    db_session.expire_all()
    moved = db_session.query(User).filter(User.id == paid_member.json()["user_id"]).first()
    assert moved.organization_id == client_org["id"]

    # Total profiles counted for Coach A remains 3/3
    limit_after = client.get("/api/billing/check-limit?resource=profiles", headers=coach_headers)
    assert limit_after.status_code == 200
    assert limit_after.json()["current"] == 3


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


# ---------------------------------------------------------------------------
# KAM-532: Independent company org with guest coach access
# ---------------------------------------------------------------------------


def test_company_with_expired_trial_and_guest_pro_coach_keeps_own_limit_and_billing(
    client, db_session, monkeypatch
):
    """Expired-trial company (with ADMIN) + guest PRO coach still hits its own 3-profile cap
    and can access /api/billing/status, /checkout, and /portal (no 403)."""
    from models import OrganizationAccess

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    # 1. Company registered with organization_name -> has ADMIN, trial expired
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "guest-pro-company-admin@example.com",
            "password": "password123",
            "full_name": "Company Owner",
            "organization_name": "Independent Sp. z o.o.",
        },
    )
    assert reg.status_code == 201, reg.text
    company_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    company_admin = db_session.query(User).filter(User.email == "guest-pro-company-admin@example.com").first()
    company_org = _get_coach_org(db_session, company_admin.id)
    company_org.plan = PlanTier.FREE
    company_org.subscription_status = SubscriptionStatus.FREE
    company_org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)

    # 2. Superadmin grants a PRO coach OrganizationAccess to the company
    pro_coach_headers, pro_coach_id = _register_coach(client, db_session, email="guest-pro-coach@example.com")
    pro_coach_org = _get_coach_org(db_session, pro_coach_id)
    pro_coach_org.plan = PlanTier.PRO
    pro_coach_org.subscription_status = SubscriptionStatus.ACTIVE
    pro_coach_org.trial_ends_at = None
    db_session.add(OrganizationAccess(user_id=pro_coach_id, organization_id=company_org.id))
    db_session.commit()

    # 3. Company billing status, checkout, and portal remain available to the company
    status_res = client.get("/api/billing/status", headers=company_headers)
    assert status_res.status_code == 200, status_res.text
    status_data = status_res.json()
    assert status_data["managed_by_coach"] is False
    assert status_data["enabled"] is True
    assert status_data["plan"] == "free"
    assert len(status_data["plans"]) > 0

    checkout_res = client.post("/api/billing/checkout", json={"plan": "pro"}, headers=company_headers)
    assert checkout_res.status_code == 200, checkout_res.text

    portal_res = client.get("/api/billing/portal", headers=company_headers)
    assert portal_res.status_code == 200, portal_res.text

    # 4. Company is still capped at 3 profiles (both by company ADMIN and by guest PRO coach)
    for i in range(3):
        assert _create_ghost(client, company_headers, company_org.id, f"Employee {i}").status_code == 201

    fourth_by_admin = _create_ghost(client, company_headers, company_org.id, "Employee 3")
    assert fourth_by_admin.status_code == 402, fourth_by_admin.text
    assert fourth_by_admin.json()["detail"]["code"] == "plan_limit_exceeded"

    fourth_by_guest_coach = _create_ghost(client, pro_coach_headers, company_org.id, "Employee By Coach")
    assert fourth_by_guest_coach.status_code == 402, fourth_by_guest_coach.text
    assert fourth_by_guest_coach.json()["detail"]["code"] == "plan_limit_exceeded"


def test_company_profiles_do_not_consume_guest_free_coach_limit(client, db_session, monkeypatch):
    """Profiles in an independent company (with ADMIN) do not count toward a guest FREE coach's 3-profile cap."""
    from models import OrganizationAccess

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    company_headers, company_admin_id = _register_personal_admin(
        client, db_session, email="guest-free-company-admin@example.com"
    )
    company_org = _get_coach_org(db_session, company_admin_id)
    company_org.is_workspace = False
    company_org.plan = PlanTier.FREE
    company_org.subscription_status = SubscriptionStatus.FREE
    company_org.trial_ends_at = None
    db_session.commit()

    # Fill the company up to 3 managed profiles (plus the ADMIN = 4 users in company_org)
    for i in range(3):
        assert _create_ghost(client, company_headers, company_org.id, f"Company Staff {i}").status_code == 201

    # Grant a FREE coach guest access to the company
    free_coach_headers, free_coach_id = _register_coach(client, db_session, email="guest-free-coach-2@example.com")
    free_coach_org = _get_coach_org(db_session, free_coach_id)
    _end_trial(db_session, free_coach_id)
    db_session.add(OrganizationAccess(user_id=free_coach_id, organization_id=company_org.id))
    db_session.commit()

    # Coach's own profile count must still be 0 and coach can still add 3 individual clients
    check_res = client.get("/api/billing/check-limit?resource=profiles", headers=free_coach_headers)
    assert check_res.status_code == 200, check_res.text
    assert check_res.json()["allowed"] is True
    assert check_res.json()["current"] == 0
    assert check_res.json()["limit"] == 3

    for i in range(3):
        res = _create_ghost(client, free_coach_headers, free_coach_org.id, f"Individual Client {i}")
        assert res.status_code == 201, res.text

    fourth = _create_ghost(client, free_coach_headers, free_coach_org.id, "Individual Client 3")
    assert fourth.status_code == 402, fourth.text


def test_coach_created_client_org_without_admin_still_bills_to_coach_after_trial_expiry(
    client, db_session, monkeypatch
):
    """A coach-created client org (no ADMIN) bills to the coach even if it had a trial that expired."""
    from auth import create_access_token

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    coach_headers, coach_id = _register_coach(client, db_session, email="coach-owner-client@example.com")
    coach_org = _get_coach_org(db_session, coach_id)
    coach_org.plan = PlanTier.PRO
    coach_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_org.trial_ends_at = None
    db_session.commit()

    client_org_res = _create_client_org(client, coach_headers, "Coach Created Client")
    assert client_org_res.status_code == 201, client_org_res.text
    client_org_id = client_org_res.json()["id"]

    # Even if an expired trial existed on the client org row, billing stays on the coach
    client_org = db_session.query(Organization).filter(Organization.id == client_org_id).first()
    client_org.plan = PlanTier.FREE
    client_org.subscription_status = SubscriptionStatus.TRIALING
    client_org.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=2)
    db_session.commit()

    mgr_res = client.post(
        "/api/users",
        json={
            "email": "coach-client-mgr@example.com",
            "password": "password123",
            "full_name": "Client Mgr",
            "role": "manager",
        },
        headers={**coach_headers, "X-Organization-Id": str(client_org_id)},
    )
    assert mgr_res.status_code == 201, mgr_res.text
    mgr_headers = {"Authorization": f"Bearer {create_access_token({'sub': str(mgr_res.json()['id'])})}"}

    # Coach is PRO -> client manager can add >3 profiles without hitting client_org's expired trial
    for i in range(4):
        assert _create_ghost(client, mgr_headers, client_org_id, f"Client Staff {i}").status_code == 201

    status_res = client.get("/api/billing/status", headers=mgr_headers)
    assert status_res.status_code == 200
    assert status_res.json()["managed_by_coach"] is True
    assert client.post("/api/billing/checkout", json={"plan": "pro"}, headers=mgr_headers).status_code == 403
    assert client.get("/api/billing/portal", headers=mgr_headers).status_code == 403

    # Also verify active trial on coach-created client org does NOT detach it from coach billing
    client_org.trial_ends_at = datetime.now(timezone.utc) + timedelta(days=14)
    db_session.commit()
    assert client.post("/api/billing/checkout", json={"plan": "pro"}, headers=mgr_headers).status_code == 403
    assert client.get("/api/billing/status", headers=mgr_headers).json()["managed_by_coach"] is True


def test_external_provision_users_with_guest_pro_coach_key_enforces_company_limit(
    client, db_session, monkeypatch
):
    """External /provision/users with a guest PRO coach's API key must enforce the
    company's own 3-profile Free cap when the company has an ADMIN owner and expired trial."""
    from models import ApiKey, OrganizationAccess, Team

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    _, company_admin_id = _register_personal_admin(
        client, db_session, email="ext-guest-co-admin@example.com"
    )
    company_org = _get_coach_org(db_session, company_admin_id)
    company_org.is_workspace = False
    company_org.plan = PlanTier.FREE
    company_org.subscription_status = SubscriptionStatus.FREE
    company_org.trial_ends_at = None
    company_team = Team(name="Company Team", organization_id=company_org.id)
    db_session.add(company_team)

    _, pro_coach_id = _register_coach(client, db_session, email="ext-guest-pro-coach@example.com")
    pro_coach_org = _get_coach_org(db_session, pro_coach_id)
    pro_coach_org.plan = PlanTier.PRO
    pro_coach_org.subscription_status = SubscriptionStatus.ACTIVE
    pro_coach_org.trial_ends_at = None
    db_session.flush()

    db_session.add(OrganizationAccess(user_id=pro_coach_id, organization_id=company_org.id))
    db_session.add(
        ApiKey(
            key="ext_guest_pro_coach_key",
            name="Guest Pro Coach App",
            is_active=True,
            organization_id=pro_coach_org.id,
        )
    )
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": company_org.id,
                "team_id": company_team.id,
                "users": [
                    {"email": f"ext-co-emp-{i}@example.com", "full_name": f"Co Emp {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_guest_pro_coach_key"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["created"] == 3
    assert body["errors"] == 1
    assert "402" in body["results"][3]["error"] or "plan_limit_exceeded" in body["results"][3]["error"]


@patch("routers.gallup.extract_gallup_rankings")
def test_billing_check_limit_and_parse_pdf_respect_active_org_header_for_guest_coach(
    mock_extract, client, db_session, monkeypatch
):
    """/api/billing/check-limit and /api/gallup/parse-pdf?intent=new_profile respect
    X-Organization-Id for a guest coach acting in a company context."""
    from models import OrganizationAccess

    monkeypatch.setattr(config.settings, "billing_provider", "fake")
    mock_extract.return_value = ({"achiever": 1}, 5, GallupPersonInfo())

    # 1. Expired-trial company at 3/3 profiles + guest PRO coach
    co_headers, co_admin_id = _register_personal_admin(
        client, db_session, email="active-hdr-co-admin@example.com"
    )
    co_org = _get_coach_org(db_session, co_admin_id)
    co_org.is_workspace = False
    _end_trial(db_session, co_admin_id)
    for i in range(3):
        assert _create_ghost(client, co_headers, co_org.id, f"Cap Member {i}").status_code == 201

    pro_headers, pro_coach_id = _register_coach(client, db_session, email="active-hdr-pro@example.com")
    pro_org = _get_coach_org(db_session, pro_coach_id)
    pro_org.plan = PlanTier.PRO
    pro_org.subscription_status = SubscriptionStatus.ACTIVE
    pro_org.trial_ends_at = None
    db_session.add(OrganizationAccess(user_id=pro_coach_id, organization_id=co_org.id))
    db_session.commit()

    # Without X-Organization-Id -> PRO coach's own workspace is unlimited
    own_check = client.get("/api/billing/check-limit?resource=profiles", headers=pro_headers)
    assert own_check.status_code == 200
    assert own_check.json()["allowed"] is True

    # With X-Organization-Id=co_org.id -> company's 3/3 cap is reported and enforced on parse-pdf
    co_ctx_headers = {**pro_headers, "X-Organization-Id": str(co_org.id)}
    ctx_check = client.get("/api/billing/check-limit?resource=profiles", headers=co_ctx_headers)
    assert ctx_check.status_code == 200, ctx_check.text
    assert ctx_check.json()["allowed"] is False
    assert ctx_check.json()["limit"] == 3
    assert ctx_check.json()["current"] == 3

    pdf_res = client.post(
        "/api/gallup/parse-pdf?intent=new_profile",
        files={"file": ("test.pdf", b"%PDF-1.4 test", "application/pdf")},
        headers=co_ctx_headers,
    )
    assert pdf_res.status_code == 402, pdf_res.text

    # 2. Full FREE coach (3/3 in own workspace) acting in a company with free slots (0/3)
    _, free_co_admin_id = _register_personal_admin(
        client, db_session, email="active-hdr-open-co@example.com"
    )
    open_co_org = _get_coach_org(db_session, free_co_admin_id)
    open_co_org.is_workspace = False
    _end_trial(db_session, free_co_admin_id)

    free_headers, free_coach_id = _register_coach(client, db_session, email="active-hdr-free@example.com")
    free_org = _get_coach_org(db_session, free_coach_id)
    _end_trial(db_session, free_coach_id)
    for i in range(3):
        assert _create_ghost(client, free_headers, free_org.id, f"Coach Own {i}").status_code == 201
    db_session.add(OrganizationAccess(user_id=free_coach_id, organization_id=open_co_org.id))
    db_session.commit()

    open_ctx_headers = {**free_headers, "X-Organization-Id": str(open_co_org.id)}
    open_check = client.get("/api/billing/check-limit?resource=profiles", headers=open_ctx_headers)
    assert open_check.status_code == 200, open_check.text
    assert open_check.json()["allowed"] is True
    assert open_check.json()["limit"] == 3
    assert open_check.json()["current"] == 0

    # client_orgs resource always checks the coach's own workspace, even with X-Organization-Id
    client_orgs_check = client.get("/api/billing/check-limit?resource=client_orgs", headers=open_ctx_headers)
    assert client_orgs_check.status_code == 200, client_orgs_check.text
    assert client_orgs_check.json()["allowed"] is False
    assert client_orgs_check.json()["limit"] == 0


def test_external_provision_users_with_guest_free_coach_key_uses_company_limit(
    client, db_session, monkeypatch
):
    """External /provision/users with a guest FREE coach's API key enforces the
    company's own 3-profile cap without consuming the FREE coach's own workspace slots."""
    from models import ApiKey, OrganizationAccess, Team

    monkeypatch.setattr(config.settings, "billing_provider", "fake")

    _, company_admin_id = _register_personal_admin(
        client, db_session, email="ext-guest-free-co-admin@example.com"
    )
    company_org = _get_coach_org(db_session, company_admin_id)
    company_org.is_workspace = False
    company_org.plan = PlanTier.FREE
    company_org.subscription_status = SubscriptionStatus.FREE
    company_org.trial_ends_at = None
    company_team = Team(name="Company Free Team", organization_id=company_org.id)
    db_session.add(company_team)

    free_coach_headers, free_coach_id = _register_coach(
        client, db_session, email="ext-guest-free-coach@example.com"
    )
    free_coach_org = _get_coach_org(db_session, free_coach_id)
    _end_trial(db_session, free_coach_id)
    db_session.flush()

    db_session.add(OrganizationAccess(user_id=free_coach_id, organization_id=company_org.id))
    db_session.add(
        ApiKey(
            key="ext_guest_free_coach_key",
            name="Guest Free Coach App",
            is_active=True,
            organization_id=free_coach_org.id,
        )
    )
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": company_org.id,
                "team_id": company_team.id,
                "users": [
                    {"email": f"ext-free-co-emp-{i}@example.com", "full_name": f"Free Co Emp {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_guest_free_coach_key"},
        )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["created"] == 3
    assert body["errors"] == 1
    assert "402" in body["results"][3]["error"] or "plan_limit_exceeded" in body["results"][3]["error"]

    # Company's 3 provisioned profiles did NOT eat the guest FREE coach's own 3-profile allowance
    coach_check = client.get("/api/billing/check-limit?resource=profiles", headers=free_coach_headers)
    assert coach_check.status_code == 200, coach_check.text
    assert coach_check.json()["allowed"] is True
    assert coach_check.json()["current"] == 0
    assert coach_check.json()["limit"] == 3


def test_client_org_with_two_coaches_counts_only_for_primary_coach(client, db_session):
    """KAM-611: Client org X created by Coach A (Free) with later access granted to Coach B (Free)
    counts its profiles only toward primary Coach A's limit, never Coach B's."""
    from models import OrganizationAccess
    from services.plan_limits import is_profile_counted_in_billing_org

    coach_a_headers, coach_a_id = _register_coach(client, db_session, email="primary-coach-a@example.com")
    coach_a_org = _get_coach_org(db_session, coach_a_id)
    client_org_res = _create_client_org(client, coach_a_headers, "Client Org X")
    assert client_org_res.status_code == 201, client_org_res.text
    client_org_id = client_org_res.json()["id"]
    _end_trial(db_session, coach_a_id)

    coach_b_headers, coach_b_id = _register_coach(client, db_session, email="secondary-coach-b@example.com")
    coach_b_org = _get_coach_org(db_session, coach_b_id)
    _end_trial(db_session, coach_b_id)

    db_session.add(OrganizationAccess(user_id=coach_b_id, organization_id=client_org_id))
    db_session.commit()

    for i in range(3):
        res = _create_ghost(client, coach_a_headers, client_org_id, f"Client X Member {i}")
        assert res.status_code == 201, res.text

    member_in_x = db_session.query(User).filter(User.organization_id == client_org_id).first()
    assert member_in_x is not None
    assert is_profile_counted_in_billing_org(db_session, coach_a_org, member_in_x) is True
    assert is_profile_counted_in_billing_org(db_session, coach_b_org, member_in_x) is False

    check_a = client.get("/api/billing/check-limit?resource=profiles", headers=coach_a_headers)
    assert check_a.status_code == 200, check_a.text
    assert check_a.json()["current"] == 3
    assert check_a.json()["limit"] == 3
    assert check_a.json()["allowed"] is False

    check_b = client.get("/api/billing/check-limit?resource=profiles", headers=coach_b_headers)
    assert check_b.status_code == 200, check_b.text
    assert check_b.json()["current"] == 0
    assert check_b.json()["limit"] == 3
    assert check_b.json()["allowed"] is True

    # Coach B acting inside Client Org X via X-Organization-Id sees A's 3/3 limit (4th -> 402),
    # while Coach B can still create 3 profiles in B's own workspace.
    check_b_in_x = client.get(
        "/api/billing/check-limit?resource=profiles",
        headers={**coach_b_headers, "X-Organization-Id": str(client_org_id)},
    )
    assert check_b_in_x.status_code == 200, check_b_in_x.text
    assert check_b_in_x.json()["current"] == 3
    assert check_b_in_x.json()["allowed"] is False

    fourth_in_x_by_b = _create_ghost(client, coach_b_headers, client_org_id, "Blocked In X")
    assert fourth_in_x_by_b.status_code == 402, fourth_in_x_by_b.text

    for i in range(3):
        own_b = _create_ghost(client, coach_b_headers, coach_b_org.id, f"Coach B Own {i}")
        assert own_b.status_code == 201, own_b.text

    fourth_own_b = _create_ghost(client, coach_b_headers, coach_b_org.id, "Coach B Own 3")
    assert fourth_own_b.status_code == 402, fourth_own_b.text


def test_external_coach_provisioning_into_own_workspace_with_guest_access_uses_own_limit(client, db_session):
    """KAM-611: Even if another coach C was granted OrganizationAccess to Coach A's workspace W_A,
    Coach A provisioning into W_A with A's API key bills against W_A (4th -> 402), not W_C."""
    from models import ApiKey, OrganizationAccess, Team

    _, coach_a_id = _register_coach(client, db_session, email="ws-owner-a@example.com")
    coach_a_org = _get_coach_org(db_session, coach_a_id)
    _end_trial(db_session, coach_a_id)

    _, coach_c_id = _register_coach(client, db_session, email="ws-guest-c@example.com")
    coach_c_org = _get_coach_org(db_session, coach_c_id)
    coach_c_org.plan = PlanTier.PRO
    coach_c_org.subscription_status = SubscriptionStatus.ACTIVE
    coach_c_org.trial_ends_at = None

    ws_team = Team(name="Workspace Team", organization_id=coach_a_org.id)
    db_session.add_all([
        ws_team,
        OrganizationAccess(user_id=coach_c_id, organization_id=coach_a_org.id),
        ApiKey(key="ext_ws_owner_a_key", name="Owner A Key", is_active=True, organization_id=coach_a_org.id),
    ])
    db_session.commit()

    with patch("routers.external.send_invitation_email"):
        res = client.post(
            "/api/external/v1/provision/users",
            json={
                "org_id": coach_a_org.id,
                "team_id": ws_team.id,
                "users": [
                    {"email": f"ws-a-{i}@example.com", "full_name": f"WS A {i}"}
                    for i in range(4)
                ],
            },
            headers={"X-API-Key": "ext_ws_owner_a_key"},
        )
    assert res.status_code == 200, res.text
    assert res.json()["created"] == 3
    assert res.json()["errors"] == 1
    assert "402" in res.json()["results"][3]["error"] or "plan_limit_exceeded" in res.json()["results"][3]["error"]


def test_external_inactive_coach_api_key_returns_403(client, db_session):
    """KAM-611: An inactive coach's API key cannot bypass limits via fallback and is rejected with 403."""
    from models import ApiKey, OrganizationAccess, Team

    _, coach_k_id = _register_coach(client, db_session, email="inactive-coach-k@example.com")
    coach_k = db_session.query(User).filter(User.id == coach_k_id).first()
    coach_k_org = _get_coach_org(db_session, coach_k_id)
    _end_trial(db_session, coach_k_id)

    client_org = Organization(name="Inactive Coach Client Org", is_workspace=False)
    db_session.add(client_org)
    db_session.flush()
    client_team = Team(name="Inactive Coach Team", organization_id=client_org.id)
    db_session.add_all([
        client_team,
        OrganizationAccess(user_id=coach_k_id, organization_id=client_org.id),
        ApiKey(key="ext_inactive_coach_key", name="Inactive Coach App", is_active=True, organization_id=coach_k_org.id),
    ])
    coach_k.is_active = False
    db_session.commit()

    res_users = client.post(
        "/api/external/v1/provision/users",
        json={
            "org_id": client_org.id,
            "team_id": client_team.id,
            "users": [{"email": "blocked-user@example.com", "full_name": "Blocked User"}],
        },
        headers={"X-API-Key": "ext_inactive_coach_key"},
    )
    assert res_users.status_code == 403, res_users.text
    assert res_users.json()["detail"] == "API key owner is inactive"

    res_org_team = client.post(
        "/api/external/v1/provision/org-team",
        json={"org_name": "Should Fail Org", "team_name": "Should Fail Team"},
        headers={"X-API-Key": "ext_inactive_coach_key"},
    )
    assert res_org_team.status_code == 403, res_org_team.text
    assert res_org_team.json()["detail"] == "API key owner is inactive"
