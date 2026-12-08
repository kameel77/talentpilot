"""Tests for HNSW pgvector migration and retrieve_knowledge max_cosine_distance cutoff (KAM-509)."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from pgvector.sqlalchemy import Vector

from config import settings
from models import AppSetting, KnowledgeItem
from services.assistant_service import MAX_COSINE_DISTANCE_DEFAULT, retrieve_knowledge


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
    """On PostgreSQL dialect, upgrade creates and downgrade drops HNSW cosine indexes."""
    mig = _load_hnsw_migration()
    executed_sql: list[str] = []

    monkeypatch.setattr(mig.op, "get_bind", lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
    monkeypatch.setattr(mig.op, "execute", lambda sql: executed_sql.append(str(sql)))

    mig.upgrade()
    assert len(executed_sql) == 2
    assert "ix_knowledge_items_embedding_hnsw" in executed_sql[0]
    assert "USING hnsw (embedding vector_cosine_ops)" in executed_sql[0]
    assert "ix_user_queries_embedding_hnsw" in executed_sql[1]
    assert "USING hnsw (embedding vector_cosine_ops)" in executed_sql[1]

    executed_sql.clear()
    mig.downgrade()
    assert executed_sql == [
        "DROP INDEX IF EXISTS ix_user_queries_embedding_hnsw",
        "DROP INDEX IF EXISTS ix_knowledge_items_embedding_hnsw",
    ]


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

    def test_invalid_setting_falls_back_to_default(self, db_session, test_organization, monkeypatch):
        self._seed_items(db_session, test_organization.id)
        self._patch_distance(monkeypatch)

        db_session.add(AppSetting(key="rag_max_cosine_distance", value="not-a-number"))
        db_session.commit()

        assert MAX_COSINE_DISTANCE_DEFAULT == 0.75
        results = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl")
        assert [item.title for item in results] == ["near", "boundary"]
