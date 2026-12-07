"""Security & bypass regression suite for S0.1a (KAM-502).

Verifies strict separation between Platform Superadmin (`User.is_superadmin == True`)
and Organization Admin (`UserRole.ADMIN` with `is_superadmin == False` assigned via
public `/api/auth/register`).
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
import sqlalchemy as sa

from auth import hash_password, sync_superadmins_from_env
from config import settings
from models import GallupDomain, Organization, Talent, Team, User, UserRole, UserTalent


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

    def test_org_admin_can_upgrade_own_workspace_and_manage_teams(self, client):
        headers, me = _register_self_serve_admin(client, email="legit-founder@example.com")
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

    def test_superadmin_emails_env_sync_on_startup_and_login(self, client, db_session, monkeypatch):
        _, me = _register_self_serve_admin(client, email="Founder@company.pl")
        assert me["is_superadmin"] is False

        # Configure SUPERADMIN_EMAILS (case-insensitive) after account already exists
        monkeypatch.setattr(settings, "superadmin_emails", "FOUNDER@COMPANY.PL, second@company.pl")

        # Login promotes matching user idempotently without wholesale promoting other ADMINs
        _register_self_serve_admin(client, email="other-admin@example.com")
        login_res = client.post(
            "/api/auth/login",
            json={"email": "Founder@company.pl", "password": "password123"},
        )
        assert login_res.status_code == 200
        founder_headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}
        founder_me = client.get("/api/auth/me", headers=founder_headers).json()
        assert founder_me["is_superadmin"] is True

        other_user = db_session.query(User).filter(User.email == "other-admin@example.com").first()
        assert other_user.is_superadmin is False

        # Startup sync helper is also idempotent
        assert sync_superadmins_from_env(db_session) == 0


def test_alembic_is_superadmin_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    """Migration d4e5f6a7b8c9 defaults all existing ADMINs to False, promotes only SUPERADMIN_EMAILS, and downgrades cleanly."""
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
                "role VARCHAR(32) NOT NULL"
                ")"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO users (id, email, role) VALUES "
                "(1, 'RealOwner@Example.com', 'ADMIN'), "
                "(2, 'random-signup@example.com', 'ADMIN')"
            )
        )

    monkeypatch.setenv("SUPERADMIN_EMAILS", "realowner@example.com")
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
        assert bool(rows["random-signup@example.com"]) is False

    command.downgrade(cfg, "c3d4e5f6a7b8")
    with engine.connect() as conn:
        cols = [row[1] for row in conn.execute(sa.text("PRAGMA table_info(users)")).fetchall()]
        assert "is_superadmin" not in cols
