"""Assistant service for embeddings, retrieval, and prompt building."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
from typing import Iterable, Sequence

from fastapi import HTTPException, status
from openai import OpenAI, OpenAIError
from sqlalchemy import case, func, or_, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from config import settings
from models import ALLOWED_RENDER_MODES, GeneratedAnswer, KnowledgeItem, Talent, TalentTranslation, User, UserQuery, UserTalent
from services.settings_service import get_setting


logger = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "pl"
DEFAULT_RENDER_MODE = "freeform"
TOP_K_SOURCES_DEFAULT = 8
MAX_COSINE_DISTANCE_DEFAULT = 0.75


def normalize_render_mode(value: object, *, default: str = DEFAULT_RENDER_MODE) -> str:
    """Normalize a render_mode string against ALLOWED_RENDER_MODES."""
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ALLOWED_RENDER_MODES:
            return normalized
    return default


def get_openrouter_client() -> OpenAI:
    """Initialize OpenRouter client via OpenAI SDK.
    
    Raises:
        HTTPException: If OpenRouter API key is not configured.
    """
    if not settings.openrouter_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI assistant is not configured. Please set OPENROUTER_API_KEY in environment."
        )
    return OpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
    )


def normalize_question(question: str) -> str:
    """Normalize question text for hashing."""
    normalized = question.strip().lower()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def compute_question_hash(question: str) -> str:
    """Compute a deterministic hash for exact-match detection."""
    normalized = normalize_question(question)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def get_user_talents(db: Session, user_id: int, language: str) -> list[dict]:
    """Return ordered talent info for a user in a given language."""
    talents = (
        db.query(UserTalent, TalentTranslation, Talent)
        .join(TalentTranslation, UserTalent.talent_id == TalentTranslation.talent_id)
        .join(Talent, UserTalent.talent_id == Talent.id)
        .filter(UserTalent.user_id == user_id, TalentTranslation.language == language)
        .order_by(UserTalent.rank.asc())
        .all()
    )
    if not talents:
        return []
    return [
        {
            "name": trans.name,
            "rank": ut.rank,
            "domain": t.domain.value if hasattr(t.domain, "value") else str(t.domain)
        }
        for ut, trans, t in talents
    ]


def get_embedding(db: Session, text: str) -> list[float]:
    """Generate embedding for the given text using OpenRouter.
    
    Raises:
        HTTPException: If embedding generation fails.
    """
    try:
        client = get_openrouter_client()
        embedding_model = get_setting(db, "openrouter_embedding_model")
        response = client.embeddings.create(
            model=embedding_model,
            input=text,
        )
        return response.data[0].embedding
    except OpenAIError as e:
        logger.error(f"OpenRouter embedding error: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Usługa generowania embeddingów jest chwilowo niedostępna. Spróbuj ponownie za chwilę."
        )


def _base_knowledge_query(
    db: Session,
    organization_id: int,
    language: str,
):
    """Build base RAG query excluding formatting instruction and intent_prompt entries."""
    return db.query(KnowledgeItem).filter(
        KnowledgeItem.is_active.is_(True),
        KnowledgeItem.language == language,
        KnowledgeItem.section != "instructions",
        func.coalesce(func.json_extract_path_text(KnowledgeItem.metadata_json, "content_type"), "") != "intent_prompt",
        func.coalesce(func.json_extract_path_text(KnowledgeItem.metadata_json, "contentType"), "") != "intent_prompt",
        (KnowledgeItem.organization_id.is_(None) | (KnowledgeItem.organization_id == organization_id)),
    )


def _parse_valid_cosine_distance(value: object) -> float | None:
    """Parse a finite cosine distance threshold in (0.0, 2.0], rejecting booleans/invalid values."""
    if isinstance(value, bool):
        return None
    try:
        val = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return val if 0.0 < val <= 2.0 else None


def _resolve_max_cosine_distance(db: Session, override: float | None) -> float:
    """Resolve and validate the max cosine distance cutoff in (0.0, 2.0]."""
    if override is not None:
        parsed = _parse_valid_cosine_distance(override)
        if parsed is not None:
            return parsed
        logger.warning(
            "Invalid max_cosine_distance override %r; falling back to configured setting/default",
            override,
        )

    raw = get_setting(db, "rag_max_cosine_distance")
    if not raw:
        return MAX_COSINE_DISTANCE_DEFAULT
    parsed = _parse_valid_cosine_distance(raw)
    if parsed is not None:
        return parsed
    logger.warning("Invalid rag_max_cosine_distance setting %r; falling back to %s", raw, MAX_COSINE_DISTANCE_DEFAULT)
    return MAX_COSINE_DISTANCE_DEFAULT


def _enable_pgvector_iterative_scan(
    db: Session,
    *,
    max_scan_tuples: int | None = None,
) -> None:
    """Enable pgvector HNSW iterative scan on PostgreSQL to prevent post-filter truncation."""
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return
    with db.begin_nested() as savepoint:
        try:
            db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
            if max_scan_tuples is not None:
                db.execute(text(f"SET LOCAL hnsw.max_scan_tuples = {int(max_scan_tuples)}"))
        except SQLAlchemyError as exc:
            savepoint.rollback()
            logger.warning("Could not enable hnsw.iterative_scan (pgvector < 0.8.0?): %s", exc)


def retrieve_knowledge(
    db: Session,
    organization_id: int,
    embedding: list[float],
    language: str,
    top_k: int | None = None,
    max_cosine_distance: float | None = None,
) -> list[KnowledgeItem]:
    """Retrieve curated knowledge items using vector similarity with a relevance cutoff.
    
    Returns both global knowledge (organization_id=null) and org-specific knowledge
    whose cosine distance to `embedding` is <= `max_cosine_distance`.
    Global knowledge contains general talent management advice.
    Org-specific knowledge contains cultural/team-specific context added by org admins.
    
    If top_k is not provided, reads from app_settings (rag_top_k) or defaults to 8.
    If max_cosine_distance is not provided, reads rag_max_cosine_distance or defaults to 0.75.
    """
    if top_k is None:
        top_k = int(get_setting(db, "rag_top_k") or str(TOP_K_SOURCES_DEFAULT))
    cutoff = _resolve_max_cosine_distance(db, max_cosine_distance)
    distance_expr = KnowledgeItem.embedding.cosine_distance(embedding)
    _enable_pgvector_iterative_scan(db)

    return (
        _base_knowledge_query(db, organization_id, language)
        .filter(distance_expr <= cutoff)
        .order_by(distance_expr)
        .limit(top_k)
        .all()
    )


def retrieve_knowledge_with_reranking(
    db: Session,
    organization_id: int,
    embedding: list[float],
    language: str,
    top_k: int | None = None,
    domain_hint: str | None = None,
    content_type_hint: str | None = None,
) -> list[KnowledgeItem]:
    """Two-phase retrieval with metadata-based re-ranking.
    
    Phase 1: Fetch top_k * 2 candidates via cosine similarity.
    Phase 2: Re-score using metadata boost (domain, content_type match).
    Return top_k best items.
    
    This function is prepared for future activation. Currently not called
    in the main flow — use retrieve_knowledge() instead.
    """
    if top_k is None:
        top_k = int(get_setting(db, "rag_top_k") or str(TOP_K_SOURCES_DEFAULT))

    # Phase 1: Over-fetch candidates
    candidates = (
        _base_knowledge_query(db, organization_id, language)
        .order_by(KnowledgeItem.embedding.cosine_distance(embedding))
        .limit(top_k * 2)
        .all()
    )

    if not candidates:
        return []

    # Phase 2: Re-rank with metadata boost
    scored: list[tuple[float, KnowledgeItem]] = []
    for item in candidates:
        # Base score from cosine similarity (position-based approximation)
        base_score = 1.0
        meta = item.metadata_json or {}

        # Domain boost: +20% if domain matches hint
        if domain_hint and meta.get("domain") == domain_hint:
            base_score *= 1.2

        # Content type boost: +15% if content_type matches hint
        if content_type_hint and meta.get("content_type") == content_type_hint:
            base_score *= 1.15

        scored.append((base_score, item))

    # Sort by boosted score descending, take top_k
    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[:top_k]]


from services.domains import DOMAIN_LABELS_BILINGUAL as DOMAIN_LABELS


def retrieve_instruction(db: Session, intent: str, language: str) -> tuple[str | None, str]:
    """Fetch dedicated instruction content and its preferred render mode.
    
    Returns (content, render_mode)
    render_mode defaults to 'freeform' if not found.
    Intent classes are derived from unique category values of instruction entries.
    """
    if intent == "default":
        return None, "freeform"

    instruction = (
        db.query(KnowledgeItem)
        .filter(
            or_(
                KnowledgeItem.section == "instructions",
                func.json_extract_path_text(KnowledgeItem.metadata_json, "content_type") == "intent_prompt",
                func.json_extract_path_text(KnowledgeItem.metadata_json, "contentType") == "intent_prompt",
            ),
            KnowledgeItem.is_active.is_(True),
            KnowledgeItem.language == language,
            KnowledgeItem.organization_id.is_(None),
            KnowledgeItem.category == intent,
        )
        .order_by(
            case((KnowledgeItem.section == "instructions", 0), else_=1),
            KnowledgeItem.id.asc(),
        )
        .first()
    )
    if instruction:
        meta = instruction.metadata_json or {}
        raw_render_mode = meta.get("render_mode", DEFAULT_RENDER_MODE)
        render_mode = normalize_render_mode(raw_render_mode, default=DEFAULT_RENDER_MODE)
        if raw_render_mode != render_mode:
            logger.warning(
                "Invalid render_mode %r on KnowledgeItem id=%s; falling back to %s",
                raw_render_mode,
                instruction.id,
                render_mode,
            )
        logger.info(f"Retrieved instruction for intent '{intent}': {instruction.title} (render_mode={render_mode})")
        return instruction.content, render_mode
    return None, DEFAULT_RENDER_MODE


def build_prompt(
    db: Session,
    question: str,
    talents: Iterable[dict],
    knowledge_items: Iterable[KnowledgeItem],
    language: str,
    instruction_content: str | None = None,
) -> list[dict]:
    """Build chat prompt messages for LLM using configurable system prompt.
    
    Args:
        instruction_content: Optional format instruction from KB (driven by intent classification).
    """
    if talents:
        talents_lines = []
        for t in talents:
            domain_label = DOMAIN_LABELS.get(t["domain"], t["domain"])
            line = f"Rank {t['rank']}: {t['name']} (Domena: {domain_label})"
            if t["rank"] <= 5:
                line = f"[TOP 5] {line}"
            talents_lines.append(line)
        talents_section = "\n".join(talents_lines)
    else:
        talents_section = "Brak danych o talentach."

    knowledge_section = "\n".join(f"- {item.content}" for item in knowledge_items) or "Brak dodatkowej wiedzy."

    # Get configurable system prompt from settings (editable by admin)
    system_prompt_base = get_setting(db, "system_prompt")
    system_message = f"{system_prompt_base} Odpowiedzi udzielaj w języku: {language}."

    # Build user message with optional instruction section
    parts = []
    if instruction_content:
        parts.append(f"INSTRUKCJA FORMATU ODPOWIEDZI:\n{instruction_content}")
    parts.append(f"Kontekst talentów:\n{talents_section}")
    parts.append(f"Kontekst wiedzy kuratorowanej:\n{knowledge_section}")
    parts.append(f"Pytanie użytkownika:\n{question}")

    user_message = "\n\n".join(parts)

    return [
        {"role": "system", "content": system_message},
        {"role": "user", "content": user_message},
    ]


def generate_answer(
    db: Session,
    question: str,
    talents: Iterable[dict],
    knowledge_items: Iterable[KnowledgeItem],
    language: str,
    instruction_content: str | None = None,
    messages_override: list[dict] | None = None,
    model_name: str | None = None,
) -> tuple[str, str]:
    """Generate answer using LLM.
    
    Args:
        instruction_content: Optional format instruction from KB.
        messages_override: Optional pre-built chat messages (e.g. from ContextAssembler).
        model_name: Optional model; defaults to the openrouter_chat_model setting.
    
    Raises:
        HTTPException: If LLM API call fails.
    """
    try:
        client = get_openrouter_client()
        model_name = model_name or get_setting(db, "openrouter_chat_model")
        messages = (
            messages_override
            if messages_override is not None
            else build_prompt(
                db, question, talents, knowledge_items, language,
                instruction_content=instruction_content,
            )
        )
        
        total_chars = sum(len(m.get("content", "")) for m in messages)
        logger.info(f"--- LLM REQUEST (Model: {model_name}, messages={len(messages)}, chars={total_chars}) ---")

        response = client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=0.4,
        )
        answer_text = response.choices[0].message.content.strip()
        return answer_text, model_name
    except OpenAIError as e:
        logger.error(f"OpenRouter chat completion error: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Usługa AI jest chwilowo niedostępna. Spróbuj ponownie za chwilę."
        )


def stream_answer_chunks(
    model_name: str,
    messages: list[dict],
    temperature: float = 0.4,
):
    """Stream answer text chunks from LLM (SSE support).

    Yields text deltas as they arrive from the provider.
    Note: deliberately takes no DB session — this generator runs after the
    request-scoped session may have been closed (StreamingResponse).

    Raises:
        OpenAIError: propagated to the caller, which translates it into an
        SSE error event (cannot raise HTTPException mid-stream).
    """
    client = get_openrouter_client()
    stream = client.chat.completions.create(
        model=model_name,
        messages=messages,
        temperature=temperature,
        stream=True,
    )
    for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta and delta.content:
            yield delta.content


def find_similar_query(
    db: Session,
    organization_id: int,
    embedding: list[float],
    language: str,
    target_user_id: int,
    user_id: int,
    threshold: float = 0.9,
) -> UserQuery | None:
    """Find a semantically similar query scoped to organization, language, target_user, and asker."""
    max_distance = 1 - threshold
    _enable_pgvector_iterative_scan(db, max_scan_tuples=1000)
    return (
        db.query(UserQuery)
        .filter(
            UserQuery.organization_id == organization_id,
            UserQuery.language == language,
            UserQuery.target_user_id == target_user_id,
            UserQuery.user_id == user_id,
            UserQuery.embedding.cosine_distance(embedding) <= max_distance,
        )
        .order_by(UserQuery.embedding.cosine_distance(embedding))
        .first()
    )


def get_accessible_user(
    db: Session,
    current_user: User,
    target_user_id: int,
    active_org_id: int | None = None,
) -> User:
    """Fetch a user by ID, enforce check_user_access, and verify active_org_id scope for other users."""
    from auth import check_user_access
    from models import Team, user_teams

    target_user = db.query(User).filter(User.id == target_user_id).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    if not check_user_access(db, current_user, target_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this user",
        )
    if active_org_id is not None and target_user.id != current_user.id:
        in_active_org = target_user.organization_id == active_org_id
        if not in_active_org:
            in_active_org = (
                db.query(Team.id)
                .join(user_teams, Team.id == user_teams.c.team_id)
                .filter(
                    user_teams.c.user_id == target_user.id,
                    Team.organization_id == active_org_id,
                )
                .first()
                is not None
            )
        if not in_active_org:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Target user does not belong to the active organization context",
            )
    return target_user


def matched_query_id_in_scope(db: Session, query: UserQuery) -> int | None:
    """Id of the row ``query`` matched, if it is about the same subject and asker.

    The matched row counts only when it has the same organization, asker,
    target user and language. Rows written before f6b9f84 can point at a row
    about another target user (find_similar_query then filtered by organization
    and language only), and that person's answer must never be served, or
    rated, as if it were about this one.
    """
    if query.matched_query_id is None or query.target_user_id is None:
        return None
    matched = (
        db.query(UserQuery.id)
        .filter(
            UserQuery.id == query.matched_query_id,
            UserQuery.user_id == query.user_id,
            UserQuery.organization_id == query.organization_id,
            UserQuery.target_user_id == query.target_user_id,
            UserQuery.language == query.language,
        )
        .first()
    )
    return matched.id if matched else None


def discard_unanswered_query(db: Session, query_id: int) -> None:
    """Delete a committed UserQuery whose answer could not be produced.

    The query is committed before the LLM call (to release the daily-limit
    lock), so without this a failed provider call would consume the user's
    daily limit and shadow older answered rows in the exact-hash cache.
    Errors here are logged, never raised: the caller re-raises the original.
    """
    try:
        db.rollback()
        has_answer = db.query(GeneratedAnswer.id).filter(GeneratedAnswer.query_id == query_id).exists()
        deleted = db.query(UserQuery).filter(UserQuery.id == query_id, ~has_answer).delete(
            synchronize_session=False
        )
        db.commit()
        if deleted:
            key = db.identity_key(UserQuery, (query_id,))
            stale = db.identity_map.get(key)
            if stale is not None:
                db.expunge(stale)
    except Exception:
        db.rollback()
        logger.exception("Could not discard unanswered UserQuery %s", query_id)


def enforce_daily_query_limit(db: Session, user_id: int, *, lock: bool = True) -> None:
    """Enforce per-user 24h query limit configured via AppSetting.

    With ``lock=False`` this is a cheap pre-check, run before the paid
    embedding call so an over-limit user costs nothing. It does not hold the
    row lock, so the authoritative ``lock=True`` check must still run right
    before the UserQuery insert.
    """
    daily_limit_raw = get_setting(db, "daily_query_limit")
    if not daily_limit_raw:
        return
    daily_limit = int(daily_limit_raw)
    if daily_limit <= 0:
        return
    # Serialize concurrent queries of the same user: the row lock is held until
    # the caller commits its UserQuery, so count-then-insert cannot overshoot
    # the limit. Callers must insert and commit right after this call (no
    # network I/O in between). FOR NO KEY UPDATE does not conflict with FK
    # inserts referencing the user; it is a no-op on SQLite (tests).
    if lock:
        db.query(User.id).filter(User.id == user_id).with_for_update(key_share=True).first()
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    usage_count = (
        db.query(UserQuery)
        .filter(
            UserQuery.user_id == user_id,
            UserQuery.created_at >= since,
        )
        .count()
    )
    if usage_count >= daily_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily query limit exceeded.",
        )
