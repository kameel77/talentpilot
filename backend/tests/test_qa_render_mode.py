"""Tests for persistent GeneratedAnswer.render_mode (KAM-507 / S0.3) and team UI RBAC."""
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
    Organization,
    Talent,
    TalentTranslation,
    Team,
    User,
    UserRole,
    UserTalent,
)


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
        lambda _db, _q, _talents, _kb, _lang, instruction_content=None: (answer_text, "test-model"),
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
