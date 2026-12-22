"""PostgreSQL tests for session preparation: send limits, single live link, one report, cascades.

SQLite has neither advisory nor row locks and does not enforce foreign keys in
the test setup, so these guarantees can only be shown here.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier, Event

import pytest
from fastapi import HTTPException

from config import settings
from models import (
    GallupDomain,
    Organization,
    SessionPrep,
    SessionPrepSend,
    Talent,
    User,
    UserRole,
    UserTalent,
)
from routers import prepare
from routers.session_preps import create_session_prep, resend_session_prep
from routers.users import update_user
from schemas import SessionPrepCreate, UserUpdate
from services.gallup_pdf_parser import GallupPersonInfo
from services.session_prep_service import resolve_active_prep
from services.smart_replace_service import perform_smart_replace

pytestmark = pytest.mark.postgres

WORKERS = 12


@pytest.fixture(autouse=True)
def feature(monkeypatch):
    monkeypatch.setattr(settings, "session_prep_enabled", True)
    monkeypatch.setattr(settings, "frontend_url", "http://app.test")
    monkeypatch.setattr("services.session_prep_service.send_session_prep_email", lambda **_: True)


def _seed(factory, participants: int) -> tuple[int, list[int]]:
    with factory() as db:
        org = Organization(name="Workspace", is_workspace=True)
        db.add(org)
        db.flush()

        def user(email, role, **extra):
            row = User(
                email=email, hashed_password="x", full_name="Jan Kowalski", role=role,
                organization_id=org.id, **extra,
            )
            db.add(row)
            db.flush()
            return row.id

        coach_id = user("coach@example.com", UserRole.COACH)
        ids = [
            user(f"p{i}@example.com", UserRole.USER, is_ghost=True, is_active=False)
            for i in range(participants)
        ]
        db.commit()
        return coach_id, ids


def _invite(factory, coach_id: int, participant_id: int):
    with factory() as db:
        return create_session_prep(
            SessionPrepCreate(
                participant_id=participant_id,
                session_at=datetime.now(timezone.utc) + timedelta(days=7),
            ),
            db=db,
            current_user=db.get(User, coach_id),
        )


def _parallel(call, args) -> list[int]:
    """Run `call` for every argument at the same moment and return HTTP statuses."""
    barrier = Barrier(len(args), timeout=10)

    def run(arg):
        barrier.wait()
        try:
            call(arg)
            return 200
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(len(args)) as pool:
        return sorted(pool.map(run, args))


def test_coach_limit_holds_for_parallel_invites(pg_session_factory, monkeypatch):
    monkeypatch.setattr(settings, "session_prep_daily_limit_coach", 4)
    coach_id, ids = _seed(pg_session_factory, WORKERS)
    statuses = _parallel(lambda pid: _invite(pg_session_factory, coach_id, pid), ids)
    assert statuses == [200] * 4 + [429] * (WORKERS - 4)
    with pg_session_factory() as db:
        assert db.query(SessionPrepSend).count() == 4


def test_parallel_invites_for_one_person_leave_one_live_link(pg_session_factory):
    coach_id, (pid,) = _seed(pg_session_factory, 1)
    statuses = _parallel(lambda _: _invite(pg_session_factory, coach_id, pid), range(WORKERS))
    assert statuses == [200] * 3 + [429] * (WORKERS - 3)
    with pg_session_factory() as db:
        assert db.query(SessionPrep).filter(SessionPrep.revoked_at.is_(None)).count() == 1


def test_parallel_resends_send_once(pg_session_factory):
    coach_id, (pid,) = _seed(pg_session_factory, 1)
    prep_id = _invite(pg_session_factory, coach_id, pid)["id"]
    with pg_session_factory() as db:
        db.get(SessionPrep, prep_id).last_sent_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    def resend(_):
        with pg_session_factory() as db:
            resend_session_prep(prep_id, db=db, current_user=db.get(User, coach_id))

    assert _parallel(resend, range(WORKERS)) == [200] + [429] * (WORKERS - 1)


def _talents(factory) -> dict[str, int]:
    rankings = {f"talent-{rank}": rank for rank in range(1, 35)}
    with factory() as db:
        db.add_all(Talent(code=code, domain=GallupDomain.EXECUTING) for code in rankings)
        db.commit()
    return rankings


def test_parallel_confirms_save_one_report(pg_session_factory, monkeypatch):
    coach_id, (pid,) = _seed(pg_session_factory, 1)
    rankings = _talents(pg_session_factory)
    monkeypatch.setattr(prepare, "extract_gallup_rankings", lambda _: (rankings, 0, GallupPersonInfo()))
    token = _invite(pg_session_factory, coach_id, pid)["link"].split("#", 1)[1]

    def confirm(_):
        with pg_session_factory() as db:
            prepare._process_report(db, token, b"%PDF-", True)

    assert _parallel(confirm, range(WORKERS)) == [200] + [409] * (WORKERS - 1)
    with pg_session_factory() as db:
        assert db.query(UserTalent).filter(UserTalent.user_id == pid).count() == 34


@pytest.mark.parametrize("rival", ["email_change", "new_invite"])
def test_saving_a_report_does_not_deadlock(pg_session_factory, monkeypatch, rival):
    coach_id, (pid,) = _seed(pg_session_factory, 1)
    rankings = _talents(pg_session_factory)
    token = _invite(pg_session_factory, coach_id, pid)["link"].split("#", 1)[1]
    monkeypatch.setattr(prepare, "extract_gallup_rankings", lambda _: (rankings, 0, GallupPersonInfo()))
    profile_locked = Event()
    real_load = prepare.load_talents

    def slow_load(*args):
        profile_locked.set()
        time.sleep(0.5)  # the rival now queues behind the locked profile
        return real_load(*args)

    monkeypatch.setattr(prepare, "load_talents", slow_load)

    def save_report():
        with pg_session_factory() as db:
            prepare._process_report(db, token, b"%PDF-", True)

    def run_rival():
        assert profile_locked.wait(10)
        if rival == "new_invite":
            _invite(pg_session_factory, coach_id, pid)
            return
        with pg_session_factory() as db:
            update_user(
                pid, UserUpdate(email="new@example.com"), db=db, current_user=db.get(User, coach_id)
            )

    with ThreadPoolExecutor(2) as pool:
        for future in [pool.submit(save_report), pool.submit(run_rival)]:
            future.result(timeout=20)
    with pg_session_factory() as db:
        assert db.query(UserTalent).filter(UserTalent.user_id == pid).count() == 34
        assert resolve_active_prep(db, token) is None


@pytest.mark.parametrize("how", ["delete", "merge"])
def test_removed_profile_takes_its_invites_along(pg_session_factory, how):
    coach_id, (pid, other_id) = _seed(pg_session_factory, 2)
    token = _invite(pg_session_factory, coach_id, pid)["link"].split("#", 1)[1]
    with pg_session_factory() as db:
        ghost = db.get(User, pid)
        if how == "delete":
            db.delete(ghost)
        else:
            perform_smart_replace(
                db, db.get(User, coach_id), ghost, db.get(User, other_id), is_pending_ghost=True
            )
        db.commit()
    with pg_session_factory() as db:
        assert db.get(User, pid) is None
        assert db.query(SessionPrep).count() == 0
        assert resolve_active_prep(db, token) is None
        assert db.query(SessionPrepSend).count() == 1
