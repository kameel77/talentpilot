"""Privacy of Q&A conversation threads: complete deletion and author control."""
import pytest
from sqlalchemy.orm import sessionmaker

import routers.qa as qa_router
from auth import hash_password
from models import (
    AnswerReview,
    AppSetting,
    ConversationMessage,
    ConversationThread,
    GeneratedAnswer,
    Organization,
    OrganizationAccess,
    ReviewStatus,
    User,
    UserFeedback,
    UserQuery,
    UserRole,
)
from services.conversation_service import delete_thread_content, lock_owned_thread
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
