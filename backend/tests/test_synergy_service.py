"""Tests for the 1:1 synergy verdict (pure function + compare/tip endpoints).

Spec: docs/superpowers/specs/2026-12-23-synergy-verdict-design.md
"""
import json

import pytest

from models import User, UserRole
from services.domains import DOMAIN_ORDER
from services.synergy_service import evaluate_synergy
from tests.test_context_assembler import _assign_talents, _auth_headers, _seed_34_talents
from tests.test_security_ai_isolation import _patch_sqlite_ai_pipeline

LETTERS = {
    "E": "executing",
    "I": "influencing",
    "R": "relationship_building",
    "S": "strategic_thinking",
}

INSUFFICIENT = {"verdict": "insufficient_data", "common_ground": None, "gain": None, "domains": []}


def _profile(spec: str) -> list[dict]:
    """Build a talent list from e.g. "R0-2 E0-4 I7", listed from rank 1."""
    codes = []
    for part in spec.split():
        letter, span = part[0], part[1:]
        first, _, last = span.partition("-")
        codes += [f"{letter}{i}" for i in range(int(first), int(last or first) + 1)]
    return [
        {"code": code, "domain": LETTERS[code[0]], "rank": rank}
        for rank, code in enumerate(codes, start=1)
    ]


CASES = {
    "synergy": (
        "R0-2 E0-4 S0-2 R3-4 I0-1", "R0-2 I0-4 S0-2 R3-4 E0-1", 100, 99, "synergy",
    ),
    "identical": (
        "E0-3 S0-3 R0-3 I0-2", "E0-3 S0-3 R0-3 I0-2", 100, 5, "alignment",
    ),
    "same_domains": (
        "E0-4 S0-3 E5-8 S4-5", "S4-7 E5-8 S0-3 E0-2", 87, 5, "alignment",
    ),
    "opposite": ("E0-8 S0-5", "I0-7 R0-6", 0, 100, "potential"),
    "neutral": (
        "E0-2 I0-2 R0-2 S0-2 E3-5", "E6-8 I4-6 R4-6 S4-6 I7 R7-8", 0, 5, "neutral",
    ),
}


def _mirrored(domains: list[dict]) -> list[dict]:
    swap = {"a": "b", "b": "a", None: None}
    return [{**d, "lead": swap[d["lead"]]} for d in domains]


@pytest.mark.parametrize("case", CASES)
def test_verdict_table(case):
    spec_a, spec_b, common, gain, verdict = CASES[case]
    a, b = _profile(spec_a), _profile(spec_b)
    assert len(a) == len(b) == 15

    result = evaluate_synergy(a, b)

    assert (result["common_ground"], result["gain"], result["verdict"]) == (common, gain, verdict)
    assert [d["domain"] for d in result["domains"]] == list(DOMAIN_ORDER)

    swapped = evaluate_synergy(b, a)
    assert (swapped["common_ground"], swapped["gain"], swapped["verdict"]) == (common, gain, verdict)
    assert swapped["domains"] == _mirrored(result["domains"])


FULL = _profile("E0-8 S0-5")


@pytest.mark.parametrize(
    "incomplete",
    [
        FULL[:5],
        FULL[:14],
        [t for t in FULL if t["rank"] != 7],
        [],
    ],
    ids=["top5", "fourteen", "missing_rank", "empty"],
)
def test_incomplete_profile_is_insufficient_data(incomplete):
    assert evaluate_synergy(incomplete, FULL) == INSUFFICIENT
    assert evaluate_synergy(FULL, incomplete) == INSUFFICIENT


def _weighted_profile(executing: list[int]) -> list[dict]:
    """Profile whose executing talents carry exactly the given weights (16 - rank)."""
    return [
        {
            "code": f"{'E' if 16 - rank in executing else 'S'}{rank}",
            "domain": "executing" if 16 - rank in executing else "strategic_thinking",
            "rank": rank,
        }
        for rank in range(1, 16)
    ]


def _executing(weights_a: list[int], weights_b: list[int]) -> dict:
    result = evaluate_synergy(_weighted_profile(weights_a), _weighted_profile(weights_b))
    return result["domains"][0]


def test_lead_needs_a_difference_of_ten():
    assert _executing([15, 4], [10])["lead"] is None  # 19 - 10 = 9
    assert _executing([15, 5], [10])["lead"] == "a"  # 20 - 10 = 10
    assert _executing([10], [15, 4])["lead"] is None
    assert _executing([10], [15, 5])["lead"] == "b"


def test_gap_needs_both_below_fifteen():
    assert _executing([14], [14])["gap"] is True
    assert _executing([15], [14])["gap"] is False
    assert _executing([14], [15])["gap"] is False


def test_gap_domain_has_no_lead():
    assert _executing([14], [1]) == {"domain": "executing", "lead": None, "gap": True}


# -------- Endpoints --------


def _seed_pair(db_session, test_org_admin, *, caller_top: int, peer_top: int) -> tuple[User, User]:
    talents = _seed_34_talents(db_session)
    peer = User(
        email="peer@example.com",
        hashed_password="x",
        full_name="Peer User",
        role=UserRole.USER,
        organization_id=test_org_admin.organization_id,
    )
    db_session.add(peer)
    db_session.commit()
    db_session.refresh(peer)
    _assign_talents(db_session, test_org_admin, talents[:caller_top])
    _assign_talents(db_session, peer, talents[5:5 + peer_top])
    return test_org_admin, peer


def _stream_meta(body: str) -> dict:
    block = next(b for b in body.split("\n\n") if b.startswith("event: meta"))
    return json.loads(block.split("data: ", 1)[1])


@pytest.mark.parametrize(
    "caller_top,peer_top,expect_verdict",
    [(15, 15, True), (15, 5, False), (0, 15, False)],
    ids=["full", "peer_top5", "caller_not_ready"],
)
def test_endpoints_return_synergy(
    client, db_session, test_org_admin, monkeypatch, mock_openrouter,
    caller_top, peer_top, expect_verdict,
):
    _patch_sqlite_ai_pipeline(monkeypatch, db_session)
    caller, peer = _seed_pair(db_session, test_org_admin, caller_top=caller_top, peer_top=peer_top)
    headers = _auth_headers(caller)

    compare = client.get(f"/api/compare/{caller.id}/{peer.id}", headers=headers)
    tip = client.get(f"/api/tips/synergy/{peer.id}", headers=headers)
    stream = client.get(f"/api/tips/synergy/{peer.id}/stream", headers=headers)
    assert compare.status_code == tip.status_code == stream.status_code == 200

    for payload in (compare.json(), tip.json(), _stream_meta(stream.text)):
        assert "synergy_score" not in payload
        if expect_verdict:
            assert payload["synergy"]["verdict"] in {"synergy", "alignment", "potential", "neutral"}
            assert 0 <= payload["synergy"]["common_ground"] <= 100
            assert 0 <= payload["synergy"]["gain"] <= 100
            assert [d["domain"] for d in payload["synergy"]["domains"]] == list(DOMAIN_ORDER)
        else:
            assert payload["synergy"] == INSUFFICIENT
