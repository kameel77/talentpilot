"""Tests for session preparation invites and the coach API.

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md
"""
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
from email.header import decode_header, make_header
from unittest.mock import MagicMock

import pytest

from auth import create_access_token
from config import settings
from models import (
    GallupDomain,
    Organization,
    SessionPrep,
    SessionPrepSend,
    Talent,
    Team,
    User,
    UserRole,
    UserTalent,
)
from services.email_service import email_service
from services.session_prep_service import resolve_active_prep
from utils import as_utc

URL = "/api/session-preps"


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    """Never touch a real SMTP server, whatever the local .env holds."""
    mock = MagicMock()
    monkeypatch.setattr("services.email_service.smtplib", mock)
    monkeypatch.setattr(email_service, "server", "smtp.test")
    monkeypatch.setattr(email_service, "port", 587)
    monkeypatch.setattr(email_service, "username", "user")
    monkeypatch.setattr(email_service, "password", "secret")
    monkeypatch.setattr(email_service, "from_email", "noreply@test.example")
    monkeypatch.setattr(settings, "session_prep_enabled", True)
    monkeypatch.setattr(settings, "frontend_url", "http://app.test")
    return mock


def sent_messages(smtp):
    server = smtp.SMTP.return_value.__enter__.return_value
    return [c.args[0] for c in server.send_message.call_args_list]


def make_user(db, org, email, *, role=UserRole.USER, name="Jan Kowalski", **extra):
    user = User(
        email=email,
        hashed_password="x",
        full_name=name,
        role=role,
        organization_id=org.id,
        **extra,
    )
    db.add(user)
    db.commit()
    return user


def make_org(db, name, *, is_workspace=True, language="pl"):
    org = Organization(name=name, is_workspace=is_workspace, language=language)
    db.add(org)
    db.commit()
    return org


def headers(user):
    return {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}


@pytest.fixture
def workspace(db_session):
    return make_org(db_session, "Coach Space")


@pytest.fixture
def coach(db_session, workspace):
    return make_user(db_session, workspace, "coach@example.com", role=UserRole.COACH, name="Ewa Coach")


@pytest.fixture
def participant(db_session, workspace):
    return make_user(db_session, workspace, "jan@example.com", is_active=False, is_ghost=True)


def payload(participant, **extra):
    session_at = datetime.now(timezone.utc) + timedelta(days=10)
    body = {"participant_id": participant.id, "session_at": session_at.isoformat()}
    body.update(extra)
    return body


def invite(client, coach, participant, **extra):
    return client.post(URL, json=payload(participant, **extra), headers=headers(coach))


def raw_token(response):
    return response.json()["link"].split("#", 1)[1]


def code(response):
    return response.json()["detail"]["code"]


def age_last_send(db, prep_id, seconds=120):
    db.expire_all()
    prep = db.get(SessionPrep, prep_id)
    prep.last_sent_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    db.commit()


def test_coach_invites_own_client(client, db_session, coach, participant, smtp):
    res = invite(client, coach, participant, message="  Do zobaczenia  ")
    assert res.status_code == 201
    data = res.json()
    token = raw_token(res)
    assert len(token) >= 43
    assert data["link"] == f"http://app.test/prepare?lang=pl#{token}"
    assert data["status"] == "awaiting_report"
    assert data["email_status"] == "sent"
    assert data["has_report"] is False
    assert data["message"] == "Do zobaczenia"
    assert data["timezone"] == "Europe/Warsaw"
    session_at = datetime.fromisoformat(data["session_at"])
    assert datetime.fromisoformat(data["expires_at"]) == session_at + timedelta(hours=24)

    db_session.expire_all()
    prep = db_session.get(SessionPrep, data["id"])
    assert prep.token_hash == hashlib.sha256(token.encode()).hexdigest()
    for column in SessionPrep.__table__.columns:
        assert token not in str(getattr(prep, column.name))
    assert prep.coach_id == coach.id and prep.created_by == coach.id

    (msg,) = sent_messages(smtp)
    assert msg["To"] == "jan@example.com"
    assert str(msg["From"]) == "Ewa Coach przez TalentPilot <noreply@test.example>"
    assert "coach@example.com" in str(msg["Reply-To"])
    assert data["link"] in msg.get_content()


def test_english_organization_gets_english_mail(client, db_session, smtp):
    org = make_org(db_session, "EN Space", language="en")
    coach = make_user(db_session, org, "c@example.com", role=UserRole.COACH, name="Ann Coach")
    person = make_user(db_session, org, "p@example.com", name="Bob Client")
    res = invite(client, coach, person)
    assert "/prepare?lang=en#" in res.json()["link"]
    (msg,) = sent_messages(smtp)
    assert str(msg["Subject"]).startswith("Preparing for your session: ")
    assert "Ann Coach via TalentPilot" in str(msg["From"])
    assert "Hi Bob," in msg.get_content()


@pytest.mark.parametrize("role", [UserRole.ADMIN, UserRole.MANAGER, UserRole.USER])
def test_admin_manager_user_forbidden(client, db_session, workspace, participant, role):
    other = make_user(db_session, workspace, "other@example.com", role=role)
    assert invite(client, other, participant).status_code == 403
    assert client.get(URL, headers=headers(other)).status_code == 403
    for method, path in (("post", "/1/resend"), ("post", "/1/confirm-report"), ("delete", "/1")):
        res = client.request(method, URL + path, headers=headers(other))
        assert res.status_code == 403
    assert db_session.query(SessionPrep).count() == 0


def test_coach_cannot_name_other_recipient(client, db_session, coach, participant):
    org = make_org(db_session, "Other Space")
    other = make_user(db_session, org, "coach2@example.com", role=UserRole.COACH)
    res = invite(client, coach, participant, coach_id=other.id)
    assert res.status_code == 403
    assert db_session.query(SessionPrep).count() == 0


@pytest.mark.parametrize(
    "case", ["other_coach", "client_company", "in_team", "deactivated", "unknown", "superadmin", "manager"]
)
def test_not_eligible(client, db_session, workspace, coach, participant, case):
    target_id = participant.id
    if case == "other_coach":
        org = make_org(db_session, "Other Space")
        target_id = make_user(db_session, org, "x@example.com").id
    elif case == "client_company":
        org = make_org(db_session, "Company", is_workspace=False)
        from models import OrganizationAccess

        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=org.id))
        db_session.commit()
        target_id = make_user(db_session, org, "x@example.com").id
    elif case == "in_team":
        team = Team(name="T", organization_id=workspace.id)
        team.members.append(participant)
        db_session.add(team)
        db_session.commit()
    elif case == "deactivated":
        participant.is_active = False
        participant.is_ghost = False
        db_session.commit()
    elif case == "unknown":
        target_id = 999999
    elif case == "superadmin":
        participant.is_superadmin = True
        db_session.commit()
    elif case == "manager":
        participant.role = UserRole.MANAGER
        db_session.commit()

    res = client.post(URL, json={**payload(participant), "participant_id": target_id}, headers=headers(coach))
    assert res.status_code == 400
    assert code(res) == "PARTICIPANT_NOT_ELIGIBLE"
    assert db_session.query(SessionPrep).count() == 0
    assert db_session.query(SessionPrepSend).count() == 0


def test_coach_with_superadmin_flag_invites_as_self(client, db_session, coach, participant):
    coach.is_superadmin = True
    db_session.commit()
    res = invite(client, coach, participant)
    assert res.status_code == 201
    assert db_session.get(SessionPrep, res.json()["id"]).coach_id == coach.id


def test_feature_flag_off(client, db_session, workspace, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_enabled", False)
    user = make_user(db_session, workspace, "u@example.com")
    for actor in (coach, user):
        assert client.get(f"{URL}/config", headers=headers(actor)).json() == {"enabled": False}
        assert client.get(URL, headers=headers(actor)).status_code == 404
        assert invite(client, actor, participant).status_code == 404
        for method, path in (("post", "/1/resend"), ("post", "/1/confirm-report"), ("delete", "/1")):
            res = client.request(method, URL + path, headers=headers(actor))
            assert res.status_code == 404
    monkeypatch.setattr(settings, "session_prep_enabled", True)
    assert client.get(f"{URL}/config", headers=headers(coach)).json() == {"enabled": True}


def test_config_requires_workspace_and_working_links(client, db_session, workspace, coach, participant, monkeypatch):
    def enabled(user):
        return client.get(f"{URL}/config", headers=headers(user)).json()["enabled"]

    assert enabled(coach) is True
    assert enabled(make_user(db_session, workspace, "active@example.com")) is False
    workspace.is_workspace = False
    db_session.commit()
    assert enabled(coach) is False
    workspace.is_workspace = True
    db_session.commit()
    monkeypatch.setattr(settings, "frontend_url", "")
    assert enabled(coach) is False
    assert invite(client, coach, participant).status_code == 404


def test_email_change_kills_sent_link(client, db_session, coach, participant):
    token = raw_token(invite(client, coach, participant))
    url = f"/api/users/{participant.id}"
    same = client.patch(url, json={"email": participant.email.upper()}, headers=headers(coach))
    assert same.status_code == 200
    assert resolve_active_prep(db_session, token) is not None
    changed = client.patch(url, json={"email": "corrected@example.com"}, headers=headers(coach))
    assert changed.status_code == 200
    db_session.expire_all()
    assert resolve_active_prep(db_session, token) is None


def test_report_status_outlives_the_link(client, db_session, coach, participant):
    prep = db_session.get(SessionPrep, invite(client, coach, participant).json()["id"])
    prep.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    def state():
        return client.get(URL, headers=headers(coach)).json()[0]["status"]

    assert state() == "expired"
    talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
    db_session.add(talent)
    db_session.flush()
    db_session.add(UserTalent(user_id=participant.id, talent_id=talent.id, rank=1))
    db_session.commit()
    assert state() == "report_ready"


def test_superadmin_email_change_kills_sent_link(client, db_session, workspace, coach, participant):
    superadmin = make_user(db_session, workspace, "root@example.com", role=UserRole.ADMIN, is_superadmin=True)
    token = raw_token(invite(client, coach, participant))
    url = f"/api/admin/users/{participant.id}"
    assert client.patch(url, json={"full_name": "Nowe Imię"}, headers=headers(superadmin)).status_code == 200
    assert resolve_active_prep(db_session, token) is not None
    assert client.patch(url, json={"email": "corrected@example.com"}, headers=headers(superadmin)).status_code == 200
    db_session.expire_all()
    assert resolve_active_prep(db_session, token) is None


def test_report_warning_survives_revocation_and_new_invite(client, db_session, coach, participant):
    prep = db_session.get(SessionPrep, invite(client, coach, participant).json()["id"])
    prep.report_name_mismatch = True
    talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
    db_session.add(talent)
    db_session.flush()
    db_session.add(UserTalent(user_id=participant.id, talent_id=talent.id, rank=1))
    db_session.commit()

    def newest():
        return client.get(URL, headers=headers(coach)).json()[0]

    client.patch(f"/api/users/{participant.id}", json={"email": "new@example.com"}, headers=headers(coach))
    assert newest()["revoked_at"] is not None
    assert newest()["status"] == "check_report"
    assert invite(client, coach, participant).json()["status"] == "check_report"
    res = client.post(f"{URL}/{newest()['id']}/confirm-report", headers=headers(coach))
    assert res.json()["status"] == "report_ready"
    assert invite(client, coach, participant).json()["status"] == "report_ready"


def test_superadmin_invites_for_coach(client, db_session, coach, participant, test_admin, smtp):
    res = invite(client, test_admin, participant, coach_id=coach.id)
    assert res.status_code == 201
    prep = db_session.get(SessionPrep, res.json()["id"])
    assert (prep.coach_id, prep.created_by) == (coach.id, test_admin.id)
    (msg,) = sent_messages(smtp)
    assert "Ewa Coach przez TalentPilot" in str(msg["From"])


def test_superadmin_without_coach_id_rejected(client, participant, test_admin):
    res = invite(client, test_admin, participant)
    assert res.status_code == 400
    assert code(res) == "COACH_REQUIRED"


@pytest.mark.parametrize("email", ["ghost_1@placeholder.talentpilot.local", ""])
def test_placeholder_email_rejected(client, db_session, coach, participant, email):
    participant.email = email
    db_session.commit()
    res = invite(client, coach, participant)
    assert res.status_code == 400
    assert code(res) == "PARTICIPANT_EMAIL_REQUIRED"


@pytest.mark.parametrize("delta", [timedelta(minutes=-1), timedelta(days=366)])
def test_session_date_must_be_future_and_within_year(client, coach, participant, delta):
    session_at = (datetime.now(timezone.utc) + delta).isoformat()
    res = invite(client, coach, participant, session_at=session_at)
    assert res.status_code == 400
    assert code(res) == "SESSION_DATE_INVALID"


def test_naive_datetime_rejected(client, coach, participant):
    naive = (datetime.now() + timedelta(days=10)).replace(tzinfo=None).isoformat()
    res = invite(client, coach, participant, session_at=naive)
    assert res.status_code == 400
    assert code(res) == "SESSION_DATE_INVALID"


@pytest.mark.parametrize("name", ["Mars/Olympus", "", "../etc/passwd", "Europe", "x" * 300])
def test_unknown_timezone_rejected(client, coach, participant, name):
    res = invite(client, coach, participant, timezone=name)
    assert res.status_code == 400
    assert code(res) == "TIMEZONE_INVALID"


@pytest.mark.parametrize(
    "message",
    [
        "see http://x.pl", "HTTPS://evil", "wejdź na WWW.evil.com",
        "wejdź na evil-bank.com/login", "EVIL.COM", "bit.ly/abc", "t.co/abc", "pisz na a@b.pl", "raport.pdf.example.com",
    ],
)
def test_message_with_link_rejected(client, coach, participant, message, smtp):
    res = invite(client, coach, participant, message=message)
    assert res.status_code == 400
    assert code(res) == "MESSAGE_HAS_LINK"
    assert sent_messages(smtp) == []


@pytest.mark.parametrize(
    "message",
    ["Wgraj raport.pdf przed sesją", "Plik Top5.PDF", "Spotkanie o 10.30, m.in. o raporcie.", "Do zobaczenia.Jan", "Weź np. notes itd.", "To już 14.01.2027!"],
)
def test_ordinary_message_accepted(client, coach, participant, message):
    assert invite(client, coach, participant, message=message).status_code == 201


def test_new_invite_revokes_previous(client, db_session, coach, participant):
    first = invite(client, coach, participant)
    second = invite(client, coach, participant)
    assert second.status_code == 201
    db_session.expire_all()
    assert db_session.get(SessionPrep, first.json()["id"]).revoked_at is not None
    assert resolve_active_prep(db_session, raw_token(first)) is None
    assert resolve_active_prep(db_session, raw_token(second)).id == second.json()["id"]


def test_resend_rotates_token(client, db_session, coach, participant, smtp):
    first = invite(client, coach, participant)
    prep_id = first.json()["id"]
    age_last_send(db_session, prep_id)
    db_session.get(SessionPrep, prep_id).upload_attempts = 7
    db_session.commit()

    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert res.status_code == 200
    assert raw_token(res) != raw_token(first)
    db_session.expire_all()
    assert db_session.get(SessionPrep, prep_id).upload_attempts == 0
    assert resolve_active_prep(db_session, raw_token(first)) is None
    assert resolve_active_prep(db_session, raw_token(res)).id == prep_id
    assert len(sent_messages(smtp)) == 2


def test_resend_rechecks_eligibility_and_email(client, db_session, workspace, coach, participant):
    prep_id = invite(client, coach, participant).json()["id"]
    age_last_send(db_session, prep_id)

    participant.email = "ghost_2@placeholder.talentpilot.local"
    db_session.commit()
    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert code(res) == "PARTICIPANT_EMAIL_REQUIRED"

    team = Team(name="T", organization_id=workspace.id)
    team.members.append(participant)
    db_session.add(team)
    db_session.commit()
    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert res.status_code == 400
    assert code(res) == "PARTICIPANT_NOT_ELIGIBLE"


def test_resend_too_soon(client, coach, participant):
    prep_id = invite(client, coach, participant).json()["id"]
    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert res.status_code == 429
    assert code(res) == "RESEND_TOO_SOON"


@pytest.mark.parametrize("field", ["revoked_at", "expires_at"])
def test_resend_revoked_conflict(client, db_session, coach, participant, field):
    prep_id = invite(client, coach, participant).json()["id"]
    age_last_send(db_session, prep_id)
    setattr(db_session.get(SessionPrep, prep_id), field, datetime.now(timezone.utc) - timedelta(hours=1))
    db_session.commit()
    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert res.status_code == 409
    assert code(res) == "PREP_NOT_ACTIVE"


def test_coach_limit_survives_profile_deletion(client, db_session, workspace, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_coach", 2)
    assert invite(client, coach, participant).status_code == 201
    db_session.delete(participant)
    db_session.commit()
    second = make_user(db_session, workspace, "b@example.com")
    third = make_user(db_session, workspace, "c@example.com")
    assert invite(client, coach, second).status_code == 201
    res = invite(client, coach, third)
    assert res.status_code == 429
    assert code(res) == "SEND_LIMIT"


def test_recipient_limit_across_coaches(client, db_session, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_recipient", 1)
    assert invite(client, coach, participant).status_code == 201
    db_session.delete(participant)
    db_session.commit()

    org = make_org(db_session, "Other Space")
    other = make_user(db_session, org, "coach2@example.com", role=UserRole.COACH)
    same_address = make_user(db_session, org, "JAN@example.com")
    res = invite(client, other, same_address)
    assert res.status_code == 429
    assert code(res) == "SEND_LIMIT"


def test_global_limit(client, db_session, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_global", 1)
    assert invite(client, coach, participant).status_code == 201
    org = make_org(db_session, "Other Space")
    other = make_user(db_session, org, "coach2@example.com", role=UserRole.COACH)
    person = make_user(db_session, org, "p2@example.com")
    res = invite(client, other, person)
    assert res.status_code == 429
    assert code(res) == "SEND_LIMIT"


def test_old_send_rows_are_ignored_and_purged(client, db_session, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_global", 1)
    old = datetime.now(timezone.utc) - timedelta(hours=49)
    db_session.add(SessionPrepSend(coach_id=coach.id, recipient_hash="x" * 64, sent_at=old))
    db_session.commit()
    assert invite(client, coach, participant).status_code == 201
    assert db_session.query(SessionPrepSend).count() == 1


def test_refused_send_keeps_old_link_working(client, db_session, coach, participant, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_coach", 1)
    first = invite(client, coach, participant)
    prep_id = first.json()["id"]

    assert code(invite(client, coach, participant)) == "SEND_LIMIT"
    age_last_send(db_session, prep_id)
    res = client.post(f"{URL}/{prep_id}/resend", headers=headers(coach))
    assert code(res) == "SEND_LIMIT"

    db_session.expire_all()
    assert resolve_active_prep(db_session, raw_token(first)).id == prep_id
    assert db_session.query(SessionPrep).count() == 1


def test_confirm_report_clears_mismatch(client, db_session, coach, participant):
    prep_id = invite(client, coach, participant).json()["id"]
    talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
    db_session.add(talent)
    db_session.flush()
    db_session.add(UserTalent(user_id=participant.id, talent_id=talent.id, rank=1))
    db_session.get(SessionPrep, prep_id).report_name_mismatch = True
    db_session.commit()

    listed = client.get(URL, headers=headers(coach)).json()
    assert listed[0]["status"] == "check_report"
    assert listed[0]["has_report"] is True
    res = client.post(f"{URL}/{prep_id}/confirm-report", headers=headers(coach))
    assert res.status_code == 200
    assert res.json()["report_name_mismatch"] is False
    assert res.json()["status"] == "report_ready"


def test_list_returns_only_own_newest(client, db_session, workspace, coach, participant):
    invite(client, coach, participant)
    newest = invite(client, coach, participant).json()["id"]
    leaving = make_user(db_session, workspace, "leaving@example.com")
    invite(client, coach, leaving)

    org = make_org(db_session, "Other Space")
    other = make_user(db_session, org, "coach2@example.com", role=UserRole.COACH)
    invite(client, other, make_user(db_session, org, "p2@example.com"))

    team = Team(name="T", organization_id=workspace.id)
    team.members.append(leaving)
    db_session.add(team)
    db_session.commit()

    res = client.get(URL, headers=headers(coach))
    assert res.status_code == 200
    assert [item["id"] for item in res.json()] == [newest]
    assert "link" not in res.json()[0]
    assert res.json()[0]["session_at"].endswith(("Z", "+00:00"))


def test_revoke_foreign_prep_404(client, db_session, coach, participant, test_admin):
    res = invite(client, coach, participant)
    prep_id = res.json()["id"]
    org = make_org(db_session, "Other Space")
    other = make_user(db_session, org, "coach2@example.com", role=UserRole.COACH)

    for method, path in (("delete", ""), ("post", "/resend"), ("post", "/confirm-report")):
        denied = client.request(method, f"{URL}/{prep_id}{path}", headers=headers(other))
        assert denied.status_code == 404
    assert client.delete(f"{URL}/424242", headers=headers(coach)).status_code == 404
    assert resolve_active_prep(db_session, raw_token(res)) is not None

    assert client.delete(f"{URL}/{prep_id}", headers=headers(test_admin)).status_code == 204
    db_session.expire_all()
    assert resolve_active_prep(db_session, raw_token(res)) is None
    assert client.get(URL, headers=headers(coach)).json()[0]["status"] == "revoked"


@pytest.mark.parametrize("failure", ["smtp_error", "not_configured"])
def test_smtp_failure_reported(client, coach, participant, smtp, monkeypatch, failure):
    if failure == "smtp_error":
        smtp.SMTP.side_effect = OSError("connection refused")
    else:
        monkeypatch.setattr(email_service, "password", None)
    res = invite(client, coach, participant)
    assert res.status_code == 201
    assert res.json()["email_status"] == "failed"
    assert res.json()["status"] == "email_failed"
    assert raw_token(res)


def test_email_escapes_html_and_header_newlines(client, db_session, coach, participant, smtp):
    coach.full_name = "Ewa\r\nBcc: evil@example.com <b>"
    participant.full_name = "<img> Kowalski"
    db_session.commit()
    res = invite(client, coach, participant, message="<script>alert(1)</script>\nDruga linia")
    assert res.json()["email_status"] == "sent"
    (msg,) = sent_messages(smtp)
    assert msg["Bcc"] is None
    for header in ("From", "Subject", "To", "Reply-To"):
        assert "\n" not in str(msg[header]) and "\r" not in str(msg[header])
    assert "Ewa Bcc: evil@example.com" in str(make_header(decode_header(str(msg["From"]))))
    html_body = msg.get_content()
    assert "<script>" not in html_body and "&lt;script&gt;" in html_body
    assert "<img>" not in html_body and "&lt;img&gt;" in html_body
    assert "<b>" not in html_body


@pytest.mark.parametrize("name", ["Zoë Kowalska, PhD", 'Łucja "Lu" Żak (ICF), PCC', "Jan Nowak"])
def test_sender_address_survives_any_coach_name(client, db_session, coach, participant, smtp, name):
    coach.full_name = name
    db_session.commit()
    invite(client, coach, participant)
    (msg,) = sent_messages(smtp)
    received = message_from_bytes(msg.as_bytes(), policy=policy.default)["From"].addresses
    assert [(a.display_name, a.addr_spec) for a in received] == [
        (f"{name} przez TalentPilot", "noreply@test.example")
    ]


def test_offset_input_stored_as_utc(client, db_session, coach, participant):
    base = (datetime.now(timezone.utc) + timedelta(days=10)).replace(microsecond=0)
    plus_two = base.astimezone(timezone(timedelta(hours=2))).isoformat()
    first = invite(client, coach, participant, session_at=plus_two).json()["id"]
    second = invite(client, coach, participant, session_at=base.isoformat()).json()["id"]
    db_session.expire_all()
    stored = [as_utc(db_session.get(SessionPrep, i).session_at) for i in (first, second)]
    assert stored == [base, base]


def test_email_local_time_across_dst(client, coach, participant, smtp):
    res = invite(client, coach, participant, session_at="2027-03-28T22:30:00+00:00")
    assert res.status_code == 201
    (msg,) = sent_messages(smtp)
    assert str(msg["Subject"]) == "Przygotowanie do sesji: 29 marca 2027"
    assert "29 marca 2027 o 00:30" in msg.get_content()


@pytest.mark.parametrize("fail", [False, True])
def test_logs_have_no_token_or_email(client, coach, participant, smtp, caplog, fail):
    if fail:
        server = smtp.SMTP.return_value.__enter__.return_value
        server.send_message.side_effect = RuntimeError("refused jan@example.com")
    with caplog.at_level(logging.DEBUG):
        res = invite(client, coach, participant, message="tajna wiadomość")
    assert caplog.text
    assert raw_token(res) not in caplog.text
    assert "jan@example.com" not in caplog.text
    assert "tajna" not in caplog.text
