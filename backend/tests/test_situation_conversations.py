"""Situation conversations: `kind` on Q&A threads behind SITUATION_TALKS_ENABLED."""
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from auth import hash_password
from config import settings
from models import ConversationThread, Organization, Team, User, UserQuery, UserRole
from tests.test_conversation_threads import _auth_headers, _patch_qa_mocks

QUERY_URL = "/api/v1/qa/query"
STREAM_URL = "/api/v1/qa/query/stream"
BOTH_URLS = pytest.mark.parametrize("url", [QUERY_URL, STREAM_URL], ids=["sync", "stream"])
PAIR_KINDS = ["relation", "prepare"]


@pytest.fixture
def talks_on(monkeypatch):
    monkeypatch.setattr(settings, "situation_talks_enabled", True)


def _add_user(db_session, org, email, full_name, role=UserRole.USER):
    user = User(
        email=email,
        hashed_password=hash_password("password123"),
        full_name=full_name,
        role=role,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    return user


def _seed(db_session):
    """Asker and teammate in one team, a non-teammate, and a person in another organization."""
    org = Organization(name="Talk Org")
    other_org = Organization(name="Other Org")
    db_session.add_all([org, other_org])
    db_session.flush()
    asker = _add_user(db_session, org, "asker@talk.test", "Alina Pytająca")
    mate = _add_user(db_session, org, "mate@talk.test", "Borys Kolega")
    loner = _add_user(db_session, org, "loner@talk.test", "Celina Osobna")
    foreign = _add_user(db_session, other_org, "foreign@talk.test", "Dorota Obca")
    team = Team(name="Zespół Rozmów", organization_id=org.id, manager_id=mate.id)
    team.members.extend([asker, mate])
    db_session.add(team)
    db_session.commit()
    return org, asker, mate, loner, foreign, team


def _post(client, url, user, org_id, **payload):
    body = {"context": "self", "question": "Co się stało?", **payload}
    return client.post(url, json=body, headers=_auth_headers(user, org_id))


def _ok(res, url):
    assert res.status_code == 200, res.text
    if url == STREAM_URL:
        assert "event: done" in res.text, res.text


def _only_thread(db_session) -> ConversationThread:
    db_session.expire_all()
    return db_session.query(ConversationThread).one()


class TestKindValidation:
    @BOTH_URLS
    @pytest.mark.parametrize("kind", PAIR_KINDS)
    def test_pair_kind_saved_listed_and_returned(self, client, db_session, monkeypatch, talks_on, url, kind):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)

        # `context` from the request is ignored: the server derives "team".
        _ok(_post(client, url, asker, org.id, kind=kind, target_user_id=mate.id, context="self"), url)

        thread = _only_thread(db_session)
        assert (thread.kind, thread.context, thread.target_user_id) == (kind, "team", mate.id)
        headers = _auth_headers(asker, org.id)
        [summary] = client.get("/api/v1/qa/threads", headers=headers).json()
        assert summary["kind"] == kind
        assert client.get(f"/api/v1/qa/threads/{thread.id}", headers=headers).json()["kind"] == kind

    @BOTH_URLS
    @pytest.mark.parametrize("with_target", [False, True], ids=["no-target", "self-target"])
    def test_self_kind_is_about_the_asker(self, client, db_session, monkeypatch, talks_on, url, with_target):
        org, asker, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        payload = {"kind": "self", "context": "team"}
        if with_target:
            payload["target_user_id"] = asker.id

        _ok(_post(client, url, asker, org.id, **payload), url)

        thread = _only_thread(db_session)
        assert (thread.kind, thread.context, thread.target_user_id) == ("self", "self", asker.id)

    @BOTH_URLS
    @pytest.mark.parametrize("kind", PAIR_KINDS)
    @pytest.mark.parametrize("target", ["missing", "asker"])
    def test_pair_kind_needs_another_person(self, client, db_session, monkeypatch, talks_on, url, kind, target):
        org, asker, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        payload = {"kind": kind}
        if target == "asker":
            payload["target_user_id"] = asker.id

        assert _post(client, url, asker, org.id, **payload).status_code == 400
        assert db_session.query(UserQuery).count() == 0

    @BOTH_URLS
    def test_self_kind_rejects_another_person(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)

        res = _post(client, url, asker, org.id, kind="self", target_user_id=mate.id)

        assert res.status_code == 400
        assert db_session.query(UserQuery).count() == 0

    @BOTH_URLS
    def test_kind_rejects_team_id(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, mate, _loner, _foreign, team = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)

        res = _post(client, url, asker, org.id, kind="relation", target_user_id=mate.id, team_id=team.id)
        assert res.status_code == 400
        assert db_session.query(UserQuery).count() == 0

        _ok(_post(client, url, asker, org.id, kind="relation", target_user_id=mate.id), url)
        thread_id = _only_thread(db_session).id
        res = _post(client, url, asker, org.id, thread_id=thread_id, team_id=team.id)
        assert res.status_code == 400
        assert db_session.query(UserQuery).count() == 1

    @BOTH_URLS
    def test_unknown_kind_is_rejected(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)

        assert _post(client, url, asker, org.id, kind="therapy").status_code == 422

    @BOTH_URLS
    @pytest.mark.parametrize("target", ["non_teammate", "other_org"])
    def test_user_cannot_talk_about_an_outsider(self, client, db_session, monkeypatch, talks_on, url, target):
        org, asker, _mate, loner, foreign, _team = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        person = loner if target == "non_teammate" else foreign

        res = _post(client, url, asker, org.id, kind="relation", target_user_id=person.id)

        assert res.status_code == 403, res.text
        assert db_session.query(UserQuery).count() == 0
        assert db_session.query(ConversationThread).count() == 0


class TestKindContinuation:
    @BOTH_URLS
    def test_continue_without_kind_uses_the_stored_one(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        _ok(_post(client, url, asker, org.id, kind="relation", target_user_id=mate.id), url)
        thread_id = _only_thread(db_session).id

        _ok(_post(client, url, asker, org.id, thread_id=thread_id), url)
        _ok(_post(client, url, asker, org.id, thread_id=thread_id, kind="relation"), url)

        thread = _only_thread(db_session)
        assert (thread.kind, len(thread.messages)) == ("relation", 6)

    @BOTH_URLS
    def test_different_kind_is_rejected(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        _ok(_post(client, url, asker, org.id, kind="relation", target_user_id=mate.id), url)
        thread_id = _only_thread(db_session).id

        res = _post(client, url, asker, org.id, thread_id=thread_id, kind="prepare")

        assert res.status_code == 400
        assert db_session.query(UserQuery).count() == 1

    @BOTH_URLS
    def test_kind_on_an_ordinary_thread_is_rejected(self, client, db_session, monkeypatch, talks_on, url):
        org, asker, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        _ok(_post(client, url, asker, org.id), url)
        thread = _only_thread(db_session)
        assert thread.kind is None

        res = _post(client, url, asker, org.id, thread_id=thread.id, kind="self")

        assert res.status_code == 400


class TestFeatureFlag:
    @BOTH_URLS
    def test_new_kind_conversation_is_404(self, client, db_session, monkeypatch, url):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)

        res = _post(client, url, asker, org.id, kind="relation", target_user_id=mate.id)

        assert res.status_code == 404
        assert db_session.query(UserQuery).count() == 0

    @BOTH_URLS
    def test_existing_kind_thread_is_404_and_ordinary_works(self, client, db_session, monkeypatch, url):
        org, asker, mate, *_ = _seed(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        monkeypatch.setattr(settings, "situation_talks_enabled", True)
        _ok(_post(client, url, asker, org.id, kind="relation", target_user_id=mate.id), url)
        thread_id = _only_thread(db_session).id
        monkeypatch.setattr(settings, "situation_talks_enabled", False)

        for extra in ({}, {"kind": "relation"}):
            res = _post(client, url, asker, org.id, thread_id=thread_id, **extra)
            assert res.status_code == 404, res.text
        assert db_session.query(UserQuery).count() == 1

        _ok(_post(client, url, asker, org.id, kind=None), url)

    @pytest.mark.parametrize("enabled", [False, True])
    def test_config_reflects_the_flag(self, client, db_session, monkeypatch, enabled):
        org, asker, *_ = _seed(db_session)
        monkeypatch.setattr(settings, "situation_talks_enabled", enabled)

        res = client.get("/api/v1/qa/config", headers=_auth_headers(asker, org.id))

        assert res.status_code == 200
        assert res.json() == {"situation_talks_enabled": enabled}

    def test_config_requires_sign_in(self, client):
        assert client.get("/api/v1/qa/config").status_code in (401, 403)


def test_alembic_thread_kind_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'mig_kind.sqlite'}"
    engine = sa.create_engine(db_url)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('c9d0e1f2a3b4')"))
        conn.execute(sa.text("CREATE TABLE conversation_threads (id INTEGER PRIMARY KEY)"))

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(settings, "database_url", db_url)

    def columns():
        return {column["name"]: column for column in sa.inspect(engine).get_columns("conversation_threads")}

    command.upgrade(cfg, "head")
    assert columns()["kind"]["nullable"] is True

    command.downgrade(cfg, "c9d0e1f2a3b4")
    assert set(columns()) == {"id"}
