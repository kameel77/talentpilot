"""PostgreSQL + pgvector integration test fixtures and URL safety guard."""
import ipaddress
import os
import re
import pytest
import sqlalchemy as sa
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import sessionmaker

from database import Base

# Ensure all SQLAlchemy models are registered on Base.metadata before create_all.
import models  # noqa: F401

_ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1"})
_REQUIRED_DB_PREFIX = "tp_test"
_FORBIDDEN_QUERY_KEYS = frozenset({"host", "hostaddr", "dbname", "database", "service", "dsn"})
_FORBIDDEN_ENV_VARS = ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")


def validate_test_postgres_url(raw_url: str) -> URL:
    """Validate that TEST_POSTGRES_URL targets a local tp_test* PostgreSQL DB.

    Refuses any non-PostgreSQL, non-localhost, or non-tp_test* URL, libpq
    query/env target overrides, or whitespace-padded database/host names so
    ``Base.metadata.drop_all`` can never run against dev/staging/prod data.
    """
    active_env_overrides = [var for var in _FORBIDDEN_ENV_VARS if var in os.environ]
    if active_env_overrides:
        raise ValueError(
            f"Refusing to run PostgreSQL tests while libpq env override(s) "
            f"{active_env_overrides!r} are set."
        )

    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise ValueError("TEST_POSTGRES_URL must not be empty.")

    try:
        parsed = make_url(cleaned)
    except (ArgumentError, ValueError) as exc:
        raise ValueError(f"Invalid TEST_POSTGRES_URL: {exc}") from exc

    if parsed.get_backend_name() != "postgresql":
        raise ValueError(
            f"TEST_POSTGRES_URL must use a postgresql dialect, got {parsed.drivername!r}."
        )

    host = parsed.host or ""
    if host != host.strip() or host.lower() not in _ALLOWED_HOSTS:
        raise ValueError(
            f"Refusing TEST_POSTGRES_URL with host {parsed.host!r}: "
            f"only {sorted(_ALLOWED_HOSTS)} are allowed."
        )

    # Guard against libpq/SQLAlchemy query overrides (?dbname=, ?hostaddr=, ?service=, ?host=, ?dsn=).
    forbidden_found = [
        key for key in parsed.query.keys() if key.strip().lower() in _FORBIDDEN_QUERY_KEYS
    ]
    if forbidden_found:
        raise ValueError(
            f"Refusing TEST_POSTGRES_URL with forbidden query parameter(s) {forbidden_found!r}: "
            "connection target overrides in query string are not allowed."
        )

    db_name = parsed.database or ""
    if not re.fullmatch(r"tp_test[A-Za-z0-9_-]*", db_name):
        raise ValueError(
            f"Refusing TEST_POSTGRES_URL with database {parsed.database!r}: "
            f"database name must match ^tp_test[A-Za-z0-9_-]*$."
        )

    return parsed


def create_pg_test_engine(raw_url: str) -> sa.Engine:
    """Validate URL and build a SQLAlchemy Engine sized for concurrency tests."""
    validated_url = validate_test_postgres_url(raw_url)
    return sa.create_engine(
        validated_url,
        pool_size=40,
        max_overflow=0,
        pool_pre_ping=True,
        connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=15000"},
    )


def _verify_connected_postgres_target(conn: sa.Connection) -> None:
    """Verify server-side after connect that DB and peer address are local test targets."""
    current_db, server_addr = conn.execute(
        sa.text("SELECT current_database(), host(inet_server_addr())")
    ).one()
    if not (current_db or "").startswith(_REQUIRED_DB_PREFIX):
        raise RuntimeError(
            f"Refusing to run PG tests on connected database {current_db!r}: "
            f"expected name starting with {_REQUIRED_DB_PREFIX!r}."
        )
    if server_addr is not None and not ipaddress.ip_address(server_addr).is_loopback:
        raise RuntimeError(
            f"Refusing to run PG tests on non-loopback server address {server_addr!r}."
        )


def _truncate_all_tables(engine: sa.Engine) -> None:
    """Truncate all model tables between tests while preserving schema/extensions."""
    table_names = [f'"{table.name}"' for table in Base.metadata.sorted_tables]
    if not table_names:
        return
    stmt = f"TRUNCATE TABLE {', '.join(table_names)} RESTART IDENTITY CASCADE"
    with engine.begin() as conn:
        conn.execute(sa.text(stmt))


@pytest.fixture(scope="session")
def pg_engine():
    """Session-scoped PostgreSQL engine with pgvector enabled and clean schema."""
    raw_url = os.environ.get("TEST_POSTGRES_URL", "").strip()
    if not raw_url:
        pytest.skip("TEST_POSTGRES_URL is not set — skipping PostgreSQL integration test")

    engine = create_pg_test_engine(raw_url)
    setup_complete = False
    try:
        with engine.begin() as conn:
            _verify_connected_postgres_target(conn)
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        setup_complete = True
        yield engine
    finally:
        try:
            if setup_complete:
                Base.metadata.drop_all(bind=engine)
        finally:
            engine.dispose()


@pytest.fixture(scope="function")
def pg_session_factory(pg_engine):
    """Return a sessionmaker bound to pg_engine and clean all tables after each test."""
    factory = sessionmaker(autocommit=False, autoflush=False, bind=pg_engine)
    try:
        yield factory
    finally:
        _truncate_all_tables(pg_engine)
