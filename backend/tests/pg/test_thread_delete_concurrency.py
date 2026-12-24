"""PostgreSQL concurrency tests: deleting a thread while an answer is being stored."""
import threading
import time

import pytest
import sqlalchemy as sa

from auth import hash_password
from models import (
    ConversationMessage,
    ConversationThread,
    GeneratedAnswer,
    Organization,
    User,
    UserQuery,
    UserRole,
)
from routers.qa import _persist_thread_turn
from services.assistant_service import find_similar_query
from services.conversation_service import delete_thread_content, lock_owned_thread, scrub_queries

WAIT_SECONDS = 5  # below the 10 s lock_timeout of the test engine


def _query(user_id: int, org_id: int, question: str, embedding: list[float]) -> UserQuery:
    return UserQuery(
        user_id=user_id,
        target_user_id=user_id,
        organization_id=org_id,
        question=question,
        question_hash=f"hash-{question}",
        embedding=embedding,
        language="pl",
    )


def _seed(pg_session_factory) -> tuple[int, int, int, int]:
    """A thread with one stored turn and a second, not yet answered question."""
    session = pg_session_factory()
    try:
        org = Organization(name="PG Thread Org")
        session.add(org)
        session.flush()
        user = User(
            email="pg-thread@example.com",
            hashed_password=hash_password("testpassword123"),
            full_name="PG Thread User",
            role=UserRole.USER,
            organization_id=org.id,
        )
        session.add(user)
        session.flush()
        first = _query(user.id, org.id, "q1", [0.1] * 1536)
        second = _query(user.id, org.id, "q2", [0.2] * 1536)
        session.add_all([first, second])
        session.flush()
        session.add(GeneratedAnswer(query_id=first.id, answer_text="a1", model_name="m", sources=[]))
        thread_id = _persist_thread_turn(
            session,
            thread_id=None,
            user_id=user.id,
            organization_id=org.id,
            target_user_id=user.id,
            team_id=None,
            question="q1",
            answer_text="a1",
            render_mode="freeform",
            query_id=first.id,
        )
        session.commit()
        return org.id, user.id, thread_id, second.id
    finally:
        session.close()


def _backend_pid(session) -> int:
    return session.execute(sa.text("SELECT pg_backend_pid()")).scalar_one()


def _wait_until_blocked(pg_session_factory, pid_ready: threading.Event, pid: list[int]) -> None:
    """Return once PostgreSQL reports the backend as waiting for another one."""
    assert pid_ready.wait(WAIT_SECONDS), "second session did not start"
    deadline = time.monotonic() + WAIT_SECONDS
    observer = pg_session_factory()
    try:
        while time.monotonic() < deadline:
            blockers = observer.execute(
                sa.text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pid[0]}
            ).scalar_one()
            observer.rollback()
            if blockers:
                return
            time.sleep(0.02)
    finally:
        observer.close()
    pytest.fail("second session never waited for the row lock")


def _start(pg_session_factory, work):
    """Run ``work(session)`` in a thread and wait until it blocks on a lock."""
    pid_ready = threading.Event()
    pid: list[int] = []
    errors: list[Exception] = []

    def run() -> None:
        session = pg_session_factory()
        try:
            pid.append(_backend_pid(session))
            pid_ready.set()
            work(session)
            session.commit()
        except Exception as exc:  # pragma: no cover - surfaced in assertion
            session.rollback()
            errors.append(exc)
        finally:
            session.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    _wait_until_blocked(pg_session_factory, pid_ready, pid)
    return thread, errors


def _join(thread: threading.Thread, errors: list[Exception]) -> None:
    thread.join(timeout=30)
    assert not thread.is_alive(), "second session timed out"
    assert errors == []


@pytest.mark.postgres
def test_delete_waits_for_finishing_answer(pg_session_factory):
    org_id, user_id, thread_id, query_id = _seed(pg_session_factory)
    owner = {"thread_id": thread_id, "user_id": user_id, "organization_id": org_id}

    def delete(session) -> None:
        delete_thread_content(session, lock_owned_thread(session, **owner))

    writer = pg_session_factory()
    try:
        assert lock_owned_thread(writer, **owner) is not None
        deleter, errors = _start(pg_session_factory, delete)

        writer.add(GeneratedAnswer(query_id=query_id, answer_text="a2", model_name="m", sources=[]))
        assert _persist_thread_turn(
            writer,
            **owner,
            target_user_id=user_id,
            team_id=None,
            question="q2",
            answer_text="a2",
            render_mode="freeform",
            query_id=query_id,
        ) == thread_id
        writer.commit()
    finally:
        writer.close()
    _join(deleter, errors)

    check = pg_session_factory()
    try:
        assert check.query(ConversationThread).count() == 0
        assert check.query(ConversationMessage).count() == 0
        assert check.query(GeneratedAnswer).count() == 0
        queries = check.query(UserQuery).all()
        assert len(queries) == 2
        assert {(q.question, q.question_hash, q.target_user_id) for q in queries} == {("", "", None)}
        assert all(not any(q.embedding) for q in queries)
    finally:
        check.close()


@pytest.mark.postgres
def test_finishing_answer_sees_deleted_thread(pg_session_factory):
    org_id, user_id, thread_id, query_id = _seed(pg_session_factory)
    owner = {"thread_id": thread_id, "user_id": user_id, "organization_id": org_id}
    persisted: list[int | None] = []

    def write(session) -> None:
        persisted.append(
            _persist_thread_turn(
                session,
                **owner,
                target_user_id=user_id,
                team_id=None,
                question="q2",
                answer_text="a2",
                render_mode="freeform",
                query_id=query_id,
            )
        )

    deleter = pg_session_factory()
    try:
        delete_thread_content(deleter, lock_owned_thread(deleter, **owner))
        writer, errors = _start(pg_session_factory, write)
        deleter.commit()
    finally:
        deleter.close()
    _join(writer, errors)

    assert persisted == [None]
    check = pg_session_factory()
    try:
        assert check.query(ConversationMessage).count() == 0
        assert check.query(GeneratedAnswer).count() == 0
    finally:
        check.close()


@pytest.mark.postgres
def test_similarity_search_ignores_scrubbed_rows(pg_session_factory):
    org_id, user_id, _thread_id, query_id = _seed(pg_session_factory)
    session = pg_session_factory()
    try:
        scrub_queries(session, [query_id])
        session.commit()
        kept_id = session.query(UserQuery.id).filter(UserQuery.question == "q1").scalar()
        search = {
            "organization_id": org_id,
            "language": "pl",
            "target_user_id": user_id,
            "user_id": user_id,
        }

        found = find_similar_query(session, embedding=[0.2] * 1536, **search)
        assert found is not None and found.id == kept_id
        scrub_queries(session, [kept_id])
        session.commit()
        assert find_similar_query(session, embedding=[0.2] * 1536, **search) is None
    finally:
        session.close()
