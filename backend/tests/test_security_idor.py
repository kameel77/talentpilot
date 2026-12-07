"""Security & IDOR regression suite for S0.1c (KAM-504).

Covers all 6 bypass scenarios + post-KAM-502 regressions:
1. Cross-tenant & role checks on POST /api/users/{user_id}/generate-manual + openrouter_chat_model setting key.
2. Cross-tenant / superadmin / self-replacement blocked in POST /api/users/{ghost_id}/replace and POST /api/teams/{team_id}/replace-member.
3. Cross-tenant email enumeration blocked in PATCH /api/users/{user_id} (409 without existing_user PII).
4. USER-role team isolation in GET /api/teams/{team_id}, GET /api/teams/{team_id}/matrix, and GET /api/users?team_id={team_id} (multi-team org + coach workspace), plus consistent _serialize_team output.
5. Cross-tenant manager_id blocked in POST/PATCH /api/teams.
6. Placeholder email hidden (null) in GET /api/public/{slug_or_token}.
7. Regressions from KAM-502 review:
   - POST /api/invitations/ghost rejects already active/non-ghost users without issuing invite_token.
   - PATCH /api/users/{user_id} preserves is_superadmin ability to toggle is_active even without UserRole.ADMIN.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from auth import create_access_token, hash_password
from models import (
    AppSetting,
    GallupDomain,
    InvitationStatus,
    Organization,
    OrganizationAccess,
    Talent,
    TalentTranslation,
    Team,
    TeamInvitation,
    User,
    UserRole,
    UserTalent,
)


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {"Authorization": f"Bearer {token}"}


def _register_admin(client, email: str, full_name: str = "Org Admin"):
    res = client.post(
        "/api/auth/register",
        json={"email": email, "password": "password123", "full_name": full_name},
    )
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = client.get("/api/auth/me", headers=headers).json()
    return headers, me


def _register_coach(client, email: str, full_name: str = "Coach User"):
    res = client.post(
        "/api/auth/register-coach",
        json={"email": email, "password": "password123", "full_name": full_name},
    )
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    me = client.get("/api/auth/me", headers=headers).json()
    return headers, me


def _seed_talent(db_session, code: str = "achiever") -> Talent:
    talent = db_session.query(Talent).filter(Talent.code == code).first()
    if talent:
        return talent
    talent = Talent(code=code, domain=GallupDomain.EXECUTING)
    db_session.add(talent)
    db_session.flush()
    db_session.add_all(
        [
            TalentTranslation(talent_id=talent.id, language="pl", name="Osiąganie"),
            TalentTranslation(talent_id=talent.id, language="en", name="Achiever"),
        ]
    )
    db_session.commit()
    db_session.refresh(talent)
    return talent


def _assign_talent(db_session, user: User, talent: Talent, rank: int = 1) -> None:
    db_session.add(UserTalent(user_id=user.id, talent_id=talent.id, rank=rank))
    db_session.commit()


class TestBypass1GenerateManualIdorAndModelKey:
    """Bypass #1: Cross-tenant generate-manual blocked (403); openrouter_chat_model setting respected."""

    def test_cross_tenant_coach_and_admin_blocked_on_generate_manual(self, client, db_session):
        _, victim_me = _register_admin(client, "victim-gm@example.com", "Victim Admin")
        victim = db_session.query(User).filter(User.id == victim_me["id"]).first()
        talent = _seed_talent(db_session, "achiever")
        _assign_talent(db_session, victim, talent, rank=1)

        attacker_admin_headers, _ = _register_admin(client, "attacker-admin-gm@example.com", "Attacker Admin")
        attacker_coach_headers, _ = _register_coach(client, "attacker-coach-gm@example.com", "Attacker Coach")

        assert (
            client.post(f"/api/users/{victim.id}/generate-manual", headers=attacker_admin_headers).status_code
            == 403
        )
        assert (
            client.post(f"/api/users/{victim.id}/generate-manual", headers=attacker_coach_headers).status_code
            == 403
        )

    def test_user_cannot_generate_manual_for_teammate_but_manager_and_self_can_with_chat_model(
        self, client, db_session
    ):
        org = Organization(name="Manual Org")
        db_session.add(org)
        db_session.flush()

        manager = User(
            email="mgr-gm@example.com",
            hashed_password=hash_password("password123"),
            full_name="Manager",
            role=UserRole.MANAGER,
            organization_id=org.id,
        )
        user_a = User(
            email="user-a-gm@example.com",
            hashed_password=hash_password("password123"),
            full_name="User A",
            role=UserRole.USER,
            organization_id=org.id,
        )
        user_b = User(
            email="user-b-gm@example.com",
            hashed_password=hash_password("password123"),
            full_name="User B",
            role=UserRole.USER,
            organization_id=org.id,
        )
        db_session.add_all([manager, user_a, user_b])
        db_session.flush()

        team = Team(name="Alpha", organization_id=org.id, members=[user_a, user_b])
        db_session.add(team)
        db_session.add(AppSetting(key="openrouter_chat_model", value="anthropic/claude-3.5-sonnet"))
        db_session.commit()

        talent = _seed_talent(db_session, "focus")
        _assign_talent(db_session, user_a, talent, rank=1)
        _assign_talent(db_session, user_b, talent, rank=1)

        # USER cannot generate manual for teammate
        assert client.post(f"/api/users/{user_b.id}/generate-manual", headers=_auth_headers(user_a)).status_code == 403

        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [
            MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps(
                                {
                                    "superpowers": "S",
                                    "motivators": "M",
                                    "blockers": "B",
                                    "feedback_style": "F",
                                }
                            )
                        )
                    )
                ]
            ),
            MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps(
                                {
                                    "superpowers": "S2",
                                    "motivators": "M2",
                                    "blockers": "B2",
                                    "feedback_style": "F2",
                                }
                            )
                        )
                    )
                ]
            ),
            MagicMock(
                choices=[
                    MagicMock(
                        message=MagicMock(
                            content=json.dumps(
                                {
                                    "job_title_en": "Engineer",
                                    "superpowers_en": "S",
                                    "motivators_en": "M",
                                    "blockers_en": "B",
                                    "feedback_style_en": "F",
                                }
                            )
                        )
                    )
                ]
            ),
        ]

        with (
            patch("services.assistant_service.get_openrouter_client", return_value=mock_client),
            patch("services.assistant_service.retrieve_instruction", return_value=(None, "freeform")),
        ):
            # Self works
            res_self = client.post(f"/api/users/{user_a.id}/generate-manual", headers=_auth_headers(user_a))
            assert res_self.status_code == 200, res_self.text
            # Manager in same org works
            res_mgr = client.post(f"/api/users/{user_b.id}/generate-manual", headers=_auth_headers(manager))
            assert res_mgr.status_code == 200, res_mgr.text
            # Translate profile also uses openrouter_chat_model
            res_tr = client.post("/api/users/me/translate-profile", headers=_auth_headers(user_a))
            assert res_tr.status_code == 200, res_tr.text

        assert mock_client.chat.completions.create.call_count == 3
        for call in mock_client.chat.completions.create.call_args_list:
            assert call.kwargs["model"] == "anthropic/claude-3.5-sonnet"


class TestBypass2SmartReplaceCrossTenantSuperadminSelf:
    """Bypass #2: replace & replace-member block foreign victims, superadmins, and self."""

    def test_coach_and_admin_cannot_replace_foreign_victim_superadmin_or_self(self, client, db_session):
        talent_victim = _seed_talent(db_session, "strategic")
        talent_ghost = _seed_talent(db_session, "achiever")

        # Victim org and user with existing talent
        _, victim_me = _register_admin(client, "victim-rep@example.com", "Victim User")
        victim = db_session.query(User).filter(User.id == victim_me["id"]).first()
        _assign_talent(db_session, victim, talent_victim, rank=1)

        # Test both ADMIN and COACH attackers
        admin_headers, admin_me = _register_admin(client, "attacker-admin-rep@example.com", "Attacker Admin")
        coach_headers, coach_me = _register_coach(client, "attacker-coach-rep@example.com", "Attacker Coach")

        for label, headers, me in [
            ("admin", admin_headers, admin_me),
            ("coach", coach_headers, coach_me),
        ]:
            own_org_id = me["organization_id"]
            if label == "admin":
                up = client.post(
                    f"/api/organizations/{own_org_id}/upgrade",
                    headers=headers,
                    json={"name": f"Company {label}"},
                )
                assert up.status_code == 200, up.text
                team_org_id = own_org_id
            else:
                client_org = client.post(
                    "/api/organizations",
                    headers=headers,
                    json={"name": "Coach Client Org"},
                )
                assert client_org.status_code == 201, client_org.text
                team_org_id = client_org.json()["id"]

            team_res = client.post(
                "/api/teams",
                headers=headers,
                json={"name": f"Team {label}", "organization_id": team_org_id},
            )
            assert team_res.status_code == 201, team_res.text
            team_id = team_res.json()["id"]

            ghost_res = client.post(
                "/api/invitations/ghost",
                headers=headers,
                json={
                    "full_name": f"Ghost {label}",
                    "team_id": team_id,
                    "talents": [{"talent_id": talent_ghost.id, "rank": 1}],
                },
            )
            assert ghost_res.status_code == 201, ghost_res.text
            ghost_id = ghost_res.json()["user_id"]

            # Foreign victim via /users/{ghost_id}/replace -> 403
            res_u = client.post(
                f"/api/users/{ghost_id}/replace",
                headers=headers,
                json={"existing_user_id": victim.id},
            )
            assert res_u.status_code == 403, res_u.text

            # Foreign victim via /teams/{team_id}/replace-member -> 403
            res_t = client.post(
                f"/api/teams/{team_id}/replace-member",
                headers=headers,
                json={"ghost_user_id": ghost_id, "existing_user_id": victim.id},
            )
            assert res_t.status_code == 403, res_t.text

            # Self-replace via both endpoints -> 400
            assert (
                client.post(
                    f"/api/users/{ghost_id}/replace",
                    headers=headers,
                    json={"existing_user_id": me["id"]},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    f"/api/teams/{team_id}/replace-member",
                    headers=headers,
                    json={"ghost_user_id": ghost_id, "existing_user_id": me["id"]},
                ).status_code
                == 400
            )

            # Superadmin in same org -> 403
            sa = User(
                email=f"sa-{label}@example.com",
                hashed_password=hash_password("password123"),
                full_name="Platform SA",
                role=UserRole.ADMIN,
                is_superadmin=True,
                organization_id=team_org_id,
            )
            db_session.add(sa)
            db_session.commit()
            db_session.refresh(sa)

            assert (
                client.post(
                    f"/api/users/{ghost_id}/replace",
                    headers=headers,
                    json={"existing_user_id": sa.id},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    f"/api/teams/{team_id}/replace-member",
                    headers=headers,
                    json={"ghost_user_id": ghost_id, "existing_user_id": sa.id},
                ).status_code
                == 403
            )

        # Victim's talents remain intact
        db_session.expire_all()
        victim_talents = db_session.query(UserTalent).filter(UserTalent.user_id == victim.id).all()
        assert len(victim_talents) == 1
        assert victim_talents[0].talent_id == talent_victim.id


class TestBypass3EmailEnumerationOnPatchUser:
    """Bypass #3: Cross-tenant PATCH /api/users/{id} returns 409 without existing_user PII."""

    def test_foreign_email_conflict_omits_existing_user_pii_while_same_org_keeps_smart_replace(
        self, client, db_session
    ):
        # Foreign victim
        _, victim_me = _register_admin(client, "secret-victim@foreign.pl", "Secret Foreign Name")

        # Attacker org with upgrade + ghost + same-org existing user
        headers, me = _register_admin(client, "owner-enum@example.com", "Owner")
        org_id = me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_id}/upgrade",
                headers=headers,
                json={"name": "Enum Org"},
            ).status_code
            == 200
        )
        team_res = client.post("/api/teams", headers=headers, json={"name": "Enum Team"})
        assert team_res.status_code == 201
        team_id = team_res.json()["id"]

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=headers,
            json={"full_name": "Ghost Member", "team_id": team_id},
        )
        assert ghost_res.status_code == 201
        ghost_id = ghost_res.json()["user_id"]

        same_org_user = client.post(
            "/api/users",
            headers=headers,
            json={
                "email": "colleague@example.com",
                "password": "password123",
                "full_name": "Colleague Name",
                "role": "user",
            },
        )
        assert same_org_user.status_code == 201
        colleague_id = same_org_user.json()["id"]

        # 1. Foreign email conflict -> 409 WITHOUT existing_user / id / full_name
        foreign_conflict = client.patch(
            f"/api/users/{ghost_id}",
            headers=headers,
            json={"email": "secret-victim@foreign.pl"},
        )
        assert foreign_conflict.status_code == 409
        detail = foreign_conflict.json()["detail"]
        assert detail["code"] == "EMAIL_CONFLICT"
        assert "existing_user" not in detail
        assert "Secret Foreign Name" not in foreign_conflict.text
        assert str(victim_me["id"]) not in str(detail)

        # 2. Same-org email conflict -> 409 WITH existing_user for Smart Replace
        same_org_conflict = client.patch(
            f"/api/users/{ghost_id}",
            headers=headers,
            json={"email": "colleague@example.com"},
        )
        assert same_org_conflict.status_code == 409
        same_detail = same_org_conflict.json()["detail"]
        assert same_detail["code"] == "EMAIL_CONFLICT"
        assert same_detail["existing_user"]["id"] == colleague_id
        assert same_detail["existing_user"]["full_name"] == "Colleague Name"
        assert same_detail["existing_user"]["email"] == "colleague@example.com"


class TestBypass4UserRoleTeamIsolation:
    """Bypass #4: USER role cannot access other teams in same multi-team org or coach workspace."""

    def test_user_blocked_from_other_team_in_same_org_and_gets_serialized_own_team(
        self, client, db_session
    ):
        org = Organization(name="Multi Team Org", is_workspace=False)
        db_session.add(org)
        db_session.flush()

        user_a = User(
            email="usera@multiteam.pl",
            hashed_password=hash_password("password123"),
            full_name="User A",
            role=UserRole.USER,
            organization_id=org.id,
        )
        user_b = User(
            email="userb@multiteam.pl",
            hashed_password=hash_password("password123"),
            full_name="User B",
            role=UserRole.USER,
            organization_id=org.id,
        )
        admin = User(
            email="admin@multiteam.pl",
            hashed_password=hash_password("password123"),
            full_name="Admin Multi",
            role=UserRole.ADMIN,
            organization_id=org.id,
        )
        db_session.add_all([user_a, user_b, admin])
        db_session.flush()

        team_a = Team(name="Team A", organization_id=org.id, members=[user_a])
        team_b = Team(name="Team B", organization_id=org.id, members=[user_b])
        db_session.add_all([team_a, team_b])
        db_session.commit()

        headers_a = _auth_headers(user_a)

        # Foreign team in the same org -> 403 on all three endpoints
        assert client.get(f"/api/teams/{team_b.id}", headers=headers_a).status_code == 403
        assert client.get(f"/api/teams/{team_b.id}/matrix", headers=headers_a).status_code == 403
        assert client.get(f"/api/users?team_id={team_b.id}", headers=headers_a).status_code == 403

        # Own team -> 200 with consistent _serialize_team fields
        own_team = client.get(f"/api/teams/{team_a.id}", headers=headers_a)
        assert own_team.status_code == 200
        own_team_json = own_team.json()
        assert own_team_json["organization_name"] == "Multi Team Org"
        assert own_team_json["members_count"] == 1

        own_matrix = client.get(f"/api/teams/{team_a.id}/matrix", headers=headers_a)
        assert own_matrix.status_code == 200
        assert [m["email"] for m in own_matrix.json()["members"]] == ["usera@multiteam.pl"]

        own_users = client.get(f"/api/users?team_id={team_a.id}", headers=headers_a)
        assert own_users.status_code == 200
        assert [u["id"] for u in own_users.json()] == [user_a.id]

        # PATCH /api/teams/{team_id} also returns _serialize_team fields
        patched = client.patch(
            f"/api/teams/{team_a.id}",
            headers=_auth_headers(admin),
            json={"description": "Updated"},
        )
        assert patched.status_code == 200
        assert patched.json()["organization_name"] == "Multi Team Org"
        assert patched.json()["members_count"] == 1

    def test_user_in_coach_workspace_blocked_from_other_teams(self, client, db_session):
        coach_ws = Organization(name="Coach Workspace", is_workspace=True)
        db_session.add(coach_ws)
        db_session.flush()

        client_a = User(
            email="client-a@coachws.pl",
            hashed_password=hash_password("password123"),
            full_name="Client A",
            role=UserRole.USER,
            organization_id=coach_ws.id,
        )
        client_b = User(
            email="client-b@coachws.pl",
            hashed_password=hash_password("password123"),
            full_name="Client B",
            role=UserRole.USER,
            organization_id=coach_ws.id,
        )
        db_session.add_all([client_a, client_b])
        db_session.flush()

        other_team = Team(name="Other Client Team", organization_id=coach_ws.id, members=[client_b])
        db_session.add(other_team)
        db_session.commit()

        headers_a = _auth_headers(client_a)
        assert client.get(f"/api/teams/{other_team.id}", headers=headers_a).status_code == 403
        assert client.get(f"/api/teams/{other_team.id}/matrix", headers=headers_a).status_code == 403
        assert client.get(f"/api/users?team_id={other_team.id}", headers=headers_a).status_code == 403


class TestBypass5CrossTenantManagerId:
    """Bypass #5: Cross-tenant manager_id blocked in POST/PATCH /api/teams."""

    def test_cross_tenant_and_wrong_org_manager_id_blocked(self, client, db_session):
        _, victim_me = _register_admin(client, "victim-mgr@example.com", "Foreign Manager")
        coach_headers, coach_me = _register_coach(client, "coach-mgr@example.com", "Coach Mgr")

        org_a = client.post("/api/organizations", headers=coach_headers, json={"name": "Client Org A"}).json()
        org_b = client.post("/api/organizations", headers=coach_headers, json={"name": "Client Org B"}).json()

        user_in_org_a = User(
            email="user-org-a@example.com",
            hashed_password=hash_password("password123"),
            full_name="Org A User",
            role=UserRole.USER,
            organization_id=org_a["id"],
        )
        user_in_org_b = User(
            email="user-org-b@example.com",
            hashed_password=hash_password("password123"),
            full_name="Org B User",
            role=UserRole.USER,
            organization_id=org_b["id"],
        )
        db_session.add_all([user_in_org_a, user_in_org_b])
        db_session.commit()
        db_session.refresh(user_in_org_a)
        db_session.refresh(user_in_org_b)

        # Foreign tenant victim -> 403 on POST and PATCH
        assert (
            client.post(
                "/api/teams",
                headers=coach_headers,
                json={"name": "T", "organization_id": org_b["id"], "manager_id": victim_me["id"]},
            ).status_code
            == 403
        )
        # User from Org A (even though coach has access to Org A) cannot manage a team in Org B -> 403
        assert (
            client.post(
                "/api/teams",
                headers=coach_headers,
                json={"name": "T", "organization_id": org_b["id"], "manager_id": user_in_org_a.id},
            ).status_code
            == 403
        )

        # Create valid team in Org B
        team_b = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": "Org B Team", "organization_id": org_b["id"], "manager_id": user_in_org_b.id},
        )
        assert team_b.status_code == 201, team_b.text
        team_b_id = team_b.json()["id"]

        # PATCH with foreign victim or Org A user -> 403
        assert (
            client.patch(
                f"/api/teams/{team_b_id}",
                headers=coach_headers,
                json={"manager_id": victim_me["id"]},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/teams/{team_b_id}",
                headers=coach_headers,
                json={"manager_id": user_in_org_a.id},
            ).status_code
            == 403
        )


class TestBypass6PublicProfilePlaceholderEmailHidden:
    """Bypass #6: Placeholder ghost email must return null on GET /api/public/{token}."""

    def test_ghost_placeholder_email_is_null_on_public_card(self, client, db_session):
        coach_headers, _ = _register_coach(client, "coach-pub@example.com", "Coach Public")
        client_org = client.post("/api/organizations", headers=coach_headers, json={"name": "Public Org"}).json()
        team = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": "Public Team", "organization_id": client_org["id"]},
        ).json()

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={"full_name": "Ghost No Email", "team_id": team["id"]},
        )
        assert ghost_res.status_code == 201, ghost_res.text
        public_token = ghost_res.json()["public_token"]

        pub = client.get(f"/api/public/{public_token}")
        assert pub.status_code == 200, pub.text
        data = pub.json()
        assert data["full_name"] == "Ghost No Email"
        assert data["email"] is None
        assert "placeholder.talentpilot.local" not in pub.text

        # Real email with show_email=True is still returned
        real_ghost = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={"full_name": "Real Email Ghost", "email": "real.person@example.com", "team_id": team["id"]},
        )
        assert real_ghost.status_code == 201
        pub_real = client.get(f"/api/public/{real_ghost.json()['public_token']}")
        assert pub_real.status_code == 200
        assert pub_real.json()["email"] == "real.person@example.com"


class TestKam502ReviewRegressions:
    """Regressions flagged during KAM-502 review."""

    def test_create_ghost_invite_blocks_active_non_ghost_user_in_same_org(self, client, db_session):
        headers, me = _register_admin(client, "org-owner-inv@example.com", "Org Owner")
        org_id = me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_id}/upgrade",
                headers=headers,
                json={"name": "Invite Guard Org"},
            ).status_code
            == 200
        )
        team_res = client.post("/api/teams", headers=headers, json={"name": "Main Team"})
        assert team_res.status_code == 201
        team_id = team_res.json()["id"]

        talent = _seed_talent(db_session, "learner")
        active_member = User(
            email="active-member@example.com",
            hashed_password=hash_password("originalpassword123"),
            full_name="Active Member",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        db_session.add(active_member)
        db_session.commit()
        db_session.refresh(active_member)
        original_hash = active_member.hashed_password

        # Trying to create a ghost invite with an active user's email in the same org must fail (409)
        res = client.post(
            "/api/invitations/ghost",
            headers=headers,
            json={
                "email": "active-member@example.com",
                "full_name": "Active Member",
                "team_id": team_id,
                "talents": [{"talent_id": talent.id, "rank": 1}],
            },
        )
        assert res.status_code == 409, res.text
        assert "invite_token" not in res.json()

        db_session.expire_all()
        assert db_session.query(TeamInvitation).filter(TeamInvitation.user_id == active_member.id).count() == 0
        assert db_session.query(UserTalent).filter(UserTalent.user_id == active_member.id).count() == 0
        assert db_session.query(User).filter(User.id == active_member.id).first().hashed_password == original_hash

        # Defense in depth: even if an active/non-ghost user somehow has an active TeamInvitation, /accept rejects it
        raw_token = "stale-active-token-xyz"
        db_session.add(
            TeamInvitation(
                user_id=active_member.id,
                team_id=team_id,
                token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
                status=InvitationStatus.ACTIVE,
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                created_by=me["id"],
            )
        )
        db_session.commit()

        accept_res = client.post(
            "/api/invitations/accept",
            json={"token": raw_token, "password": "overwrittenpassword123"},
        )
        assert accept_res.status_code == 400, accept_res.text
        db_session.expire_all()
        assert db_session.query(User).filter(User.id == active_member.id).first().hashed_password == original_hash

    def test_superadmin_without_admin_role_can_toggle_is_active_while_regular_coach_cannot(
        self, client, db_session
    ):
        org = Organization(name="Superadmin Toggle Org")
        db_session.add(org)
        db_session.flush()

        sa_coach = User(
            email="sa-coach@example.com",
            hashed_password=hash_password("password123"),
            full_name="SA Coach",
            role=UserRole.COACH,
            is_superadmin=True,
            is_active=True,
            organization_id=org.id,
        )
        normal_coach = User(
            email="normal-coach@example.com",
            hashed_password=hash_password("password123"),
            full_name="Normal Coach",
            role=UserRole.COACH,
            is_superadmin=False,
            is_active=True,
            organization_id=org.id,
        )
        target = User(
            email="target-toggle@example.com",
            hashed_password=hash_password("password123"),
            full_name="Target Toggle",
            role=UserRole.USER,
            is_active=True,
            organization_id=org.id,
        )
        db_session.add_all([sa_coach, normal_coach, target])
        db_session.commit()
        db_session.refresh(sa_coach)
        db_session.refresh(normal_coach)
        db_session.refresh(target)

        # Non-superadmin coach cannot toggle is_active -> 403
        res_forbidden = client.patch(
            f"/api/users/{target.id}",
            headers=_auth_headers(normal_coach),
            json={"is_active": False},
        )
        assert res_forbidden.status_code == 403

        # Superadmin with COACH role CAN toggle is_active -> 200
        res_off = client.patch(
            f"/api/users/{target.id}",
            headers=_auth_headers(sa_coach),
            json={"is_active": False},
        )
        assert res_off.status_code == 200, res_off.text
        assert res_off.json()["is_active"] is False

        res_on = client.patch(
            f"/api/users/{target.id}",
            headers=_auth_headers(sa_coach),
            json={"is_active": True},
        )
        assert res_on.status_code == 200, res_on.text
        assert res_on.json()["is_active"] is True


class TestKam515SmartReplaceAndIdorGaps:
    """S0.1d (KAM-515): Smart Replace rejects non-ghost/active accounts + IDOR test coverage."""

    def test_smart_replace_rejects_non_ghost_or_active_accounts_for_all_roles(
        self, client, db_session
    ):
        talent_admin = _seed_talent(db_session, "strategic")
        talent_member = _seed_talent(db_session, "achiever")
        talent_inactive = _seed_talent(db_session, "consistency")
        talent_active_ghost = _seed_talent(db_session, "focus")
        talent_pending_ghost_1 = _seed_talent(db_session, "learner")
        talent_pending_ghost_2 = _seed_talent(db_session, "ideation")
        talent_pending_ghost_3 = _seed_talent(db_session, "relator")

        coach_headers, coach_me = _register_coach(client, "coach-s01d@example.com", "Coach S01d")
        coach = db_session.query(User).filter(User.id == coach_me["id"]).first()

        # Client org where coach has legitimate OrganizationAccess, plus an Org ADMIN
        client_org = Organization(name="Client Org S01d")
        db_session.add(client_org)
        db_session.flush()
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))

        org_admin = User(
            email="real-org-admin@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Org Admin",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=client_org.id,
        )
        org_member = User(
            email="real-member@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Member",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=client_org.id,
        )
        org_member_2 = User(
            email="real-member-2@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Member Two",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=client_org.id,
        )
        inactive_real = User(
            email="inactive-real@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Inactive Real User",
            role=UserRole.USER,
            is_active=False,
            is_ghost=False,
            organization_id=client_org.id,
        )
        # Edge case: row with is_ghost=True but already is_active=True must NOT be treated as pending ghost
        active_ghost = User(
            email="active-ghost@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Already Active Ghost",
            role=UserRole.USER,
            is_active=True,
            is_ghost=True,
            organization_id=client_org.id,
        )
        pending_ghost_1 = User(
            email="ghost_pending_1_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Pending Ghost 1",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=client_org.id,
        )
        pending_ghost_2 = User(
            email="ghost_pending_2_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Pending Ghost 2",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=client_org.id,
        )
        pending_ghost_3 = User(
            email="ghost_pending_3_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Pending Ghost 3",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=client_org.id,
        )
        sa_home_org = Organization(name="SA Home Org S01d")
        db_session.add(sa_home_org)
        db_session.flush()
        sa_user = User(
            email="sa-user-replace@platform.pl",
            hashed_password=hash_password("password123"),
            full_name="SA With User Role",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=sa_home_org.id,
        )
        db_session.add_all(
            [
                org_admin,
                org_member,
                org_member_2,
                inactive_real,
                active_ghost,
                pending_ghost_1,
                pending_ghost_2,
                pending_ghost_3,
                sa_user,
            ]
        )
        db_session.flush()

        team = Team(
            name="Leadership Team",
            organization_id=client_org.id,
            manager_id=org_admin.id,
            members=[
                org_admin,
                org_member,
                org_member_2,
                inactive_real,
                active_ghost,
                pending_ghost_1,
                pending_ghost_2,
                pending_ghost_3,
            ],
        )
        db_session.add(team)
        db_session.commit()

        _assign_talent(db_session, org_admin, talent_admin, rank=1)
        _assign_talent(db_session, org_member, talent_member, rank=1)
        _assign_talent(db_session, inactive_real, talent_inactive, rank=1)
        _assign_talent(db_session, active_ghost, talent_active_ghost, rank=1)
        _assign_talent(db_session, pending_ghost_1, talent_pending_ghost_1, rank=1)
        _assign_talent(db_session, pending_ghost_2, talent_pending_ghost_2, rank=1)
        _assign_talent(db_session, pending_ghost_3, talent_pending_ghost_3, rank=1)

        admin_headers = _auth_headers(org_admin)
        sa_headers = _auth_headers(sa_user)

        # 1. Coach, Org ADMIN, and Superadmin all get 400 when target is not a pending ghost
        for caller_headers, non_ghost_target in [
            (coach_headers, org_admin),
            (coach_headers, org_member_2),
            (coach_headers, inactive_real),
            (coach_headers, active_ghost),
            (admin_headers, org_member_2),
            (admin_headers, inactive_real),
            (admin_headers, active_ghost),
            (sa_headers, org_admin),
            (sa_headers, org_member_2),
            (sa_headers, inactive_real),
            (sa_headers, active_ghost),
        ]:
            res_u = client.post(
                f"/api/users/{non_ghost_target.id}/replace",
                headers=caller_headers,
                json={"existing_user_id": org_member.id},
            )
            assert res_u.status_code == 400, f"{non_ghost_target.email}: {res_u.status_code} {res_u.text}"
            assert res_u.json()["detail"] == "Only pending ghost accounts can be replaced"

            res_t = client.post(
                f"/api/teams/{team.id}/replace-member",
                headers=caller_headers,
                json={"ghost_user_id": non_ghost_target.id, "existing_user_id": org_member.id},
            )
            assert res_t.status_code == 400, f"{non_ghost_target.email}: {res_t.status_code} {res_t.text}"
            assert res_t.json()["detail"] == "Only pending ghost accounts can be replaced"

        # 2. PATCH email conflict on a real user omits existing_user for both COACH and ADMIN
        for caller_headers, target_user in [(coach_headers, org_admin), (admin_headers, inactive_real)]:
            patch_real = client.patch(
                f"/api/users/{target_user.id}",
                headers=caller_headers,
                json={"email": org_member.email},
            )
            assert patch_real.status_code == 409, patch_real.text
            assert patch_real.json()["detail"]["code"] == "EMAIL_CONFLICT"
            assert "existing_user" not in patch_real.json()["detail"]

        # 3. Verify victim accounts, team leadership, memberships, and talents are untouched
        db_session.expire_all()
        refreshed_admin = db_session.query(User).filter(User.id == org_admin.id).first()
        refreshed_inactive = db_session.query(User).filter(User.id == inactive_real.id).first()
        refreshed_active_ghost = db_session.query(User).filter(User.id == active_ghost.id).first()
        refreshed_team = db_session.query(Team).filter(Team.id == team.id).first()
        assert refreshed_admin is not None and refreshed_admin.is_active is True
        assert refreshed_inactive is not None and refreshed_inactive.is_ghost is False
        assert refreshed_active_ghost is not None and refreshed_active_ghost.is_active is True
        assert refreshed_team.manager_id == org_admin.id
        assert org_admin in refreshed_team.members
        assert inactive_real in refreshed_team.members
        assert active_ghost in refreshed_team.members
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == org_admin.id).all()] == [
            talent_admin.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == inactive_real.id).all()] == [
            talent_inactive.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == active_ghost.id).all()] == [
            talent_active_ghost.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == org_member.id).all()] == [
            talent_member.id
        ]

        # 4. Regular USER cannot replace even a pending ghost -> 403
        assert (
            client.post(
                f"/api/users/{pending_ghost_1.id}/replace",
                headers=_auth_headers(org_member),
                json={"existing_user_id": org_admin.id},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/teams/{team.id}/replace-member",
                headers=_auth_headers(org_member),
                json={"ghost_user_id": pending_ghost_1.id, "existing_user_id": org_admin.id},
            ).status_code
            == 403
        )

        # 5. Positive controls: COACH, ADMIN, and Superadmin (even with role=USER) CAN replace pending ghosts -> 200
        patch_ghost = client.patch(
            f"/api/users/{pending_ghost_1.id}",
            headers=coach_headers,
            json={"email": org_member.email},
        )
        assert patch_ghost.status_code == 409
        assert patch_ghost.json()["detail"]["existing_user"]["id"] == org_member.id

        ok_coach = client.post(
            f"/api/users/{pending_ghost_1.id}/replace",
            headers=coach_headers,
            json={"existing_user_id": org_member.id},
        )
        assert ok_coach.status_code == 200, ok_coach.text

        ok_admin = client.post(
            f"/api/teams/{team.id}/replace-member",
            headers=admin_headers,
            json={"ghost_user_id": pending_ghost_2.id, "existing_user_id": org_member.id},
        )
        assert ok_admin.status_code == 200, ok_admin.text

        ok_sa = client.post(
            f"/api/users/{pending_ghost_3.id}/replace",
            headers=sa_headers,
            json={"existing_user_id": org_member.id},
        )
        assert ok_sa.status_code == 200, ok_sa.text

    def test_foreign_ghost_rejected_in_replace_user_and_replace_member(self, client, db_session):
        talent_foreign = _seed_talent(db_session, "analytical")

        # Victim org with pending ghost
        foreign_org = Organization(name="Foreign Ghost Org")
        db_session.add(foreign_org)
        db_session.flush()
        foreign_ghost = User(
            email="foreign_ghost_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Foreign Pending Ghost",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=foreign_org.id,
        )
        foreign_real = User(
            email="foreign_real_s01d@foreign.pl",
            hashed_password=hash_password("password123"),
            full_name="Foreign Real User",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=foreign_org.id,
        )
        db_session.add_all([foreign_ghost, foreign_real])
        db_session.commit()
        _assign_talent(db_session, foreign_ghost, talent_foreign, rank=1)

        # Attacker ADMIN and COACH in their own orgs
        admin_headers, admin_me = _register_admin(client, "att-admin-fg@example.com", "Attacker Admin FG")
        coach_headers, coach_me = _register_coach(client, "att-coach-fg@example.com", "Attacker Coach FG")

        for label, headers, me in [("admin", admin_headers, admin_me), ("coach", coach_headers, coach_me)]:
            org_id = me["organization_id"]
            own_target = User(
                email=f"own-target-{label}@example.com",
                hashed_password=hash_password("password123"),
                full_name=f"Own Target {label}",
                role=UserRole.USER,
                is_active=True,
                is_ghost=False,
                organization_id=org_id,
            )
            db_session.add(own_target)
            db_session.flush()
            # Attach foreign users to attacker's team so replace-member reaches check_org_access(ghost_user.organization_id)
            team = Team(
                name=f"Attacker Team {label}",
                organization_id=org_id,
                members=[own_target, foreign_ghost, foreign_real],
            )
            db_session.add(team)
            db_session.commit()

            for foreign_target in (foreign_ghost, foreign_real):
                assert (
                    client.post(
                        f"/api/users/{foreign_target.id}/replace",
                        headers=headers,
                        json={"existing_user_id": own_target.id},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        f"/api/teams/{team.id}/replace-member",
                        headers=headers,
                        json={"ghost_user_id": foreign_target.id, "existing_user_id": own_target.id},
                    ).status_code
                    == 403
                )

        db_session.expire_all()
        still_there = db_session.query(User).filter(User.id == foreign_ghost.id).first()
        assert still_there is not None and still_there.is_ghost is True
        fg_talents = db_session.query(UserTalent).filter(UserTalent.user_id == foreign_ghost.id).all()
        assert [ut.talent_id for ut in fg_talents] == [talent_foreign.id]

    def test_superadmin_with_user_role_can_edit_foreign_profile_and_toggle_is_active(
        self, client, db_session
    ):
        org_sa = Organization(name="SA User Org")
        org_target = Organization(name="Target User Org")
        db_session.add_all([org_sa, org_target])
        db_session.flush()

        sa_user = User(
            email="sa-pure-user@example.com",
            hashed_password=hash_password("password123"),
            full_name="SA Pure User",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=org_sa.id,
        )
        same_org_peer = User(
            email="peer-user@example.com",
            hashed_password=hash_password("password123"),
            full_name="Peer User",
            role=UserRole.USER,
            is_superadmin=False,
            is_active=True,
            organization_id=org_target.id,
        )
        target = User(
            email="target-user-s01d@example.com",
            hashed_password=hash_password("password123"),
            full_name="Original Target Name",
            role=UserRole.USER,
            is_superadmin=False,
            is_active=True,
            organization_id=org_target.id,
        )
        db_session.add_all([sa_user, same_org_peer, target])
        db_session.flush()
        db_session.add(Team(name="Shared Peer Team", organization_id=org_target.id, members=[same_org_peer, target]))
        db_session.commit()

        # Non-superadmin USER cannot edit peer's profile or toggle is_active -> 403
        assert (
            client.patch(
                f"/api/users/{target.id}",
                headers=_auth_headers(same_org_peer),
                json={"full_name": "Hijacked Name"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/users/{target.id}",
                headers=_auth_headers(same_org_peer),
                json={"is_active": False},
            ).status_code
            == 403
        )

        # Superadmin with role=USER CAN edit another user's profile and toggle is_active -> 200
        res_edit = client.patch(
            f"/api/users/{target.id}",
            headers=_auth_headers(sa_user),
            json={"full_name": "Edited By SA User", "is_active": False},
        )
        assert res_edit.status_code == 200, res_edit.text
        assert res_edit.json()["full_name"] == "Edited By SA User"
        assert res_edit.json()["is_active"] is False

        res_reactivate = client.patch(
            f"/api/users/{target.id}",
            headers=_auth_headers(sa_user),
            json={"is_active": True},
        )
        assert res_reactivate.status_code == 200, res_reactivate.text
        assert res_reactivate.json()["is_active"] is True

    def test_generate_manual_blocks_foreign_manager_and_allows_superadmin_with_user_role(
        self, client, db_session
    ):
        org_a = Organization(name="Manager Org A")
        org_b = Organization(name="Victim Org B")
        db_session.add_all([org_a, org_b])
        db_session.flush()

        foreign_manager = User(
            email="foreign-mgr-s01d@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="Foreign Manager",
            role=UserRole.MANAGER,
            is_superadmin=False,
            is_active=True,
            organization_id=org_a.id,
        )
        sa_user = User(
            email="sa-gm-user@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="SA GM User",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=org_a.id,
        )
        victim = User(
            email="victim-gm-s01d@org-b.pl",
            hashed_password=hash_password("password123"),
            full_name="Victim In Org B",
            role=UserRole.USER,
            is_superadmin=False,
            is_active=True,
            organization_id=org_b.id,
        )
        db_session.add_all([foreign_manager, sa_user, victim])
        db_session.commit()

        talent = _seed_talent(db_session, "command")
        _assign_talent(db_session, victim, talent, rank=1)

        # Foreign MANAGER -> 403
        res_mgr = client.post(
            f"/api/users/{victim.id}/generate-manual",
            headers=_auth_headers(foreign_manager),
        )
        assert res_mgr.status_code == 403, res_mgr.text

        # Superadmin (even with role=USER) -> 200
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = MagicMock(
            choices=[
                MagicMock(
                    message=MagicMock(
                        content=json.dumps(
                            {
                                "superpowers": "SA S",
                                "motivators": "SA M",
                                "blockers": "SA B",
                                "feedback_style": "SA F",
                            }
                        )
                    )
                )
            ]
        )
        with (
            patch("services.assistant_service.get_openrouter_client", return_value=mock_client),
            patch("services.assistant_service.retrieve_instruction", return_value=(None, "freeform")),
        ):
            res_sa = client.post(
                f"/api/users/{victim.id}/generate-manual",
                headers=_auth_headers(sa_user),
            )
            assert res_sa.status_code == 200, res_sa.text
            assert res_sa.json()["superpowers"] == "SA S"
