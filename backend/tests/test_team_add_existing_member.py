"""Tests for KAM-516: adding an active org member to a team without invite_token."""
from unittest.mock import patch

from auth import create_access_token, hash_password
from models import (
    GallupDomain,
    Organization,
    OrganizationAccess,
    PlanTier,
    SubscriptionStatus,
    Talent,
    Team,
    TeamInvitation,
    User,
    UserRole,
    UserTalent,
)


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token(data={"sub": str(user.id), "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _seed_org_with_teams(db_session, name: str = "Org A"):
    org = Organization(name=name, is_workspace=False)
    db_session.add(org)
    db_session.flush()
    team_1 = Team(name=f"{name} Team 1", organization_id=org.id)
    team_2 = Team(name=f"{name} Team 2", organization_id=org.id)
    db_session.add_all([team_1, team_2])
    db_session.commit()
    db_session.refresh(org)
    db_session.refresh(team_1)
    db_session.refresh(team_2)
    return org, team_1, team_2


def _seed_user(
    db_session,
    *,
    email: str,
    organization_id: int,
    role: UserRole = UserRole.USER,
    is_active: bool = True,
    is_ghost: bool = False,
    is_superadmin: bool = False,
    full_name: str = "Test Person",
) -> User:
    user = User(
        email=email,
        hashed_password=hash_password("secret-password-123"),
        full_name=full_name,
        role=role,
        is_active=is_active,
        is_ghost=is_ghost,
        is_superadmin=is_superadmin,
        organization_id=organization_id,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


class TestAddExistingTeamMember:
    """Authorization, validation, idempotency, and immutability for POST /api/teams/{team_id}/members."""

    def test_admin_and_manager_add_active_colleague_idempotent_and_preserves_talents_and_password(
        self, client, db_session
    ):
        org, team_1, team_2 = _seed_org_with_teams(db_session, "Alpha")
        admin = _seed_user(db_session, email="admin@alpha.pl", organization_id=org.id, role=UserRole.ADMIN)
        manager = _seed_user(db_session, email="mgr@alpha.pl", organization_id=org.id, role=UserRole.MANAGER)
        colleague = _seed_user(
            db_session,
            email="colleague@alpha.pl",
            organization_id=org.id,
            role=UserRole.USER,
            full_name="Jan Kolega",
        )
        team_1.members.append(colleague)

        talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
        db_session.add(talent)
        db_session.flush()
        db_session.add(UserTalent(user_id=colleague.id, talent_id=talent.id, rank=1))
        db_session.commit()

        original_hash = colleague.hashed_password

        with patch("services.email_service.email_service.send_email") as mock_send_email:
            # Admin adds colleague to team_2 -> 200
            res = client.post(
                f"/api/teams/{team_2.id}/members",
                headers=_auth_headers(admin),
                json={"user_id": colleague.id},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["already_member"] is False
            assert body["user"] == {
                "id": colleague.id,
                "full_name": "Jan Kolega",
                "email": "colleague@alpha.pl",
            }
            assert "invite_token" not in body

            # Idempotent repeat by manager -> 200 without changes
            res_repeat = client.post(
                f"/api/teams/{team_2.id}/members",
                headers=_auth_headers(manager),
                json={"user_id": colleague.id},
            )
            assert res_repeat.status_code == 200, res_repeat.text
            assert res_repeat.json()["already_member"] is True

            # Manager actually adds another active colleague to team_2 (not just idempotent repeat) -> 200
            colleague_2 = _seed_user(
                db_session,
                email="colleague2@alpha.pl",
                organization_id=org.id,
                role=UserRole.USER,
                full_name="Anna Kolega",
            )
            res_mgr_add = client.post(
                f"/api/teams/{team_2.id}/members",
                headers=_auth_headers(manager),
                json={"user_id": colleague_2.id},
            )
            assert res_mgr_add.status_code == 200, res_mgr_add.text
            assert res_mgr_add.json()["already_member"] is False
            assert res_mgr_add.json()["user"]["id"] == colleague_2.id
            mock_send_email.assert_not_called()

        db_session.expire_all()
        refreshed_user = db_session.query(User).filter(User.id == colleague.id).first()
        refreshed_team_2 = db_session.query(Team).filter(Team.id == team_2.id).first()
        assert refreshed_user.hashed_password == original_hash
        assert refreshed_user.is_active is True
        assert refreshed_user.is_ghost is False
        assert len([m for m in refreshed_team_2.members if m.id == colleague.id]) == 1
        assert [ut.talent_id for ut in db_session.query(UserTalent).filter(UserTalent.user_id == colleague.id).all()] == [
            talent.id
        ]
        assert db_session.query(TeamInvitation).filter(TeamInvitation.user_id == colleague.id).count() == 0

    def test_coach_with_org_access_succeeds_and_without_access_gets_403(self, client, db_session):
        coach_ws, _, _ = _seed_org_with_teams(db_session, "CoachWS")
        client_org, team_1, _ = _seed_org_with_teams(db_session, "ClientOrg")
        coach = _seed_user(db_session, email="coach@ws.pl", organization_id=coach_ws.id, role=UserRole.COACH)
        colleague = _seed_user(db_session, email="member@client.pl", organization_id=client_org.id, role=UserRole.USER)

        # Without OrganizationAccess -> 403
        res_denied = client.post(
            f"/api/teams/{team_1.id}/members",
            headers=_auth_headers(coach),
            json={"user_id": colleague.id},
        )
        assert res_denied.status_code == 403, res_denied.text

        # Grant OrganizationAccess -> 200
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))
        db_session.commit()

        res_ok = client.post(
            f"/api/teams/{team_1.id}/members",
            headers=_auth_headers(coach),
            json={"user_id": colleague.id},
        )
        assert res_ok.status_code == 200, res_ok.text
        assert res_ok.json()["already_member"] is False

    def test_user_role_without_team_management_privileges_gets_403(self, client, db_session):
        org, team_1, _ = _seed_org_with_teams(db_session, "RoleTest")
        regular_user = _seed_user(db_session, email="user@roletest.pl", organization_id=org.id, role=UserRole.USER)
        colleague = _seed_user(db_session, email="colleague@roletest.pl", organization_id=org.id, role=UserRole.USER)
        team_1.members.append(regular_user)
        team_1.manager_id = regular_user.id
        db_session.commit()

        res = client.post(
            f"/api/teams/{team_1.id}/members",
            headers=_auth_headers(regular_user),
            json={"user_id": colleague.id},
        )
        assert res.status_code == 403, res.text

    def test_foreign_org_user_gets_403_even_for_coach_with_both_orgs_and_superadmin(self, client, db_session):
        org_a, team_a, _ = _seed_org_with_teams(db_session, "OrgA")
        org_b, _, _ = _seed_org_with_teams(db_session, "OrgB")
        coach_ws, _, _ = _seed_org_with_teams(db_session, "CoachWS2")

        admin_a = _seed_user(db_session, email="admin@orga.pl", organization_id=org_a.id, role=UserRole.ADMIN)
        coach = _seed_user(db_session, email="coach2@ws.pl", organization_id=coach_ws.id, role=UserRole.COACH)
        superadmin = _seed_user(
            db_session,
            email="sa@orga.pl",
            organization_id=org_a.id,
            role=UserRole.ADMIN,
            is_superadmin=True,
        )
        user_b = _seed_user(db_session, email="victim@orgb.pl", organization_id=org_b.id, role=UserRole.USER)

        db_session.add_all(
            [
                OrganizationAccess(user_id=coach.id, organization_id=org_a.id),
                OrganizationAccess(user_id=coach.id, organization_id=org_b.id),
            ]
        )
        db_session.commit()

        for actor in (admin_a, coach, superadmin):
            res = client.post(
                f"/api/teams/{team_a.id}/members",
                headers=_auth_headers(actor),
                json={"user_id": user_b.id},
            )
            assert res.status_code == 403, f"{actor.email}: {res.status_code} {res.text}"

    def test_inactive_and_pending_ghost_users_return_400(self, client, db_session):
        org, team_1, _ = _seed_org_with_teams(db_session, "StatusOrg")
        admin = _seed_user(db_session, email="admin@status.pl", organization_id=org.id, role=UserRole.ADMIN)
        inactive_user = _seed_user(
            db_session,
            email="inactive@status.pl",
            organization_id=org.id,
            role=UserRole.USER,
            is_active=False,
            is_ghost=False,
        )
        pending_ghost = _seed_user(
            db_session,
            email="ghost@status.pl",
            organization_id=org.id,
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
        )

        for target in (inactive_user, pending_ghost):
            res = client.post(
                f"/api/teams/{team_1.id}/members",
                headers=_auth_headers(admin),
                json={"user_id": target.id},
            )
            assert res.status_code == 400, res.text

    def test_superadmin_can_add_member_across_any_org_200(self, client, db_session):
        sa_org, _, _ = _seed_org_with_teams(db_session, "SAOrg")
        target_org, target_team, _ = _seed_org_with_teams(db_session, "TargetOrg")
        superadmin = _seed_user(
            db_session,
            email="sa@platform.pl",
            organization_id=sa_org.id,
            role=UserRole.USER,  # non-admin base role, superadmin flag must grant access
            is_superadmin=True,
        )
        colleague = _seed_user(
            db_session,
            email="active@target.pl",
            organization_id=target_org.id,
            role=UserRole.USER,
        )

        res = client.post(
            f"/api/teams/{target_team.id}/members",
            headers=_auth_headers(superadmin),
            json={"user_id": colleague.id},
        )
        assert res.status_code == 200, res.text
        assert res.json()["user"]["id"] == colleague.id

    def test_ghost_invite_409_exposes_existing_user_only_for_active_same_org(self, client, db_session):
        org_a, team_a, _ = _seed_org_with_teams(db_session, "InviteOrgA")
        org_b, _, _ = _seed_org_with_teams(db_session, "InviteOrgB")
        admin_a = _seed_user(db_session, email="admin@inva.pl", organization_id=org_a.id, role=UserRole.ADMIN)
        active_a = _seed_user(
            db_session,
            email="active@inva.pl",
            organization_id=org_a.id,
            role=UserRole.USER,
            full_name="Active A",
        )
        inactive_a = _seed_user(
            db_session,
            email="inactive@inva.pl",
            organization_id=org_a.id,
            role=UserRole.USER,
            is_active=False,
            is_ghost=False,
            full_name="Inactive A",
        )
        foreign_b = _seed_user(
            db_session,
            email="secret@invb.pl",
            organization_id=org_b.id,
            role=UserRole.USER,
            full_name="Secret Foreign User",
        )

        # 1. Active same-org -> 409 with ACTIVE_USER_EXISTS & existing_user
        res_active = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(admin_a),
            json={"email": active_a.email, "full_name": "Active A", "team_id": team_a.id},
        )
        assert res_active.status_code == 409, res_active.text
        detail_active = res_active.json()["detail"]
        assert detail_active["code"] == "ACTIVE_USER_EXISTS"
        assert detail_active["existing_user"] == {
            "id": active_a.id,
            "full_name": "Active A",
            "email": "active@inva.pl",
        }

        # 2. Inactive same-org -> 409 WITHOUT existing_user
        res_inactive = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(admin_a),
            json={"email": inactive_a.email, "full_name": "Inactive A", "team_id": team_a.id},
        )
        assert res_inactive.status_code == 409, res_inactive.text
        detail_inactive = res_inactive.json()["detail"]
        assert detail_inactive["code"] == "USER_EXISTS_NOT_ADDABLE"
        assert "cannot be added directly" in detail_inactive["message"].lower()
        assert "existing_user" not in detail_inactive

        # 2b. Active ghost (is_ghost=True, is_active=True) same-org -> 409 USER_EXISTS_NOT_ADDABLE without existing_user,
        # and direct /teams/{id}/members returns 400
        active_ghost = _seed_user(
            db_session,
            email="active-ghost@inva.pl",
            organization_id=org_a.id,
            role=UserRole.USER,
            is_active=True,
            is_ghost=True,
            full_name="Active Ghost A",
        )
        res_active_ghost = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(admin_a),
            json={"email": active_ghost.email, "full_name": "Active Ghost A", "team_id": team_a.id},
        )
        assert res_active_ghost.status_code == 409, res_active_ghost.text
        detail_ag = res_active_ghost.json()["detail"]
        assert detail_ag["code"] == "USER_EXISTS_NOT_ADDABLE"
        assert "cannot be added directly" in detail_ag["message"].lower()
        assert "inactive" not in detail_ag["message"].lower()
        assert "existing_user" not in detail_ag
        assert (
            client.post(
                f"/api/teams/{team_a.id}/members",
                headers=_auth_headers(admin_a),
                json={"user_id": active_ghost.id},
            ).status_code
            == 400
        )

        # 3. Foreign org -> 403 without leaking foreign user PII
        res_foreign = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(admin_a),
            json={"email": foreign_b.email, "full_name": "Someone", "team_id": team_a.id},
        )
        assert res_foreign.status_code == 403, res_foreign.text
        assert "Secret Foreign User" not in res_foreign.text
        assert str(foreign_b.id) not in res_foreign.text

    def test_workspace_team_and_missing_resources_return_expected_400_and_404(self, client, db_session):
        org, team_1, _ = _seed_org_with_teams(db_session, "EdgeOrg")
        ws_org = Organization(name="Private WS", is_workspace=True)
        db_session.add(ws_org)
        db_session.flush()
        ws_team = Team(name="WS Team", organization_id=ws_org.id)
        db_session.add(ws_team)
        db_session.commit()
        db_session.refresh(ws_team)

        admin = _seed_user(db_session, email="admin@edge.pl", organization_id=org.id, role=UserRole.ADMIN)
        ws_admin = _seed_user(db_session, email="wsadmin@edge.pl", organization_id=ws_org.id, role=UserRole.ADMIN)
        ws_coach = _seed_user(db_session, email="wscoach@edge.pl", organization_id=ws_org.id, role=UserRole.COACH)
        colleague = _seed_user(db_session, email="colleague@edge.pl", organization_id=org.id, role=UserRole.USER)

        assert (
            client.post(
                "/api/teams/999999/members",
                headers=_auth_headers(admin),
                json={"user_id": colleague.id},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/teams/{team_1.id}/members",
                headers=_auth_headers(admin),
                json={"user_id": 999999},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/teams/{ws_team.id}/members",
                headers=_auth_headers(ws_admin),
                json={"user_id": ws_admin.id},
            ).status_code
            == 400
        )
        assert (
            client.post(
                f"/api/teams/{ws_team.id}/members",
                headers=_auth_headers(ws_coach),
                json={"user_id": ws_admin.id},
            ).status_code
            == 400
        )

    def test_ghost_invite_dual_access_coach_cannot_leak_foreign_user_409(self, client, db_session):
        coach_ws, _, _ = _seed_org_with_teams(db_session, "DualCoachWS")
        org_a, team_a, _ = _seed_org_with_teams(db_session, "DualOrgA")
        org_b, _, _ = _seed_org_with_teams(db_session, "DualOrgB")
        coach = _seed_user(db_session, email="dualcoach@ws.pl", organization_id=coach_ws.id, role=UserRole.COACH)
        user_b = _seed_user(
            db_session,
            email="userb@dualb.pl",
            organization_id=org_b.id,
            role=UserRole.USER,
            full_name="Foreign Dual User",
        )
        db_session.add_all(
            [
                OrganizationAccess(user_id=coach.id, organization_id=org_a.id),
                OrganizationAccess(user_id=coach.id, organization_id=org_b.id),
            ]
        )
        db_session.commit()

        res = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(coach),
            json={"email": user_b.email, "full_name": "Attempt", "team_id": team_a.id},
        )
        assert res.status_code == 403, res.text
        assert "Foreign Dual User" not in res.text
        assert str(user_b.id) not in res.text

    def test_coach_at_profiles_limit_gets_409_and_can_add_existing_member_while_new_profile_returns_402(
        self, client, db_session
    ):
        """KAM-537: exhausted profiles limit must still allow 409 ACTIVE_USER_EXISTS + POST /teams/{id}/members,
        while creating a new ghost profile remains blocked with 402 plan_limit_exceeded."""
        coach_ws = Organization(
            name="LimitedCoachWS",
            is_workspace=True,
            plan=PlanTier.FREE,
            subscription_status=SubscriptionStatus.FREE,
            trial_ends_at=None,
        )
        db_session.add(coach_ws)
        db_session.flush()
        client_org, team_1, team_2 = _seed_org_with_teams(db_session, "LimitedClientOrg")
        coach = _seed_user(
            db_session,
            email="coach-limit@ws.pl",
            organization_id=coach_ws.id,
            role=UserRole.COACH,
        )
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))

        # Seed 3 profiles under coach's billing scope (Free profiles limit = 3).
        existing_active = _seed_user(
            db_session,
            email="existing@limit.pl",
            organization_id=client_org.id,
            role=UserRole.USER,
            full_name="Existing Active",
        )
        team_1.members.append(existing_active)
        _seed_user(
            db_session,
            email="other1@limit.pl",
            organization_id=client_org.id,
            role=UserRole.USER,
            full_name="Other One",
        )
        _seed_user(
            db_session,
            email="other2@limit.pl",
            organization_id=client_org.id,
            role=UserRole.USER,
            full_name="Other Two",
        )
        db_session.commit()

        # 1. Existing active member email -> 409 ACTIVE_USER_EXISTS (NOT 402)
        res_409 = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(coach),
            json={"email": existing_active.email, "full_name": "Existing Active", "team_id": team_2.id},
        )
        assert res_409.status_code == 409, res_409.text
        detail = res_409.json()["detail"]
        assert detail["code"] == "ACTIVE_USER_EXISTS"
        assert detail["existing_user"]["id"] == existing_active.id

        # 2. Direct team addition succeeds despite exhausted profiles limit
        res_add = client.post(
            f"/api/teams/{team_2.id}/members",
            headers=_auth_headers(coach),
            json={"user_id": existing_active.id},
        )
        assert res_add.status_code == 200, res_add.text
        assert res_add.json()["already_member"] is False
        assert res_add.json()["user"]["id"] == existing_active.id

        # 3. Creating a genuinely new profile at the limit is still blocked with 402
        res_402 = client.post(
            "/api/invitations/ghost",
            headers=_auth_headers(coach),
            json={"email": "brand-new@limit.pl", "full_name": "Brand New", "team_id": team_2.id},
        )
        assert res_402.status_code == 402, res_402.text
        assert res_402.json()["detail"]["code"] == "plan_limit_exceeded"
        assert res_402.json()["detail"]["resource"] == "profiles"
