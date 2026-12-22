"""Tests for the public preparation API (token in the X-Prepare-Token header).

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from config import settings
from models import (
    GallupDomain,
    Organization,
    SessionPrep,
    Talent,
    TalentTranslation,
    Team,
    User,
    UserRole,
    UserTalent,
)
from rate_limiter import reset_rate_limiter
from services.gallup_pdf_parser import GallupPersonInfo
from services.session_prep_service import create_prep
from utils import as_utc

URL = "/api/prepare"
PDF = b"%PDF-1.7\nfake report"
CODES = [f"talent-{i:02d}" for i in range(1, 35)]
RANKINGS = {code: rank for rank, code in enumerate(CODES, start=1)}
MAX_BYTES = 10 * 1024 * 1024


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    reset_rate_limiter()
    monkeypatch.setattr("services.email_service.smtplib", MagicMock())
    monkeypatch.setattr(settings, "session_prep_enabled", True)
    yield
    reset_rate_limiter()


@pytest.fixture
def parser(monkeypatch):
    mock = MagicMock(return_value=(dict(RANKINGS), 1, GallupPersonInfo("Jan", "Kowalski")))
    monkeypatch.setattr("routers.prepare.extract_gallup_rankings", mock)
    return mock


@pytest.fixture
def talents(db_session):
    for code in CODES:
        talent = Talent(code=code, domain=GallupDomain.EXECUTING)
        db_session.add(talent)
        db_session.flush()
        db_session.add(TalentTranslation(talent_id=talent.id, language="pl", name=f"PL {code}", description="Opis"))
    db_session.commit()
    return {t.code: t.id for t in db_session.query(Talent)}


@pytest.fixture
def setup(db_session, talents):
    org = Organization(name="Secret Coach Space", is_workspace=True)
    db_session.add(org)
    db_session.commit()
    coach = User(
        email="coach@example.com", hashed_password="x", full_name="Ewa Coach",
        role=UserRole.COACH, organization_id=org.id, gallup_certified=True,
    )
    participant = User(
        email="jan@example.com", hashed_password="x", full_name="Jan Kowalski",
        role=UserRole.USER, organization_id=org.id, phone="+48 600 000 000",
        is_active=False, is_ghost=True,
    )
    db_session.add_all([coach, participant])
    db_session.commit()
    prep, token = create_prep(
        db_session,
        actor=coach,
        participant=participant,
        coach=coach,
        session_at=datetime.now(timezone.utc) + timedelta(days=5),
        timezone_name="Europe/Warsaw",
        message="Do zobaczenia",
    )
    db_session.commit()
    return {"org": org, "coach": coach, "participant": participant, "prep": prep, "token": token}


def auth(token):
    return {"X-Prepare-Token": token}


def get(client, setup):
    return client.get(URL, headers=auth(setup["token"]))


def upload(client, setup, *, confirm=False, content=PDF, token=None):
    return client.post(
        f"{URL}/report?confirm={'true' if confirm else 'false'}",
        content=content,
        headers={**auth(token or setup["token"]), "Content-Type": "application/pdf"},
    )


def code(response):
    return response.json()["detail"]["code"]


def saved_talents(db, setup):
    db.expire_all()
    rows = db.query(UserTalent).filter(UserTalent.user_id == setup["participant"].id)
    return sorted((row.talent_id, row.rank) for row in rows)


def add_talent(db, setup, talent_id, rank=1):
    db.add(UserTalent(user_id=setup["participant"].id, talent_id=talent_id, rank=rank))
    db.commit()


def test_get_returns_minimal_payload(client, db_session, setup, talents):
    for rank, talent_code in enumerate(CODES[:8], start=1):
        add_talent(db_session, setup, talents[talent_code], rank)

    res = get(client, setup)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["x-robots-tag"] == "noindex, nofollow"
    data = res.json()
    assert set(data) == {
        "participant_first_name", "coach_name", "coach_certified", "session_at", "timezone",
        "message", "language", "expires_at", "has_report", "report_uploaded_at", "top5",
    }
    assert data["participant_first_name"] == "Jan"
    assert data["coach_name"] == "Ewa Coach"
    assert data["coach_certified"] is True
    assert data["has_report"] is True
    assert data["report_uploaded_at"] is None
    assert data["message"] == "Do zobaczenia"
    assert data["session_at"].endswith(("Z", "+00:00"))
    assert data["top5"] == [
        {"rank": i, "code": CODES[i - 1], "name": f"PL {CODES[i - 1]}", "domain": "executing"}
        for i in range(1, 6)
    ]
    for secret in ("@", "600 000", "Kowalski", "Secret Coach Space", CODES[5]):
        assert secret not in res.text


@pytest.mark.parametrize("stored", [False, None])
def test_certification_hidden_when_coach_hides_it(client, db_session, setup, stored):
    setup["coach"].public_profile_settings = {"show_certification": stored}
    db_session.commit()
    assert get(client, setup).json()["coach_certified"] is False


@pytest.mark.parametrize(
    "case",
    ["no_header", "unknown", "expired", "revoked", "coach_inactive", "participant_deactivated",
     "moved_to_company", "added_to_team", "flag_off"],
)
def test_dead_links_identical_404(client, db_session, setup, parser, monkeypatch, case):
    token = setup["token"]
    if case == "unknown":
        token = "not-a-token"
    elif case == "expired":
        setup["prep"].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    elif case == "revoked":
        setup["prep"].revoked_at = datetime.now(timezone.utc)
    elif case == "coach_inactive":
        setup["coach"].is_active = False
    elif case == "participant_deactivated":
        setup["participant"].is_ghost = False
    elif case == "moved_to_company":
        company = Organization(name="Company", is_workspace=False)
        db_session.add(company)
        db_session.commit()
        setup["participant"].organization_id = company.id
    elif case == "added_to_team":
        team = Team(name="T", organization_id=setup["org"].id)
        team.members.append(setup["participant"])
        db_session.add(team)
    elif case == "flag_off":
        monkeypatch.setattr(settings, "session_prep_enabled", False)
    db_session.commit()

    headers = {} if case == "no_header" else auth(token)
    responses = [
        client.get(URL, headers=headers),
        client.post(f"{URL}/report", content=PDF, headers=headers),
        client.post(f"{URL}/report?confirm=true", content=PDF, headers=headers),
    ]
    for res in responses:
        assert res.status_code == 404
        assert res.json() == {"detail": "Preparation link not found"}
    parser.assert_not_called()


def test_preview_does_not_save(client, db_session, setup, parser):
    res = upload(client, setup)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    assert res.headers["x-robots-tag"] == "noindex, nofollow"
    data = res.json()
    assert data["saved"] is False
    assert data["name_mismatch"] is False
    assert data["detected_name"] == "Jan Kowalski"
    assert [item["code"] for item in data["top5"]] == CODES[:5]
    assert data["top5"][0]["name"] == f"PL {CODES[0]}"
    assert saved_talents(db_session, setup) == []
    assert db_session.get(SessionPrep, setup["prep"].id).report_uploaded_at is None


def test_confirm_saves_full_ranking(client, db_session, setup, parser, talents):
    res = upload(client, setup, confirm=True)
    assert res.status_code == 200
    assert res.json()["saved"] is True
    assert saved_talents(db_session, setup) == sorted((talents[c], r) for c, r in RANKINGS.items())
    prep = db_session.get(SessionPrep, setup["prep"].id)
    assert prep.report_uploaded_at is not None
    assert prep.report_name_mismatch is False
    page = get(client, setup).json()
    assert page["has_report"] is True
    assert as_utc(datetime.fromisoformat(page["report_uploaded_at"])) == as_utc(prep.report_uploaded_at)


@pytest.mark.parametrize("confirm", [False, True])
def test_upload_rejected_when_talents_exist(client, db_session, setup, parser, talents, confirm):
    add_talent(db_session, setup, talents[CODES[10]])
    res = upload(client, setup, confirm=confirm)
    assert res.status_code == 409
    assert code(res) == "REPORT_EXISTS"
    assert saved_talents(db_session, setup) == [(talents[CODES[10]], 1)]


def test_report_added_between_preview_and_confirm_is_kept(client, db_session, setup, parser, talents):
    assert upload(client, setup).status_code == 200
    add_talent(db_session, setup, talents[CODES[10]])
    res = upload(client, setup, confirm=True)
    assert res.status_code == 409
    assert code(res) == "REPORT_EXISTS"
    assert saved_talents(db_session, setup) == [(talents[CODES[10]], 1)]


def test_report_added_while_parsing_is_kept(client, db_session, setup, parser, talents):
    def coach_imports_meanwhile(_path):
        add_talent(db_session, setup, talents[CODES[10]])
        return dict(RANKINGS), 1, GallupPersonInfo("Jan", "Kowalski")

    parser.side_effect = coach_imports_meanwhile
    res = upload(client, setup, confirm=True)
    assert res.status_code == 409
    assert saved_talents(db_session, setup) == [(talents[CODES[10]], 1)]


def test_link_revoked_while_parsing_saves_nothing(client, db_session, setup, parser):
    def revoke_meanwhile(_path):
        db_session.get(SessionPrep, setup["prep"].id).revoked_at = datetime.now(timezone.utc)
        db_session.commit()
        return dict(RANKINGS), 1, GallupPersonInfo()

    parser.side_effect = revoke_meanwhile
    res = upload(client, setup, confirm=True)
    assert res.status_code == 404
    assert saved_talents(db_session, setup) == []


def test_name_mismatch_flagged(client, db_session, setup, parser):
    parser.return_value = (dict(RANKINGS), 1, GallupPersonInfo("Adam", "Nowak"))
    preview = upload(client, setup).json()
    assert preview["name_mismatch"] is True
    assert preview["detected_name"] == "Adam Nowak"
    assert upload(client, setup, confirm=True).json()["saved"] is True
    db_session.expire_all()
    assert db_session.get(SessionPrep, setup["prep"].id).report_name_mismatch is True


@pytest.mark.parametrize(
    "full_name, person",
    [
        ("Łukasz Żółkiewski", GallupPersonInfo("Zolkiewski", "LUKASZ")),
        ("Anna Maria Mróz-Kowalska", GallupPersonInfo("Anna Maria", "Mróz-Kowalska")),
        ("Jan Kowalski", GallupPersonInfo()),
    ],
)
def test_name_match_ignores_case_diacritics_order(client, db_session, setup, parser, full_name, person):
    setup["participant"].full_name = full_name
    db_session.commit()
    parser.return_value = (dict(RANKINGS), 1, person)
    res = upload(client, setup)
    assert res.json()["name_mismatch"] is False


def test_body_not_read_for_dead_link(client, setup, monkeypatch):
    spy = MagicMock()
    monkeypatch.setattr("routers.prepare._read_body", spy)
    res = upload(client, setup, token="not-a-token", content=b"x" * (MAX_BYTES + 1))
    assert res.status_code == 404
    spy.assert_not_called()


@pytest.mark.parametrize("with_length", [True, False])
def test_file_too_large(client, setup, parser, with_length):
    body = PDF + b"0" * MAX_BYTES
    content = body if with_length else iter([body[:1024], body[1024:]])
    res = upload(client, setup, content=content)
    assert ("content-length" in res.request.headers) is with_length
    assert res.status_code == 413
    assert code(res) == "FILE_TOO_LARGE"
    parser.assert_not_called()


def test_streaming_stops_above_the_limit():
    from fastapi import HTTPException

    from routers.prepare import _read_body

    consumed = []

    class FakeRequest:
        async def stream(self):
            for index in range(100):
                consumed.append(index)
                yield b"0" * (1024 * 1024)

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(_read_body(FakeRequest()))
    assert excinfo.value.status_code == 413
    assert len(consumed) == 11


@pytest.mark.parametrize("content", [b"", b"PK\x03\x04 not a pdf", b" %PDF-1.7"])
def test_not_pdf(client, setup, parser, content):
    res = upload(client, setup, content=content)
    assert res.status_code == 400
    assert code(res) == "NOT_A_PDF"
    parser.assert_not_called()


@pytest.mark.parametrize(
    "rankings",
    [
        {},
        {c: r for c, r in RANKINGS.items() if r != 3},
        {**RANKINGS, "made-up-talent": 35},
    ],
)
def test_unreadable_report(client, db_session, setup, parser, rankings):
    parser.return_value = (rankings, 1, GallupPersonInfo())
    res = upload(client, setup, confirm=True)
    assert res.status_code == 422
    assert code(res) == "REPORT_UNREADABLE"
    assert saved_talents(db_session, setup) == []


def test_attempt_limit(client, db_session, setup, parser):
    for _ in range(20):
        reset_rate_limiter()
        assert upload(client, setup).status_code == 200
    reset_rate_limiter()
    res = upload(client, setup)
    assert res.status_code == 429
    assert code(res) == "UPLOAD_LIMIT"
    db_session.expire_all()
    assert db_session.get(SessionPrep, setup["prep"].id).upload_attempts == 20


def test_rejected_files_count_as_attempts(client, db_session, setup, parser):
    upload(client, setup, content=b"nope")
    db_session.expire_all()
    assert db_session.get(SessionPrep, setup["prep"].id).upload_attempts == 1


def test_public_endpoints_are_rate_limited(client, setup):
    for _ in range(30):
        assert get(client, setup).status_code == 200
    assert get(client, setup).status_code == 429


def test_temp_file_removed_on_parser_error(client, setup, parser):
    seen = []

    def explode(path):
        with open(path, "rb") as handle:
            seen.append((path, handle.read()))
        raise ValueError("broken pdf")

    parser.side_effect = explode
    res = upload(client, setup)
    assert res.status_code == 422
    assert code(res) == "REPORT_UNREADABLE"
    ((path, content),) = seen
    assert content == PDF
    assert not os.path.exists(path)
