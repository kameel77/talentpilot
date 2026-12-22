"""Golden-fixture TS<->Python parity tests & RBAC tests for team_graph_service (KAM-508)."""
import json
from pathlib import Path

import pytest

from auth import create_access_token, hash_password
from models import (
    GallupDomain,
    Organization,
    OrganizationAccess,
    Talent,
    Team,
    User,
    UserRole,
    UserTalent,
)
from services.team_graph_service import (
    _geometric_mean,
    check_domain_specialist,
    classify_profile_completeness,
    complementary_pairs,
    dominant_domain,
    find_spof,
    find_team_weaknesses,
    js_round,
    js_round_decimals,
    talent_buckets,
    talent_score,
    team_domain_scores,
    team_resilience,
    team_talent_ranks,
    unique_contributions,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_PATH = REPO_ROOT / "tests" / "fixtures" / "team_graph_golden.json"
GOLDEN = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))

TALENT_CODES = GOLDEN["talent_codes"]
TALENT_DOMAIN_MAP = GOLDEN["talent_domain_map"]
TALENTS_BY_DOMAIN = GOLDEN["talents_by_domain"]


def _camel_dominant(res: dict) -> dict:
    return {
        "dominantDomain": res["dominant_domain"],
        "top5Counts": res["top5_counts"],
        "top5RanksByDomain": res["top5_ranks_by_domain"],
    }


def _camel_specialist(res: dict) -> dict:
    return {
        "isSpecialist": res["is_specialist"],
        "specialistDomain": res["specialist_domain"],
        "count": res["count"],
    }


def _camel_talent_ranks(items: list[dict]) -> list[dict]:
    return [
        {
            "talent": r["talent"],
            "geometricMean": r["geometric_mean"],
            "teamRank": r["team_rank"],
            "avgRank": r["avg_rank"],
            "buckets": r["buckets"],
        }
        for r in items
    ]


def _camel_domain_scores(items: list[dict]) -> list[dict]:
    return [
        {
            "domain": d["domain"],
            "score": d["score"],
            "maxPossible": d["max_possible"],
            "percentage": d["percentage"],
        }
        for d in items
    ]


def _camel_weaknesses(items: list[dict]) -> list[dict]:
    return [
        {
            "talentCode": w["talent_code"],
            "bottomCount": w["bottom_count"],
            "totalMembers": w["total_members"],
            "percentage": w["percentage"],
        }
        for w in items
    ]


def _camel_spof(items: list[dict]) -> list[dict]:
    return [
        {
            "talentCode": s["talent_code"],
            "memberIndex": s["member_index"],
            "memberRank": s["member_rank"],
        }
        for s in items
    ]


def _camel_unique(items: list[dict]) -> list[dict]:
    return [
        {
            "memberIndex": u["member_index"],
            "talents": [
                {"talentCode": t["talent_code"], "rank": t["rank"]}
                for t in u["talents"]
            ],
        }
        for u in items
    ]


def _camel_pairs(items: list[dict]) -> list[dict]:
    return [
        {
            "memberA": p["member_a"],
            "memberB": p["member_b"],
            "aCoversB": [
                {
                    "talentCode": c["talent_code"],
                    "coveringRank": c["covering_rank"],
                    "coveredRank": c["covered_rank"],
                }
                for c in p["a_covers_b"]
            ],
            "bCoversA": [
                {
                    "talentCode": c["talent_code"],
                    "coveringRank": c["covering_rank"],
                    "coveredRank": c["covered_rank"],
                }
                for c in p["b_covers_a"]
            ],
            "strength": p["strength"],
        }
        for p in items
    ]


def _camel_resilience(res: dict) -> dict:
    return {
        "percentage": res["percentage"],
        "coveredCount": res["covered_count"],
        "totalCount": res["total_count"],
    }


class TestGoldenFixturesParity:
    @pytest.mark.parametrize("case", GOLDEN["talent_score_cases"], ids=lambda c: f"rank_{c['rank']}")
    def test_talent_score(self, case):
        assert talent_score(case["rank"]) == pytest.approx(case["expected"])

    @pytest.mark.parametrize("case", GOLDEN["talent_buckets_cases"], ids=lambda c: f"len_{len(c['ranks'])}")
    def test_talent_buckets(self, case):
        assert talent_buckets(case["ranks"]) == case["expected"]

    @pytest.mark.parametrize("case", GOLDEN["dominant_domain_cases"], ids=lambda c: c["name"])
    def test_dominant_domain(self, case):
        assert _camel_dominant(dominant_domain(case["person_talents"])) == case["expected"]

    @pytest.mark.parametrize("case", GOLDEN["domain_specialist_cases"], ids=lambda c: c["name"])
    def test_domain_specialist(self, case):
        actual = check_domain_specialist(case["member_rank_map"], TALENT_CODES, TALENT_DOMAIN_MAP)
        assert _camel_specialist(actual) == case["expected"]

    @pytest.mark.parametrize("case", GOLDEN["team_cases"], ids=lambda c: c["name"])
    def test_team_algorithms_exact_parity(self, case):
        maps = case["members_rank_maps"]
        threshold = case.get("weakness_threshold", 0.3)
        expected = case["expected"]

        assert _camel_talent_ranks(team_talent_ranks(maps, TALENT_CODES)) == expected["team_talent_ranks"]
        assert _camel_domain_scores(team_domain_scores(maps, TALENTS_BY_DOMAIN)) == expected["team_domain_scores"]
        assert _camel_weaknesses(find_team_weaknesses(maps, TALENT_CODES, threshold)) == expected["find_team_weaknesses"]
        assert _camel_spof(find_spof(maps, TALENT_CODES)) == expected["find_spof"]
        assert _camel_unique(unique_contributions(maps, TALENT_CODES)) == expected["unique_contributions"]
        assert _camel_pairs(complementary_pairs(maps, TALENT_CODES)) == expected["complementary_pairs"]
        assert _camel_resilience(team_resilience(maps, TALENT_CODES)) == expected["team_resilience"]


class TestEdgeCasesAndFullProfileDenominator:
    def test_js_half_up_rounding_differs_from_bankers_rounding(self):
        # 12.5 -> 13 and 1.125 -> 1.13 in JS Math.round (Python round() gives 12 and 1.12)
        assert js_round(12.5) == 13
        assert js_round(37.5) == 38
        assert js_round_decimals(1.125, 2) == 1.13
        assert js_round_decimals(1.005, 2) == 1.0  # IEEE-754 100.49999999999999 matches JS Math.round

    def test_only_full_profiles_prevents_top5_dilution_in_weaknesses(self):
        full_profile = {code: idx + 1 for idx, code in enumerate(TALENT_CODES)}
        top5_only = {"achiever": 1, "focus": 2, "analytical": 3, "strategic": 4, "learner": 5}
        # 1 full-34 + 4 top-5-only members: bottom talent (rank 34) is 20% of total (below 30%),
        # but 100% of full-34 members!
        maps = [full_profile, top5_only, top5_only, top5_only, top5_only]

        raw_weaknesses = find_team_weaknesses(maps, TALENT_CODES, threshold=0.3, only_full_profiles=False)
        assert raw_weaknesses == []

        full_only_weaknesses = find_team_weaknesses(maps, TALENT_CODES, threshold=0.3, only_full_profiles=True)
        assert len(full_only_weaknesses) == 5
        assert all(w["total_members"] == 1 and w["percentage"] == 100 for w in full_only_weaknesses)

    def test_only_full_profiles_returns_empty_when_no_full_profiles_exist(self):
        top5_only = {"achiever": 1, "focus": 2, "analytical": 3, "strategic": 4, "learner": 5}
        assert find_team_weaknesses([top5_only], TALENT_CODES, only_full_profiles=True) == []

    def test_classify_profile_completeness_all_variants(self):
        assert classify_profile_completeness({}) == "empty"
        assert classify_profile_completeness({"achiever": 1, "focus": 5}) == "top_5"
        assert classify_profile_completeness({c: i + 1 for i, c in enumerate(TALENT_CODES[:10])}) == "partial"
        assert classify_profile_completeness({c: i + 1 for i, c in enumerate(TALENT_CODES)}) == "full_34"

    def test_boundary_15_16_gm_ties_and_non_default_weakness_threshold(self):
        cases_by_name = {c["name"]: c for c in GOLDEN["team_cases"]}

        for case_name in ("team_gm_tie_boundary_15_16_resilience", "team_gm_tie_boundary_15_16_ulp_flip"):
            ranks = team_talent_ranks(cases_by_name[case_name]["members_rank_maps"], TALENT_CODES)
            assert len(ranks) >= 16
            assert ranks[14]["team_rank"] == 15 and ranks[14]["talent"] == "command"
            assert ranks[15]["team_rank"] == 16 and ranks[15]["talent"] == "strategic"
            assert ranks[14]["geometric_mean"] == ranks[15]["geometric_mean"]

        th_case = cases_by_name["team_weakness_threshold_05"]
        w_05 = find_team_weaknesses(th_case["members_rank_maps"], TALENT_CODES, threshold=0.5)
        w_03 = find_team_weaknesses(th_case["members_rank_maps"], TALENT_CODES, threshold=0.3)
        assert len(w_05) == 5
        assert len(w_03) == 10
        assert len(w_05) < len(w_03)

    def test_float_integer_ranks_match_integer_tie_breaking(self):
        ranks = team_talent_ranks([{"learner": 3.0}, {"maximizer": 9.0, "learner": 27.0}], TALENT_CODES)
        assert [r["talent"] for r in ranks] == ["maximizer", "learner"]

        # Exact GM difference < 1e-9: old float path treats this as a tie and picks lower idx
        # ("achiever"), whereas exact integer prod comparison picks smaller exact GM ("maximizer").
        smaller_gm_ranks = [11.0, 13.0, 13.0, 14.0, 14.0, 19.0, 19.0, 21.0, 22.0, 24.0, 28.0, 28.0, 30.0, 34.0]
        larger_gm_ranks = [10.0, 11.0, 12.0, 12.0, 16.0, 17.0, 21.0, 23.0, 25.0, 27.0, 27.0, 31.0, 31.0, 32.0]
        assert abs(_geometric_mean(smaller_gm_ranks) - _geometric_mean(larger_gm_ranks)) < 1e-9
        assert TALENT_CODES.index("achiever") < TALENT_CODES.index("maximizer")

        float_maps = [{"achiever": a, "maximizer": m} for a, m in zip(larger_gm_ranks, smaller_gm_ranks)]
        int_maps = [{"achiever": int(a), "maximizer": int(m)} for a, m in zip(larger_gm_ranks, smaller_gm_ranks)]
        assert [r["talent"] for r in team_talent_ranks(int_maps, TALENT_CODES)] == ["maximizer", "achiever"]
        assert [r["talent"] for r in team_talent_ranks(float_maps, TALENT_CODES)] == ["maximizer", "achiever"]

    def test_is_int_rank_semantics(self):
        from services.team_graph_service import _is_int_rank

        assert _is_int_rank(3) is True
        assert _is_int_rank(3.0) is True
        assert _is_int_rank(3.5) is False
        assert _is_int_rank(True) is False
        assert _is_int_rank(False) is False
        assert _is_int_rank(float("nan")) is False
        assert _is_int_rank(float("inf")) is False


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {"Authorization": f"Bearer {token}"}


def _seed_all_talents(db_session) -> list[Talent]:
    talents = []
    for code in TALENT_CODES:
        domain = GallupDomain(TALENT_DOMAIN_MAP[code])
        t = Talent(code=code, domain=domain)
        db_session.add(t)
        talents.append(t)
    db_session.commit()
    for t in talents:
        db_session.refresh(t)
    return talents


def _assign_full34(db_session, user: User, talents: list[Talent], *, reverse: bool = False):
    ordered = list(reversed(talents)) if reverse else talents
    for idx, t in enumerate(ordered):
        db_session.add(UserTalent(user_id=user.id, talent_id=t.id, rank=idx + 1))


def _assign_top5(db_session, user: User, talents: list[Talent]):
    for idx, t in enumerate(talents[:5]):
        db_session.add(UserTalent(user_id=user.id, talent_id=t.id, rank=idx + 1))


class TestTeamIntelligenceEndpointRBAC:
    def test_intelligence_rbac_and_payload(self, client, db_session):
        talents = _seed_all_talents(db_session)

        org_a = Organization(name="Org A")
        org_b = Organization(name="Org B")
        db_session.add_all([org_a, org_b])
        db_session.flush()

        member_in = User(
            email="in@orga.test",
            hashed_password=hash_password("password123"),
            full_name="Member In",
            role=UserRole.USER,
            organization_id=org_a.id,
        )
        member_top5 = User(
            email="top5@orga.test",
            hashed_password=hash_password("password123"),
            full_name="Member Top5",
            role=UserRole.USER,
            organization_id=org_a.id,
        )
        user_outside_team = User(
            email="outsider@orga.test",
            hashed_password=hash_password("password123"),
            full_name="Outsider Same Org",
            role=UserRole.USER,
            organization_id=org_a.id,
        )
        foreign_admin = User(
            email="admin@orgb.test",
            hashed_password=hash_password("password123"),
            full_name="Foreign Admin",
            role=UserRole.ADMIN,
            organization_id=org_b.id,
        )
        coach_guest = User(
            email="coach@orgb.test",
            hashed_password=hash_password("password123"),
            full_name="Guest Coach",
            role=UserRole.COACH,
            organization_id=org_b.id,
        )
        db_session.add_all([member_in, member_top5, user_outside_team, foreign_admin, coach_guest])
        db_session.flush()

        _assign_full34(db_session, member_in, talents, reverse=False)
        _assign_top5(db_session, member_top5, list(reversed(talents)))
        db_session.add(OrganizationAccess(user_id=coach_guest.id, organization_id=org_a.id))

        team = Team(name="Core Team", organization_id=org_a.id)
        team.members.extend([member_in, member_top5])
        db_session.add(team)
        db_session.commit()
        db_session.refresh(team)

        # 1. Cross-tenant admin -> 403
        r_foreign = client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(foreign_admin))
        assert r_foreign.status_code == 403

        # 2. Same-org USER not in team -> 403
        r_outsider = client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(user_outside_team))
        assert r_outsider.status_code == 403

        # 3. Non-existent team -> 404
        r_missing = client.get("/api/teams/999999/intelligence", headers=_auth_headers(coach_guest))
        assert r_missing.status_code == 404

        # 4. Team member USER -> 200
        r_member = client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(member_in))
        assert r_member.status_code == 200

        # 5. Guest COACH with OrganizationAccess -> 200
        r_coach = client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(coach_guest))
        assert r_coach.status_code == 200
        payload = r_coach.json()

        assert payload["team_id"] == team.id
        assert payload["team_name"] == "Core Team"
        assert payload["member_count"] == 2
        assert payload["analyzed_member_count"] == 2
        assert payload["full_34_member_count"] == 1
        assert payload["top5_only_member_count"] == 1
        assert len(payload["domain_scores"]) == 4
        assert len(payload["weaknesses"]) == 5
        assert all(w["total_members"] == 1 and w["percentage"] == 100 for w in payload["weaknesses"])
        assert payload["resilience"]["total_count"] == 15
        assert len(payload["members"]) == 2
        assert {m["profile_type"] for m in payload["members"]} == {"full_34", "top_5"}
        assert all("email" not in m for m in payload["members"])

    def test_intelligence_rbac_manager_superadmin_and_unauthorized_coach(self, client, db_session):
        talents = _seed_all_talents(db_session)

        org_a = Organization(name="Org A")
        org_b = Organization(name="Org B")
        db_session.add_all([org_a, org_b])
        db_session.flush()

        manager_a = User(
            email="mgr@orga.test",
            hashed_password=hash_password("password123"),
            full_name="Manager A",
            role=UserRole.MANAGER,
            organization_id=org_a.id,
        )
        coach_no_access = User(
            email="coach-no@orgb.test",
            hashed_password=hash_password("password123"),
            full_name="Coach No Access",
            role=UserRole.COACH,
            organization_id=org_b.id,
        )
        superadmin = User(
            email="super@platform.test",
            hashed_password=hash_password("password123"),
            full_name="Platform Superadmin",
            role=UserRole.ADMIN,
            is_superadmin=True,
            organization_id=org_b.id,
        )
        member_a = User(
            email="member@orga.test",
            hashed_password=hash_password("password123"),
            full_name="Member A",
            role=UserRole.USER,
            organization_id=org_a.id,
        )
        db_session.add_all([manager_a, coach_no_access, superadmin, member_a])
        db_session.flush()
        _assign_full34(db_session, member_a, talents)

        team = Team(name="Alpha", organization_id=org_a.id)
        team.members.append(member_a)
        db_session.add(team)
        db_session.commit()
        db_session.refresh(team)

        # Unauthenticated -> 401/403
        assert client.get(f"/api/teams/{team.id}/intelligence").status_code in (401, 403)
        # COACH without OrganizationAccess -> 403
        assert client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(coach_no_access)).status_code == 403
        # MANAGER in same org (not in team.members) -> 200
        assert client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(manager_a)).status_code == 200
        # Superadmin from another org -> 200
        assert client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(superadmin)).status_code == 200

    def test_empty_ghost_members_excluded_from_calculations_and_dominant_domain_null(self, client, db_session):
        talents = _seed_all_talents(db_session)

        org = Organization(name="Ghost Org")
        db_session.add(org)
        db_session.flush()

        admin = User(
            email="admin@ghost.test",
            hashed_password=hash_password("password123"),
            full_name="Org Admin",
            role=UserRole.ADMIN,
            organization_id=org.id,
        )
        full_member = User(
            email="full@ghost.test",
            hashed_password=hash_password("password123"),
            full_name="Full Member",
            role=UserRole.USER,
            organization_id=org.id,
        )
        empty_ghost = User(
            email="ghost@placeholder.talentpilot.local",
            hashed_password=hash_password("password123"),
            full_name="Pending Ghost",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org.id,
        )
        db_session.add_all([admin, full_member, empty_ghost])
        db_session.flush()
        _assign_full34(db_session, full_member, talents)

        solo_team = Team(name="Solo", organization_id=org.id)
        solo_team.members.append(full_member)
        mixed_team = Team(name="Mixed With Ghost", organization_id=org.id)
        mixed_team.members.extend([full_member, empty_ghost])
        only_ghost_team = Team(name="Only Ghosts", organization_id=org.id)
        only_ghost_team.members.append(empty_ghost)
        db_session.add_all([solo_team, mixed_team, only_ghost_team])
        db_session.commit()

        solo_resp = client.get(f"/api/teams/{solo_team.id}/intelligence", headers=_auth_headers(admin))
        mixed_resp = client.get(f"/api/teams/{mixed_team.id}/intelligence", headers=_auth_headers(admin))
        empty_resp = client.get(f"/api/teams/{only_ghost_team.id}/intelligence", headers=_auth_headers(admin))

        assert solo_resp.status_code == 200
        assert mixed_resp.status_code == 200
        assert empty_resp.status_code == 200

        solo = solo_resp.json()
        mixed = mixed_resp.json()
        only_empty = empty_resp.json()

        # Empty ghost does NOT dilute domain_scores / max_possible / weaknesses / spof / resilience
        assert mixed["member_count"] == 2
        assert mixed["analyzed_member_count"] == 1
        assert mixed["domain_scores"] == solo["domain_scores"]
        assert mixed["talent_ranks"] == solo["talent_ranks"]
        assert mixed["weaknesses"] == solo["weaknesses"]
        assert mixed["spof"] == solo["spof"]
        assert mixed["resilience"] == solo["resilience"]

        ghost_summary = next(m for m in mixed["members"] if m["user_id"] == empty_ghost.id)
        assert ghost_summary["profile_type"] == "empty"
        assert ghost_summary["dominant_domain"] is None
        assert ghost_summary["unique_contributions"] == []
        assert ghost_summary["domain_specialist"] == {
            "is_specialist": False,
            "specialist_domain": None,
            "count": 0,
        }

        assert only_empty["member_count"] == 1
        assert only_empty["analyzed_member_count"] == 0
        assert only_empty["domain_scores"] == []
        assert only_empty["talent_ranks"] == []
        assert only_empty["weaknesses"] == []
        assert only_empty["spof"] == []
        assert only_empty["resilience"] == {"percentage": 0, "covered_count": 0, "total_count": 0}
        assert only_empty["members"][0]["dominant_domain"] is None

    def test_interleaved_empty_ghost_preserves_index_remapping(self, client, db_session):
        talents = _seed_all_talents(db_session)

        org = Organization(name="Interleaved Ghost Org")
        db_session.add(org)
        db_session.flush()

        admin = User(
            email="admin@interleaved.test",
            hashed_password=hash_password("password123"),
            full_name="Admin",
            role=UserRole.ADMIN,
            organization_id=org.id,
        )
        member_a = User(
            email="a@interleaved.test",
            hashed_password=hash_password("password123"),
            full_name="Member A",
            role=UserRole.USER,
            organization_id=org.id,
        )
        empty_ghost = User(
            email="ghost-mid@placeholder.talentpilot.local",
            hashed_password=hash_password("password123"),
            full_name="Middle Ghost",
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=org.id,
        )
        member_b = User(
            email="b@interleaved.test",
            hashed_password=hash_password("password123"),
            full_name="Member B",
            role=UserRole.USER,
            organization_id=org.id,
        )
        # Flush sequentially to guarantee member_a.id < empty_ghost.id < member_b.id
        db_session.add(admin)
        db_session.add(member_a)
        db_session.flush()
        db_session.add(empty_ghost)
        db_session.flush()
        db_session.add(member_b)
        db_session.flush()
        assert member_a.id < empty_ghost.id < member_b.id

        _assign_full34(db_session, member_a, talents, reverse=False)
        _assign_full34(db_session, member_b, talents, reverse=True)

        team = Team(name="Interleaved", organization_id=org.id)
        team.members.extend([member_a, empty_ghost, member_b])
        db_session.add(team)
        db_session.commit()

        resp = client.get(f"/api/teams/{team.id}/intelligence", headers=_auth_headers(admin))
        assert resp.status_code == 200
        payload = resp.json()

        assert payload["member_count"] == 3
        assert payload["analyzed_member_count"] == 2
        assert len(payload["spof"]) > 0
        assert {s["user_id"] for s in payload["spof"]} == {member_a.id, member_b.id}
        assert empty_ghost.id not in {s["user_id"] for s in payload["spof"]}

        assert len(payload["complementary_pairs"]) == 1
        pair = payload["complementary_pairs"][0]
        assert pair["member_a_id"] == member_a.id
        assert pair["member_b_id"] == member_b.id

        members_by_id = {m["user_id"]: m for m in payload["members"]}
        assert members_by_id[empty_ghost.id]["dominant_domain"] is None
        assert members_by_id[empty_ghost.id]["unique_contributions"] == []
        assert len(members_by_id[member_a.id]["unique_contributions"]) > 0
        assert len(members_by_id[member_b.id]["unique_contributions"]) > 0
