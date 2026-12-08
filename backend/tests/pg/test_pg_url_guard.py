"""Tests for TEST_POSTGRES_URL safety guard (runs on all environments, no PG needed)."""
import pytest
import sqlalchemy as sa

from database import Base
from tests.pg import conftest as pg_conftest


@pytest.mark.parametrize(
    "valid_url",
    [
        "postgresql://postgres@localhost:55432/tp_test",
        "postgresql://postgres@127.0.0.1:55432/tp_test",
        "postgresql://user:pass@127.0.0.1:5432/tp_test_kam522",
        "postgresql+psycopg2://postgres@LOCALHOST:55432/tp_test_ci",
    ],
)
def test_validate_test_postgres_url_accepts_local_tp_test(valid_url):
    assert pg_conftest.validate_test_postgres_url(valid_url) == valid_url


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
        "postgresql://postgres@/tp_test",
        "postgresql://postgres@localhost:55432/talentpilot",
        "postgresql://postgres@localhost:55432/prod_tp_test",
        "postgresql://postgres@localhost:55432/",
        "postgresql://postgres@localhost:55432",
        "postgresql://postgres@localhost:55432/tp_test?host=/var/run/postgresql",
        "postgresql://postgres@localhost:55432/tp_test?dbname=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?DBNAME=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?database=talentpilot",
        "postgresql://postgres@localhost:55432/tp_test?hostaddr=204.168.226.1",
        "postgresql://postgres@localhost:55432/tp_test?service=prod",
    ],
)
def test_validate_test_postgres_url_rejects_unsafe_targets(unsafe_url):
    with pytest.raises(ValueError):
        pg_conftest.validate_test_postgres_url(unsafe_url)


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
