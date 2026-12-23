"""Privacy of Q&A conversation threads: complete deletion and author control."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

import database
import routers.qa as qa_router
from auth import hash_password
from models import (
    AnswerReview,
    AppSetting,
    ConversationMessage,
    ConversationThread,
    GeneratedAnswer,
    KnowledgeItem,
    Organization,
    OrganizationAccess,
    ReviewStatus,
    Team,
    User,
    UserFeedback,
    UserQuery,
    UserRole,
)
from routers.assistant import latest_answer_for
from services import conversation_service
from services.conversation_service import delete_thread_content, lock_owned_thread, scrub_orphan_query
from tests.test_conversation_threads import _auth_headers, _patch_qa_mocks

QUERY_URL = "/api/v1/qa/query"
STREAM_URL = "/api/v1/qa/query/stream"


def _seed_org_user(db_session, *, role: UserRole = UserRole.USER, email: str = "author@privacy.test"):
    org = Organization(name="Privacy Org")
    db_session.add(org)
    db_session.flush()
    user = User(
        email=email,
        hashed_password=hash_password("password123"),
        full_name="Author",
        role=role,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.commit()
    return org, user


def _ask(client, user, org_id, question, thread_id=None):
    payload = {"context": "self", "question": question}
    if thread_id is not None:
        payload["thread_id"] = thread_id
    return client.post(QUERY_URL, json=payload, headers=_auth_headers(user, org_id))


def _assert_scrubbed(query: UserQuery) -> None:
    assert query.question == ""
    assert query.question_hash == ""
    assert list(query.embedding) == [0.0] * 1536
    assert query.target_user_id is None


class TestThreadDeletion:
    def test_delete_thread_removes_all_content(self, client, db_session, monkeypatch):
        org, user = _seed_org_user(db_session)
        _patch_qa_mocks(monkeypatch, db_session, responses=["Odpowiedź 1", "Odpowiedź 2"])

        first = _ask(client, user, org.id, "sekret-pytanie-1").json()
        thread_id = first["thread_id"]
        assert _ask(client, user, org.id, "sekret-pytanie-2", thread_id).status_code == 200

        feedback = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": first["query_id"], "answer_id": first["answer_id"], "comment": "sekret-komentarz"},
            headers=_auth_headers(user, org.id),
        )
        assert feedback.status_code == 200
        db_session.add(AnswerReview(generated_answer_id=first["answer_id"], edited_text="sekret-recenzja"))
        db_session.add(
            UserQuery(
                user_id=user.id,
                target_user_id=user.id,
                organization_id=org.id,
                question="sekret-pytanie-1",
                question_hash="hash-kopii",
                embedding=[0.1] * 1536,
                language="pl",
                is_unique=False,
                matched_query_id=first["query_id"],
            )
        )
        db_session.commit()
        query_count = db_session.query(UserQuery).count()
        assert query_count == 3

        res = client.delete(f"/api/v1/qa/threads/{thread_id}", headers=_auth_headers(user, org.id))
        assert res.status_code == 204, res.text

        db_session.expire_all()
        for model in (ConversationThread, ConversationMessage, GeneratedAnswer, AnswerReview, UserFeedback):
            assert db_session.query(model).count() == 0, model.__name__
        queries = db_session.query(UserQuery).all()
        assert len(queries) == query_count
        for query in queries:
            _assert_scrubbed(query)
        assert client.get("/api/v1/qa/history", headers=_auth_headers(user, org.id)).json() == []

    def test_delete_thread_keeps_other_threads(self, client, db_session, monkeypatch):
        org, user = _seed_org_user(db_session)
        _patch_qa_mocks(monkeypatch, db_session, responses=["Odpowiedź A", "Odpowiedź B"])
        doomed = _ask(client, user, org.id, "Pytanie A").json()["thread_id"]
        kept = _ask(client, user, org.id, "Pytanie B").json()["thread_id"]

        assert client.delete(f"/api/v1/qa/threads/{doomed}", headers=_auth_headers(user, org.id)).status_code == 204

        detail = client.get(f"/api/v1/qa/threads/{kept}", headers=_auth_headers(user, org.id))
        assert detail.status_code == 200
        assert [m["content"] for m in detail.json()["messages"]] == ["Pytanie B", "Odpowiedź B"]
        history = client.get("/api/v1/qa/history", headers=_auth_headers(user, org.id)).json()
        assert [item["question"] for item in history] == ["Pytanie B"]

    def test_delete_foreign_thread_is_404_and_untouched(self, client, db_session, monkeypatch):
        org, coach = _seed_org_user(db_session, role=UserRole.COACH)
        other_org = Organization(name="Other Org")
        db_session.add(other_org)
        db_session.flush()
        intruder = User(
            email="intruder@privacy.test",
            hashed_password=hash_password("password123"),
            full_name="Intruder",
            role=UserRole.ADMIN,
            organization_id=org.id,
        )
        db_session.add(intruder)
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=other_org.id))
        db_session.commit()
        _patch_qa_mocks(monkeypatch, db_session, responses=["Odpowiedź coacha"])
        thread_id = _ask(client, coach, org.id, "Pytanie coacha").json()["thread_id"]

        for headers in (_auth_headers(intruder, org.id), _auth_headers(coach, other_org.id)):
            res = client.delete(f"/api/v1/qa/threads/{thread_id}", headers=headers)
            assert res.status_code == 404
            assert res.json()["detail"] == "Thread not found"

        db_session.expire_all()
        assert db_session.query(ConversationThread).count() == 1
        assert db_session.query(ConversationMessage).count() == 2
        assert db_session.query(GeneratedAnswer).count() == 1
        assert db_session.query(UserQuery).one().question == "Pytanie coacha"

    def test_delete_thread_does_not_reset_daily_limit(self, client, db_session, monkeypatch):
        org, user = _seed_org_user(db_session)
        db_session.add(AppSetting(key="daily_query_limit", value="1"))
        db_session.commit()
        _patch_qa_mocks(monkeypatch, db_session)

        thread_id = _ask(client, user, org.id, "Jedyne pytanie").json()["thread_id"]
        assert client.delete(f"/api/v1/qa/threads/{thread_id}", headers=_auth_headers(user, org.id)).status_code == 204

        assert _ask(client, user, org.id, "Jeszcze jedno").status_code == 429

    @pytest.mark.parametrize("url", [QUERY_URL, STREAM_URL], ids=["sync", "stream"])
    def test_thread_deleted_during_generation(self, client, db_session, monkeypatch, url):
        org, user = _seed_org_user(db_session)
        _patch_qa_mocks(monkeypatch, db_session)
        thread_id = _ask(client, user, org.id, "Pytanie 1").json()["thread_id"]
        user_id, org_id = user.id, org.id

        def delete_thread_now():
            session = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())()
            try:
                thread = lock_owned_thread(session, thread_id=thread_id, user_id=user_id, organization_id=org_id)
                delete_thread_content(session, thread)
                session.commit()
            finally:
                session.close()

        real_generate = qa_router.generate_answer
        real_stream = qa_router.stream_answer_chunks

        def generate_then_delete(*args, **kwargs):
            result = real_generate(*args, **kwargs)
            delete_thread_now()
            return result

        def stream_then_delete(*args, **kwargs):
            yield from real_stream(*args, **kwargs)
            delete_thread_now()

        monkeypatch.setattr(qa_router, "generate_answer", generate_then_delete)
        monkeypatch.setattr(qa_router, "stream_answer_chunks", stream_then_delete)

        res = client.post(
            url,
            json={"context": "self", "thread_id": thread_id, "question": "Pytanie 2"},
            headers=_auth_headers(user, org_id),
        )
        if url == QUERY_URL:
            assert res.status_code == 404
            assert res.json()["detail"] == "Thread not found"
        else:
            assert res.status_code == 200
            assert "event: error" in res.text
            assert "Ta rozmowa została usunięta." in res.text
            assert "event: done" not in res.text

        db_session.expire_all()
        assert db_session.query(GeneratedAnswer).count() == 0
        assert db_session.query(ConversationMessage).count() == 0
        queries = db_session.query(UserQuery).all()
        assert len(queries) == 2  # the paid question still counts towards the limit
        for query in queries:
            _assert_scrubbed(query)


def test_orphan_query_scrub_is_retried(db_session, monkeypatch):
    org, user = _seed_org_user(db_session)
    query = _seed_answer(db_session, user, org.id, in_thread=False).query
    real_scrub = conversation_service.scrub_queries
    calls = []

    def flaky_scrub(db, query_ids):
        calls.append(query_ids)
        if len(calls) == 1:
            raise RuntimeError("connection dropped")
        real_scrub(db, query_ids)

    monkeypatch.setattr(conversation_service, "scrub_queries", flaky_scrub)
    scrub_orphan_query(db_session, query.id)

    assert len(calls) == 2
    db_session.expire_all()
    _assert_scrubbed(query)


def test_thread_answers_are_not_reused_outside_the_thread(db_session):
    org, user = _seed_org_user(db_session)
    private = _seed_answer(db_session, user, org.id, in_thread=True)
    ordinary = _seed_answer(db_session, user, org.id, in_thread=False)

    assert latest_answer_for(db_session, private.query) is None
    assert latest_answer_for(db_session, ordinary.query).id == ordinary.id


def _seed_shared_team(db_session):
    org, viewer = _seed_org_user(db_session, email="viewer@privacy.test")
    mate = User(
        email="mate@privacy.test",
        hashed_password=hash_password("password123"),
        full_name="Zenobia Teammate",
        role=UserRole.USER,
        organization_id=org.id,
    )
    db_session.add(mate)
    db_session.flush()
    team = Team(name="Shared", organization_id=org.id, manager_id=mate.id)
    team.members.extend([viewer, mate])
    db_session.add(team)
    db_session.commit()
    return org, viewer, mate, team


class TestLockedThreads:
    def _create_thread_about_mate(self, client, db_session, monkeypatch):
        org, viewer, mate, team = _seed_shared_team(db_session)
        _patch_qa_mocks(monkeypatch, db_session, responses=["sekret-odpowiedź"])
        res = client.post(
            QUERY_URL,
            json={
                "context": "team",
                "target_user_id": mate.id,
                "team_id": team.id,
                "question": "sekret-pytanie o Zenobii",
            },
            headers=_auth_headers(viewer, org.id),
        )
        assert res.status_code == 200, res.text
        return org, viewer, mate, team, res.json()["thread_id"]

    def _assert_locked_but_deletable(self, client, viewer, org_id, thread_id):
        headers = _auth_headers(viewer, org_id)
        listed = client.get("/api/v1/qa/threads", headers=headers)
        assert listed.status_code == 200
        [item] = listed.json()
        created_at, updated_at = item.pop("created_at"), item.pop("updated_at")
        assert created_at and updated_at
        assert item == {
            "id": thread_id,
            "title": "",
            "context": "team",
            "target_user_id": None,
            "target_user_name": None,
            "team_id": None,
            "message_count": 0,
            "is_locked": True,
            "kind": None,
        }
        assert "sekret" not in listed.text
        assert "Zenobia" not in listed.text

        assert client.get(f"/api/v1/qa/threads/{thread_id}", headers=headers).status_code == 404
        for url in (QUERY_URL, STREAM_URL):
            append = client.post(
                url,
                json={"context": "team", "thread_id": thread_id, "question": "Dalej?"},
                headers=headers,
            )
            assert append.status_code == 404

        assert client.delete(f"/api/v1/qa/threads/{thread_id}", headers=headers).status_code == 204
        assert client.get("/api/v1/qa/threads", headers=headers).json() == []

    def test_locked_thread_after_access_loss(self, client, db_session, monkeypatch):
        org, viewer, _mate, team, thread_id = self._create_thread_about_mate(client, db_session, monkeypatch)
        team.members.remove(viewer)
        db_session.commit()

        self._assert_locked_but_deletable(client, viewer, org.id, thread_id)

    def test_locked_thread_after_person_deleted(self, client, db_session, monkeypatch):
        org, viewer, _mate, _team, thread_id = self._create_thread_about_mate(client, db_session, monkeypatch)
        # What ondelete=SET NULL leaves behind when the person's account is deleted.
        thread = db_session.get(ConversationThread, thread_id)
        thread.target_user_id = None
        db_session.commit()
        assert thread.context == "team"

        self._assert_locked_but_deletable(client, viewer, org.id, thread_id)

    def test_history_hides_inaccessible_and_other_org(self, client, db_session):
        org, viewer, _mate, _team = _seed_shared_team(db_session)
        other_org = Organization(name="Elsewhere")
        db_session.add(other_org)
        db_session.flush()
        stranger = User(
            email="stranger@privacy.test",
            hashed_password=hash_password("password123"),
            full_name="Stranger",
            role=UserRole.USER,
            organization_id=org.id,
        )
        db_session.add(stranger)
        db_session.flush()
        base = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

        def answered(question, target_user_id, organization_id, minutes):
            query = UserQuery(
                user_id=viewer.id,
                target_user_id=target_user_id,
                organization_id=organization_id,
                question=question,
                question_hash="hash",
                embedding=[0.1] * 1536,
                language="pl",
                created_at=base + timedelta(minutes=minutes),
            )
            db_session.add(query)
            db_session.flush()
            db_session.add(GeneratedAnswer(query_id=query.id, answer_text="a", model_name="m", sources=[]))

        answered("dostępne starsze", viewer.id, org.id, 0)
        for i in range(20):
            answered(f"o obcym {i}", stranger.id, org.id, 10 + i)
        answered("o usuniętej osobie", None, org.id, 40)
        answered("inna organizacja", viewer.id, other_org.id, 50)
        db_session.commit()

        res = client.get("/api/v1/qa/history", headers=_auth_headers(viewer, org.id))
        assert res.status_code == 200
        assert [item["question"] for item in res.json()] == ["dostępne starsze"]


def _seed_answer(db_session, user, org_id, *, in_thread: bool) -> GeneratedAnswer:
    query = UserQuery(
        user_id=user.id,
        target_user_id=user.id,
        organization_id=org_id,
        question="pytanie z wątku" if in_thread else "pytanie bez wątku",
        question_hash="hash",
        embedding=[0.1] * 1536,
        language="pl",
    )
    db_session.add(query)
    db_session.flush()
    answer = GeneratedAnswer(query_id=query.id, answer_text="odpowiedź", model_name="m", sources=[])
    db_session.add(answer)
    if in_thread:
        thread = ConversationThread(user_id=user.id, organization_id=org_id, title="Wątek")
        thread.messages.append(ConversationMessage(role="user", content=query.question, query_id=query.id))
        db_session.add(thread)
    db_session.commit()
    return answer


class TestAdminAndLogs:
    @pytest.mark.parametrize("review_status", ["pending", "approved", "rejected"])
    def test_admin_cannot_review_thread_answer(
        self, client, db_session, test_admin, auth_headers_admin, mock_openrouter, review_status
    ):
        answer = _seed_answer(db_session, test_admin, test_admin.organization_id, in_thread=True)

        res = client.patch(
            f"/api/admin/answers/{answer.id}", json={"status": review_status}, headers=auth_headers_admin
        )

        assert res.status_code == 409
        db_session.expire_all()
        assert db_session.query(AnswerReview).count() == 0
        assert db_session.query(KnowledgeItem).count() == 0

    def test_admin_queries_exclude_thread_answers(self, client, db_session, test_admin, auth_headers_admin):
        for in_thread in (True, False):
            answer = _seed_answer(db_session, test_admin, test_admin.organization_id, in_thread=in_thread)
            db_session.add(AnswerReview(generated_answer_id=answer.id, status=ReviewStatus.PENDING))
        db_session.commit()

        res = client.get("/api/admin/queries", headers=auth_headers_admin)

        assert res.status_code == 200
        assert [item["question"] for item in res.json()] == ["pytanie bez wątku"]

    def test_engine_hides_sql_parameters(self):
        assert database.engine.hide_parameters is True
