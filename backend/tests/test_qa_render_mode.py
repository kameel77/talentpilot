"""Tests for persistent GeneratedAnswer.render_mode (KAM-507 / S0.3) and team UI RBAC."""
import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import sessionmaker

import routers.qa as qa_router
from auth import create_access_token, hash_password
from config import settings
from models import (
    GallupDomain,
    GeneratedAnswer,
    KnowledgeItem,
    Organization,
    Talent,
    TalentTranslation,
    Team,
    User,
    UserRole,
    UserQuery,
    UserTalent,
)
from services.assistant_service import normalize_render_mode, retrieve_instruction


def _auth_headers(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {"Authorization": f"Bearer {token}"}


def _seed_user_with_talent(db_session, *, role: UserRole = UserRole.USER) -> tuple[Organization, User]:
    org = Organization(name="RenderMode Org")
    db_session.add(org)
    db_session.flush()

    talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
    db_session.add(talent)
    db_session.flush()
    db_session.add(
        TalentTranslation(
            talent_id=talent.id,
            language="pl",
            name="Osiąganie",
            short_description="Opis",
            description="Długi opis",
        )
    )

    user = User(
        email=f"{role.value}@rendermode.test",
        hashed_password=hash_password("password123"),
        full_name="Test User",
        role=role,
        is_superadmin=False,
        is_active=True,
        organization_id=org.id,
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(UserTalent(user_id=user.id, talent_id=talent.id, rank=1))
    db_session.commit()
    db_session.refresh(org)
    db_session.refresh(user)
    return org, user


def _patch_qa_pipeline(monkeypatch, db_session, *, render_mode: str, answer_text: str):
    test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
    monkeypatch.setattr(qa_router, "SessionLocal", test_session_factory)
    monkeypatch.setattr("routers.qa.get_embedding", lambda _db, _q: [0.1] * 1536)
    monkeypatch.setattr("routers.qa.retrieve_knowledge", lambda _db, _org_id, _emb, _lang: [])
    monkeypatch.setattr("routers.qa.classify_intent", lambda _db, _q, _lang: "freeform_intent")
    monkeypatch.setattr("routers.qa.retrieve_instruction", lambda _db, _intent, _lang: ("inst", render_mode))
    monkeypatch.setattr(
        "routers.qa.generate_answer",
        lambda _db, _q, _talents, _kb, _lang, instruction_content=None, messages_override=None, **_kwargs: (answer_text, "test-model"),
    )
    monkeypatch.setattr(
        "routers.qa.stream_answer_chunks",
        lambda _model, _msgs, temperature=0.4: iter([answer_text]),
    )


class TestQARenderModePersistence:
    def test_sync_query_freeform_persists_render_mode_in_history(self, client, db_session, monkeypatch):
        _, user = _seed_user_with_talent(db_session)
        freeform_text = "To jest swobodna odpowiedź bez sekcji Talent/Kompetencja/Akcja."
        _patch_qa_pipeline(monkeypatch, db_session, render_mode="freeform", answer_text=freeform_text)

        resp = client.post(
            "/api/v1/qa/query",
            json={"question": "Jak rozmawiać 1:1?", "context": "self", "language": "pl"},
            headers=_auth_headers(user),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["render_mode"] == "freeform"

        saved = db_session.query(GeneratedAnswer).filter(GeneratedAnswer.id == body["answer_id"]).first()
        assert saved is not None
        assert saved.render_mode == "freeform"

        hist_resp = client.get("/api/v1/qa/history", headers=_auth_headers(user))
        assert hist_resp.status_code == 200
        items = hist_resp.json()
        assert len(items) == 1
        assert items[0]["render_mode"] == "freeform"
        assert items[0]["answer_raw"] == freeform_text
        assert items[0]["answer"]["fallback"] is False

    def test_stream_query_freeform_persists_render_mode_in_history(self, client, db_session, monkeypatch):
        _, user = _seed_user_with_talent(db_session)
        freeform_text = "Swobodny tekst ze streamingu bez struktury."
        _patch_qa_pipeline(monkeypatch, db_session, render_mode="freeform", answer_text=freeform_text)

        resp = client.post(
            "/api/v1/qa/query/stream",
            json={"question": "Porada na spotkanie?", "context": "self", "language": "pl"},
            headers=_auth_headers(user),
        )
        assert resp.status_code == 200
        assert '"render_mode": "freeform"' in resp.text

        saved = db_session.query(GeneratedAnswer).first()
        assert saved is not None
        assert saved.render_mode == "freeform"

        hist_resp = client.get("/api/v1/qa/history", headers=_auth_headers(user))
        assert hist_resp.status_code == 200
        items = hist_resp.json()
        assert len(items) == 1
        assert items[0]["render_mode"] == "freeform"
        assert items[0]["answer"]["fallback"] is False

    def test_sync_query_structured_parses_structured_in_history(self, client, db_session, monkeypatch):
        _, user = _seed_user_with_talent(db_session)
        structured_text = (
            "Talent: Osiąganie\n"
            "Kompetencja: Dowożenie celów\n"
            "Akcja:\n"
            "1) Ustal jasny termin."
        )
        _patch_qa_pipeline(monkeypatch, db_session, render_mode="structured", answer_text=structured_text)

        resp = client.post(
            "/api/v1/qa/query",
            json={"question": "Jak dowozić?", "context": "self", "language": "pl"},
            headers=_auth_headers(user),
        )
        assert resp.status_code == 200
        assert resp.json()["render_mode"] == "structured"

        hist_resp = client.get("/api/v1/qa/history", headers=_auth_headers(user))
        assert hist_resp.status_code == 200
        items = hist_resp.json()
        assert len(items) == 1
        assert items[0]["render_mode"] == "structured"
        assert items[0]["answer"]["talent"] == "Osiąganie"
        assert items[0]["answer"]["competency"] == "Dowożenie celów"
        assert items[0]["answer"]["actions"] == ["Ustal jasny termin."]

    @pytest.mark.parametrize(
        "raw_mode",
        [
            "unknown_mode",
            "x" * 64,
            "Structured; DROP TABLE generated_answers;",
        ],
    )
    def test_invalid_or_oversized_render_mode_is_sanitized_before_persist(
        self, client, db_session, monkeypatch, raw_mode
    ):
        _, user = _seed_user_with_talent(db_session)
        _patch_qa_pipeline(monkeypatch, db_session, render_mode=raw_mode, answer_text="Swobodny tekst.")

        resp = client.post(
            "/api/v1/qa/query",
            json={"question": "Test trybu?", "context": "self", "language": "pl"},
            headers=_auth_headers(user),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["render_mode"] == "freeform"

        saved = db_session.query(GeneratedAnswer).filter(GeneratedAnswer.id == body["answer_id"]).first()
        assert saved is not None
        assert saved.render_mode == "freeform"
        assert len(saved.render_mode) <= 32

        hist_resp = client.get("/api/v1/qa/history", headers=_auth_headers(user))
        assert hist_resp.status_code == 200
        assert hist_resp.json()[0]["render_mode"] == "freeform"

    def test_stream_query_oversized_render_mode_is_sanitized_before_persist(self, client, db_session, monkeypatch):
        _, user = _seed_user_with_talent(db_session)
        _patch_qa_pipeline(monkeypatch, db_session, render_mode="x" * 64, answer_text="Swobodny tekst ze streamu.")

        resp = client.post(
            "/api/v1/qa/query/stream",
            json={"question": "Stream test trybu?", "context": "self", "language": "pl"},
            headers=_auth_headers(user),
        )
        assert resp.status_code == 200
        assert '"render_mode": "freeform"' in resp.text

        saved = db_session.query(GeneratedAnswer).first()
        assert saved is not None
        assert saved.render_mode == "freeform"
        assert len(saved.render_mode) <= 32

    def test_normalize_render_mode_whitelist(self):
        assert normalize_render_mode("structured") == "structured"
        assert normalize_render_mode(" Freeform ") == "freeform"
        assert normalize_render_mode("STRUCTURED") == "structured"
        assert normalize_render_mode("invalid") == "freeform"
        assert normalize_render_mode("x" * 100) == "freeform"
        assert normalize_render_mode(None) == "freeform"
        assert normalize_render_mode(123, default="structured") == "structured"

    def test_admin_knowledge_rejects_invalid_and_normalizes_valid_render_mode(self, client, db_session, monkeypatch):
        org, _ = _seed_user_with_talent(db_session)
        admin = User(
            email="superadmin@rendermode.test",
            hashed_password=hash_password("password123"),
            full_name="Super Admin",
            role=UserRole.ADMIN,
            is_superadmin=True,
            is_active=True,
            organization_id=org.id,
        )
        db_session.add(admin)
        db_session.commit()
        db_session.refresh(admin)

        monkeypatch.setattr("routers.admin.get_embedding", lambda _db, _txt: [0.1] * 1536)

        bad_resp = client.post(
            "/api/admin/knowledge",
            json={
                "title": "Bad mode",
                "category": "custom_intent",
                "section": "instructions",
                "content": "Instrukcja",
                "language": "pl",
                "metadata_json": {"render_mode": "x" * 40},
            },
            headers=_auth_headers(admin),
        )
        assert bad_resp.status_code == 422

        bad_unknown = client.post(
            "/api/admin/knowledge",
            json={
                "title": "Unknown mode",
                "category": "custom_intent",
                "section": "instructions",
                "content": "Instrukcja",
                "language": "pl",
                "metadata_json": {"render_mode": "custom_card"},
            },
            headers=_auth_headers(admin),
        )
        assert bad_unknown.status_code == 422

        ok_resp = client.post(
            "/api/admin/knowledge",
            json={
                "title": "Valid mode",
                "category": "custom_intent",
                "section": "instructions",
                "content": "Instrukcja",
                "language": "pl",
                "metadata_json": {"render_mode": " Structured "},
            },
            headers=_auth_headers(admin),
        )
        assert ok_resp.status_code == 200
        created = ok_resp.json()
        assert created["metadata_json"]["render_mode"] == "structured"

        patch_bad = client.patch(
            f"/api/admin/knowledge/{created['id']}",
            json={"metadata_json": {"render_mode": "too_long_" * 6}},
            headers=_auth_headers(admin),
        )
        assert patch_bad.status_code == 422

        # Register json_extract_path_text on SQLite so retrieve_instruction runs end-to-end
        raw_conn = db_session.connection().connection
        raw_conn.create_function(
            "json_extract_path_text",
            2,
            lambda raw_json, key: json.loads(raw_json).get(key) if raw_json else None,
        )

        # Verify retrieve_instruction sanitizes pre-existing legacy/invalid DB metadata
        item = db_session.query(KnowledgeItem).filter(KnowledgeItem.id == created["id"]).first()
        item.metadata_json = {"render_mode": "Freeform"}
        db_session.commit()
        _, mode_ci = retrieve_instruction(db_session, "custom_intent", "pl")
        assert mode_ci == "freeform"

        item.metadata_json = {"render_mode": "x" * 64}
        db_session.commit()
        _, mode_fallback = retrieve_instruction(db_session, "custom_intent", "pl")
        assert mode_fallback == "freeform"

    def test_history_unknown_nonempty_render_mode_falls_back_to_freeform(self, client, db_session):
        org, user = _seed_user_with_talent(db_session)
        q_custom = UserQuery(
            user_id=user.id,
            target_user_id=user.id,
            organization_id=org.id,
            question="Pytanie custom",
            question_hash="hash-custom",
            embedding=[0.1] * 1536,
        )
        q_empty = UserQuery(
            user_id=user.id,
            target_user_id=user.id,
            organization_id=org.id,
            question="Pytanie puste",
            question_hash="hash-empty",
            embedding=[0.1] * 1536,
        )
        db_session.add_all([q_custom, q_empty])
        db_session.flush()

        db_session.add_all([
            GeneratedAnswer(
                query_id=q_custom.id,
                answer_text="Swobodna odpowiedź zapisana pod starym trybem custom.",
                model_name="test-model",
                sources=[],
                render_mode="custom",
            ),
            GeneratedAnswer(
                query_id=q_empty.id,
                answer_text="Talent: Osiąganie\nKompetencja: Dowożenie\nAkcja:\n1) Zrób krok.",
                model_name="test-model",
                sources=[],
                render_mode="",
            ),
        ])
        db_session.commit()

        hist_resp = client.get("/api/v1/qa/history", headers=_auth_headers(user))
        assert hist_resp.status_code == 200
        by_question = {item["question"]: item for item in hist_resp.json()}

        custom_item = by_question["Pytanie custom"]
        assert custom_item["render_mode"] == "freeform"
        assert custom_item["answer"]["fallback"] is False
        assert custom_item["answer"]["talent"] == ""
        assert custom_item["answer"]["actions"] == []

        empty_item = by_question["Pytanie puste"]
        assert empty_item["render_mode"] == "structured"
        assert empty_item["answer"]["talent"] == "Osiąganie"
        assert empty_item["answer"]["competency"] == "Dowożenie"
        assert empty_item["answer"]["actions"] == ["Zrób krok."]


class TestTeamMemberModificationRBAC:
    def test_regular_user_cannot_modify_team_membership(self, client, db_session):
        org, regular_user = _seed_user_with_talent(db_session, role=UserRole.USER)
        teammate = User(
            email="teammate@rendermode.test",
            hashed_password=hash_password("password123"),
            full_name="Teammate",
            role=UserRole.USER,
            is_superadmin=False,
            is_active=True,
            organization_id=org.id,
        )
        db_session.add(teammate)
        db_session.flush()

        team = Team(name="Alpha", organization_id=org.id)
        team.members.extend([regular_user, teammate])
        db_session.add(team)
        db_session.commit()
        db_session.refresh(team)

        invite_resp = client.post(
            "/api/invitations/ghost",
            json={"team_id": team.id, "full_name": "Nowy", "email": "nowy@rendermode.test"},
            headers=_auth_headers(regular_user),
        )
        assert invite_resp.status_code == 403

        remove_resp = client.delete(
            f"/api/teams/{team.id}/members/{teammate.id}",
            headers=_auth_headers(regular_user),
        )
        assert remove_resp.status_code == 403


def test_alembic_render_mode_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    """Migration e5f6a7b8c9d0 adds render_mode with default 'structured' and downgrades cleanly."""
    db_file = tmp_path / "mig_render_mode.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('d4e5f6a7b8c9')"))
        conn.execute(
            sa.text(
                "CREATE TABLE generated_answers ("
                "id INTEGER PRIMARY KEY, "
                "query_id INTEGER NOT NULL, "
                "answer_text TEXT NOT NULL, "
                "model_name VARCHAR(200) NOT NULL, "
                "sources JSON NOT NULL"
                ")"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO generated_answers (id, query_id, answer_text, model_name, sources) "
                "VALUES (1, 10, 'Historical text', 'gpt-4o', '[]')"
            )
        )

    monkeypatch.setenv("DATABASE_URL", db_url)
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    monkeypatch.setattr(settings, "database_url", db_url)

    command.upgrade(cfg, "e5f6a7b8c9d0")
    with engine.connect() as conn:
        row = conn.execute(sa.text("SELECT render_mode FROM generated_answers WHERE id = 1")).fetchone()
        assert row is not None
        assert row[0] == "structured"

    command.downgrade(cfg, "d4e5f6a7b8c9")
    with engine.connect() as conn:
        cols = [row[1] for row in conn.execute(sa.text("PRAGMA table_info(generated_answers)")).fetchall()]
        assert "render_mode" not in cols
