"""PostgreSQL integration tests for KAM-538: user_teams uniqueness and concurrent add_team_member."""
import importlib.util
from pathlib import Path
import threading

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from auth import create_access_token, hash_password
from database import get_db
from main import app
from models import Organization, Team, User, UserRole, user_teams


_MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "alembic"
    / "versions"
    / "h8c9d0e1f2a3_add_unique_constraint_user_teams.py"
)


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("user_teams_unique_pg_migration", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration = _load_migration_module()


def _run_migration_step(engine: sa.Engine, fn) -> None:
    with engine.connect() as connection:
        ctx = MigrationContext.configure(connection)
        with Operations.context(ctx):
            fn()
        connection.commit()


@pytest.mark.postgres
def test_pg_migration_up_down_deduplicates_user_teams(pg_engine, pg_session_factory):
    """On PostgreSQL, downgrade -> insert duplicates/NULL -> upgrade deduplicates and enforces unique constraint."""
    session = pg_session_factory()
    try:
        org = Organization(name="PG Mig Org")
        session.add(org)
        session.flush()
        user = User(
            email="pg-mig@example.com",
            hashed_password=hash_password("testpassword123"),
            full_name="PG Mig User",
            role=UserRole.USER,
            organization_id=org.id,
        )
        team = Team(name="PG Mig Team", organization_id=org.id)
        session.add_all([user, team])
        session.commit()
        user_id, team_id = user.id, team.id
    finally:
        session.close()

    try:
        _run_migration_step(pg_engine, migration.downgrade)

        inspector_down = sa.inspect(pg_engine)
        uq_down = {c["name"] for c in inspector_down.get_unique_constraints("user_teams")}
        assert "uq_user_teams_user_team" not in uq_down
        cols_down = {c["name"]: c for c in inspector_down.get_columns("user_teams")}
        assert cols_down["user_id"]["nullable"] is True
        assert cols_down["team_id"]["nullable"] is True

        # Insert duplicate rows and a NULL row in pre-migration state
        with pg_engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO user_teams (user_id, team_id) VALUES "
                    "(:uid, :tid), (:uid, :tid), (:uid, :tid), (NULL, :tid)"
                ),
                {"uid": user_id, "tid": team_id},
            )

        _run_migration_step(pg_engine, migration.upgrade)

        inspector_up = sa.inspect(pg_engine)
        uq_up = {c["name"] for c in inspector_up.get_unique_constraints("user_teams")}
        assert "uq_user_teams_user_team" in uq_up
        cols_up = {c["name"]: c for c in inspector_up.get_columns("user_teams")}
        assert cols_up["user_id"]["nullable"] is False
        assert cols_up["team_id"]["nullable"] is False

        with pg_engine.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT user_id, team_id FROM user_teams")
            ).fetchall()
            assert rows == [(user_id, team_id)]

        with pytest.raises(IntegrityError):
            with pg_engine.begin() as conn:
                conn.execute(
                    sa.text("INSERT INTO user_teams (user_id, team_id) VALUES (:uid, :tid)"),
                    {"uid": user_id, "tid": team_id},
                )
    finally:
        # Ensure schema is always left in upgraded state for other session tests.
        inspector_final = sa.inspect(pg_engine)
        if "uq_user_teams_user_team" not in {
            c["name"] for c in inspector_final.get_unique_constraints("user_teams")
        }:
            _run_migration_step(pg_engine, migration.upgrade)


@pytest.mark.postgres
def test_pg_concurrent_add_team_member_is_idempotent_without_duplicates(pg_session_factory):
    """Concurrent POST /api/teams/{team_id}/members requests return 200 and insert exactly 1 row."""
    num_workers = 12
    session = pg_session_factory()
    try:
        org = Organization(name="PG Race Org", is_workspace=False)
        session.add(org)
        session.flush()
        team = Team(name="PG Race Team", organization_id=org.id)
        session.add(team)
        session.flush()

        admin = User(
            email="pg-admin@example.com",
            hashed_password=hash_password("testpassword123"),
            full_name="PG Admin",
            role=UserRole.ADMIN,
            is_active=True,
            is_ghost=False,
            organization_id=org.id,
        )
        target = User(
            email="pg-target@example.com",
            hashed_password=hash_password("testpassword123"),
            full_name="PG Target",
            role=UserRole.USER,
            is_active=True,
            is_ghost=False,
            organization_id=org.id,
        )
        session.add_all([admin, target])
        session.commit()

        team_id = team.id
        target_id = target.id
        headers = {
            "Authorization": f"Bearer {create_access_token({'sub': str(admin.id), 'role': admin.role.value})}"
        }
    finally:
        session.close()

    def override_get_db():
        db = pg_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    barrier = threading.Barrier(num_workers, timeout=10)
    results_lock = threading.Lock()
    responses: list[tuple[int, dict]] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            with TestClient(app) as worker_client:
                barrier.wait()
                res = worker_client.post(
                    f"/api/teams/{team_id}/members",
                    headers=headers,
                    json={"user_id": target_id},
                )
                with results_lock:
                    responses.append((res.status_code, res.json()))
        except Exception as exc:  # pragma: no cover - surfaced in assertion
            with results_lock:
                errors.append(exc)

    try:
        threads = [threading.Thread(target=worker, daemon=True) for _ in range(num_workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
            assert not t.is_alive(), "Worker thread timed out"
    finally:
        app.dependency_overrides.clear()

    assert errors == []
    assert len(responses) == num_workers
    assert all(status_code == 200 for status_code, _ in responses), responses
    created_count = sum(1 for _, body in responses if body["already_member"] is False)
    already_count = sum(1 for _, body in responses if body["already_member"] is True)
    assert created_count == 1
    assert already_count == num_workers - 1

    verify_session = pg_session_factory()
    try:
        row_count = (
            verify_session.query(user_teams)
            .filter(
                user_teams.c.user_id == target_id,
                user_teams.c.team_id == team_id,
            )
            .count()
        )
        assert row_count == 1
    finally:
        verify_session.close()
