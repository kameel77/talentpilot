"""Tests for KAM-538: user_teams (user_id, team_id) uniqueness migration and IntegrityError handling."""
import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from auth import create_access_token, hash_password
from models import Organization, Team, User, UserRole, user_teams


_MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "h8c9d0e1f2a3_add_unique_constraint_user_teams.py"
)


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("user_teams_unique_migration", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration = _load_migration_module()


def _create_pre_migration_schema(engine: sa.Engine) -> None:
    """Create minimal tables matching pre-KAM-538 schema (user_teams nullable, no unique constraint)."""
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                CREATE TABLE organizations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(255) NOT NULL
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email VARCHAR(255) NOT NULL,
                    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """
                CREATE TABLE teams (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name VARCHAR(255) NOT NULL,
                    organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """
                CREATE TABLE user_teams (
                    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                    team_id INTEGER REFERENCES teams(id) ON DELETE CASCADE
                )
                """
            )
        )


def _run_migration_step(engine: sa.Engine, fn) -> None:
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    with engine.connect() as connection:
        ctx = MigrationContext.configure(connection)
        with Operations.context(ctx):
            fn()
        connection.commit()


def test_migration_deduplicates_and_supports_up_down_sqlite(tmp_path):
    """Upgrade removes NULL/duplicate rows & adds unique constraint; downgrade reverts cleanly."""
    db_path = tmp_path / "scratch_user_teams.db"
    engine = create_engine(f"sqlite:///{db_path}")
    try:
        _create_pre_migration_schema(engine)
        with engine.begin() as conn:
            conn.execute(sa.text("INSERT INTO organizations (id, name) VALUES (1, 'Org')"))
            conn.execute(sa.text("INSERT INTO users (id, email, organization_id) VALUES (1, 'a@x.pl', 1), (2, 'b@x.pl', 1)"))
            conn.execute(sa.text("INSERT INTO teams (id, name, organization_id) VALUES (10, 'Team A', 1), (20, 'Team B', 1)"))
            # Seed duplicates + distinct row + malformed NULL row
            conn.execute(
                sa.text(
                    "INSERT INTO user_teams (user_id, team_id) VALUES "
                    "(1, 10), (1, 10), (1, 10), (2, 10), (1, 20), (NULL, 10)"
                )
            )

        _run_migration_step(engine, migration.upgrade)

        inspector = inspect(engine)
        uq_names = {c["name"] for c in inspector.get_unique_constraints("user_teams")}
        assert "uq_user_teams_user_team" in uq_names
        cols = {c["name"]: c for c in inspector.get_columns("user_teams")}
        assert cols["user_id"]["nullable"] is False
        assert cols["team_id"]["nullable"] is False

        with engine.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT user_id, team_id FROM user_teams ORDER BY user_id, team_id")
            ).fetchall()
            assert rows == [(1, 10), (1, 20), (2, 10)]

        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(sa.text("INSERT INTO user_teams (user_id, team_id) VALUES (1, 10)"))

        # Downgrade must revert constraint and nullability
        _run_migration_step(engine, migration.downgrade)

        inspector_after_down = inspect(engine)
        uq_names_down = {c["name"] for c in inspector_after_down.get_unique_constraints("user_teams")}
        assert "uq_user_teams_user_team" not in uq_names_down
        cols_down = {c["name"]: c for c in inspector_after_down.get_columns("user_teams")}
        assert cols_down["user_id"]["nullable"] is True
        assert cols_down["team_id"]["nullable"] is True

        # Re-upgrade works cleanly as well
        _run_migration_step(engine, migration.upgrade)
        inspector_reup = inspect(engine)
        assert "uq_user_teams_user_team" in {
            c["name"] for c in inspector_reup.get_unique_constraints("user_teams")
        }
    finally:
        engine.dispose()


def _seed_add_member_fixture(db_session):
    org = Organization(name="Race Org", is_workspace=False)
    db_session.add(org)
    db_session.flush()
    team = Team(name="Race Team", organization_id=org.id)
    db_session.add(team)
    db_session.flush()

    admin = User(
        email="admin@race.pl",
        hashed_password=hash_password("secret-pass-123"),
        full_name="Race Admin",
        role=UserRole.ADMIN,
        is_active=True,
        is_ghost=False,
        organization_id=org.id,
    )
    target = User(
        email="target@race.pl",
        hashed_password=hash_password("secret-pass-123"),
        full_name="Race Target",
        role=UserRole.USER,
        is_active=True,
        is_ghost=False,
        organization_id=org.id,
    )
    db_session.add_all([admin, target])
    db_session.commit()
    db_session.refresh(admin)
    db_session.refresh(target)
    db_session.refresh(team)
    token = create_access_token(data={"sub": str(admin.id), "role": admin.role.value})
    return team, target, {"Authorization": f"Bearer {token}"}


def test_add_team_member_returns_200_idempotent_on_integrity_error_race(client, db_session):
    """If a concurrent request inserts (user_id, team_id) before commit, IntegrityError maps to 200 already_member=True."""
    team, target, headers = _seed_add_member_fixture(db_session)

    original_commit = db_session.commit
    simulated_once = False

    def racing_commit():
        nonlocal simulated_once
        if not simulated_once:
            simulated_once = True
            # Undo ORM pending insert in this session, persist row as if another request won,
            # then raise IntegrityError just like a concurrent unique constraint violation.
            db_session.rollback()
            db_session.execute(
                user_teams.insert().values(user_id=target.id, team_id=team.id)
            )
            original_commit()
            raise IntegrityError("INSERT INTO user_teams", {}, Exception("UNIQUE constraint failed"))
        return original_commit()

    with patch.object(db_session, "commit", side_effect=racing_commit):
        res = client.post(
            f"/api/teams/{team.id}/members",
            headers=headers,
            json={"user_id": target.id},
        )

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["already_member"] is True
    assert body["message"] == "User is already a member of this team"
    assert body["user"] == {
        "id": target.id,
        "full_name": "Race Target",
        "email": "target@race.pl",
    }

    count = (
        db_session.query(user_teams)
        .filter(user_teams.c.user_id == target.id, user_teams.c.team_id == team.id)
        .count()
    )
    assert count == 1


def test_add_team_member_reraises_unrelated_integrity_error(client, db_session):
    """IntegrityError when membership row does NOT exist must not be masked as 200 already_member."""
    team, target, headers = _seed_add_member_fixture(db_session)

    def failing_commit():
        raise IntegrityError("INSERT INTO user_teams", {}, Exception("FOREIGN KEY constraint failed"))

    with patch.object(db_session, "commit", side_effect=failing_commit):
        with pytest.raises(IntegrityError):
            client.post(
                f"/api/teams/{team.id}/members",
                headers=headers,
                json={"user_id": target.id},
            )
