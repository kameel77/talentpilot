"""Tests for TEST_POSTGRES_URL safety guard (runs on all environments, no PG needed)."""
from types import SimpleNamespace
import pytest
import sqlalchemy as sa
from sqlalchemy.engine import URL

from database import Base
from tests import conftest as root_conftest
from tests.pg import conftest as pg_conftest


@pytest.fixture(autouse=True)
def _clear_libpq_override_env(monkeypatch):
    """Ensure ambient libpq env vars do not pollute unit tests of the URL guard."""
    for env_name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(env_name, raising=False)


@pytest.mark.parametrize(
    ("valid_url", "expected_host", "expected_db"),
    [
        ("postgresql://postgres@localhost:55432/tp_test", "localhost", "tp_test"),
        ("postgresql://postgres@127.0.0.1:55432/tp_test", "127.0.0.1", "tp_test"),
        ("postgresql://user:pass@127.0.0.1:5432/tp_test_kam522", "127.0.0.1", "tp_test_kam522"),
        ("postgresql+psycopg2://postgres@LOCALHOST:55432/tp_test_ci", "LOCALHOST", "tp_test_ci"),
    ],
)
def test_validate_test_postgres_url_accepts_local_tp_test(valid_url, expected_host, expected_db):
    parsed = pg_conftest.validate_test_postgres_url(valid_url)
    assert isinstance(parsed, URL)
    assert parsed.host == expected_host
    assert parsed.database == expected_db


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "",
        "   ",
        "not-a-url",
        "sqlite:///:memory:",
        "postgresql://postgres@37.27.193.161:5432/tp_test",
        "postgresql://postgres@prod.talentpilot.io:5432/tp_test",
        "postgresql://postgres@localhost.evil.com:5432/tp_test",
        "postgresql://postgres@%20localhost:55432/tp_test",
        "postgresql://postgres@/tp_test",
        "postgresql://postgres@localhost:55432/talentpilot",
        "postgresql://postgres@localhost:55432/prod_tp_test",
        "postgresql://postgres@localhost:55432/%20tp_test",
        "postgresql://postgres@localhost:55432/tp_test%20",
        "postgresql://postgres@localhost:55432/tp_test%09",
        "postgresql://postgres@localhost:55432/",
        "postgresql://postgres@localhost:55432",
        "postgresql://postgres@localhost:55432/tp_test?host=/var/run/postgresql",
        "postgresql://postgres@localhost:55432/tp_test?dbname=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?DBNAME=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?database=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?hostaddr=204.168.226.1",
        "postgresql://postgres@localhost:55432/tp_test?service=prod",
        "postgresql://postgres@localhost:55432/tp_test?dsn=host=prod.talentpilot.io",
    ],
)
def test_validate_test_postgres_url_rejects_unsafe_targets(unsafe_url):
    with pytest.raises(ValueError):
        pg_conftest.validate_test_postgres_url(unsafe_url)


@pytest.mark.parametrize("env_var", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"])
def test_validate_test_postgres_url_rejects_libpq_env_overrides(monkeypatch, env_var):
    monkeypatch.setenv(env_var, "override_value")
    with pytest.raises(ValueError, match=env_var):
        pg_conftest.validate_test_postgres_url("postgresql://postgres@127.0.0.1:55432/tp_test")


def test_create_pg_test_engine_passes_validated_url_object_and_timeouts(monkeypatch):
    captured = {}

    def fake_create_engine(url_arg, **kwargs):
        captured["url"] = url_arg
        captured["kwargs"] = kwargs
        return "FAKE_ENGINE"

    monkeypatch.setattr(sa, "create_engine", fake_create_engine)
    res = pg_conftest.create_pg_test_engine("postgresql://postgres@127.0.0.1:55432/tp_test")

    assert res == "FAKE_ENGINE"
    assert isinstance(captured["url"], URL)
    assert captured["url"].database == "tp_test"
    assert "lock_timeout=10000" in captured["kwargs"]["connect_args"]["options"]
    assert "statement_timeout=15000" in captured["kwargs"]["connect_args"]["options"]


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "postgresql://postgres@prod-db.internal:5432/tp_test",
        "postgresql://postgres@localhost:55432/talentpilot",
    ],
)
def test_pg_engine_fixture_refuses_unsafe_url_before_connect_or_drop_all(monkeypatch, unsafe_url):
    create_engine_called = False
    drop_all_called = False

    def fake_create_engine(*args, **kwargs):
        nonlocal create_engine_called
        create_engine_called = True
        raise AssertionError("create_engine must not be called for unsafe TEST_POSTGRES_URL")

    def fake_drop_all(*args, **kwargs):
        nonlocal drop_all_called
        drop_all_called = True
        raise AssertionError("drop_all must not be called for unsafe TEST_POSTGRES_URL")

    monkeypatch.setenv("TEST_POSTGRES_URL", unsafe_url)
    monkeypatch.setattr(sa, "create_engine", fake_create_engine)
    monkeypatch.setattr(Base.metadata, "drop_all", fake_drop_all)

    gen = pg_conftest.pg_engine.__wrapped__()
    with pytest.raises(ValueError):
        next(gen)

    assert not create_engine_called
    assert not drop_all_called


@pytest.mark.parametrize(
    ("connected_db", "server_addr"),
    [
        ("talentpilot", "127.0.0.1"),
        ("tp_test", "204.168.226.1"),
        ("tp_test", "10.0.0.5"),
    ],
)
def test_pg_engine_fixture_aborts_before_drop_all_if_connected_target_is_unsafe(
    monkeypatch, connected_db, server_addr
):
    drop_all_called = False
    disposed = False

    class FakeResult:
        def one(self):
            return (connected_db, server_addr)

    class FakeConn:
        def execute(self, stmt):
            return FakeResult()

    class FakeCtx:
        def __enter__(self):
            return FakeConn()

        def __exit__(self, exc_type, exc, tb):
            return False

    class FakeEngine:
        def begin(self):
            return FakeCtx()

        def dispose(self):
            nonlocal disposed
            disposed = True

    def fake_drop_all(*args, **kwargs):
        nonlocal drop_all_called
        drop_all_called = True

    monkeypatch.setenv("TEST_POSTGRES_URL", "postgresql://postgres@127.0.0.1:55432/tp_test")
    monkeypatch.setattr(pg_conftest, "create_pg_test_engine", lambda _url: FakeEngine())
    monkeypatch.setattr(Base.metadata, "drop_all", fake_drop_all)

    gen = pg_conftest.pg_engine.__wrapped__()
    with pytest.raises(RuntimeError):
        next(gen)

    assert not drop_all_called
    assert disposed


@pytest.mark.parametrize(
    ("connected_db", "server_addr"),
    [
        ("tp_test", "127.0.0.1"),
        ("tp_test_local", "::1"),
        ("tp_test", None),
    ],
)
def test_verify_connected_postgres_target_accepts_loopback_and_socket(connected_db, server_addr):
    fake_conn = SimpleNamespace(
        execute=lambda _stmt: SimpleNamespace(one=lambda: (connected_db, server_addr))
    )
    pg_conftest._verify_connected_postgres_target(fake_conn)


def test_pytest_runtest_setup_uses_closest_marker_postgres(monkeypatch):
    monkeypatch.delenv("TEST_POSTGRES_URL", raising=False)
    pg_item = SimpleNamespace(get_closest_marker=lambda name: object() if name == "postgres" else None)
    normal_item = SimpleNamespace(get_closest_marker=lambda name: None)

    root_conftest.pytest_runtest_setup(normal_item)
    with pytest.raises(pytest.skip.Exception):
        root_conftest.pytest_runtest_setup(pg_item)

    monkeypatch.setenv("TEST_POSTGRES_URL", "postgresql://postgres@127.0.0.1:55432/tp_test")
    root_conftest.pytest_runtest_setup(pg_item)
