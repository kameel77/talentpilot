"""Security, multi-tenancy & X-Organization-Id tests for S0.1b (KAM-503).

Covers all 5 required bypass/positive scenarios across:
- /api/v1/qa/query, /api/v1/qa/query/stream, /api/v1/qa/feedback
- /api/assistant/query (including exact-hash & semantic cache isolation)
- /api/compare/{user_a_id}/{user_b_id}
- /api/tips/daily, /api/tips/daily/stream, /api/tips/synergy/{id}, /api/tips/synergy/{id}/stream, /api/tips/feedback
- /api/users/{user_id}/domains, /api/users/{user_id}/talents
"""
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import sessionmaker

from auth import create_access_token, hash_password
from models import (
    AppSetting,
    GallupDomain,
    Organization,
    OrganizationAccess,
    Talent,
    TalentTranslation,
    User,
    UserQuery,
    UserRole,
    UserTalent,
)
import routers.qa as qa_router
import routers.tips as tips_router


def _auth_headers(user: User, org_id: int | None = None) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    headers = {"Authorization": f"Bearer {token}"}
    if org_id is not None:
        headers["X-Organization-Id"] = str(org_id)
    return headers


def _seed_talent(db_session, code="achiever", name_pl="Osiąganie", domain=GallupDomain.EXECUTING) -> Talent:
    talent = db_session.query(Talent).filter(Talent.code == code).first()
    if talent:
        return talent
    talent = Talent(code=code, domain=domain)
    db_session.add(talent)
    db_session.flush()
    db_session.add(
        TalentTranslation(
            talent_id=talent.id,
            language="pl",
            name=name_pl,
            short_description="Opis",
            description="Długi opis",
        )
    )
    db_session.commit()
    db_session.refresh(talent)
    return talent


def _create_user(
    db_session,
    *,
    email: str,
    full_name: str,
    role: UserRole,
    organization_id: int,
    talent: Talent | None = None,
) -> User:
    user = User(
        email=email,
        hashed_password=hash_password("password123"),
        full_name=full_name,
        role=role,
        is_superadmin=False,
        is_active=True,
        organization_id=organization_id,
    )
    db_session.add(user)
    db_session.flush()
    if talent is not None:
        db_session.add(UserTalent(user_id=user.id, talent_id=talent.id, rank=1))
    db_session.commit()
    db_session.refresh(user)
    return user


def _patch_sqlite_ai_pipeline(monkeypatch, db_session, *, answer_prefix="Talent: Osiąganie\nKompetencja: Dowożenie\nAkcja:\n1) Krok pierwszy"):
    """Patch pgvector / PostgreSQL-only calls and OpenRouter calls for SQLite tests."""
    test_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())
    monkeypatch.setattr(qa_router, "SessionLocal", test_session_factory)
    monkeypatch.setattr(tips_router, "SessionLocal", test_session_factory)

    captured = {
        "retrieve_knowledge_orgs": [],
        "find_similar_calls": [],
        "generate_calls": 0,
        "qa_messages": [],
    }

    def fake_embedding(_db, _text):
        return [0.1] * 1536

    def fake_retrieve_knowledge(_db, organization_id, _embedding, language, top_k=None):
        captured["retrieve_knowledge_orgs"].append((organization_id, language))
        return []

    def fake_find_similar_query(
        _db,
        organization_id,
        _embedding,
        language,
        target_user_id,
        user_id,
        threshold=0.9,
    ):
        captured["find_similar_calls"].append(
            {
                "organization_id": organization_id,
                "language": language,
                "target_user_id": target_user_id,
                "user_id": user_id,
            }
        )
        return None

    def fake_classify_intent(_db, _question, _language):
        return "default"

    def fake_retrieve_instruction(_db, _intent, _language):
        return None, "structured"

    def fake_generate_answer(
        _db,
        question,
        talents,
        _knowledge,
        _language,
        instruction_content=None,
        messages_override=None,
        **_kwargs,
    ):
        captured["generate_calls"] += 1
        if messages_override is not None:
            captured["qa_messages"].append(messages_override)
        talent_names = ",".join(t["name"] for t in talents) or "none"
        return f"{answer_prefix} [talents={talent_names}; q={question}]", "test-model"

    def fake_stream_chunks(_model_name, _messages, temperature=0.4):
        yield "Talent: Osiąganie\n"
        yield "Kompetencja: Dowożenie\n"
        yield "Akcja:\n1) Krok streamingowy"

    monkeypatch.setattr("routers.qa.get_embedding", fake_embedding)
    monkeypatch.setattr("routers.qa.retrieve_knowledge", fake_retrieve_knowledge)
    monkeypatch.setattr("routers.qa.classify_intent", fake_classify_intent)
    monkeypatch.setattr("routers.qa.retrieve_instruction", fake_retrieve_instruction)
    monkeypatch.setattr("routers.qa.generate_answer", fake_generate_answer)
    monkeypatch.setattr("routers.qa.stream_answer_chunks", fake_stream_chunks)

    monkeypatch.setattr("routers.assistant.get_embedding", fake_embedding)
    monkeypatch.setattr("routers.assistant.find_similar_query", fake_find_similar_query)
    monkeypatch.setattr("routers.assistant.retrieve_knowledge", fake_retrieve_knowledge)
    monkeypatch.setattr("routers.assistant.generate_answer", fake_generate_answer)

    monkeypatch.setattr("services.tips_service.get_embedding", fake_embedding)
    monkeypatch.setattr("services.tips_service.retrieve_knowledge", fake_retrieve_knowledge)
    monkeypatch.setattr("routers.tips.stream_answer_chunks", lambda *_args, **_kwargs: iter(["Świetna ", "synergia!"]))

    mock_client = MagicMock()
    mock_chat = MagicMock()
    mock_chat.choices = [MagicMock(message=MagicMock(content="Wskazówka synergii testowej."))]
    mock_client.chat.completions.create.return_value = mock_chat
    monkeypatch.setattr("services.tips_service.get_openrouter_client", lambda: mock_client)

    return captured


class TestBypass1WorkspaceUserIsolation:
    """Bypass #1: Stranger USER A in coach workspace cannot access USER B via AI/Compare/Synergy/Domains."""

    def test_individual_user_cannot_access_stranger_in_same_workspace(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        coach_ws = Organization(name="Coach Workspace", is_workspace=True)
        db_session.add(coach_ws)
        db_session.commit()
        db_session.refresh(coach_ws)

        t1 = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        t2 = _seed_talent(db_session, "empathy", "Empatia", GallupDomain.RELATIONSHIP_BUILDING)

        user_a = _create_user(
            db_session,
            email="client-a@example.com",
            full_name="Klient A",
            role=UserRole.USER,
            organization_id=coach_ws.id,
            talent=t1,
        )
        user_b = _create_user(
            db_session,
            email="client-b@example.com",
            full_name="Klient B",
            role=UserRole.USER,
            organization_id=coach_ws.id,
            talent=t2,
        )

        headers_a = _auth_headers(user_a)

        # Q&A query & stream
        r_qa = client.post(
            "/api/v1/qa/query",
            json={"context": "team", "question": "Jak pracować z B?", "target_user_id": user_b.id},
            headers=headers_a,
        )
        assert r_qa.status_code == 403, r_qa.text

        r_qa_stream = client.post(
            "/api/v1/qa/query/stream",
            json={"context": "team", "question": "Jak pracować z B?", "target_user_id": user_b.id},
            headers=headers_a,
        )
        assert r_qa_stream.status_code == 403, r_qa_stream.text

        # Assistant query
        r_asst = client.post(
            "/api/assistant/query",
            json={"question": "Jak motywować B?", "target_user_id": user_b.id},
            headers=headers_a,
        )
        assert r_asst.status_code == 403, r_asst.text

        # Compare (both directions)
        r_cmp1 = client.get(f"/api/compare/{user_a.id}/{user_b.id}", headers=headers_a)
        assert r_cmp1.status_code == 403, r_cmp1.text
        r_cmp2 = client.get(f"/api/compare/{user_b.id}/{user_a.id}", headers=headers_a)
        assert r_cmp2.status_code == 403, r_cmp2.text

        # Synergy & Synergy stream
        r_syn = client.get(f"/api/tips/synergy/{user_b.id}", headers=headers_a)
        assert r_syn.status_code == 403, r_syn.text
        r_syn_stream = client.get(f"/api/tips/synergy/{user_b.id}/stream", headers=headers_a)
        assert r_syn_stream.status_code == 403, r_syn_stream.text

        # Domains
        r_dom = client.get(f"/api/users/{user_b.id}/domains", headers=headers_a)
        assert r_dom.status_code == 403, r_dom.text

        # Feedback IDOR check: user_a cannot submit feedback on user_b's query
        r_b_self = client.post(
            "/api/v1/qa/query",
            json={"context": "self", "question": "Moje pytanie B"},
            headers=_auth_headers(user_b),
        )
        assert r_b_self.status_code == 200, r_b_self.text
        b_data = r_b_self.json()

        r_fb = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": b_data["query_id"], "answer_id": b_data["answer_id"], "rating": 1},
            headers=headers_a,
        )
        assert r_fb.status_code in (403, 404), r_fb.text


class TestBypass2SpoofedOrganizationHeader:
    """Bypass #2: User from org X supplying X-Organization-Id of org Y without OrganizationAccess -> 403."""

    def test_spoofed_x_organization_id_returns_403_across_all_endpoints(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org_x = Organization(name="Org X")
        org_y = Organization(name="Org Y")
        db_session.add_all([org_x, org_y])
        db_session.commit()
        db_session.refresh(org_x)
        db_session.refresh(org_y)

        talent = _seed_talent(db_session)
        user_x = _create_user(
            db_session,
            email="user-x@example.com",
            full_name="User X",
            role=UserRole.USER,
            organization_id=org_x.id,
            talent=talent,
        )
        org_admin_x = _create_user(
            db_session,
            email="admin-x@example.com",
            full_name="Admin X",
            role=UserRole.ADMIN,
            organization_id=org_x.id,
            talent=talent,
        )
        coach_x = _create_user(
            db_session,
            email="coach-x@example.com",
            full_name="Coach X",
            role=UserRole.COACH,
            organization_id=org_x.id,
            talent=talent,
        )
        user_y = _create_user(
            db_session,
            email="user-y@example.com",
            full_name="User Y",
            role=UserRole.USER,
            organization_id=org_y.id,
            talent=talent,
        )

        # Even if user_x / org_admin_x / coach_x have NO OrganizationAccess to org_y
        for caller in (user_x, org_admin_x, coach_x):
            spoof_headers = _auth_headers(caller, org_id=org_y.id)

            assert client.post(
                "/api/v1/qa/query",
                json={"context": "self", "question": "Test"},
                headers=spoof_headers,
            ).status_code == 403

            assert client.post(
                "/api/v1/qa/query/stream",
                json={"context": "self", "question": "Test"},
                headers=spoof_headers,
            ).status_code == 403

            assert client.post(
                "/api/v1/qa/feedback",
                json={"query_id": 1, "answer_id": 1, "rating": 5},
                headers=spoof_headers,
            ).status_code == 403

            assert client.post(
                "/api/assistant/query",
                json={"question": "Test"},
                headers=spoof_headers,
            ).status_code == 403

            assert client.get(
                f"/api/compare/{caller.id}/{user_y.id}",
                headers=spoof_headers,
            ).status_code == 403

            assert client.get("/api/tips/daily", headers=spoof_headers).status_code == 403
            assert client.get("/api/tips/daily/stream", headers=spoof_headers).status_code == 403
            assert client.get(f"/api/tips/synergy/{user_y.id}", headers=spoof_headers).status_code == 403
            assert client.get(f"/api/tips/synergy/{user_y.id}/stream", headers=spoof_headers).status_code == 403
            assert client.post(
                "/api/tips/feedback",
                json={"tip_id": 1, "helpful": True},
                headers=spoof_headers,
            ).status_code == 403

            assert client.get(f"/api/users/{caller.id}/domains", headers=spoof_headers).status_code == 403
            assert client.get(f"/api/users/{caller.id}/talents", headers=spoof_headers).status_code == 403


class TestBypass3SelfRegisteredAdminCrossTenant:
    """Bypass #3: Self-registered ADMIN (is_superadmin=False) cannot query foreign target_user_id."""

    def test_registered_admin_blocked_from_foreign_target_user(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        foreign_org = Organization(name="Foreign Corp")
        db_session.add(foreign_org)
        db_session.commit()
        db_session.refresh(foreign_org)

        talent = _seed_talent(db_session)
        foreign_user = _create_user(
            db_session,
            email="victim@foreign-corp.com",
            full_name="Foreign Victim",
            role=UserRole.USER,
            organization_id=foreign_org.id,
            talent=talent,
        )

        # Register via public /api/auth/register -> role=ADMIN, is_superadmin=False
        reg = client.post(
            "/api/auth/register",
            json={"email": "self-admin@example.com", "password": "password123", "full_name": "Self Admin"},
        )
        assert reg.status_code == 201, reg.text
        admin_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        me = client.get("/api/auth/me", headers=admin_headers).json()
        assert me["role"] == "admin"
        assert me["is_superadmin"] is False

        assert client.post(
            "/api/v1/qa/query",
            json={"context": "team", "question": "Jak zarządzać?", "target_user_id": foreign_user.id},
            headers=admin_headers,
        ).status_code == 403

        assert client.post(
            "/api/v1/qa/query/stream",
            json={"context": "team", "question": "Jak zarządzać?", "target_user_id": foreign_user.id},
            headers=admin_headers,
        ).status_code == 403

        assert client.post(
            "/api/assistant/query",
            json={"question": "Jak zarządzać?", "target_user_id": foreign_user.id},
            headers=admin_headers,
        ).status_code == 403

        assert client.get(
            f"/api/compare/{me['id']}/{foreign_user.id}",
            headers=admin_headers,
        ).status_code == 403

        assert client.get(
            f"/api/tips/synergy/{foreign_user.id}",
            headers=admin_headers,
        ).status_code == 403

        assert client.get(
            f"/api/tips/synergy/{foreign_user.id}/stream",
            headers=admin_headers,
        ).status_code == 403

        assert client.get(
            f"/api/users/{foreign_user.id}/domains",
            headers=admin_headers,
        ).status_code == 403


class TestBypass4AssistantCacheIsolation:
    """Bypass #4: assistant.py cache keys must isolate by target_user_id and active_org_id."""

    def test_cache_does_not_leak_across_employees(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Acme Corp")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        t_achiever = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        t_empathy = _seed_talent(db_session, "empathy", "Empatia", GallupDomain.RELATIONSHIP_BUILDING)

        coach = _create_user(
            db_session,
            email="coach-cache@example.com",
            full_name="Coach Cache",
            role=UserRole.COACH,
            organization_id=org.id,
            talent=t_achiever,
        )
        emp1 = _create_user(
            db_session,
            email="emp1@acme.com",
            full_name="Emp One",
            role=UserRole.USER,
            organization_id=org.id,
            talent=t_achiever,
        )
        emp2 = _create_user(
            db_session,
            email="emp2@acme.com",
            full_name="Emp Two",
            role=UserRole.USER,
            organization_id=org.id,
            talent=t_empathy,
        )

        headers = _auth_headers(coach)
        question = "Jak efektywnie prowadzić spotkania 1:1?"

        res1 = client.post(
            "/api/assistant/query",
            json={"question": question, "target_user_id": emp1.id},
            headers=headers,
        )
        assert res1.status_code == 200, res1.text
        d1 = res1.json()
        assert "talents=Osiąganie" in d1["answer_text"]

        # Same exact question for emp2 must NOT hit emp1's cache!
        res2 = client.post(
            "/api/assistant/query",
            json={"question": question, "target_user_id": emp2.id},
            headers=headers,
        )
        assert res2.status_code == 200, res2.text
        d2 = res2.json()
        assert d2["answer_id"] != d1["answer_id"]
        assert "talents=Empatia" in d2["answer_text"]
        assert "talents=Osiąganie" not in d2["answer_text"]
        assert captured["generate_calls"] == 2

        # Repeating same question for emp1 hits emp1's own cache
        res1_repeat = client.post(
            "/api/assistant/query",
            json={"question": question, "target_user_id": emp1.id},
            headers=headers,
        )
        assert res1_repeat.status_code == 200
        assert res1_repeat.json()["answer_id"] == d1["answer_id"]
        assert captured["generate_calls"] == 2

        # Verify find_similar_query was invoked with target_user_id, active_org_id, and user_id
        assert captured["find_similar_calls"] == [
            {"organization_id": org.id, "language": "pl", "target_user_id": emp1.id, "user_id": coach.id},
            {"organization_id": org.id, "language": "pl", "target_user_id": emp2.id, "user_id": coach.id},
        ]

    def test_cache_does_not_leak_across_active_org_contexts(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        coach_ws = Organization(name="Coach WS", is_workspace=True)
        client_org = Organization(name="Client B2B")
        db_session.add_all([coach_ws, client_org])
        db_session.commit()
        db_session.refresh(coach_ws)
        db_session.refresh(client_org)

        t_achiever = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        coach = _create_user(
            db_session,
            email="coach-org-cache@example.com",
            full_name="Coach Org Cache",
            role=UserRole.COACH,
            organization_id=coach_ws.id,
            talent=t_achiever,
        )
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))
        db_session.commit()

        question = "Jak wykorzystać mój top talent?"
        res_home = client.post(
            "/api/assistant/query",
            json={"question": question},
            headers=_auth_headers(coach),
        )
        assert res_home.status_code == 200

        res_client = client.post(
            "/api/assistant/query",
            json={"question": question},
            headers=_auth_headers(coach, org_id=client_org.id),
        )
        assert res_client.status_code == 200
        assert res_client.json()["answer_id"] != res_home.json()["answer_id"]
        assert captured["generate_calls"] == 2
        assert captured["retrieve_knowledge_orgs"] == [(coach_ws.id, "pl"), (client_org.id, "pl")]

    def test_find_similar_query_sql_includes_target_user_id_filter(self, db_session):
        """Ensure find_similar_query compiles both organization_id and target_user_id filters."""
        from services.assistant_service import find_similar_query

        # Capture compiled SQL without executing pgvector operator on SQLite
        with patch.object(db_session, "query") as mock_query:
            chain = mock_query.return_value
            chain.filter.return_value = chain
            chain.order_by.return_value = chain
            chain.first.return_value = None

            find_similar_query(
                db_session,
                organization_id=7,
                embedding=[0.1] * 1536,
                language="pl",
                target_user_id=42,
                user_id=99,
            )

            # Single filter call with org, language, target_user_id, user_id, and cosine_distance
            assert chain.filter.call_count == 1
            compiled = " ".join(
                str(arg.compile(compile_kwargs={"literal_binds": True}))
                for arg in chain.filter.call_args_list[0].args
            )
            assert "user_queries.organization_id = 7" in compiled
            assert "user_queries.target_user_id = 42" in compiled
            assert "user_queries.user_id = 99" in compiled

    def test_qa_answer_does_not_leak_to_target_via_assistant_cache(self, client, db_session, monkeypatch):
        """Manager M querying /v1/qa about T must not populate /assistant/query cache for T (KAM-511 B1)."""
        from models import Team

        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Cache Asker Isolation Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        t_achiever = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        t_strategic = _seed_talent(db_session, "strategic", "Strateg", GallupDomain.STRATEGIC_THINKING)

        manager = _create_user(
            db_session,
            email="mgr-cache@example.com",
            full_name="Manager Cache",
            role=UserRole.MANAGER,
            organization_id=org.id,
            talent=t_strategic,
        )
        target = _create_user(
            db_session,
            email="target-cache@example.com",
            full_name="Target Cache",
            role=UserRole.USER,
            organization_id=org.id,
            talent=t_achiever,
        )
        secret_team = Team(name="Executive Insights", organization_id=org.id, manager_id=manager.id)
        secret_team.members.append(target)
        db_session.add(secret_team)
        db_session.commit()

        question = "Jak pracować z tymi talentami na co dzień?"

        # 1. Manager asks /api/v1/qa/query about Target (includes L1 Manager Strateg, L3 delta, L4 team)
        res_m = client.post(
            "/api/v1/qa/query",
            json={"context": "team", "question": question, "target_user_id": target.id},
            headers=_auth_headers(manager),
        )
        assert res_m.status_code == 200, res_m.text
        assert len(captured["qa_messages"]) == 1
        qa_user_prompt = captured["qa_messages"][0][1]["content"]
        assert "Strateg" in qa_user_prompt
        assert "Osiąganie" in qa_user_prompt
        assert "Executive Insights" in qa_user_prompt

        # 2. Target (USER) asks /api/assistant/query with the exact same question about self:
        #    must trigger a fresh LLM call, NEVER return Manager's cached answer_id.
        res_t = client.post(
            "/api/assistant/query",
            json={"question": question},
            headers=_auth_headers(target),
        )
        assert res_t.status_code == 200, res_t.text
        assert captured["generate_calls"] == 2
        assert res_t.json()["answer_id"] != res_m.json()["answer_id"]
        assert captured["find_similar_calls"][-1]["user_id"] == target.id


class TestBypass5CoachPositivePathAndLimits:
    """Bypass #5: Coach with OrganizationAccess & X-Organization-Id succeeds (200 OK) on all AI/Compare/Synergy/Domains routes."""

    def test_coach_cross_org_positive_flow(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        coach_ws = Organization(name="Coach WS", is_workspace=True)
        client_org = Organization(name="Client B2B")
        db_session.add_all([coach_ws, client_org])
        db_session.commit()
        db_session.refresh(coach_ws)
        db_session.refresh(client_org)

        t_achiever = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        t_strategic = _seed_talent(db_session, "strategic", "Strateg", GallupDomain.STRATEGIC_THINKING)

        coach = _create_user(
            db_session,
            email="coach-pos@example.com",
            full_name="Coach Positive",
            role=UserRole.COACH,
            organization_id=coach_ws.id,
            talent=t_achiever,
        )
        emp1 = _create_user(
            db_session,
            email="emp1@client.com",
            full_name="Client Emp 1",
            role=UserRole.USER,
            organization_id=client_org.id,
            talent=t_strategic,
        )
        emp2 = _create_user(
            db_session,
            email="emp2@client.com",
            full_name="Client Emp 2",
            role=UserRole.USER,
            organization_id=client_org.id,
            talent=t_achiever,
        )
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))
        db_session.commit()

        coach_client_headers = _auth_headers(coach, org_id=client_org.id)

        # 1. Q&A /query
        r_qa = client.post(
            "/api/v1/qa/query",
            json={"context": "team", "question": "Jak rozmawiać z Emp1?", "target_user_id": emp1.id},
            headers=coach_client_headers,
        )
        assert r_qa.status_code == 200, r_qa.text
        qa_data = r_qa.json()
        q_row = db_session.query(UserQuery).filter(UserQuery.id == qa_data["query_id"]).first()
        assert q_row is not None
        assert q_row.organization_id == client_org.id
        assert q_row.target_user_id == emp1.id

        # 2. Q&A /query/stream + /feedback
        r_stream = client.post(
            "/api/v1/qa/query/stream",
            json={"context": "team", "question": "Jak wspierać Emp1 w projekcie?", "target_user_id": emp1.id},
            headers=coach_client_headers,
        )
        assert r_stream.status_code == 200, r_stream.text
        assert "event: meta" in r_stream.text
        assert "event: done" in r_stream.text

        # Parse done payload to get query_id and answer_id from stream
        import json as _json
        done_payload = None
        for block in r_stream.text.strip().split("\n\n"):
            if block.startswith("event: done"):
                data_line = next(line for line in block.split("\n") if line.startswith("data:"))
                done_payload = _json.loads(data_line[5:].strip())
        assert done_payload is not None

        stream_query = db_session.query(UserQuery).filter(UserQuery.id == done_payload["query_id"]).first()
        assert stream_query.organization_id == client_org.id

        # Feedback WITH X-Organization-Id -> 200 OK
        r_fb_ok = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": done_payload["query_id"], "answer_id": done_payload["answer_id"], "rating": 5, "is_effective": True},
            headers=coach_client_headers,
        )
        assert r_fb_ok.status_code == 200, r_fb_ok.text

        # Feedback WITHOUT X-Organization-Id for client-org query -> 404 (context mismatch)
        r_fb_wrong_ctx = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": done_payload["query_id"], "answer_id": done_payload["answer_id"], "rating": 5},
            headers=_auth_headers(coach),
        )
        assert r_fb_wrong_ctx.status_code == 404

        # 3. Assistant /query
        r_asst = client.post(
            "/api/assistant/query",
            json={"question": "Co motywuje Emp1?", "target_user_id": emp1.id},
            headers=coach_client_headers,
        )
        assert r_asst.status_code == 200, r_asst.text

        # 4. Compare (coach vs emp1 AND emp1 vs emp2)
        r_cmp_self = client.get(f"/api/compare/{coach.id}/{emp1.id}", headers=coach_client_headers)
        assert r_cmp_self.status_code == 200, r_cmp_self.text
        r_cmp_pair = client.get(f"/api/compare/{emp1.id}/{emp2.id}", headers=coach_client_headers)
        assert r_cmp_pair.status_code == 200, r_cmp_pair.text

        # 5. Synergy Tips (sync & stream)
        r_syn = client.get(f"/api/tips/synergy/{emp1.id}", headers=coach_client_headers)
        assert r_syn.status_code == 200, r_syn.text
        r_syn_stream = client.get(f"/api/tips/synergy/{emp1.id}/stream", headers=coach_client_headers)
        assert r_syn_stream.status_code == 200, r_syn_stream.text
        assert "event: done" in r_syn_stream.text

        # 6. Domains
        r_dom = client.get(f"/api/users/{emp1.id}/domains", headers=coach_client_headers)
        assert r_dom.status_code == 200, r_dom.text
        assert r_dom.json()["strategic_thinking"] == 1

        # Verify all RAG calls used client_org.id
        assert captured["retrieve_knowledge_orgs"]
        assert all(org_id == client_org.id for org_id, _ in captured["retrieve_knowledge_orgs"])

    def test_coach_cannot_query_client_employee_under_wrong_active_org(self, client, db_session, monkeypatch):
        """Coach with access to org W and org C cannot record UserQuery for C's employee under org W."""
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        coach_ws = Organization(name="Coach WS", is_workspace=True)
        client_org = Organization(name="Client B2B")
        db_session.add_all([coach_ws, client_org])
        db_session.commit()
        db_session.refresh(coach_ws)
        db_session.refresh(client_org)

        talent = _seed_talent(db_session)
        coach = _create_user(
            db_session,
            email="coach-ctx@example.com",
            full_name="Coach Ctx",
            role=UserRole.COACH,
            organization_id=coach_ws.id,
            talent=talent,
        )
        client_emp = _create_user(
            db_session,
            email="emp@client-ctx.com",
            full_name="Client Emp",
            role=UserRole.USER,
            organization_id=client_org.id,
            talent=talent,
        )
        db_session.add(OrganizationAccess(user_id=coach.id, organization_id=client_org.id))
        db_session.commit()

        # Calling without X-Organization-Id (active_org_id == coach_ws.id) for client_emp -> 403
        home_headers = _auth_headers(coach)
        assert client.post(
            "/api/v1/qa/query",
            json={"context": "team", "question": "Test", "target_user_id": client_emp.id},
            headers=home_headers,
        ).status_code == 403
        assert client.post(
            "/api/v1/qa/query/stream",
            json={"context": "team", "question": "Test", "target_user_id": client_emp.id},
            headers=home_headers,
        ).status_code == 403
        assert client.post(
            "/api/assistant/query",
            json={"question": "Test", "target_user_id": client_emp.id},
            headers=home_headers,
        ).status_code == 403

        # Switching to X-Organization-Id: client_org.id succeeds, AND coach self-query in client_org also succeeds
        client_headers = _auth_headers(coach, org_id=client_org.id)
        assert client.post(
            "/api/v1/qa/query",
            json={"context": "self", "question": "Moje talenty w kontekście klienta"},
            headers=client_headers,
        ).status_code == 200

    def test_qa_enforces_daily_query_limit(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Limit Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        talent = _seed_talent(db_session)
        user = _create_user(
            db_session,
            email="limited@example.com",
            full_name="Limited User",
            role=UserRole.USER,
            organization_id=org.id,
            talent=talent,
        )
        db_session.add(AppSetting(key="daily_query_limit", value="2"))
        db_session.commit()

        headers = _auth_headers(user)
        assert client.post(
            "/api/v1/qa/query",
            json={"context": "self", "question": "Q1"},
            headers=headers,
        ).status_code == 200
        assert client.post(
            "/api/v1/qa/query/stream",
            json={"context": "self", "question": "Q2"},
            headers=headers,
        ).status_code == 200

        # 3rd query exceeds limit on both /query and /query/stream -> 429
        r3 = client.post(
            "/api/v1/qa/query",
            json={"context": "self", "question": "Q3"},
            headers=headers,
        )
        assert r3.status_code == 429

        r3_stream = client.post(
            "/api/v1/qa/query/stream",
            json={"context": "self", "question": "Q3 stream"},
            headers=headers,
        )
        assert r3_stream.status_code == 429


class TestAssistantCacheHitOwnership:
    """Exact-hash cache hit records the asker's own UserQuery (KAM-518 fix)."""

    def test_cache_hit_creates_own_query_counts_limit_and_accepts_feedback(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Cache Owner Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        talent = _seed_talent(db_session)
        user = _create_user(
            db_session,
            email="cache-owner@example.com",
            full_name="Cache Owner",
            role=UserRole.USER,
            organization_id=org.id,
            talent=talent,
        )
        db_session.add(AppSetting(key="daily_query_limit", value="3"))
        db_session.commit()

        headers = _auth_headers(user)
        question = "Jak lepiej planować tydzień?"

        first = client.post("/api/assistant/query", json={"question": question}, headers=headers)
        assert first.status_code == 200, first.text
        d1 = first.json()

        hit = client.post("/api/assistant/query", json={"question": question}, headers=headers)
        assert hit.status_code == 200, hit.text
        d2 = hit.json()
        assert captured["generate_calls"] == 1
        assert d2["answer_id"] == d1["answer_id"]
        assert d2["query_id"] != d1["query_id"]

        own = db_session.query(UserQuery).filter(UserQuery.id == d2["query_id"]).first()
        assert own is not None
        assert own.user_id == user.id
        assert own.matched_query_id == d1["query_id"]
        assert own.is_unique is False

        fb = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": d2["query_id"], "answer_id": d2["answer_id"], "rating": 5},
            headers=headers,
        )
        assert fb.status_code == 200, fb.text

        # A hit on a hit row still resolves to the original answer
        hit2 = client.post("/api/assistant/query", json={"question": question}, headers=headers)
        assert hit2.status_code == 200, hit2.text
        assert hit2.json()["answer_id"] == d1["answer_id"]
        assert captured["generate_calls"] == 1

        # Cache hits count toward the daily limit (3 rows already)
        over = client.post("/api/assistant/query", json={"question": question}, headers=headers)
        assert over.status_code == 429

    def test_semantic_hit_on_cache_hit_row_reuses_original_answer(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Semantic Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        talent = _seed_talent(db_session)
        user = _create_user(
            db_session,
            email="semantic@example.com",
            full_name="Semantic User",
            role=UserRole.USER,
            organization_id=org.id,
            talent=talent,
        )
        headers = _auth_headers(user)

        d1 = client.post("/api/assistant/query", json={"question": "Pytanie A"}, headers=headers).json()
        d2 = client.post("/api/assistant/query", json={"question": "Pytanie A"}, headers=headers).json()
        hit_row_id = d2["query_id"]

        # Semantic search returns the answerless cache-hit row
        def similar_returns_hit_row(_db, *_args, **_kwargs):
            return _db.query(UserQuery).filter(UserQuery.id == hit_row_id).first()

        monkeypatch.setattr("routers.assistant.find_similar_query", similar_returns_hit_row)

        res = client.post("/api/assistant/query", json={"question": "Pytanie A?"}, headers=headers)
        assert res.status_code == 200, res.text
        d3 = res.json()
        assert d3["answer_id"] == d1["answer_id"]
        assert captured["generate_calls"] == 1
        row = db_session.query(UserQuery).filter(UserQuery.id == d3["query_id"]).first()
        assert row.matched_query_id == d1["query_id"]

    def test_feedback_rejects_unrelated_answer(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)

        org = Organization(name="Feedback Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        talent = _seed_talent(db_session)
        user = _create_user(
            db_session,
            email="feedback-neg@example.com",
            full_name="Feedback Neg",
            role=UserRole.USER,
            organization_id=org.id,
            talent=talent,
        )
        headers = _auth_headers(user)

        a = client.post("/api/assistant/query", json={"question": "Pierwsze"}, headers=headers).json()
        b = client.post("/api/assistant/query", json={"question": "Drugie"}, headers=headers).json()

        res = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": a["query_id"], "answer_id": b["answer_id"], "rating": 3},
            headers=headers,
        )
        assert res.status_code == 404, res.text


class TestKAM503ReviewFollowups:
    """Second-review follow-ups on 2c757fd (KAM-503).

    1. A `matched_query_id` written before f6b9f84 may point at a row of another
       target user (find_similar_query used to filter by org + language only).
       Following it must never serve that user's answer.
    2. An over-limit request must be rejected before the paid embedding call.
    3. A failed LLM call must not leave an answerless UserQuery behind that
       consumes the daily limit.
    """

    @staticmethod
    def _setup_coach_with_two_clients(db_session):
        org = Organization(name="Coach Workspace Followups", is_workspace=True)
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

        t_achiever = _seed_talent(db_session, "achiever", "Osiąganie", GallupDomain.EXECUTING)
        t_empathy = _seed_talent(db_session, "empathy", "Empatia", GallupDomain.RELATIONSHIP_BUILDING)

        coach = _create_user(
            db_session,
            email="coach-followups@example.com",
            full_name="Coach Followups",
            role=UserRole.COACH,
            organization_id=org.id,
            talent=t_achiever,
        )
        client_a = _create_user(
            db_session,
            email="client-a@example.com",
            full_name="Client A",
            role=UserRole.USER,
            organization_id=org.id,
            talent=t_achiever,
        )
        client_b = _create_user(
            db_session,
            email="client-b@example.com",
            full_name="Client B",
            role=UserRole.USER,
            organization_id=org.id,
            talent=t_empathy,
        )
        return org, coach, client_a, client_b

    @staticmethod
    def _seed_legacy_cross_target_pointer(db_session, org, coach, client_a, client_b, question):
        """Recreate pre-f6b9f84 data: a row about A whose matched_query_id points at B."""
        from models import GeneratedAnswer
        from services.assistant_service import compute_question_hash

        question_hash = compute_question_hash(question)
        row_b = UserQuery(
            user_id=coach.id,
            target_user_id=client_b.id,
            organization_id=org.id,
            question=question,
            question_hash=question_hash,
            embedding=[0.1] * 1536,
            language="pl",
            is_unique=True,
        )
        db_session.add(row_b)
        db_session.flush()
        answer_b = GeneratedAnswer(
            query_id=row_b.id,
            answer_text="PRIVATE ANSWER ABOUT CLIENT B",
            model_name="legacy-model",
            sources=[],
        )
        db_session.add(answer_b)
        db_session.flush()
        row_a = UserQuery(
            user_id=coach.id,
            target_user_id=client_a.id,
            organization_id=org.id,
            question=question,
            question_hash=question_hash,
            embedding=[0.1] * 1536,
            language="pl",
            is_unique=False,
            matched_query_id=row_b.id,
        )
        db_session.add(row_a)
        db_session.commit()
        return row_a, row_b, answer_b

    def test_exact_hash_hit_does_not_follow_legacy_cross_target_pointer(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        org, coach, client_a, client_b = self._setup_coach_with_two_clients(db_session)
        question = "Jak motywować tę osobę?"
        _row_a, _row_b, answer_b = self._seed_legacy_cross_target_pointer(
            db_session, org, coach, client_a, client_b, question
        )

        res = client.post(
            "/api/assistant/query",
            json={"question": question, "target_user_id": client_a.id},
            headers=_auth_headers(coach),
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["answer_id"] != answer_b.id
        assert "CLIENT B" not in data["answer_text"]
        assert "talents=Osiąganie" in data["answer_text"]
        assert captured["generate_calls"] == 1

    def test_semantic_hit_does_not_follow_legacy_cross_target_pointer(self, client, db_session, monkeypatch):
        captured = _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        org, coach, client_a, client_b = self._setup_coach_with_two_clients(db_session)
        row_a, _row_b, answer_b = self._seed_legacy_cross_target_pointer(
            db_session, org, coach, client_a, client_b, "Stare pytanie"
        )
        row_a_id = row_a.id

        def similar_returns_legacy_row(_db, *_args, **_kwargs):
            return _db.query(UserQuery).filter(UserQuery.id == row_a_id).first()

        monkeypatch.setattr("routers.assistant.find_similar_query", similar_returns_legacy_row)

        res = client.post(
            "/api/assistant/query",
            json={"question": "Zupełnie inne brzmienie", "target_user_id": client_a.id},
            headers=_auth_headers(coach),
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["answer_id"] != answer_b.id
        assert "CLIENT B" not in data["answer_text"]
        assert captured["generate_calls"] == 1
        new_row = db_session.query(UserQuery).filter(UserQuery.id == data["query_id"]).first()
        assert new_row.matched_query_id is None
        assert new_row.is_unique is True

    @pytest.mark.parametrize(
        "path,embedding_target",
        [
            ("/api/v1/qa/query", "routers.qa.get_embedding"),
            ("/api/v1/qa/query/stream", "routers.qa.get_embedding"),
            ("/api/assistant/query", "routers.assistant.get_embedding"),
        ],
    )
    def test_over_limit_request_is_rejected_before_embedding(
        self, client, db_session, monkeypatch, path, embedding_target
    ):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        org, coach, client_a, _client_b = self._setup_coach_with_two_clients(db_session)
        db_session.add(AppSetting(key="daily_query_limit", value="1"))
        db_session.add(
            UserQuery(
                user_id=coach.id,
                target_user_id=client_a.id,
                organization_id=org.id,
                question="already used",
                question_hash="used-hash",
                embedding=[0.1] * 1536,
                language="pl",
                is_unique=True,
            )
        )
        db_session.commit()

        embedding_calls = {"n": 0}

        def counting_embedding(_db, _text):
            embedding_calls["n"] += 1
            return [0.1] * 1536

        monkeypatch.setattr(embedding_target, counting_embedding)

        res = client.post(
            path,
            json={"context": "team", "question": "Nowe pytanie po limicie", "target_user_id": client_a.id},
            headers=_auth_headers(coach),
        )
        assert res.status_code == 429, res.text
        assert embedding_calls["n"] == 0

    @pytest.mark.parametrize(
        "path,generate_target",
        [
            ("/api/v1/qa/query", "routers.qa.generate_answer"),
            ("/api/assistant/query", "routers.assistant.generate_answer"),
        ],
    )
    def test_failed_llm_call_does_not_consume_daily_limit(
        self, client, db_session, monkeypatch, path, generate_target
    ):
        from fastapi import HTTPException

        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        _org, coach, client_a, _client_b = self._setup_coach_with_two_clients(db_session)
        db_session.add(AppSetting(key="daily_query_limit", value="1"))
        db_session.commit()

        def failing_generate(*_args, **_kwargs):
            raise HTTPException(status_code=503, detail="LLM provider unavailable")

        monkeypatch.setattr(generate_target, failing_generate)

        res = client.post(
            path,
            json={"context": "team", "question": "Pytanie w czasie awarii", "target_user_id": client_a.id},
            headers=_auth_headers(coach),
        )
        assert res.status_code == 503, res.text
        db_session.expire_all()
        assert db_session.query(UserQuery).filter(UserQuery.user_id == coach.id).count() == 0

        # Provider is back: the single allowed query must still be available.
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        retry = client.post(
            path,
            json={"context": "team", "question": "Pytanie w czasie awarii", "target_user_id": client_a.id},
            headers=_auth_headers(coach),
        )
        assert retry.status_code == 200, retry.text

    @pytest.mark.parametrize("failure", ["stream_error", "generate_error", "empty_answer"])
    def test_failed_sse_answer_does_not_consume_daily_limit(self, client, db_session, monkeypatch, failure):
        from openai import OpenAIError

        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        _org, coach, client_a, _client_b = self._setup_coach_with_two_clients(db_session)
        db_session.add(AppSetting(key="daily_query_limit", value="1"))
        db_session.add(
            AppSetting(key="qa_streaming_enabled", value="false" if failure == "generate_error" else "true")
        )
        db_session.commit()

        if failure == "stream_error":
            def broken_stream(*_args, **_kwargs):
                yield "Częściowa "
                raise OpenAIError("provider dropped the stream")

            monkeypatch.setattr("routers.qa.stream_answer_chunks", broken_stream)
        elif failure == "generate_error":
            def broken_generate(*_args, **_kwargs):
                raise OpenAIError("provider unavailable")

            monkeypatch.setattr("routers.qa.generate_answer", broken_generate)
        else:
            monkeypatch.setattr("routers.qa.stream_answer_chunks", lambda *_a, **_k: iter(["   "]))

        body = {"context": "team", "question": "Pytanie przez SSE", "target_user_id": client_a.id}
        res = client.post("/api/v1/qa/query/stream", json=body, headers=_auth_headers(coach))
        assert res.status_code == 200, res.text
        assert "event: error" in res.text
        assert "event: done" not in res.text
        db_session.expire_all()
        assert db_session.query(UserQuery).filter(UserQuery.user_id == coach.id).count() == 0

        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        retry = client.post("/api/v1/qa/query/stream", json=body, headers=_auth_headers(coach))
        assert retry.status_code == 200, retry.text
        assert "event: done" in retry.text

    def test_feedback_rejects_answer_behind_legacy_cross_target_pointer(self, client, db_session, monkeypatch):
        _patch_sqlite_ai_pipeline(monkeypatch, db_session)
        org, coach, client_a, client_b = self._setup_coach_with_two_clients(db_session)
        row_a, _row_b, answer_b = self._seed_legacy_cross_target_pointer(
            db_session, org, coach, client_a, client_b, "Pytanie legacy"
        )

        res = client.post(
            "/api/v1/qa/feedback",
            json={"query_id": row_a.id, "answer_id": answer_b.id, "rating": 5},
            headers=_auth_headers(coach),
        )
        assert res.status_code == 404, res.text
