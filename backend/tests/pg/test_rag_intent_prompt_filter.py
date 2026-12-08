"""PostgreSQL + pgvector integration test for RAG intent_prompt filtering (KAM-541)."""
import pytest

from models import KnowledgeItem, Organization
from services.assistant_service import retrieve_knowledge


@pytest.mark.postgres
def test_retrieve_knowledge_excludes_intent_prompt_on_postgres(pg_session_factory):
    """Verify json_extract_path_text intent_prompt filter against real PostgreSQL + pgvector.

    Catches schema/function mismatches (e.g. switching metadata_json to jsonb while
    still calling json_extract_path_text) that SQLite JSON shims cannot detect.
    """
    query_embedding = [0.1] * 1536
    session = pg_session_factory()
    try:
        org = Organization(name="PG RAG Filter Org")
        session.add(org)
        session.flush()

        intent_snake = KnowledgeItem(
            title="Intent prompt snake_case outside instructions",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="SECRET_INTENT_PROMPT_SNAKE",
            embedding=query_embedding,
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
            embedding=query_embedding,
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
            embedding=query_embedding,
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
            embedding=query_embedding,
            language="pl",
            is_active=True,
            organization_id=org.id,
            metadata_json={},
        )
        session.add_all([intent_snake, intent_camel, normal_qa, normal_empty_meta])
        session.commit()

        results = retrieve_knowledge(
            session,
            org.id,
            query_embedding,
            "pl",
            top_k=10,
        )
        result_ids = {item.id for item in results}

        assert normal_qa.id in result_ids
        assert normal_empty_meta.id in result_ids
        assert intent_snake.id not in result_ids
        assert intent_camel.id not in result_ids
    finally:
        session.close()
