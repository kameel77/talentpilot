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
    """S0.1d (KAM-515): Smart Replace non-ghost restriction for COACH (ADMIN exception) + IDOR test coverage."""

    def test_coach_cannot_replace_non_ghost_or_active_user_via_users_or_teams_endpoints(
        self, client, db_session
    ):
        talent_admin = _seed_talent(db_session, "strategic")
        talent_member = _seed_talent(db_session, "achiever")
        talent_inactive = _seed_talent(db_session, "consistency")
        talent_active_ghost = _seed_talent(db_session, "focus")
        talent_pending_ghost = _seed_talent(db_session, "learner")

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
        pending_ghost = User(
            email="ghost_pending_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Pending Ghost",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=client_org.id,
        )
        org_member_no_talents = User(
            email="real-member-empty@client-s01d.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Member No Talents",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=client_org.id,
        )
        db_session.add_all([org_admin, org_member, org_member_no_talents, inactive_real, active_ghost, pending_ghost])
        db_session.flush()

        team = Team(
            name="Leadership Team",
            organization_id=client_org.id,
            manager_id=org_admin.id,
            members=[org_admin, org_member, inactive_real, active_ghost, pending_ghost],
        )
        db_session.add(team)
        db_session.commit()

        _assign_talent(db_session, org_admin, talent_admin, rank=1)
        _assign_talent(db_session, org_member, talent_member, rank=1)
        _assign_talent(db_session, inactive_real, talent_inactive, rank=1)
        _assign_talent(db_session, active_ghost, talent_active_ghost, rank=1)
        _assign_talent(db_session, pending_ghost, talent_pending_ghost, rank=1)

        # 1. Coach trying to replace non-ghost or active user -> 403 on both endpoints
        for non_ghost_target in (org_admin, inactive_real, active_ghost):
            res_u = client.post(
                f"/api/users/{non_ghost_target.id}/replace",
                headers=coach_headers,
                json={"existing_user_id": org_member.id},
            )
            assert res_u.status_code == 403, f"{non_ghost_target.email}: {res_u.status_code} {res_u.text}"
            assert res_u.json()["detail"] == "Only organization admins can replace or deactivate non-ghost accounts"

            res_t = client.post(
                f"/api/teams/{team.id}/replace-member",
                headers=coach_headers,
                json={"ghost_user_id": non_ghost_target.id, "existing_user_id": org_member.id},
            )
            assert res_t.status_code == 403, f"{non_ghost_target.email}: {res_t.status_code} {res_t.text}"
            assert res_t.json()["detail"] == "Only organization admins can replace or deactivate non-ghost accounts"

        # 2. PATCH email conflict by coach on real user or active ghost omits existing_user
        for target_user in (org_admin, inactive_real, active_ghost):
            patch_real = client.patch(
                f"/api/users/{target_user.id}",
                headers=coach_headers,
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

        # 4. Positive control: Coach CAN still Smart Replace a pending ghost (is_ghost=True, is_active=False)
        # into a member without existing talents -> deleted (whereas overwriting org_member's talents returns 409).
        patch_ghost = client.patch(
            f"/api/users/{pending_ghost.id}",
            headers=coach_headers,
            json={"email": org_member.email},
        )
        assert patch_ghost.status_code == 409
        assert patch_ghost.json()["detail"]["existing_user"]["id"] == org_member.id

        blocked_overwrite = client.post(
            f"/api/users/{pending_ghost.id}/replace",
            headers=coach_headers,
            json={"existing_user_id": org_member.id},
        )
        assert blocked_overwrite.status_code == 409, blocked_overwrite.text
        assert blocked_overwrite.json()["detail"]["code"] == "EXISTING_USER_HAS_TALENTS"

        ok_ghost = client.post(
            f"/api/users/{pending_ghost.id}/replace",
            headers=coach_headers,
            json={"existing_user_id": org_member_no_talents.id},
        )
        assert ok_ghost.status_code == 200, ok_ghost.text
        db_session.expire_all()
        assert db_session.query(User).filter(User.id == pending_ghost.id).first() is None

    def test_admin_exception_merges_duplicate_real_accounts_in_own_org_and_superadmin_user_role_works(
        self, client, db_session
    ):
        talent_dup1 = _seed_talent(db_session, "ideation")
        talent_dup2 = _seed_talent(db_session, "empathy")
        talent_sa_ghost = _seed_talent(db_session, "relator")
        talent_sa_real = _seed_talent(db_session, "deliberative")

        admin_headers, admin_me = _register_admin(client, "admin-merge@own-org.pl", "Own Org Admin")
        org_id = admin_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_id}/upgrade",
                headers=admin_headers,
                json={"name": "Admin Merge Co"},
            ).status_code
            == 200
        )

        dup1 = User(
            email="dup1@own-org.pl",
            hashed_password=hash_password("password123"),
            full_name="Duplicate One",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        dup2 = User(
            email="dup2@own-org.pl",
            hashed_password=hash_password("password123"),
            full_name="Duplicate Two",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        dup_sa_real = User(
            email="dup-sa-real@own-org.pl",
            hashed_password=hash_password("password123"),
            full_name="Duplicate SA Real",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        canonical = User(
            email="canonical@own-org.pl",
            hashed_password=hash_password("password123"),
            full_name="Canonical User",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        ghost_for_sa = User(
            email="ghost_sa_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Ghost For SA",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org_id,
        )
        ghost_for_sa_2 = User(
            email="ghost_sa2_s01d@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Ghost For SA 2",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org_id,
        )
        db_session.add_all([dup1, dup2, dup_sa_real, canonical, ghost_for_sa, ghost_for_sa_2])
        db_session.flush()

        team1 = Team(name="Team One", organization_id=org_id, manager_id=dup1.id, members=[dup1])
        team2 = Team(name="Team Two", organization_id=org_id, members=[dup2, dup_sa_real, ghost_for_sa])
        db_session.add_all([team1, team2])
        db_session.commit()

        _assign_talent(db_session, dup1, talent_dup1, rank=1)
        _assign_talent(db_session, dup2, talent_dup2, rank=1)
        _assign_talent(db_session, ghost_for_sa, talent_sa_ghost, rank=1)
        _assign_talent(db_session, dup_sa_real, talent_sa_real, rank=1)

        # Foreign ADMIN cannot abuse the ADMIN exception across organizations -> 403
        foreign_admin_headers, _ = _register_admin(client, "foreign-admin-s01d@other.pl", "Foreign Admin")
        assert (
            client.post(
                f"/api/users/{dup1.id}/replace",
                headers=foreign_admin_headers,
                json={"existing_user_id": canonical.id},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/teams/{team1.id}/replace-member",
                headers=foreign_admin_headers,
                json={"ghost_user_id": dup1.id, "existing_user_id": canonical.id},
            ).status_code
            == 403
        )

        # Same-org ADMIN gets existing_user on PATCH conflict even for real user
        patch_dup = client.patch(
            f"/api/users/{dup1.id}",
            headers=admin_headers,
            json={"email": canonical.email},
        )
        assert patch_dup.status_code == 409
        assert patch_dup.json()["detail"]["existing_user"]["id"] == canonical.id

        # Same-org ADMIN merges dup1 -> canonical via /api/users/{id}/replace -> 200, dup1 soft-archived (is_active=False)
        res1 = client.post(
            f"/api/users/{dup1.id}/replace",
            headers=admin_headers,
            json={"existing_user_id": canonical.id},
        )
        assert res1.status_code == 200, res1.text

        # Same-org ADMIN merges dup2 -> canonical via /api/teams/{id}/replace-member -> 200, dup2 soft-archived
        res2 = client.post(
            f"/api/teams/{team2.id}/replace-member",
            headers=admin_headers,
            json={"ghost_user_id": dup2.id, "existing_user_id": canonical.id},
        )
        assert res2.status_code == 200, res2.text

        db_session.expire_all()
        archived_1 = db_session.query(User).filter(User.id == dup1.id).first()
        archived_2 = db_session.query(User).filter(User.id == dup2.id).first()
        assert archived_1 is not None and archived_1.is_active is False
        assert archived_2 is not None and archived_2.is_active is False
        assert db_session.query(Team).filter(Team.id == team1.id).first().manager_id == canonical.id
        canonical_talents = db_session.query(UserTalent).filter(UserTalent.user_id == canonical.id).all()
        assert [ut.talent_id for ut in canonical_talents] == [talent_dup2.id]

        # Regular USER cannot replace -> 403
        assert (
            client.post(
                f"/api/users/{ghost_for_sa.id}/replace",
                headers=_auth_headers(canonical),
                json={"existing_user_id": dup1.id},
            ).status_code
            == 403
        )

        # Platform superadmin with role=USER CAN replace both pending ghosts (deleted) and real duplicates (archived) -> 200
        foreign_org = Organization(name="SA Home Org")
        db_session.add(foreign_org)
        db_session.flush()
        sa_user = User(
            email="sa-user-role@platform.pl",
            hashed_password=hash_password("password123"),
            full_name="SA With User Role",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=foreign_org.id,
        )
        db_session.add(sa_user)
        db_session.commit()
        db_session.refresh(sa_user)

        res_sa_team = client.post(
            f"/api/teams/{team2.id}/replace-member",
            headers=_auth_headers(sa_user),
            json={"ghost_user_id": ghost_for_sa.id, "existing_user_id": canonical.id},
        )
        assert res_sa_team.status_code == 200, res_sa_team.text

        res_sa_users = client.post(
            f"/api/users/{ghost_for_sa_2.id}/replace",
            headers=_auth_headers(sa_user),
            json={"existing_user_id": canonical.id},
        )
        assert res_sa_users.status_code == 200, res_sa_users.text

        res_sa_real = client.post(
            f"/api/teams/{team2.id}/replace-member",
            headers=_auth_headers(sa_user),
            json={"ghost_user_id": dup_sa_real.id, "existing_user_id": canonical.id},
        )
        assert res_sa_real.status_code == 200, res_sa_real.text

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost_for_sa.id).first() is None
        assert db_session.query(User).filter(User.id == ghost_for_sa_2.id).first() is None
        sa_archived = db_session.query(User).filter(User.id == dup_sa_real.id).first()
        assert sa_archived is not None and sa_archived.is_active is False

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


class TestKam519SmartReplaceScope:
    """KAM-519: Smart Replace enforces cross-org team scope, talent overwrite guard, and multi-team replace-member."""

    def test_admin_blocked_from_replacing_user_with_cross_org_team_via_replace_user(
        self, client, db_session
    ):
        talent_u = _seed_talent(db_session, "achiever")
        talent_v = _seed_talent(db_session, "strategic")

        admin_a_headers, admin_a_me = _register_admin(client, "admin-a-519u@org-a.pl", "Admin A")
        org_a_id = admin_a_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_a_id}/upgrade",
                headers=admin_a_headers,
                json={"name": "Org A"},
            ).status_code
            == 200
        )

        org_x = Organization(name="Foreign Org X")
        db_session.add(org_x)
        db_session.flush()

        user_u = User(
            email="u-519u@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User U",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        user_v = User(
            email="v-519u@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User V",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        db_session.add_all([user_u, user_v])
        db_session.flush()

        team_a = Team(name="Team A", organization_id=org_a_id, manager_id=user_u.id, members=[user_u])
        team_x = Team(name="Team X", organization_id=org_x.id, manager_id=user_u.id, members=[user_u])
        db_session.add_all([team_a, team_x])
        db_session.commit()

        _assign_talent(db_session, user_u, talent_u, rank=1)
        _assign_talent(db_session, user_v, talent_v, rank=1)

        res = client.post(
            f"/api/users/{user_u.id}/replace",
            headers=admin_a_headers,
            json={"existing_user_id": user_v.id},
        )
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == "Ghost belongs to teams outside your organizations"

        db_session.expire_all()
        refreshed_u = db_session.query(User).filter(User.id == user_u.id).first()
        refreshed_team_a = db_session.query(Team).filter(Team.id == team_a.id).first()
        refreshed_team_x = db_session.query(Team).filter(Team.id == team_x.id).first()
        assert refreshed_u.is_active is True
        assert refreshed_team_a.manager_id == user_u.id
        assert user_u in refreshed_team_a.members and user_v not in refreshed_team_a.members
        assert refreshed_team_x.manager_id == user_u.id
        assert user_u in refreshed_team_x.members and user_v not in refreshed_team_x.members
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == user_u.id).all()] == [
            talent_u.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == user_v.id).all()] == [
            talent_v.id
        ]

    def test_admin_blocked_from_replacing_user_with_cross_org_team_via_replace_member(
        self, client, db_session
    ):
        talent_u = _seed_talent(db_session, "learner")
        talent_v = _seed_talent(db_session, "focus")

        admin_a_headers, admin_a_me = _register_admin(client, "admin-a-519m@org-a.pl", "Admin A")
        org_a_id = admin_a_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_a_id}/upgrade",
                headers=admin_a_headers,
                json={"name": "Org A Member"},
            ).status_code
            == 200
        )

        org_x = Organization(name="Foreign Org X Member")
        db_session.add(org_x)
        db_session.flush()

        user_u = User(
            email="u-519m@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User U",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        user_v = User(
            email="v-519m@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User V",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        db_session.add_all([user_u, user_v])
        db_session.flush()

        team_a = Team(name="Team A Member", organization_id=org_a_id, manager_id=user_u.id, members=[user_u])
        team_x = Team(name="Team X Member", organization_id=org_x.id, manager_id=user_u.id, members=[user_u])
        db_session.add_all([team_a, team_x])
        db_session.commit()

        _assign_talent(db_session, user_u, talent_u, rank=1)
        _assign_talent(db_session, user_v, talent_v, rank=1)

        res = client.post(
            f"/api/teams/{team_a.id}/replace-member",
            headers=admin_a_headers,
            json={"ghost_user_id": user_u.id, "existing_user_id": user_v.id},
        )
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == "Ghost belongs to teams outside your organizations"

        db_session.expire_all()
        refreshed_u = db_session.query(User).filter(User.id == user_u.id).first()
        refreshed_team_a = db_session.query(Team).filter(Team.id == team_a.id).first()
        refreshed_team_x = db_session.query(Team).filter(Team.id == team_x.id).first()
        assert refreshed_u.is_active is True
        assert refreshed_team_a.manager_id == user_u.id
        assert user_u in refreshed_team_a.members and user_v not in refreshed_team_a.members
        assert refreshed_team_x.manager_id == user_u.id
        assert user_u in refreshed_team_x.members and user_v not in refreshed_team_x.members
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == user_u.id).all()] == [
            talent_u.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == user_v.id).all()] == [
            talent_v.id
        ]

    def test_coach_blocked_from_overwriting_existing_user_talents_409(self, client, db_session):
        talent_admin = _seed_talent(db_session, "command")
        talent_ghost = _seed_talent(db_session, "woo")

        coach_headers, _ = _register_coach(client, "coach-519-409@coach.pl", "Coach 519")
        org_res = client.post("/api/organizations", headers=coach_headers, json={"name": "Client Org X"})
        assert org_res.status_code == 201, org_res.text
        org_x_id = org_res.json()["id"]

        team_res = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": "Client Team X", "organization_id": org_x_id},
        )
        assert team_res.status_code == 201, team_res.text
        team_x_id = team_res.json()["id"]

        admin_x = User(
            email="admin-x-519@client.pl",
            hashed_password=hash_password("password123"),
            full_name="Admin X",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=org_x_id,
        )
        db_session.add(admin_x)
        db_session.commit()
        db_session.refresh(admin_x)
        _assign_talent(db_session, admin_x, talent_admin, rank=1)

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={
                "full_name": "Ghost Overwrite",
                "team_id": team_x_id,
                "talents": [{"talent_id": talent_ghost.id, "rank": 1}],
            },
        )
        assert ghost_res.status_code == 201, ghost_res.text
        ghost_id = ghost_res.json()["user_id"]

        res_u = client.post(
            f"/api/users/{ghost_id}/replace",
            headers=coach_headers,
            json={"existing_user_id": admin_x.id},
        )
        assert res_u.status_code == 409, res_u.text
        assert res_u.json()["detail"]["code"] == "EXISTING_USER_HAS_TALENTS"

        res_t = client.post(
            f"/api/teams/{team_x_id}/replace-member",
            headers=coach_headers,
            json={"ghost_user_id": ghost_id, "existing_user_id": admin_x.id},
        )
        assert res_t.status_code == 409, res_t.text
        assert res_t.json()["detail"]["code"] == "EXISTING_USER_HAS_TALENTS"

        db_session.expire_all()
        ghost_row = db_session.query(User).filter(User.id == ghost_id).first()
        assert ghost_row is not None and ghost_row.is_ghost is True
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == admin_x.id).all()] == [
            talent_admin.id
        ]
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == ghost_id).all()] == [
            talent_ghost.id
        ]

    def test_coach_replaces_existing_user_without_talents_200(self, client, db_session):
        talent_ghost = _seed_talent(db_session, "empathy")

        coach_headers, _ = _register_coach(client, "coach-519-200@coach.pl", "Coach 519 OK")
        org_res = client.post("/api/organizations", headers=coach_headers, json={"name": "Client Org OK"})
        assert org_res.status_code == 201, org_res.text
        org_x_id = org_res.json()["id"]

        team_res = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": "Client Team OK", "organization_id": org_x_id},
        )
        assert team_res.status_code == 201, team_res.text
        team_x_id = team_res.json()["id"]

        existing_no_talents = User(
            email="no-talents-519@client.pl",
            hashed_password=hash_password("password123"),
            full_name="Existing No Talents",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=org_x_id,
        )
        db_session.add(existing_no_talents)
        db_session.commit()
        db_session.refresh(existing_no_talents)

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={
                "full_name": "Ghost With Talents",
                "team_id": team_x_id,
                "talents": [{"talent_id": talent_ghost.id, "rank": 1}],
            },
        )
        assert ghost_res.status_code == 201, ghost_res.text
        ghost_id = ghost_res.json()["user_id"]

        res = client.post(
            f"/api/users/{ghost_id}/replace",
            headers=coach_headers,
            json={"existing_user_id": existing_no_talents.id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost_id).first() is None
        assert [
            ut.talent_id
            for ut in db_session.query(UserTalent).filter(UserTalent.user_id == existing_no_talents.id).all()
        ] == [talent_ghost.id]

    def test_same_org_admin_can_overwrite_duplicate_talents_200(self, client, db_session):
        talent_existing = _seed_talent(db_session, "relator")
        talent_dup = _seed_talent(db_session, "ideation")

        admin_headers, admin_me = _register_admin(client, "admin-519-dup@own.pl", "Admin Own")
        org_id = admin_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_id}/upgrade",
                headers=admin_headers,
                json={"name": "Own Org Dup"},
            ).status_code
            == 200
        )

        dup = User(
            email="dup-519@own.pl",
            hashed_password=hash_password("password123"),
            full_name="Dup Real",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        canonical = User(
            email="canonical-519@own.pl",
            hashed_password=hash_password("password123"),
            full_name="Canonical Real",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        db_session.add_all([dup, canonical])
        db_session.flush()
        db_session.add(Team(name="Dup Team", organization_id=org_id, members=[dup]))
        db_session.commit()

        _assign_talent(db_session, canonical, talent_existing, rank=1)
        _assign_talent(db_session, dup, talent_dup, rank=1)

        res = client.post(
            f"/api/users/{dup.id}/replace",
            headers=admin_headers,
            json={"existing_user_id": canonical.id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == canonical.id).all()] == [
            talent_dup.id
        ]

    def test_admin_replace_member_transfers_all_teams_and_managers(self, client, db_session):
        admin_headers, admin_me = _register_admin(client, "admin-519-multi@own.pl", "Admin Multi")
        org_id = admin_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_id}/upgrade",
                headers=admin_headers,
                json={"name": "Multi Team Org"},
            ).status_code
            == 200
        )

        user_u = User(
            email="u-multi-519@own.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Multi U",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        user_v = User(
            email="v-multi-519@own.pl",
            hashed_password=hash_password("password123"),
            full_name="Real Multi V",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_id,
        )
        db_session.add_all([user_u, user_v])
        db_session.flush()

        team1 = Team(name="Multi Team 1", organization_id=org_id, manager_id=user_u.id, members=[user_u])
        team2 = Team(name="Multi Team 2", organization_id=org_id, manager_id=user_u.id, members=[user_u])
        db_session.add_all([team1, team2])
        db_session.commit()

        res = client.post(
            f"/api/teams/{team1.id}/replace-member",
            headers=admin_headers,
            json={"ghost_user_id": user_u.id, "existing_user_id": user_v.id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        refreshed_u = db_session.query(User).filter(User.id == user_u.id).first()
        refreshed_team1 = db_session.query(Team).filter(Team.id == team1.id).first()
        refreshed_team2 = db_session.query(Team).filter(Team.id == team2.id).first()
        assert refreshed_u.is_active is False
        assert user_v in refreshed_team1.members and user_u not in refreshed_team1.members
        assert user_v in refreshed_team2.members and user_u not in refreshed_team2.members
        assert refreshed_team1.manager_id == user_v.id
        assert refreshed_team2.manager_id == user_v.id

    def test_superadmin_can_replace_ghost_with_teams_in_foreign_orgs_200(self, client, db_session):
        talent_ghost = _seed_talent(db_session, "futuristic")
        talent_existing = _seed_talent(db_session, "context")

        org_sa = Organization(name="SA Home 519")
        org_a = Organization(name="Foreign Org A 519")
        org_b = Organization(name="Foreign Org B 519")
        db_session.add_all([org_sa, org_a, org_b])
        db_session.flush()

        sa_user = User(
            email="sa-519@platform.pl",
            hashed_password=hash_password("password123"),
            full_name="Superadmin 519",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=org_sa.id,
        )
        ghost = User(
            email="ghost-519-sa@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Ghost Multi Org",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org_a.id,
        )
        existing = User(
            email="existing-519-sa@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="Existing Foreign",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a.id,
        )
        db_session.add_all([sa_user, ghost, existing])
        db_session.flush()

        team_a = Team(name="Foreign Team A", organization_id=org_a.id, manager_id=ghost.id, members=[ghost])
        team_b = Team(name="Foreign Team B", organization_id=org_b.id, manager_id=ghost.id, members=[ghost])
        db_session.add_all([team_a, team_b])
        db_session.commit()

        _assign_talent(db_session, ghost, talent_ghost, rank=1)
        _assign_talent(db_session, existing, talent_existing, rank=1)

        res = client.post(
            f"/api/users/{ghost.id}/replace",
            headers=_auth_headers(sa_user),
            json={"existing_user_id": existing.id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost.id).first() is None
        refreshed_a = db_session.query(Team).filter(Team.id == team_a.id).first()
        refreshed_b = db_session.query(Team).filter(Team.id == team_b.id).first()
        assert existing in refreshed_a.members and refreshed_a.manager_id == existing.id
        assert existing in refreshed_b.members and refreshed_b.manager_id == existing.id
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == existing.id).all()] == [
            talent_ghost.id
        ]

    def test_admin_blocked_when_ghost_only_manages_foreign_org_team_403(self, client, db_session):
        admin_a_headers, admin_a_me = _register_admin(client, "admin-a-mgronly@org-a.pl", "Admin A MgrOnly")
        org_a_id = admin_a_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_a_id}/upgrade",
                headers=admin_a_headers,
                json={"name": "Org A MgrOnly"},
            ).status_code
            == 200
        )

        org_x = Organization(name="Foreign Org X MgrOnly")
        db_session.add(org_x)
        db_session.flush()

        user_u = User(
            email="u-mgronly@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User U MgrOnly",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        user_v = User(
            email="v-mgronly@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User V MgrOnly",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        db_session.add_all([user_u, user_v])
        db_session.flush()

        team_a = Team(name="Team A MgrOnly", organization_id=org_a_id, members=[user_u])
        team_x_managed_only = Team(
            name="Team X Managed Only",
            organization_id=org_x.id,
            manager_id=user_u.id,
            members=[],
        )
        db_session.add_all([team_a, team_x_managed_only])
        db_session.commit()

        res = client.post(
            f"/api/users/{user_u.id}/replace",
            headers=admin_a_headers,
            json={"existing_user_id": user_v.id},
        )
        assert res.status_code == 403, res.text
        assert res.json()["detail"] == "Ghost belongs to teams outside your organizations"

        db_session.expire_all()
        refreshed_u = db_session.query(User).filter(User.id == user_u.id).first()
        refreshed_team_a = db_session.query(Team).filter(Team.id == team_a.id).first()
        refreshed_team_x = db_session.query(Team).filter(Team.id == team_x_managed_only.id).first()
        assert refreshed_u.is_active is True
        assert user_u in refreshed_team_a.members and user_v not in refreshed_team_a.members
        assert refreshed_team_x.manager_id == user_u.id

    def test_replace_transfers_manager_id_for_managed_only_team_200(self, client, db_session):
        admin_a_headers, admin_a_me = _register_admin(client, "admin-a-mgrok@org-a.pl", "Admin A MgrOK")
        org_a_id = admin_a_me["organization_id"]
        assert (
            client.post(
                f"/api/organizations/{org_a_id}/upgrade",
                headers=admin_a_headers,
                json={"name": "Org A MgrOK"},
            ).status_code
            == 200
        )

        ghost = User(
            email="ghost-mgrok@placeholder.talentpilot.local",
            hashed_password=hash_password("unused"),
            full_name="Ghost MgrOK",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org_a_id,
        )
        user_v = User(
            email="v-mgrok@org-a.pl",
            hashed_password=hash_password("password123"),
            full_name="User V MgrOK",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_a_id,
        )
        db_session.add_all([ghost, user_v])
        db_session.flush()

        team_member = Team(name="Member Team", organization_id=org_a_id, members=[ghost])
        team_managed_only = Team(
            name="Managed Only Team",
            organization_id=org_a_id,
            manager_id=ghost.id,
            members=[],
        )
        db_session.add_all([team_member, team_managed_only])
        db_session.commit()

        res = client.post(
            f"/api/users/{ghost.id}/replace",
            headers=admin_a_headers,
            json={"existing_user_id": user_v.id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost.id).first() is None
        refreshed_member_team = db_session.query(Team).filter(Team.id == team_member.id).first()
        refreshed_managed = db_session.query(Team).filter(Team.id == team_managed_only.id).first()
        assert user_v in refreshed_member_team.members
        assert refreshed_managed.manager_id == user_v.id
        assert user_v not in refreshed_managed.members

    def test_coach_replaces_talentless_ghost_into_existing_user_with_talents_200(self, client, db_session):
        talent_existing = _seed_talent(db_session, "harmony")

        coach_headers, _ = _register_coach(client, "coach-519-notalent@coach.pl", "Coach NoTalent Ghost")
        org_res = client.post("/api/organizations", headers=coach_headers, json={"name": "Client Org NoTalent"})
        assert org_res.status_code == 201, org_res.text
        org_x_id = org_res.json()["id"]

        team_res = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": "Client Team NoTalent", "organization_id": org_x_id},
        )
        assert team_res.status_code == 201, team_res.text
        team_x_id = team_res.json()["id"]

        existing_with_talents = User(
            email="existing-talents-519@client.pl",
            hashed_password=hash_password("password123"),
            full_name="Existing With Talents",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=org_x_id,
        )
        db_session.add(existing_with_talents)
        db_session.commit()
        db_session.refresh(existing_with_talents)
        _assign_talent(db_session, existing_with_talents, talent_existing, rank=1)

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={
                "full_name": "Ghost Without Talents",
                "team_id": team_x_id,
            },
        )
        assert ghost_res.status_code == 201, ghost_res.text
        ghost_id = ghost_res.json()["user_id"]

        res = client.post(
            f"/api/users/{ghost_id}/replace",
            headers=coach_headers,
            json={"existing_user_id": existing_with_talents.id},
        )
        assert res.status_code == 200, res.text
        assert res.json()["talents_transferred"] == 0

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost_id).first() is None
        assert [
            ut.talent_id
            for ut in db_session.query(UserTalent).filter(UserTalent.user_id == existing_with_talents.id).all()
        ] == [talent_existing.id]
        refreshed_team = db_session.query(Team).filter(Team.id == team_x_id).first()
        assert existing_with_talents in refreshed_team.members


class TestKam525SmartReplaceForeignExistingUser:
    """KAM-525: COACH cannot Smart Replace into an existing_user whose home org is outside accessible_org_ids."""

    @staticmethod
    def _setup_foreign_teammate_scenario(client, db_session, suffix: str):
        talent_ghost = _seed_talent(db_session, "strategic")

        coach_headers, _ = _register_coach(client, f"coach-525-{suffix}@coach.pl", f"Coach 525 {suffix}")
        org_res = client.post("/api/organizations", headers=coach_headers, json={"name": f"Client Org X {suffix}"})
        assert org_res.status_code == 201, org_res.text
        org_x_id = org_res.json()["id"]

        team_res = client.post(
            "/api/teams",
            headers=coach_headers,
            json={"name": f"Client Team X {suffix}", "organization_id": org_x_id},
        )
        assert team_res.status_code == 201, team_res.text
        team_x_id = team_res.json()["id"]

        org_y = Organization(name=f"Foreign Org Y {suffix}")
        db_session.add(org_y)
        db_session.flush()

        existing_user = User(
            email=f"foreign-525-{suffix}@org-y.pl",
            hashed_password=hash_password("password123"),
            full_name=f"Foreign Existing {suffix}",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org_y.id,
            superpowers=None,
            job_title=None,
        )
        db_session.add(existing_user)
        db_session.flush()

        team_x = db_session.query(Team).filter(Team.id == team_x_id).first()
        team_x.members.append(existing_user)
        db_session.commit()
        db_session.refresh(existing_user)

        ghost_res = client.post(
            "/api/invitations/ghost",
            headers=coach_headers,
            json={
                "full_name": f"Ghost 525 {suffix}",
                "team_id": team_x_id,
                "talents": [{"talent_id": talent_ghost.id, "rank": 1}],
            },
        )
        assert ghost_res.status_code == 201, ghost_res.text
        ghost_id = ghost_res.json()["user_id"]

        ghost_row = db_session.query(User).filter(User.id == ghost_id).first()
        ghost_row.superpowers = "Ghost Superpowers"
        ghost_row.job_title = "Ghost Role"
        db_session.commit()

        return coach_headers, org_x_id, team_x_id, org_y.id, existing_user.id, ghost_id, talent_ghost.id

    def test_coach_blocked_from_replacing_into_foreign_org_user_without_talents_403(self, client, db_session):
        coach_headers, _, team_x_id, _, existing_id, ghost_id, talent_ghost_id = self._setup_foreign_teammate_scenario(
            client, db_session, "403"
        )

        def _assert_unchanged():
            db_session.expire_all()
            ghost_row = db_session.query(User).filter(User.id == ghost_id).first()
            existing_row = db_session.query(User).filter(User.id == existing_id).first()
            team_row = db_session.query(Team).filter(Team.id == team_x_id).first()

            assert ghost_row is not None and ghost_row.is_ghost is True
            assert [
                ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == ghost_id).all()
            ] == [talent_ghost_id]
            assert db_session.query(UserTalent).filter(UserTalent.user_id == existing_id).all() == []
            assert existing_row.superpowers is None
            assert existing_row.job_title is None
            assert {m.id for m in team_row.members} == {ghost_id, existing_id}

        res_u = client.post(
            f"/api/users/{ghost_id}/replace",
            headers=coach_headers,
            json={"existing_user_id": existing_id},
        )
        assert res_u.status_code == 403, res_u.text
        _assert_unchanged()

        res_t = client.post(
            f"/api/teams/{team_x_id}/replace-member",
            headers=coach_headers,
            json={"ghost_user_id": ghost_id, "existing_user_id": existing_id},
        )
        assert res_t.status_code == 403, res_t.text
        _assert_unchanged()

    def test_superadmin_replaces_into_foreign_org_user_without_talents_200(self, client, db_session):
        _, _, team_x_id, _, existing_id, ghost_id, talent_ghost_id = self._setup_foreign_teammate_scenario(
            client, db_session, "sa"
        )

        org_sa = Organization(name="SA Home 525")
        db_session.add(org_sa)
        db_session.flush()
        sa_user = User(
            email="sa-525@platform.pl",
            hashed_password=hash_password("password123"),
            full_name="Superadmin 525",
            role=UserRole.USER,
            is_superadmin=True,
            is_active=True,
            organization_id=org_sa.id,
        )
        db_session.add(sa_user)
        db_session.commit()

        res = client.post(
            f"/api/users/{ghost_id}/replace",
            headers=_auth_headers(sa_user),
            json={"existing_user_id": existing_id},
        )
        assert res.status_code == 200, res.text

        db_session.expire_all()
        assert db_session.query(User).filter(User.id == ghost_id).first() is None
        existing_row = db_session.query(User).filter(User.id == existing_id).first()
        team_row = db_session.query(Team).filter(Team.id == team_x_id).first()
        assert [
            ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == existing_id).all()
        ] == [talent_ghost_id]
        assert existing_row.superpowers == "Ghost Superpowers"
        assert existing_row.job_title == "Ghost Role"
        assert {m.id for m in team_row.members} == {existing_id}

    def test_coach_email_conflict_with_foreign_org_teammate_omits_existing_user_409(self, client, db_session):
        coach_headers, _, _, _, existing_id, ghost_id, _ = self._setup_foreign_teammate_scenario(
            client, db_session, "409"
        )
        existing_email = db_session.query(User).filter(User.id == existing_id).first().email

        res = client.patch(
            f"/api/users/{ghost_id}",
            headers=coach_headers,
            json={"email": existing_email},
        )
        assert res.status_code == 409, res.text
        detail = res.json()["detail"]
        assert detail["code"] == "EMAIL_CONFLICT"
        assert "existing_user" not in detail

