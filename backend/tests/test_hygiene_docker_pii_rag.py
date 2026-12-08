"""Regression tests for KAM-505: Docker hygiene, PII-free INFO logs, and RAG instruction filtering."""
import json
import logging
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pgvector.sqlalchemy import Vector
from sqlalchemy import literal

from models import (
    GallupDomain,
    GeneratedAnswer,
    KnowledgeItem,
    Talent,
    TalentTranslation,
    User,
    UserRole,
    UserTalent,
)
from auth import create_access_token, hash_password
from routers.qa import parse_structured_answer
from services.assistant_service import (
    retrieve_knowledge,
    retrieve_knowledge_with_reranking,
)
from services.email_service import EmailService, send_invitation_email
from services.gallup_pdf_parser import (
    extract_pdf_pages_text,
    extract_ranked_talents,
    find_results_page,
)
from utils import mask_email


BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent


def _parse_dockerignore(path: Path) -> list[str]:
    patterns: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(line)
    return patterns


def _compile_dockerignore_regex(pattern: str) -> re.Pattern[str]:
    """Translate a Docker .dockerignore pattern into a regex where '*' never crosses '/'."""
    pat = pattern.strip("/")
    i = 0
    out = ["^"]
    n = len(pat)
    while i < n:
        if pat[i : i + 3] == "**/":
            out.append("(?:.*/)?")
            i += 3
        elif pat[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        elif pat[i] == "[":
            end = pat.find("]", i + 1)
            if end != -1:
                out.append(pat[i : end + 1])
                i = end + 1
            else:
                out.append(re.escape(pat[i]))
                i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def _is_dockerignored(rel_path: str, patterns: list[str]) -> bool:
    """Evaluate Docker-style ignore patterns (root-anchored unless using '**/')."""
    normalized = rel_path.lstrip("/")
    parts = normalized.split("/")
    prefixes = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    ignored = False

    for pattern in patterns:
        negate = pattern.startswith("!")
        pat = pattern[1:] if negate else pattern
        regex = _compile_dockerignore_regex(pat)
        if any(regex.match(candidate) for candidate in prefixes):
            ignored = not negate

    return ignored


def _enable_sqlite_rag(_db_session, monkeypatch):
    """Patch pgvector cosine_distance on SQLite (json_extract_path_text is registered in conftest.py)."""
    monkeypatch.setattr(Vector.comparator_factory, "cosine_distance", lambda self, other: literal(0))


class TestDockerIgnoreHygiene:
    """Verify .dockerignore rules exclude sensitive/local files while keeping runtime assets."""

    def test_backend_dockerignore_excludes_secrets_and_keeps_runtime_files(self):
        dockerignore_path = BACKEND_DIR / ".dockerignore"
        assert dockerignore_path.exists()
        patterns = _parse_dockerignore(dockerignore_path)

        must_exclude = [
            ".env",
            ".env.local",
            ".env.production",
            ".env.example",
            "services/.env",
            "talentpilot.db",
            "test.db",
            "data.db",
            "scripts/local.db",
            "gallup_report.pdf",
            "scripts/raport_gallup.pdf",
            ".venv/bin/python",
            "tests/test_assistant.py",
            "__pycache__/main.cpython-312.pyc",
            "services/__pycache__/assistant_service.cpython-312.pyc",
            ".pytest_cache/v/cache/nodeids",
            "services/.pytest_cache/v/cache/nodeids",
            "app.log",
            "scripts/debug.log",
        ]
        for rel in must_exclude:
            assert _is_dockerignored(rel, patterns), f"Expected backend/.dockerignore to exclude {rel}"

        must_keep = [
            "main.py",
            "requirements.txt",
            "start.sh",
            "alembic.ini",
            "alembic/env.py",
            "alembic/versions/001_initial.py",
            "scripts/seed_talents.py",
            "services/assistant_service.py",
            "routers/qa.py",
        ]
        for rel in must_keep:
            assert not _is_dockerignored(rel, patterns), f"Expected backend/.dockerignore to keep {rel}"

        # Mutation guard: verify helper enforces Docker's '/' boundary when '**/' lines are stripped
        root_only_patterns = [p for p in patterns if "**/" not in p]
        for nested in ("scripts/raport_gallup.pdf", "scripts/local.db", "scripts/debug.log"):
            assert not _is_dockerignored(nested, root_only_patterns), (
                f"Docker helper must not match nested {nested} without **/ rule"
            )

    def test_frontend_dockerignore_excludes_local_artifacts(self):
        dockerignore_path = REPO_ROOT / "frontend" / ".dockerignore"
        assert dockerignore_path.exists()
        patterns = _parse_dockerignore(dockerignore_path)

        must_exclude = [
            ".env",
            ".env.local",
            ".env.production",
            "app/.env.local",
            "node_modules/next/package.json",
            ".next/standalone/server.js",
            ".git/HEAD",
        ]
        for rel in must_exclude:
            assert _is_dockerignored(rel, patterns), f"Expected frontend/.dockerignore to exclude {rel}"

        must_keep = [
            "package.json",
            "package-lock.json",
            "next.config.ts",
            "app/layout.tsx",
            "public/logo.svg",
        ]
        for rel in must_keep:
            assert not _is_dockerignored(rel, patterns), f"Expected frontend/.dockerignore to keep {rel}"


class TestRagInstructionExclusion:
    """Verify KnowledgeItem with section='instructions' never leaks into RAG context."""

    def test_retrieve_knowledge_excludes_instructions(self, db_session, test_organization, monkeypatch):
        _enable_sqlite_rag(db_session, monkeypatch)

        instruction_item = KnowledgeItem(
            title="Format prompt",
            category="action_plan",
            tags=[],
            section="instructions",
            content="SECRET_SYSTEM_FORMAT_INSTRUCTION",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"contentType": "intent_prompt", "render_mode": "structured"},
        )
        merytoryka_item = KnowledgeItem(
            title="Achiever tips",
            category="Talenty",
            tags=["achiever"],
            section="merytoryka",
            content="Curated knowledge about Achiever.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={},
        )
        db_session.add_all([instruction_item, merytoryka_item])
        db_session.commit()

        results = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl", top_k=10)
        result_ids = {item.id for item in results}

        assert merytoryka_item.id in result_ids
        assert instruction_item.id not in result_ids
        assert all(item.section != "instructions" for item in results)

    def test_retrieve_knowledge_with_reranking_excludes_instructions(
        self, db_session, test_organization, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        instruction_item = KnowledgeItem(
            title="Instruction rerank",
            category="shadow_sides",
            tags=[],
            section="instructions",
            content="SECRET_SYSTEM_FORMAT_INSTRUCTION",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"domain": "executing", "content_type": "prompt"},
        )
        faq_item = KnowledgeItem(
            title="FAQ entry",
            category="FAQ",
            tags=[],
            section="faq",
            content="Useful FAQ knowledge.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=test_organization.id,
            metadata_json={"domain": "executing"},
        )
        db_session.add_all([instruction_item, faq_item])
        db_session.commit()

        results = retrieve_knowledge_with_reranking(
            db_session,
            test_organization.id,
            [0.1] * 1536,
            "pl",
            top_k=10,
            domain_hint="executing",
        )
        result_ids = {item.id for item in results}

        assert faq_item.id in result_ids
        assert instruction_item.id not in result_ids
        assert all(item.section != "instructions" for item in results)

    def test_retrieve_knowledge_excludes_intent_prompt_outside_instructions_section(
        self, db_session, test_organization, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        intent_snake = KnowledgeItem(
            title="Intent prompt snake_case outside instructions",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="SECRET_INTENT_PROMPT_SNAKE",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        intent_camel = KnowledgeItem(
            title="Intent prompt camelCase outside instructions",
            category="shadow_sides",
            tags=[],
            section="faq",
            content="SECRET_INTENT_PROMPT_CAMEL",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"contentType": "intent_prompt"},
        )
        normal_qa = KnowledgeItem(
            title="Normal QA item",
            category="Talenty",
            tags=[],
            section="faq",
            content="Normal QA knowledge.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "qa_pair"},
        )
        normal_empty_meta = KnowledgeItem(
            title="Normal item without content_type",
            category="Talenty",
            tags=[],
            section="merytoryka",
            content="Normal merytoryka knowledge.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={},
        )
        db_session.add_all([intent_snake, intent_camel, normal_qa, normal_empty_meta])
        db_session.commit()

        results = retrieve_knowledge(db_session, test_organization.id, [0.1] * 1536, "pl", top_k=10)
        result_ids = {item.id for item in results}

        assert normal_qa.id in result_ids
        assert normal_empty_meta.id in result_ids
        assert intent_snake.id not in result_ids
        assert intent_camel.id not in result_ids

    def test_retrieve_knowledge_with_reranking_excludes_intent_prompt_outside_instructions_section(
        self, db_session, test_organization, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        intent_snake = KnowledgeItem(
            title="Intent prompt rerank snake_case",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="SECRET_INTENT_PROMPT_RERANK",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"domain": "executing", "content_type": "intent_prompt"},
        )
        intent_camel = KnowledgeItem(
            title="Intent prompt rerank camelCase",
            category="shadow_sides",
            tags=[],
            section="faq",
            content="SECRET_INTENT_PROMPT_RERANK_CAMEL",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"domain": "executing", "contentType": "intent_prompt"},
        )
        normal_item = KnowledgeItem(
            title="Normal reranked item",
            category="Talenty",
            tags=[],
            section="merytoryka",
            content="Useful talent insight.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=test_organization.id,
            metadata_json={"domain": "executing"},
        )
        db_session.add_all([intent_snake, intent_camel, normal_item])
        db_session.commit()

        results = retrieve_knowledge_with_reranking(
            db_session,
            test_organization.id,
            [0.1] * 1536,
            "pl",
            top_k=10,
            domain_hint="executing",
        )
        result_ids = {item.id for item in results}

        assert normal_item.id in result_ids
        assert intent_snake.id not in result_ids
        assert intent_camel.id not in result_ids


class TestQaPiiAndInstructionFlow:
    """Verify POST /api/v1/qa/query never leaks PII to INFO logs or instructions to sources."""

    def test_qa_query_no_pii_in_info_logs_and_no_instructions_in_sources(
        self, client, db_session, test_organization, caplog, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        user_email = "jan.kowalski.poufny@example.com"
        user_question = "Poufne pytanie o konflikt w zespole w projekcie Alfa"
        talent_label = "TajnyTalentOsiaganie"
        llm_action_text = "Przeprowadź cotygodniową rozmowę 1:1 z zespołem"
        instruction_marker = "INTERNAL_FORMAT_INSTRUCTION_DO_NOT_LEAK"

        user = User(
            email=user_email,
            hashed_password=hash_password("password123"),
            full_name="Jan Kowalski",
            role=UserRole.USER,
            organization_id=test_organization.id,
            language="pl",
        )
        db_session.add(user)
        db_session.flush()

        talent = Talent(code="achiever", domain=GallupDomain.EXECUTING)
        db_session.add(talent)
        db_session.flush()
        db_session.add(TalentTranslation(talent_id=talent.id, language="pl", name=talent_label))
        db_session.add(UserTalent(user_id=user.id, talent_id=talent.id, rank=1))

        instruction_item = KnowledgeItem(
            title="Plan działania",
            category="action_plan",
            tags=[],
            section="instructions",
            content=instruction_marker,
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"contentType": "intent_prompt", "render_mode": "structured"},
        )
        merytoryka_item = KnowledgeItem(
            title="Wiedza merytoryczna",
            category="Talenty",
            tags=[],
            section="merytoryka",
            content="Merytoryczna wskazówka o zarządzaniu talentem.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={},
        )
        db_session.add_all([instruction_item, merytoryka_item])
        db_session.commit()

        token = create_access_token({"sub": str(user.id)})
        headers = {"Authorization": f"Bearer {token}"}

        json_llm_payload = json.dumps(
            {
                "response": {
                    "message": (
                        f"Talent: {talent_label}\n"
                        "Kompetencja: Przywództwo\n"
                        f"Akcja:\n1) {llm_action_text}"
                    )
                }
            }
        )

        with patch("services.assistant_service.get_openrouter_client") as mock_client_fn:
            mock_instance = MagicMock()
            emb_resp = MagicMock()
            emb_resp.data = [MagicMock(embedding=[0.1] * 1536)]
            mock_instance.embeddings.create.return_value = emb_resp

            intent_resp = MagicMock()
            intent_resp.choices = [MagicMock(message=MagicMock(content="action_plan"))]
            chat_resp = MagicMock()
            chat_resp.choices = [MagicMock(message=MagicMock(content=json_llm_payload))]
            mock_instance.chat.completions.create.side_effect = [intent_resp, chat_resp]
            mock_client_fn.return_value = mock_instance

            with caplog.at_level(logging.INFO):
                response = client.post(
                    "/api/v1/qa/query",
                    json={"context": "self", "question": user_question, "language": "pl"},
                    headers=headers,
                )

        assert response.status_code == 200
        data = response.json()
        assert data["render_mode"] == "structured"

        # 1. Instruction item must never appear in RAG sources or prompt context
        answer_record = (
            db_session.query(GeneratedAnswer)
            .filter(GeneratedAnswer.id == data["answer_id"])
            .first()
        )
        assert answer_record is not None
        assert merytoryka_item.id in answer_record.sources
        assert instruction_item.id not in answer_record.sources

        # Verify instruction_item content was NOT placed in the RAG knowledge section of the prompt
        chat_call_messages = mock_instance.chat.completions.create.call_args_list[1].kwargs["messages"]
        user_prompt = chat_call_messages[1]["content"]
        rag_section = user_prompt.split("Kontekst wiedzy kuratorowanej:\n", 1)[1]
        assert instruction_marker not in rag_section

        # 2. INFO logs must NOT contain PII (email, question, talent names, raw LLM text)
        info_logs = "\n".join(
            rec.getMessage() for rec in caplog.records if rec.levelno == logging.INFO
        )
        assert user_email not in info_logs
        assert user_question not in info_logs
        assert talent_label not in info_logs
        assert llm_action_text not in info_logs
        assert instruction_marker not in info_logs

        # Safe metadata must still be logged
        assert "openai/gpt-4o-mini" in info_logs
        assert "action_plan" in info_logs
        assert "structured" in info_logs
        assert f"question_len={len(user_question)}" in info_logs

    def test_qa_stream_no_pii_in_info_logs(
        self, client, db_session, test_organization, caplog, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        user_email = "stream.poufny@example.com"
        user_question = "Poufne pytanie streamowe o komunikację w zespole"
        user = User(
            email=user_email,
            hashed_password=hash_password("password123"),
            full_name="Stream User",
            role=UserRole.USER,
            organization_id=test_organization.id,
            language="pl",
        )
        db_session.add(user)
        db_session.commit()

        token = create_access_token({"sub": str(user.id)})
        headers = {"Authorization": f"Bearer {token}"}

        with (
            patch("services.assistant_service.get_openrouter_client") as mock_client_fn,
            patch("routers.qa.SessionLocal", return_value=db_session),
            patch.object(db_session, "close", lambda: None),
        ):
            mock_instance = MagicMock()
            emb_resp = MagicMock()
            emb_resp.data = [MagicMock(embedding=[0.1] * 1536)]
            mock_instance.embeddings.create.return_value = emb_resp

            chunk = MagicMock()
            chunk.choices = [MagicMock(delta=MagicMock(content="Przykładowa odpowiedź strumieniowa"))]
            mock_instance.chat.completions.create.return_value = iter([chunk])
            mock_client_fn.return_value = mock_instance

            with caplog.at_level(logging.INFO):
                response = client.post(
                    "/api/v1/qa/query/stream",
                    json={"context": "self", "question": user_question, "language": "pl"},
                    headers=headers,
                )

        assert response.status_code == 200
        info_logs = "\n".join(
            rec.getMessage() for rec in caplog.records if rec.levelno == logging.INFO
        )
        assert user_email not in info_logs
        assert user_question not in info_logs
        assert "Przykładowa odpowiedź strumieniowa" not in info_logs
        assert f"question_len={len(user_question)}" in info_logs

    def test_parse_structured_answer_does_not_log_raw_text_at_info(self, caplog):
        raw_secret = '{"message": "Talent: Tajny\\nKompetencja: Tajna\\nAkcja:\\n1) Sekretny tekst"}'
        with caplog.at_level(logging.INFO):
            parsed = parse_structured_answer(raw_secret)

        assert parsed.talent == "Tajny"
        info_logs = "\n".join(
            rec.getMessage() for rec in caplog.records if rec.levelno == logging.INFO
        )
        assert "Sekretny tekst" not in info_logs
        assert "Tajny" not in info_logs
        assert "chars=" in info_logs

    def test_qa_query_excludes_intent_prompt_outside_instructions_from_context_and_sources(
        self, client, db_session, test_organization, monkeypatch
    ):
        _enable_sqlite_rag(db_session, monkeypatch)

        user = User(
            email="rag.filter@example.com",
            hashed_password=hash_password("password123"),
            full_name="RAG Tester",
            role=UserRole.USER,
            organization_id=test_organization.id,
            language="pl",
        )
        db_session.add(user)
        db_session.flush()

        instruction_marker = "INTENT_PROMPT_IN_MERYTORYKA_DO_NOT_LEAK"
        intent_prompt_item = KnowledgeItem(
            title="Instrukcja intencji w merytoryce",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content=instruction_marker,
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        merytoryka_item = KnowledgeItem(
            title="Wiedza merytoryczna",
            category="Talenty",
            tags=[],
            section="merytoryka",
            content="Normalna wskazówka merytoryczna.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "qa_pair"},
        )
        db_session.add_all([intent_prompt_item, merytoryka_item])
        db_session.commit()

        token = create_access_token({"sub": str(user.id)})
        headers = {"Authorization": f"Bearer {token}"}
        json_llm_payload = json.dumps({"response": {"message": "Talent: Osiąganie\nKompetencja: Test\nAkcja:\n1) Krok"}})

        with patch("services.assistant_service.get_openrouter_client") as mock_client_fn:
            mock_instance = MagicMock()
            emb_resp = MagicMock()
            emb_resp.data = [MagicMock(embedding=[0.1] * 1536)]
            mock_instance.embeddings.create.return_value = emb_resp

            intent_resp = MagicMock()
            intent_resp.choices = [MagicMock(message=MagicMock(content="action_plan"))]
            chat_resp = MagicMock()
            chat_resp.choices = [MagicMock(message=MagicMock(content=json_llm_payload))]
            mock_instance.chat.completions.create.side_effect = [intent_resp, chat_resp]
            mock_client_fn.return_value = mock_instance

            response = client.post(
                "/api/v1/qa/query",
                json={"context": "self", "question": "Jak zaplanować działania?", "language": "pl"},
                headers=headers,
            )

        assert response.status_code == 200
        data = response.json()
        assert data["render_mode"] == "structured"

        answer_record = (
            db_session.query(GeneratedAnswer)
            .filter(GeneratedAnswer.id == data["answer_id"])
            .first()
        )
        assert answer_record is not None
        assert merytoryka_item.id in answer_record.sources
        assert intent_prompt_item.id not in answer_record.sources

        chat_call_messages = mock_instance.chat.completions.create.call_args_list[1].kwargs["messages"]
        user_prompt = chat_call_messages[1]["content"]
        rag_section = user_prompt.split("Kontekst wiedzy kuratorowanej:\n", 1)[1]
        assert instruction_marker not in rag_section
        assert "Normalna wskazówka merytoryczna." in rag_section


class TestNonQaPiiLogging:
    """Verify gallup_pdf_parser and email_service never leak PII to stdout or INFO+ logs (KAM-517)."""

    def test_gallup_pdf_parser_no_talents_or_names_in_stdout_or_info_logs(self, caplog, capsys):
        sample_text = (
            "Twoje wyniki CliftonStrengths\n"
            "1. Osiąganie\n"
            "2. Strateg\n"
            "15. Janina TajnaNazwaPII\n"
        )
        with caplog.at_level(logging.INFO):
            match = find_results_page([sample_text])
            assert match is not None
            ranked = extract_ranked_talents(match.text)
            assert ranked == {"achiever": 1, "strategic": 2}
            extract_pdf_pages_text("/nonexistent/jan_kowalski_gallup.pdf")

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""

        info_plus_logs = "\n".join(
            rec.getMessage() for rec in caplog.records if rec.levelno >= logging.INFO
        )
        for sensitive in (
            "achiever",
            "strategic",
            "Osiąganie",
            "Strateg",
            "TajnaNazwaPII",
            "Janina",
            "jan_kowalski",
            "jan_kowalski_gallup.pdf",
        ):
            assert sensitive not in info_plus_logs

        # Even at DEBUG level, talent map/dict and raw unmapped names must not be logged
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            extract_ranked_talents(sample_text)
        debug_logs = "\n".join(rec.getMessage() for rec in caplog.records)
        for sensitive in ("achiever", "strategic", "TajnaNazwaPII", "Janina"):
            assert sensitive not in debug_logs

    def test_email_service_masks_email_and_omits_body_in_logs(self, caplog, monkeypatch):
        raw_email = "jan.kowalski@example.com"
        masked = "j***@example.com"

        svc = EmailService()
        svc.server = "smtp.example.com"
        svc.port = 587
        svc.username = "mailer"
        svc.password = "secret"

        with patch("services.email_service.smtplib.SMTP") as mock_smtp:
            mock_conn = MagicMock()
            mock_smtp.return_value.__enter__.return_value = mock_conn
            with caplog.at_level(logging.INFO):
                svc.send_email(raw_email, "Temat", "<p>Poufna treść wiadomości</p>")

        info_logs = "\n".join(rec.getMessage() for rec in caplog.records if rec.levelno >= logging.INFO)
        assert raw_email not in info_logs
        assert "Poufna treść wiadomości" not in info_logs
        assert masked in info_logs

        # Error path must also mask recipient email (including inside exception text)
        caplog.clear()
        with patch("services.email_service.smtplib.SMTP") as mock_smtp:
            mock_smtp.return_value.__enter__.side_effect = RuntimeError(f"550 {raw_email} rejected")
            with caplog.at_level(logging.INFO):
                svc.send_email(raw_email, "Temat", "<p>Treść</p>")

        error_logs = "\n".join(rec.getMessage() for rec in caplog.records if rec.levelno >= logging.INFO)
        assert raw_email not in error_logs
        assert masked in error_logs

        # Backslash in recipient email must not raise re.error during exception masking
        caplog.clear()
        backslash_email = r"a\1@example.com"
        with patch("services.email_service.smtplib.SMTP") as mock_smtp:
            mock_smtp.return_value.__enter__.side_effect = RuntimeError(f"550 {backslash_email} rejected")
            with caplog.at_level(logging.INFO):
                svc.send_email(backslash_email, "Temat", "<p>Treść</p>")

        bs_logs = "\n".join(rec.getMessage() for rec in caplog.records if rec.levelno >= logging.INFO)
        assert backslash_email not in bs_logs
        assert "a***@example.com" in bs_logs

        # Unconfigured SMTP mock path must not log raw email, full_name, or invite token
        caplog.clear()
        unconfigured_svc = EmailService()
        unconfigured_svc.server = ""
        unconfigured_svc.port = 0
        unconfigured_svc.username = ""
        unconfigured_svc.password = ""
        monkeypatch.setattr("services.email_service.email_service", unconfigured_svc)

        with caplog.at_level(logging.INFO):
            send_invitation_email(
                "anna.nowak@example.com",
                "Anna Nowak",
                "super-secret-invite-token-xyz",
                "Zespół Alfa",
            )
            send_invitation_email(
                "ghost.member@placeholder.talentpilot.local",
                "Ghost Member",
                "unused-token",
                "Zespół Alfa",
            )

        all_logs = "\n".join(rec.getMessage() for rec in caplog.records if rec.levelno >= logging.INFO)
        assert "anna.nowak@example.com" not in all_logs
        assert "Anna Nowak" not in all_logs
        assert "super-secret-invite-token-xyz" not in all_logs
        assert "ghost.member@placeholder.talentpilot.local" not in all_logs
        assert "a***@example.com" in all_logs
        assert "g***@placeholder.talentpilot.local" in all_logs

    def test_mask_email_edge_cases(self):
        assert mask_email("kamil@example.com") == "k***@example.com"
        assert mask_email("a@example.com") == "***@example.com"
        assert mask_email("invalid-email") == "***"
        assert mask_email("") == "***"
        assert mask_email(None) == "***"
