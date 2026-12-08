"""PostgreSQL concurrency integration tests for daily_query_limit (KAM-518 / KAM-522)."""
import threading
import time

from fastapi import HTTPException
import pytest

from auth import hash_password
from models import AppSetting, Organization, User, UserQuery, UserRole
from services.assistant_service import enforce_daily_query_limit


DAILY_LIMIT = 3
CONCURRENT_WORKERS = 20


def _seed_user_with_daily_limit(pg_session_factory, limit: int) -> tuple[int, int]:
    session = pg_session_factory()
    try:
        org = Organization(name="PG Concurrency Org")
        session.add(org)
        session.flush()

        user = User(
            email="pg-concurrency@example.com",
            hashed_password=hash_password("testpassword123"),
            full_name="PG Concurrency User",
            role=UserRole.USER,
            organization_id=org.id,
        )
        session.add(user)
        session.add(AppSetting(key="daily_query_limit", value=str(limit)))
        session.commit()
        return org.id, user.id
    finally:
        session.close()


def _run_concurrent_workers(
    pg_session_factory,
    org_id: int,
    user_id: int,
    *,
    num_workers: int,
    lock: bool,
    delay_seconds: float = 0.05,
) -> tuple[int, list[int], list[Exception]]:
    barrier = threading.Barrier(num_workers, timeout=10)
    state_lock = threading.Lock()
    ok_count = 0
    rejected_statuses: list[int] = []
    unexpected_errors: list[Exception] = []

    def worker(idx: int) -> None:
        nonlocal ok_count
        session = pg_session_factory()
        try:
            barrier.wait()
            enforce_daily_query_limit(session, user_id, lock=lock)
            time.sleep(delay_seconds)  # Widen count -> insert race window
            session.add(
                UserQuery(
                    user_id=user_id,
                    organization_id=org_id,
                    question=f"q{idx}",
                    question_hash=f"h{idx}",
                    embedding=[0.0] * 1536,
                    language="pl",
                )
            )
            session.commit()
            with state_lock:
                ok_count += 1
        except HTTPException as exc:
            session.rollback()
            with state_lock:
                rejected_statuses.append(exc.status_code)
        except Exception as exc:  # pragma: no cover - surfaced in assertion
            session.rollback()
            with state_lock:
                unexpected_errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(num_workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive(), "Worker thread timed out"

    return ok_count, rejected_statuses, unexpected_errors


@pytest.mark.postgres
def test_daily_query_limit_enforced_under_concurrency_with_lock(pg_session_factory):
    """FOR NO KEY UPDATE serializes concurrent workers so exactly 3 queries persist."""
    org_id, user_id = _seed_user_with_daily_limit(pg_session_factory, DAILY_LIMIT)

    ok_count, rejected_statuses, unexpected_errors = _run_concurrent_workers(
        pg_session_factory,
        org_id,
        user_id,
        num_workers=CONCURRENT_WORKERS,
        lock=True,
    )

    assert unexpected_errors == []
    assert ok_count == DAILY_LIMIT
    assert len(rejected_statuses) == CONCURRENT_WORKERS - DAILY_LIMIT
    assert all(code == 429 for code in rejected_statuses)

    verify_session = pg_session_factory()
    try:
        persisted = verify_session.query(UserQuery).filter(UserQuery.user_id == user_id).count()
        assert persisted == DAILY_LIMIT
    finally:
        verify_session.close()


@pytest.mark.postgres
def test_daily_query_limit_races_without_lock(pg_session_factory):
    """Control test: without row locking, concurrent workers overshoot the daily limit."""
    org_id, user_id = _seed_user_with_daily_limit(pg_session_factory, DAILY_LIMIT)

    ok_count, _rejected_statuses, unexpected_errors = _run_concurrent_workers(
        pg_session_factory,
        org_id,
        user_id,
        num_workers=CONCURRENT_WORKERS,
        lock=False,
    )

    assert unexpected_errors == []
    assert ok_count > DAILY_LIMIT

    verify_session = pg_session_factory()
    try:
        persisted = verify_session.query(UserQuery).filter(UserQuery.user_id == user_id).count()
        assert persisted > DAILY_LIMIT
    finally:
        verify_session.close()
