"""Security & bypass regression suite for S0.1a (KAM-502).

Verifies strict separation between Platform Superadmin (`User.is_superadmin == True`)
and Organization Admin (`UserRole.ADMIN` with `is_superadmin == False` assigned via
public `/api/auth/register`).
"""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from auth import hash_password, sync_superadmins_from_env
from config import settings
import database
from main import app, lifespan
from models import ApiKey, GallupDomain, InvitationStatus, Organization, Talent, Team, TeamInvitation, User, UserRole, UserTalent


def _register_self_serve_admin(client, email="stranger@example.com", full_name="Jan Kowalski"):
    """Register via public `/api/auth/register` and return (headers, me_json)."""
    res = client.post(
        "/api/auth/register",
        json={"email": email, "password": "password123", "full_name": full_name},
    )
    assert res.status_code == 201, res.text
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    return headers, me.json()


class TestBypass1AdminPanelBlockedForRegisteredAdmin:
    """Bypass #1: Self-registered ADMIN must receive 403 on all `/api/admin/*` endpoints."""

    def test_register_never_grants_is_superadmin(self, client):
        _, me = _register_self_serve_admin(client)
        assert me["role"] == "admin"
        assert me["is_superadmin"] is False

    @pytest.mark.parametrize(
        "method,path,payload",
        [
            ("GET", "/api/admin/users", None),
            ("POST", "/api/admin/users", {"email": "x@example.com", "password": "password123", "full_name": "X", "role": "admin"}),
            ("PATCH", "/api/admin/users/1/role", {"role": "admin"}),
            ("PATCH", "/api/admin/users/1", {"full_name": "Hacked"}),
            ("DELETE", "/api/admin/users/1", None),
            ("GET", "/api/admin/organizations", None),
            ("PATCH", "/api/admin/organizations/1/billing", {"plan": "pro"}),
            ("POST", "/api/admin/users/1/organization-access", {"organization_id": 1, "has_access": True}),
            ("GET", "/api/admin/talents", None),
            ("PATCH", "/api/admin/talents/1/translations/pl", {"short_description": "Hacked"}),
            ("GET", "/api/admin/queries", None),
            ("PATCH", "/api/admin/answers/1", {"status": "approved"}),
            ("GET", "/api/admin/knowledge", None),
            ("POST", "/api/admin/knowledge", {"title": "T", "category": "C", "section": "merytoryka", "content": "X", "language": "pl"}),
            ("GET", "/api/admin/settings", None),
            ("PATCH", "/api/admin/settings", [{"key": "system_prompt", "value": "PWNED"}]),
        ],
    )
    def test_registered_admin_blocked_from_all_superadmin_routes(self, client, method, path, payload):
        headers, _ = _register_self_serve_admin(client)
        resp = client.request(method, path, headers=headers, json=payload)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}: {resp.text}"


class TestBypass2DevBillingBlockedForRegisteredAdmin:
    """Bypass #2: Self-registered ADMIN must receive 403 on `/api/dev/billing/*`."""

    @pytest.mark.parametrize(
        "path",
        [
            "/api/dev/billing/advance-trial",
            "/api/dev/billing/simulate-payment-failure",
            "/api/dev/billing/expire-subscription",
            "/api/dev/billing/reset-to-free",
        ],
    )
    def test_dev_billing_blocked_for_registered_admin(self, client, test_organization, path):
        headers, _ = _register_self_serve_admin(client)
        resp = client.post(path, headers=headers, json={"organization_id": test_organization.id})
        assert resp.status_code == 403, f"{path} returned {resp.status_code}: {resp.text}"


class TestBypass3CrossTenantIsolationForRegisteredAdmin:
    """Bypass #3: Self-registered ADMIN cannot read/modify other orgs or switch `X-Organization-Id`."""

    def test_cannot_list_or_access_foreign_organizations(self, client, db_session, test_organization):
        foreign_team = Team(name="Foreign Secret Team", organization_id=test_organization.id)
        foreign_user = User(
            email="victim@foreign.com",
            hashed_password=hash_password("password123"),
            full_name="Victim User",
            role=UserRole.USER,
            organization_id=test_organization.id,
        )
        db_session.add_all([foreign_team, foreign_user])
        db_session.commit()

        headers, me = _register_self_serve_admin(client)
        own_org_id = me["organization_id"]
        assert own_org_id != test_organization.id

        # 1. GET /api/organizations -> only own org
        orgs_resp = client.get("/api/organizations", headers=headers)
        assert orgs_resp.status_code == 200
        assert [o["id"] for o in orgs_resp.json()] == [own_org_id]

        # 2. GET /api/auth/me/organizations -> only own org
        my_orgs_resp = client.get("/api/auth/me/organizations", headers=headers)
        assert my_orgs_resp.status_code == 200
        assert [o["id"] for o in my_orgs_resp.json()] == [own_org_id]

        # 3. Direct foreign org read/update/delete/upgrade -> 403
        assert client.get(f"/api/organizations/{test_organization.id}", headers=headers).status_code == 403
        assert client.patch(
            f"/api/organizations/{test_organization.id}",
            headers=headers,
            json={"name": "Hijacked"},
        ).status_code == 403
        assert client.delete(f"/api/organizations/{test_organization.id}", headers=headers).status_code == 403

        # 4. Spoofing X-Organization-Id header -> 403 on teams, users, dashboard
        spoof_headers = {**headers, "X-Organization-Id": str(test_organization.id)}
        assert client.get("/api/teams", headers=spoof_headers).status_code == 403
        assert client.get("/api/users", headers=spoof_headers).status_code == 403
        assert client.get("/api/dashboard/overview", headers=spoof_headers).status_code == 403

        # 5. Default GET /api/teams and GET /api/users never leak foreign records
        teams_list = client.get("/api/teams", headers=headers).json()
        assert all(t["organization_id"] == own_org_id for t in teams_list)
        assert client.get(f"/api/teams/{foreign_team.id}", headers=headers).status_code == 403
        assert client.get(f"/api/users/{foreign_user.id}", headers=headers).status_code == 403


class TestBypass4PrivilegeEscalationBlocked:
    """Bypass #4: Registered ADMIN cannot spawn extra orgs, assign COACH, or tamper with superadmins."""

    def test_cannot_create_additional_orgs_or_assign_coach_role(self, client, db_session):
        headers, me = _register_self_serve_admin(client)
        own_org_id = me["organization_id"]

        # Cannot create a second organization via POST /api/organizations
        create_org_res = client.post("/api/organizations", headers=headers, json={"name": "Extra Free Org"})
        assert create_org_res.status_code == 403

        # Cannot create a COACH user in own org
        create_coach_res = client.post(
            "/api/users",
            headers=headers,
            json={
                "email": "fake-coach@example.com",
                "password": "password123",
                "full_name": "Fake Coach",
                "role": "coach",
            },
        )
        assert create_coach_res.status_code == 403

        # Create normal member in own org, then try promoting them to COACH -> 403
        member_res = client.post(
            "/api/users",
            headers=headers,
            json={
                "email": "member@example.com",
                "password": "password123",
                "full_name": "Team Member",
                "role": "user",
            },
        )
        assert member_res.status_code == 201
        member_id = member_res.json()["id"]

        promote_res = client.patch(
            f"/api/users/{member_id}/role",
            headers=headers,
            json={"role": "coach"},
        )
        assert promote_res.status_code == 403

        # Put a platform superadmin inside the same org and verify org admin cannot touch them
        sa_user = User(
            email="platform-owner@example.com",
            hashed_password=hash_password("password123"),
            full_name="Platform Owner",
            role=UserRole.ADMIN,
            is_superadmin=True,
            organization_id=own_org_id,
        )
        db_session.add(sa_user)
        db_session.commit()
        db_session.refresh(sa_user)

        assert client.patch(
            f"/api/users/{sa_user.id}",
            headers=headers,
            json={"is_active": False},
        ).status_code == 403
        assert client.patch(
            f"/api/users/{sa_user.id}/role",
            headers=headers,
            json={"role": "user"},
        ).status_code == 403
        assert client.delete(f"/api/users/{sa_user.id}", headers=headers).status_code == 403


class TestBypass7ReplaceAndGenerateManualBlocked:
    """Bypass #7 (Auditor HIGH-1 & HIGH-2): Registered ADMIN cannot abuse replace_user, replace_member, manager_id, or generate-manual."""

    def test_cannot_overwrite_foreign_or_superadmin_via_replace_or_generate_manual(
        self, client, db_session, test_organization
    ):
        talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
        db_session.add(talent)
        db_session.flush()

        foreign_victim = User(
            email="victim-talents@foreign.com",
            hashed_password=hash_password("password123"),
            full_name="Foreign Victim",
            role=UserRole.USER,
            organization_id=test_organization.id,
        )
        db_session.add(foreign_victim)
        db_session.flush()
        db_session.add(UserTalent(user_id=foreign_victim.id, talent_id=talent.id, rank=1))
        db_session.commit()

        headers, me = _register_self_serve_admin(client, email="attacker-admin@example.com")
        own_org_id = me["organization_id"]

        # Upgrade workspace so attacker can create a team and a ghost
        assert client.post(
            f"/api/organizations/{own_org_id}/upgrade",
            headers=headers,
            json={"name": "Attacker Org"},
        ).status_code == 200
        team_id = client.post("/api/teams", headers=headers, json={"name": "Attacker Team"}).json()["id"]

        # 1. Foreign manager_id in create_team / update_team -> 403
        assert client.post(
            "/api/teams",
            headers=headers,
            json={"name": "Hijack Mgr Team", "manager_id": foreign_victim.id},
        ).status_code == 403
        assert client.patch(
            f"/api/teams/{team_id}",
            headers=headers,
            json={"manager_id": foreign_victim.id},
        ).status_code == 403

        # 2. generate-manual on foreign victim -> 403
        assert client.post(
            f"/api/users/{foreign_victim.id}/generate-manual",
            headers=headers,
        ).status_code == 403

        # 3. Create ghost in attacker's team, then attempt cross-tenant replace & replace-member -> 403
        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=headers,
            json={"full_name": "Ghost Decoy", "team_id": team_id},
        )
        assert ghost_res.status_code == 201, ghost_res.text
        ghost_id = ghost_res.json()["user_id"]

        assert client.post(
            f"/api/users/{ghost_id}/replace",
            headers=headers,
            json={"existing_user_id": foreign_victim.id},
        ).status_code == 403
        assert client.post(
            f"/api/teams/{team_id}/replace-member",
            headers=headers,
            json={"ghost_user_id": ghost_id, "existing_user_id": foreign_victim.id},
        ).status_code == 403

        # Victim's talent rank #1 remains untouched
        db_session.expire_all()
        victim_talents = db_session.query(UserTalent).filter(UserTalent.user_id == foreign_victim.id).all()
        assert len(victim_talents) == 1 and victim_talents[0].rank == 1

        # 4. Superadmin in same org cannot be targeted as existing_user OR deactivated as ghost_user
        sa_in_org = User(
            email="sa-same-org@example.com",
            hashed_password=hash_password("password123"),
            full_name="Superadmin In Org",
            role=UserRole.ADMIN,
            is_superadmin=True,
            is_active=True,
            is_ghost=False,
            organization_id=own_org_id,
        )
        normal_in_org = User(
            email="normal-same-org@example.com",
            hashed_password=hash_password("password123"),
            full_name="Normal In Org",
            role=UserRole.USER,
            is_active=True,
            organization_id=own_org_id,
        )
        db_session.add_all([sa_in_org, normal_in_org])
        db_session.commit()
        db_session.refresh(sa_in_org)
        db_session.refresh(normal_in_org)

        # Put sa_in_org in team to also test replace-member deactivation attempt
        team_obj = db_session.query(Team).filter(Team.id == team_id).first()
        team_obj.members.append(sa_in_org)
        db_session.commit()

        assert client.post(
            f"/api/users/{ghost_id}/replace",
            headers=headers,
            json={"existing_user_id": sa_in_org.id},
        ).status_code == 403
        assert client.post(
            f"/api/users/{sa_in_org.id}/replace",
            headers=headers,
            json={"existing_user_id": normal_in_org.id},
        ).status_code == 403
        assert client.post(
            f"/api/teams/{team_id}/replace-member",
            headers=headers,
            json={"ghost_user_id": sa_in_org.id, "existing_user_id": normal_in_org.id},
        ).status_code == 403

        # Self-replacement also blocked (400)
        assert client.post(
            f"/api/users/{ghost_id}/replace",
            headers=headers,
            json={"existing_user_id": me["id"]},
        ).status_code == 400

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == sa_in_org.id).first().is_active is True


class TestBypass5WorkspaceSelfDeleteBlocked:
    """Bypass #5: Neither Coach nor Org Admin can delete their own home workspace/organization."""

    def test_coach_and_org_admin_cannot_delete_own_workspace(self, client):
        # Org admin
        admin_headers, admin_me = _register_self_serve_admin(client, email="owner1@example.com")
        del_own = client.delete(f"/api/organizations/{admin_me['organization_id']}", headers=admin_headers)
        assert del_own.status_code == 403

        # Coach
        coach_reg = client.post(
            "/api/auth/register-coach",
            json={"email": "coach-self@example.com", "password": "password123", "full_name": "Coach Anna"},
        )
        assert coach_reg.status_code == 201
        coach_headers = {"Authorization": f"Bearer {coach_reg.json()['access_token']}"}
        coach_me = client.get("/api/auth/me", headers=coach_headers).json()

        del_coach_ws = client.delete(f"/api/organizations/{coach_me['organization_id']}", headers=coach_headers)
        assert del_coach_ws.status_code == 403


class TestBypass6PositiveRegressionsAndSuperadminSync:
    """Bypass #6: Org Admin keeps full rights in own org; Superadmin has global X-Organization-Id access & env sync."""

    def test_org_admin_can_upgrade_own_workspace_manage_teams_and_invite(self, client, db_session):
        headers, me = _register_self_serve_admin(client, email="Legit-Founder@Example.com")
        assert me["email"] == "legit-founder@example.com"
        own_org_id = me["organization_id"]

        up = client.post(
            f"/api/organizations/{own_org_id}/upgrade",
            headers=headers,
            json={"name": "Legit Startup Sp. z o.o."},
        )
        assert up.status_code == 200, up.text
        assert up.json()["is_workspace"] is False

        team_res = client.post("/api/teams", headers=headers, json={"name": "Product Team"})
        assert team_res.status_code == 201, team_res.text
        team_id = team_res.json()["id"]

        # Invite a member via ghost invitation (email normalized to lowercase)
        invite_res = client.post(
            "/api/invitations/ghost",
            headers=headers,
            json={
                "full_name": "Invited Member",
                "email": "Invited.Member@Example.com",
                "team_id": team_id,
            },
        )
        assert invite_res.status_code == 201, invite_res.text
        invited_user = db_session.query(User).filter(User.id == invite_res.json()["user_id"]).first()
        assert invited_user is not None
        assert invited_user.email == "invited.member@example.com"

        # Add a member directly via POST /api/users (email normalized to lowercase)
        member_res = client.post(
            "/api/users",
            headers=headers,
            json={
                "email": "Direct.User@Example.com",
                "password": "password123",
                "full_name": "Direct User",
                "role": "user",
            },
        )
        assert member_res.status_code == 201, member_res.text
        assert member_res.json()["email"] == "direct.user@example.com"

    def test_superadmin_cross_org_context_without_organization_access_row(
        self, client, db_session, auth_headers_admin
    ):
        other_org = Organization(name="Enterprise Tenant")
        db_session.add(other_org)
        db_session.commit()
        db_session.refresh(other_org)

        # Superadmin switches X-Organization-Id without needing an OrganizationAccess entry
        sa_headers = {**auth_headers_admin, "X-Organization-Id": str(other_org.id)}
        assert client.get("/api/users", headers=sa_headers).status_code == 200
        assert client.get("/api/teams", headers=sa_headers).status_code == 200
        assert client.get("/api/admin/users", headers=auth_headers_admin).status_code == 200

        # Non-existent X-Organization-Id returns 404
        missing_headers = {**auth_headers_admin, "X-Organization-Id": "999999"}
        assert client.get("/api/users", headers=missing_headers).status_code == 404

    def test_case_variant_register_blocked_and_never_escalates(self, client, monkeypatch):
        """PoC Scenario A: Registering a case-variant of an existing superadmin email is blocked and cannot escalate."""
        _register_self_serve_admin(client, email="kamil@corp.pl")
        monkeypatch.setattr(settings, "superadmin_emails", "kamil@corp.pl")

        dup_res = client.post(
            "/api/auth/register",
            json={"email": "KAMIL@corp.pl", "password": "password123", "full_name": "Attacker"},
        )
        assert dup_res.status_code == 400, dup_res.text

        # Even logging in with mixed-case email as the non-superadmin user must NOT promote at login
        login_res = client.post(
            "/api/auth/login",
            json={"email": "KAMIL@corp.pl", "password": "password123"},
        )
        assert login_res.status_code == 200
        h = {"Authorization": f"Bearer {login_res.json()['access_token']}"}
        assert client.get("/api/auth/me", headers=h).json()["is_superadmin"] is False
        assert client.get("/api/admin/users", headers=h).status_code == 403

    def test_self_email_change_to_superadmin_email_blocked(self, client, monkeypatch):
        """PoC Scenario B: Non-superadmin cannot change email to a SUPERADMIN_EMAILS entry to escalate."""
        _register_self_serve_admin(client, email="kamil@corp.pl")
        monkeypatch.setattr(settings, "superadmin_emails", "kamil@corp.pl")
        attacker_headers, attacker_me = _register_self_serve_admin(client, email="attacker@evil.com")

        # Unchanged email in PATCH payload succeeds (200)
        same_email_res = client.patch(
            f"/api/users/{attacker_me['id']}",
            headers=attacker_headers,
            json={"email": "attacker@evil.com", "full_name": "Attacker Updated"},
        )
        assert same_email_res.status_code == 200, same_email_res.text

        patch_res = client.patch(
            f"/api/users/{attacker_me['id']}",
            headers=attacker_headers,
            json={"email": "Kamil@corp.pl"},
        )
        assert patch_res.status_code == 403, patch_res.text

        # Email unchanged, no superadmin promotion on re-login
        assert client.get("/api/auth/me", headers=attacker_headers).json()["email"] == "attacker@evil.com"
        relogin = client.post(
            "/api/auth/login",
            json={"email": "attacker@evil.com", "password": "password123"},
        )
        assert relogin.status_code == 200
        h2 = {"Authorization": f"Bearer {relogin.json()['access_token']}"}
        assert client.get("/api/auth/me", headers=h2).json()["is_superadmin"] is False
        assert client.get("/api/admin/settings", headers=h2).status_code == 403

    def test_register_and_provision_unclaimed_superadmin_email_blocked(self, client, db_session, monkeypatch):
        """PoC Scenario C: Public /register, /register-coach return neutral 400 and external provision blocks SUPERADMIN_EMAILS."""
        monkeypatch.setattr(settings, "superadmin_emails", "unclaimed-founder@corp.pl")

        reg_res = client.post(
            "/api/auth/register",
            json={"email": "Unclaimed-Founder@corp.pl", "password": "password123", "full_name": "Attacker"},
        )
        assert reg_res.status_code == 400, reg_res.text
        assert reg_res.json()["detail"] == "Email already registered"

        coach_res = client.post(
            "/api/auth/register-coach",
            json={"email": "Unclaimed-Founder@corp.pl", "password": "password123", "full_name": "Attacker Coach"},
        )
        assert coach_res.status_code == 400, coach_res.text
        assert coach_res.json()["detail"] == "Email already registered"

        # External provisioning also rejects reserved superadmin email
        org = Organization(name="Ext Client Org")
        db_session.add(org)
        db_session.flush()
        team = Team(name="Ext Team", organization_id=org.id)
        key = ApiKey(key="sec-test-ext-key", name="Sec Test", is_active=True)
        db_session.add_all([team, key])
        db_session.commit()

        prov_res = client.post(
            "/api/external/v1/provision/users",
            headers={"X-API-Key": key.key},
            json={
                "org_id": org.id,
                "team_id": team.id,
                "users": [{"email": "Unclaimed-Founder@corp.pl", "full_name": "Attacker"}],
            },
        )
        assert prov_res.status_code == 200, prov_res.text
        body = prov_res.json()
        assert body["results"][0]["status"] == "error"
        assert body["results"][0]["email"] == "unclaimed-founder@corp.pl"

        assert (
            db_session.query(User)
            .filter(sa.func.lower(User.email) == "unclaimed-founder@corp.pl")
            .first()
            is None
        )

    def test_lifespan_startup_skips_ghost_and_inactive_accounts(self, db_session, test_organization, monkeypatch):
        """Startup sync must skip ghost and inactive accounts even when email matches SUPERADMIN_EMAILS."""
        inactive_user = User(
            email="inactive-founder@corp.pl",
            hashed_password=hash_password("password123"),
            full_name="Inactive Founder",
            role=UserRole.ADMIN,
            is_active=False,
            is_ghost=False,
            organization_id=test_organization.id,
        )
        ghost_inactive_user = User(
            email="ghost-founder@corp.pl",
            hashed_password=hash_password("password123"),
            full_name="Ghost Founder",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=test_organization.id,
        )
        ghost_active_user = User(
            email="active-ghost-founder@corp.pl",
            hashed_password=hash_password("password123"),
            full_name="Active Ghost Founder",
            role=UserRole.USER,
            is_active=True,
            is_ghost=True,
            organization_id=test_organization.id,
        )
        db_session.add_all([inactive_user, ghost_inactive_user, ghost_active_user])
        db_session.commit()

        monkeypatch.setattr(
            settings,
            "superadmin_emails",
            "inactive-founder@corp.pl, ghost-founder@corp.pl, active-ghost-founder@corp.pl",
        )
        test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
        monkeypatch.setattr(database, "SessionLocal", test_session_factory)

        async def _run_lifespan():
            async with lifespan(app):
                pass

        asyncio.run(_run_lifespan())

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == inactive_user.id).first().is_superadmin is False
        assert db_session.query(User).filter(User.id == ghost_inactive_user.id).first().is_superadmin is False
        assert db_session.query(User).filter(User.id == ghost_active_user.id).first().is_superadmin is False

    def test_accept_invitation_blocks_reserved_superadmin_email_from_non_superadmin(
        self, client, db_session, test_organization, monkeypatch
    ):
        """Pre-existing ghost invitation for a reserved SUPERADMIN_EMAILS address cannot be activated unless invited by a superadmin."""
        import hashlib
        inviter = User(
            email="non-sa-inviter@example.com",
            hashed_password=hash_password("password123"),
            full_name="Org Admin",
            role=UserRole.ADMIN,
            is_superadmin=False,
            organization_id=test_organization.id,
        )
        ghost = User(
            email="pre-existing-ghost-sa@corp.pl",
            hashed_password=hash_password("random-temp-pw"),
            full_name="Ghost SA",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=test_organization.id,
        )
        db_session.add_all([inviter, ghost])
        db_session.flush()

        raw_token = "preexisting-ghost-token-123"
        inv = TeamInvitation(
            user_id=ghost.id,
            team_id=None,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            status=InvitationStatus.ACTIVE,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            created_by=inviter.id,
        )
        db_session.add(inv)
        db_session.commit()

        monkeypatch.setattr(settings, "superadmin_emails", "pre-existing-ghost-sa@corp.pl")
        res = client.post(
            "/api/invitations/accept",
            json={"token": raw_token, "password": "attackerpassword123"},
        )
        assert res.status_code == 403, res.text

        db_session.expire_all()
        refreshed = db_session.query(User).filter(User.id == ghost.id).first()
        assert refreshed.is_active is False
        assert refreshed.is_ghost is True
        assert refreshed.is_superadmin is False

        # created_by=None (e.g. external API pre-existing invite) is also blocked (403)
        inv.created_by = None
        db_session.commit()
        res_none = client.post(
            "/api/invitations/accept",
            json={"token": raw_token, "password": "attackerpassword123"},
        )
        assert res_none.status_code == 403, res_none.text

        # When invited by a Platform Superadmin, activation succeeds (200)
        sa_inviter = User(
            email="sa-inviter@example.com",
            hashed_password=hash_password("password123"),
            full_name="Platform Superadmin",
            role=UserRole.ADMIN,
            is_superadmin=True,
            organization_id=test_organization.id,
        )
        db_session.add(sa_inviter)
        db_session.flush()
        inv.created_by = sa_inviter.id
        db_session.commit()

        res_ok = client.post(
            "/api/invitations/accept",
            json={"token": raw_token, "password": "legitpassword123"},
        )
        assert res_ok.status_code == 200, res_ok.text
        db_session.expire_all()
        activated = db_session.query(User).filter(User.id == ghost.id).first()
        assert activated.is_active is True
        assert activated.is_ghost is False

    def test_superadmin_emails_env_sync_runs_at_lifespan_startup_only(self, client, db_session, monkeypatch):
        """App lifespan startup promotes pre-existing accounts in SUPERADMIN_EMAILS idempotently without wholesale ADMIN promotion."""
        _, founder_me = _register_self_serve_admin(client, email="Founder@company.pl")
        _, other_me = _register_self_serve_admin(client, email="other-admin@example.com")
        assert founder_me["is_superadmin"] is False
        assert other_me["is_superadmin"] is False

        # Configure SUPERADMIN_EMAILS (case-insensitive) after accounts already exist, then run app lifespan
        monkeypatch.setattr(settings, "superadmin_emails", "FOUNDER@COMPANY.PL, second@company.pl")
        test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
        monkeypatch.setattr(database, "SessionLocal", test_session_factory)

        async def _run_lifespan():
            async with lifespan(app):
                pass

        asyncio.run(_run_lifespan())

        db_session.expire_all()
        founder_user = db_session.query(User).filter(User.id == founder_me["id"]).first()
        other_user = db_session.query(User).filter(User.id == other_me["id"]).first()
        assert founder_user.is_superadmin is True
        assert other_user.is_superadmin is False

        # Idempotent when run again
        assert sync_superadmins_from_env(db_session) == 0

    def test_org_admin_cannot_reactivate_or_resend_invite_for_reserved_superadmin_email(
        self, client, db_session, auth_headers_admin, monkeypatch
    ):
        """Non-superadmin Org Admin cannot reactivate (S2) or resend-invite (S3) a reserved SUPERADMIN_EMAILS user."""
        import hashlib
        from auth import create_access_token

        org_headers, org_admin_me = _register_self_serve_admin(client, email="org-owner-s2@example.com")
        own_org_id = org_admin_me["organization_id"]

        deactivated_reserved = User(
            email="dormant-founder@corp.pl",
            hashed_password=hash_password("password123"),
            full_name="Dormant Founder",
            role=UserRole.ADMIN,
            is_superadmin=False,
            is_active=False,
            is_ghost=False,
            organization_id=own_org_id,
        )
        ghost_reserved = User(
            email="ghost-reserved-resend@corp.pl",
            hashed_password=hash_password("temp-pass"),
            full_name="Ghost Reserved",
            role=UserRole.USER,
            is_superadmin=False,
            is_active=False,
            is_ghost=True,
            organization_id=own_org_id,
        )
        db_session.add_all([deactivated_reserved, ghost_reserved])
        db_session.flush()

        inv = TeamInvitation(
            user_id=ghost_reserved.id,
            team_id=None,
            token_hash=hashlib.sha256(b"initial-token").hexdigest(),
            status=InvitationStatus.ACTIVE,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
            created_by=None,
        )
        db_session.add(inv)
        db_session.commit()

        monkeypatch.setattr(
            settings,
            "superadmin_emails",
            "dormant-founder@corp.pl, ghost-reserved-resend@corp.pl",
        )

        # S2: Org Admin cannot reactivate dormant reserved email (403)
        reactivate_res = client.patch(
            f"/api/users/{deactivated_reserved.id}",
            headers=org_headers,
            json={"is_active": True},
        )
        assert reactivate_res.status_code == 403, reactivate_res.text

        # S3: Org Admin cannot resend-invitation for reserved email (403)
        resend_res = client.post(
            f"/api/users/{ghost_reserved.id}/resend-invitation",
            headers=org_headers,
        )
        assert resend_res.status_code == 403, resend_res.text

        # Superadmin CAN reactivate and resend (and resend updates created_by to the superadmin)
        sa_reactivate = client.patch(
            f"/api/users/{deactivated_reserved.id}",
            headers=auth_headers_admin,
            json={"is_active": True},
        )
        assert sa_reactivate.status_code == 200, sa_reactivate.text
        assert sa_reactivate.json()["is_active"] is True

        from unittest.mock import patch as _patch
        sa_id = db_session.query(User).filter(User.email == "admin@example.com").first().id
        with _patch("routers.users.send_invitation_email") as mock_send:
            sa_resend = client.post(
                f"/api/users/{ghost_reserved.id}/resend-invitation",
                headers=auth_headers_admin,
            )
            assert sa_resend.status_code == 200, sa_resend.text
            assert mock_send.called

        db_session.expire_all()
        assert db_session.query(TeamInvitation).filter(TeamInvitation.id == inv.id).first().created_by == sa_id

    def test_lifespan_startup_trims_whitespace_in_existing_email(self, db_session, test_organization, monkeypatch):
        """Startup sync normalizes whitespace via trim(email) for legacy rows."""
        padded_user = User(
            email=" Padded.Founder@Corp.pl ",
            hashed_password=hash_password("password123"),
            full_name="Padded Founder",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=test_organization.id,
        )
        db_session.add(padded_user)
        db_session.commit()

        monkeypatch.setattr(settings, "superadmin_emails", "padded.founder@corp.pl")
        test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
        monkeypatch.setattr(database, "SessionLocal", test_session_factory)

        async def _run_lifespan():
            async with lifespan(app):
                pass

        asyncio.run(_run_lifespan())

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == padded_user.id).first().is_superadmin is True


def test_alembic_is_superadmin_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    """Migration d4e5f6a7b8c9 defaults all existing ADMINs to False, promotes only SUPERADMIN_EMAILS, adds lower(email) unique index, and downgrades cleanly."""
    db_file = tmp_path / "mig_superadmin.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('c3d4e5f6a7b8')"))
        conn.execute(
            sa.text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY, "
                "email VARCHAR(255) NOT NULL, "
                "role VARCHAR(32) NOT NULL, "
                "is_active BOOLEAN NOT NULL DEFAULT 1, "
                "is_ghost BOOLEAN NOT NULL DEFAULT 0"
                ")"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO users (id, email, role, is_active, is_ghost) VALUES "
                "(1, 'RealOwner@Example.com', 'ADMIN', 1, 0), "
                "(2, 'random-signup@example.com', 'ADMIN', 1, 0), "
                "(3, 'ghost-owner@example.com', 'USER', 0, 1), "
                "(4, 'inactive-owner@example.com', 'ADMIN', 0, 0), "
                "(5, 'active-ghost-owner@example.com', 'USER', 1, 1), "
                "(6, ' PaddedOwner@Example.com ', 'ADMIN', 1, 0)"
            )
        )

    monkeypatch.setenv(
        "SUPERADMIN_EMAILS",
        "realowner@example.com, ghost-owner@example.com, inactive-owner@example.com, active-ghost-owner@example.com, paddedowner@example.com",
    )
    monkeypatch.setenv("DATABASE_URL", db_url)

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Note: alembic/env.py reads config.settings.database_url, so patch settings.database_url too
    monkeypatch.setattr(settings, "database_url", db_url)

    command.upgrade(cfg, "d4e5f6a7b8c9")

    with engine.connect() as conn:
        rows = dict(conn.execute(sa.text("SELECT email, is_superadmin FROM users")).fetchall())
        assert bool(rows["RealOwner@Example.com"]) is True
        assert bool(rows[" PaddedOwner@Example.com "]) is True
        assert bool(rows["random-signup@example.com"]) is False
        assert bool(rows["ghost-owner@example.com"]) is False
        assert bool(rows["inactive-owner@example.com"]) is False
        assert bool(rows["active-ghost-owner@example.com"]) is False
        idx_names = [row[1] for row in conn.execute(sa.text("PRAGMA index_list(users)")).fetchall()]
        assert "uq_users_email_lower" in idx_names

        # Functional unique index prevents case-variant duplicates at DB level
        with pytest.raises(IntegrityError):
            conn.execute(
                sa.text("INSERT INTO users (id, email, role) VALUES (7, 'realowner@example.com', 'ADMIN')")
            )

    command.downgrade(cfg, "c3d4e5f6a7b8")
    with engine.connect() as conn:
        cols = [row[1] for row in conn.execute(sa.text("PRAGMA table_info(users)")).fetchall()]
        assert "is_superadmin" not in cols
        idx_names = [row[1] for row in conn.execute(sa.text("PRAGMA index_list(users)")).fetchall()]
        assert "uq_users_email_lower" not in idx_names


def test_alembic_is_superadmin_migration_aborts_on_case_duplicates(tmp_path, monkeypatch):
    """Migration d4e5f6a7b8c9 fails fast with a clear error if case-variant duplicate emails exist."""
    db_file = tmp_path / "mig_dupes.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('c3d4e5f6a7b8')"))
        conn.execute(
            sa.text(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY, "
                "email VARCHAR(255) NOT NULL, "
                "role VARCHAR(32) NOT NULL"
                ")"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO users (id, email, role) VALUES "
                "(1, 'Dup@Example.com', 'ADMIN'), "
                "(2, 'dup@example.com', 'ADMIN')"
            )
        )

    monkeypatch.setenv("DATABASE_URL", db_url)
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    monkeypatch.setattr(settings, "database_url", db_url)

    with pytest.raises(RuntimeError, match="dup@example\\.com"):
        command.upgrade(cfg, "d4e5f6a7b8c9")
