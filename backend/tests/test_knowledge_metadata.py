"""Tests for KnowledgeItem metadata preservation on PATCH and retrieve_instruction content_type lookup (KAM-524)."""
import json

from models import KnowledgeItem


def _register_json_extract_path_text(db_session):
    """Register PostgreSQL json_extract_path_text helper on SQLite connection for tests."""
    raw_conn = db_session.connection().connection
    raw_conn.create_function(
        "json_extract_path_text",
        2,
        lambda raw_json, key: json.loads(raw_json).get(key) if raw_json else None,
    )


class TestRetrieveInstructionContentType:
    """Tests for retrieve_instruction filtering on snake_case content_type and legacy contentType."""

    def test_retrieve_instruction_reads_content_type_outside_instructions_section(self, db_session):
        from services.assistant_service import retrieve_instruction

        _register_json_extract_path_text(db_session)
        item = KnowledgeItem(
            title="Instrukcja poza sekcją instructions",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="Zawsze buduj plan w 3 krokach.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        db_session.add(item)
        db_session.commit()

        content, render_mode = retrieve_instruction(db_session, "action_plan", "pl")
        assert content == "Zawsze buduj plan w 3 krokach."
        assert render_mode == "structured"

    def test_retrieve_instruction_supports_legacy_camel_case_content_type(self, db_session):
        from services.assistant_service import retrieve_instruction

        _register_json_extract_path_text(db_session)
        item = KnowledgeItem(
            title="Legacy instrukcja camelCase",
            category="legacy_intent",
            tags=[],
            section="faq",
            content="Stary format instrukcji.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"contentType": "intent_prompt", "render_mode": "freeform"},
        )
        db_session.add(item)
        db_session.commit()

        content, render_mode = retrieve_instruction(db_session, "legacy_intent", "pl")
        assert content == "Stary format instrukcji."
        assert render_mode == "freeform"

    def test_retrieve_instruction_ignores_other_content_types_outside_instructions(self, db_session):
        from services.assistant_service import retrieve_instruction

        _register_json_extract_path_text(db_session)
        item = KnowledgeItem(
            title="Zwykły wpis FAQ",
            category="action_plan",
            tags=[],
            section="faq",
            content="Nie jestem instrukcją.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "qa_pair", "render_mode": "structured"},
        )
        db_session.add(item)
        db_session.commit()

        content, render_mode = retrieve_instruction(db_session, "action_plan", "pl")
        assert content is None
        assert render_mode == "freeform"

    def test_retrieve_instruction_orders_instructions_section_before_other_sections_then_id(
        self, db_session
    ):
        from services.assistant_service import retrieve_instruction

        _register_json_extract_path_text(db_session)
        earlier_merytoryka = KnowledgeItem(
            title="Wcześniejsza w merytoryce",
            category="ordered_intent",
            tags=[],
            section="merytoryka",
            content="Treść z merytoryki",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "freeform"},
        )
        later_instructions = KnowledgeItem(
            title="Późniejsza w instructions",
            category="ordered_intent",
            tags=[],
            section="instructions",
            content="Treść z instructions",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        db_session.add(earlier_merytoryka)
        db_session.flush()
        db_session.add(later_instructions)
        db_session.commit()

        content, render_mode = retrieve_instruction(db_session, "ordered_intent", "pl")
        assert content == "Treść z instructions"
        assert render_mode == "structured"

        # When both are outside 'instructions', deterministic order falls back to lowest id
        first_faq = KnowledgeItem(
            title="Pierwsza FAQ",
            category="tie_intent",
            tags=[],
            section="faq",
            content="Pierwsza treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        second_merytoryka = KnowledgeItem(
            title="Druga merytoryka",
            category="tie_intent",
            tags=[],
            section="merytoryka",
            content="Druga treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "freeform"},
        )
        db_session.add(first_faq)
        db_session.flush()
        db_session.add(second_merytoryka)
        db_session.commit()

        tie_content, tie_mode = retrieve_instruction(db_session, "tie_intent", "pl")
        assert tie_content == "Pierwsza treść"
        assert tie_mode == "structured"


class TestIntentServiceContentType:
    """Tests for get_available_intents and classify_intent reading content_type."""

    def test_get_available_intents_and_classify_intent_include_content_type_outside_instructions(
        self, db_session, mock_openrouter
    ):
        from services.intent_service import classify_intent, get_available_intents

        _register_json_extract_path_text(db_session)
        item_snake = KnowledgeItem(
            title="Plan działania",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="Zbuduj plan w 3 krokach.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "intent_prompt", "render_mode": "structured"},
        )
        item_camel = KnowledgeItem(
            title="Ciemne strony",
            category="shadow_sides",
            tags=[],
            section="faq",
            content="Opisz ciemne strony.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"contentType": "intent_prompt", "render_mode": "freeform"},
        )
        item_other = KnowledgeItem(
            title="Zwykły wpis",
            category="unrelated_faq",
            tags=[],
            section="faq",
            content="Zwykła odpowiedź.",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={"content_type": "qa_pair"},
        )
        db_session.add_all([item_snake, item_camel, item_other])
        db_session.commit()

        intents = get_available_intents(db_session, "pl")
        categories = {entry["category"] for entry in intents}
        assert "action_plan" in categories
        assert "shadow_sides" in categories
        assert "unrelated_faq" not in categories

        mock_openrouter.chat.completions.create.return_value.choices[0].message.content = "action_plan"
        classified = classify_intent(db_session, "Jak zaplanować tydzień?", "pl")
        assert classified == "action_plan"


class TestAdminKnowledgePatchMetadataMerge:
    """Tests for PATCH /api/admin/knowledge/{id} metadata merge semantics."""

    def test_patch_preserves_existing_metadata_keys_on_title_and_form_update(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Pierwotne pytanie",
            category="FAQ",
            tags=[],
            section="faq",
            content="Zatwierdzona odpowiedź",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 1,
                "talent_name_pl": "Osiąganie",
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={
                "title": "Poprawiony tytuł",
                "metadata_json": {"domain": "executing", "content_type": "faq"},
            },
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["title"] == "Poprawiony tytuł"
        assert data["metadata_json"]["source"] == "generated_answer"
        assert data["metadata_json"]["query_id"] == 1
        assert data["metadata_json"]["talent_name_pl"] == "Osiąganie"
        assert data["metadata_json"]["domain"] == "executing"
        assert data["metadata_json"]["content_type"] == "faq"

    def test_patch_with_empty_render_mode_removes_key_and_preserves_other_keys(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Instrukcja z render_mode",
            category="custom_intent",
            tags=[],
            section="instructions",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 1,
                "domain": "executing",
                "render_mode": "structured",
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={
                "metadata_json": {
                    "domain": "executing",
                    "content_type": "",
                    "render_mode": "",
                }
            },
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        meta = resp.json()["metadata_json"]
        assert "render_mode" not in meta
        assert "content_type" not in meta
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 1
        assert meta["domain"] == "executing"

    def test_patch_with_null_render_mode_removes_key_and_preserves_other_keys(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Instrukcja z null render_mode",
            category="custom_intent",
            tags=[],
            section="instructions",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 7,
                "render_mode": "structured",
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={"metadata_json": {"render_mode": None}},
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        meta = resp.json()["metadata_json"]
        assert "render_mode" not in meta
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 7

    def test_patch_overwrites_payload_keys_and_syncs_updated_category(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Wpis do aktualizacji",
            category="StaraKategoria",
            tags=["stary"],
            section="merytoryka",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 42,
                "domain": "executing",
                "category": "StaraKategoria",
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={
                "category": "NowaKategoria",
                "tags": ["nowy"],
                "metadata_json": {"domain": "influencing"},
            },
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        meta = resp.json()["metadata_json"]
        assert meta["domain"] == "influencing"
        assert meta["category"] == "NowaKategoria"
        assert meta["tags"] == ["nowy"]
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 42

    def test_patch_with_empty_legacy_content_type_removes_camel_case_key(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Legacy camelCase wpis",
            category="action_plan",
            tags=[],
            section="merytoryka",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 99,
                "contentType": "intent_prompt",
                "render_mode": "structured",
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={
                "metadata_json": {
                    "domain": "",
                    "content_type": "intent_prompt",
                    "contentType": "",
                    "render_mode": "structured",
                }
            },
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        meta = resp.json()["metadata_json"]
        assert "contentType" not in meta
        assert meta["content_type"] == "intent_prompt"
        assert meta["render_mode"] == "structured"
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 99

    def test_patch_category_without_metadata_json_updates_metadata_category_and_preserves_other_keys(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Wpis do zmiany kategorii",
            category="StaraKategoria",
            tags=["stary"],
            section="merytoryka",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 42,
                "domain": "executing",
                "category": "StaraKategoria",
                "tags": ["stary"],
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={"category": "NowaKategoria"},
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["category"] == "NowaKategoria"
        meta = data["metadata_json"]
        assert meta["category"] == "NowaKategoria"
        assert meta["tags"] == ["stary"]
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 42
        assert meta["domain"] == "executing"

    def test_patch_tags_without_metadata_json_updates_metadata_tags_and_preserves_other_keys(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Wpis do zmiany tagów",
            category="Kategoria",
            tags=["stary"],
            section="merytoryka",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 43,
                "domain": "executing",
                "category": "Kategoria",
                "tags": ["stary"],
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={"tags": ["nowy1", "nowy2"]},
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["tags"] == ["nowy1", "nowy2"]
        meta = data["metadata_json"]
        assert meta["tags"] == ["nowy1", "nowy2"]
        assert meta["category"] == "Kategoria"
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 43
        assert meta["domain"] == "executing"

    def test_patch_empty_tags_without_metadata_json_clears_metadata_tags(
        self, client, auth_headers_admin, db_session
    ):
        item = KnowledgeItem(
            title="Wpis do wyczyszczenia tagów",
            category="Kategoria",
            tags=["stary"],
            section="merytoryka",
            content="Treść",
            embedding=[0.1] * 1536,
            language="pl",
            is_active=True,
            organization_id=None,
            metadata_json={
                "source": "generated_answer",
                "query_id": 44,
                "category": "Kategoria",
                "tags": ["stary"],
            },
        )
        db_session.add(item)
        db_session.commit()
        db_session.refresh(item)

        resp = client.patch(
            f"/api/admin/knowledge/{item.id}",
            json={"tags": []},
            headers=auth_headers_admin,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["tags"] == []
        meta = data["metadata_json"]
        assert "tags" not in meta
        assert meta["category"] == "Kategoria"
        assert meta["source"] == "generated_answer"
        assert meta["query_id"] == 44
