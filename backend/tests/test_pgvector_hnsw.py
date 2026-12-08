"""Tests for HNSW pgvector migration and retrieve_knowledge max_cosine_distance cutoff (KAM-509)."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from pgvector.sqlalchemy import Vector
import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from config import settings
from models import AppSetting, KnowledgeItem, UserQuery
from services.assistant_service import (
    MAX_COSINE_DISTANCE_DEFAULT,
    _enable_pgvector_iterative_scan,
    find_similar_query,
    retrieve_knowledge,
)


def _load_hnsw_migration():
    mig_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "f6a7b8c9d0e1_add_hnsw_vector_indexes.py"
    )
    spec = importlib.util.spec_from_file_location("mig_f6a7b8c9d0e1", mig_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_alembic_hnsw_migration_sqlite_noop_upgrade_and_downgrade(tmp_path, monkeypatch):
    """Migration f6a7b8c9d0e1 is a clean no-op on non-PostgreSQL dialects (SQLite tests)."""
    db_file = tmp_path / "mig_hnsw.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('e5f6a7b8c9d0')"))

    monkeypatch.setenv("DATABASE_URL", db_url)
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.config_file_name = None  # avoid fileConfig(disable_existing_loggers=True) clobbering caplog
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    monkeypatch.setattr(settings, "database_url", db_url)

    command.upgrade(cfg, "f6a7b8c9d0e1")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "f6a7b8c9d0e1"

    command.downgrade(cfg, "e5f6a7b8c9d0")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "e5f6a7b8c9d0"


def test_alembic_hnsw_migration_emits_pg_indexes_on_postgresql(monkeypatch):
    """On PostgreSQL dialect, upgrade creates and downgrade drops HNSW + scope indexes."""
    mig = _load_hnsw_migration()
    executed_sql: list[str] = []

    monkeypatch.setattr(mig.op, "get_bind", lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
    monkeypatch.setattr(mig.op, "execute", lambda sql: executed_sql.append(str(sql)))

    mig.upgrade()
    assert len(executed_sql) == 3
    assert "ix_knowledge_items_embedding_hnsw" in executed_sql[0]
    assert "USING hnsw (embedding vector_cosine_ops)" in executed_sql[0]
    assert "ix_user_queries_embedding_hnsw" in executed_sql[1]
    assert "USING hnsw (embedding vector_cosine_ops)" in executed_sql[1]
    assert "ix_user_queries_scope" in executed_sql[2]
    assert "(organization_id, target_user_id, language)" in executed_sql[2]

    executed_sql.clear()
    mig.downgrade()
    assert executed_sql == [
        "DROP INDEX IF EXISTS ix_user_queries_scope",
        "DROP INDEX IF EXISTS ix_user_queries_embedding_hnsw",
        "DROP INDEX IF EXISTS ix_knowledge_items_embedding_hnsw",
    ]


def test_models_declare_hnsw_and_scope_indexes_matching_migration():
    """SQLAlchemy models declare the same HNSW and B-tree indexes as migration f6a7b8c9d0e1."""
    ki_indexes = {idx.name for idx in KnowledgeItem.__table__.indexes}
    uq_indexes = {idx.name: idx for idx in UserQuery.__table__.indexes}

    assert "ix_knowledge_items_embedding_hnsw" in ki_indexes
    assert "ix_user_queries_embedding_hnsw" in uq_indexes
    assert "ix_user_queries_scope" in uq_indexes
    assert [col.name for col in uq_indexes["ix_user_queries_scope"].columns] == [
        "organization_id",
        "target_user_id",
        "language",
    ]


class TestPgvectorIterativeScan:
    """Verify SET LOCAL hnsw.iterative_scan runs only on PostgreSQL dialect."""

    def test_enables_strict_order_on_postgresql_for_both_vector_queries(self, monkeypatch):
        executed: list[str] = []
        mock_db = MagicMock()
        mock_db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        mock_db.execute.side_effect = lambda stmt: executed.append(str(stmt))
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.order_by.return_value = chain
        chain.limit.return_value = chain
        chain.all.return_value = []
        chain.first.return_value = None
        mock_db.query.side_effect = lambda model: (executed.append(f"query:{model.__tablename__}"), chain)[1]

        monkeypatch.setattr(
            "services.assistant_service.get_setting",
            lambda _db, key: "8" if key == "rag_top_k" else "0.75",
        )
        monkeypatch.setattr(Vector.comparator_factory, "cosine_distance", lambda self, other: sa.literal(0.1))

        retrieve_knowledge(mock_db, organization_id=1, embedding=[0.1] * 1536, language="pl")
        find_similar_query(
            mock_db,
            organization_id=1,
            embedding=[0.1] * 1536,
            language="pl",
            target_user_id=2,
            user_id=1,
        )

        assert executed == [
            "SET LOCAL hnsw.iterative_scan = strict_order",
            "query:knowledge_items",
            "SET LOCAL hnsw.iterative_scan = strict_order",
            "SET LOCAL hnsw.max_scan_tuples = 1000",
            "query:user_queries",
        ]
        assert mock_db.begin_nested.call_count == 2

    def test_savepoint_fallback_when_guc_unsupported(self, caplog, monkeypatch):
        mock_db = MagicMock()
        mock_db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        savepoint = mock_db.begin_nested.return_value.__enter__.return_value
        mock_db.execute.side_effect = OperationalError(
            "SET LOCAL hnsw.iterative_scan = strict_order", {}, Exception("unrecognized configuration parameter")
        )
        chain = mock_db.query.return_value
        chain.filter.return_value = chain
        chain.order_by.return_value = chain
        chain.limit.return_value = chain
        chain.all.return_value = []

        monkeypatch.setattr(
            "services.assistant_service.get_setting",
            lambda _db, key: "8" if key == "rag_top_k" else "0.75",
        )
        monkeypatch.setattr(Vector.comparator_factory, "cosine_distance", lambda self, other: sa.literal(0.1))

        with caplog.at_level("WARNING"):
            assert retrieve_knowledge(mock_db, organization_id=1, embedding=[0.1] * 1536, language="pl") == []

        mock_db.begin_nested.assert_called_once()
        savepoint.rollback.assert_called_once()
        assert "hnsw.iterative_scan" in caplog.text

    def test_begin_nested_flush_error_is_not_swallowed(self):
        mock_db = MagicMock()
        mock_db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        mock_db.begin_nested.side_effect = IntegrityError("INSERT", {}, Exception("duplicate key"))

        with pytest.raises(IntegrityError):
            _enable_pgvector_iterative_scan(mock_db)

    def test_skips_set_local_on_sqlite(self, db_session, test_organization, monkeypatch):
        executed_set_local: list[str] = []
        orig_execute = db_session.execute

        def spy_execute(stmt, *args, **kwargs):
            sql_text = str(stmt)
            if "hnsw.iterative_scan" in sql_text:
                executed_set_local.append(sql_text)
            return orig_execute(stmt, *args, **kwargs)

        monkeypatch.setattr(db_session, "execute", spy_execute)
        monkeypatch.setattr(Vector.comparator_factory, "cosine_distance", lambda self, other: sa.literal(0.0))

        _enable_pgvector_iterative_scan(db_session)
        assert retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl") == []

        with monkeypatch.context() as mp:
            mock_query = MagicMock()
            chain = mock_query.return_value
            chain.filter.return_value = chain
            chain.order_by.return_value = chain
            chain.first.return_value = None
            mp.setattr(db_session, "query", mock_query)
            assert (
                find_similar_query(
                    db_session,
                    test_organization.id,
                    [0.1] * 1536,
                    "pl",
                    target_user_id=1,
                    user_id=1,
                )
                is None
            )

        assert executed_set_local == []


class TestRetrieveKnowledgeCutoff:
    def _seed_items(self, db_session, org_id: int) -> None:
        for title in ("near", "boundary", "far"):
            db_session.add(
                KnowledgeItem(
                    organization_id=org_id,
                    title=title,
                    content=f"Content for {title}",
                    section="methodology",
                    language="pl",
                    is_active=True,
                    embedding=[0.1] * 1536,
                )
            )
        db_session.commit()

    def _patch_distance(self, monkeypatch):
        distance_case = sa.case(
            (KnowledgeItem.title == "near", 0.20),
            (KnowledgeItem.title == "boundary", 0.75),
            else_=0.95,
        )
        monkeypatch.setattr(Vector.comparator_factory, "cosine_distance", lambda self, other: distance_case)

    def test_default_cutoff_filters_distant_noise(self, db_session, test_organization, monkeypatch):
        self._seed_items(db_session, test_organization.id)
        self._patch_distance(monkeypatch)

        results = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl")
        assert [item.title for item in results] == ["near", "boundary"]

    def test_explicit_and_setting_cutoff_overrides(self, db_session, test_organization, monkeypatch):
        self._seed_items(db_session, test_organization.id)
        self._patch_distance(monkeypatch)

        # Explicit override stricter than default
        results = retrieve_knowledge(
            db_session, test_organization.id, [0.1] * 1536, "pl", max_cosine_distance=0.50
        )
        assert [item.title for item in results] == ["near"]

        # AppSetting override
        db_session.add(AppSetting(key="rag_max_cosine_distance", value="0.50"))
        db_session.commit()
        results_from_setting = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl")
        assert [item.title for item in results_from_setting] == ["near"]

    def test_invalid_setting_and_override_fall_back_to_default(self, db_session, test_organization, monkeypatch):
        self._seed_items(db_session, test_organization.id)
        self._patch_distance(monkeypatch)

        assert MAX_COSINE_DISTANCE_DEFAULT == 0.75

        for bad_setting in ("not-a-number", "0", "-0.2", "2.5"):
            setting = db_session.query(AppSetting).filter_by(key="rag_max_cosine_distance").first()
            if setting:
                setting.value = bad_setting
            else:
                db_session.add(AppSetting(key="rag_max_cosine_distance", value=bad_setting))
            db_session.commit()
            results = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl")
            assert [item.title for item in results] == ["near", "boundary"]

        for bad_override in ("bad", 0.0, -0.5, 2.5, True, float("nan"), float("inf")):
            results = retrieve_knowledge(
                db_session,
                test_organization.id,
                [0.1] * 1536,
                "pl",
                max_cosine_distance=bad_override,  # type: ignore[arg-type]
            )
            assert [item.title for item in results] == ["near", "boundary"]

        # Invalid override should fall back to AppSetting before code default
        setting = db_session.query(AppSetting).filter_by(key="rag_max_cosine_distance").first()
        setting.value = "0.50"
        db_session.commit()
        results = retrieve_knowledge(
            db_session,
            test_organization.id,
            [0.1] * 1536,
            "pl",
            max_cosine_distance=-1.0,
        )
        assert [item.title for item in results] == ["near"]
