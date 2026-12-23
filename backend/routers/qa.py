"""QA v1 router for Talent->Competency->Action flow."""
from datetime import datetime, timezone
import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openai import OpenAIError
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from auth import check_org_access, check_user_access, get_current_active_org_id, get_current_user
from config import settings
from database import SessionLocal, get_db
from models import (
    ConversationMessage,
    ConversationThread,
    GeneratedAnswer,
    Team,
    User,
    UserFeedback,
    UserQuery,
    UserRole,
)
from schemas import (
    QAAnswer,
    QAFeedbackRequest,
    QAHistoryItem,
    QAQueryRequest,
    QAQueryResponse,
    QAThreadDetail,
    QAThreadMessageItem,
    QAThreadSummary,
)
from services.assistant_service import (
    compute_question_hash,
    discard_unanswered_query,
    enforce_daily_query_limit,
    generate_answer,
    get_accessible_user,
    get_embedding,
    matched_query_id_in_scope,
    normalize_render_mode,
    retrieve_instruction,
    retrieve_knowledge,
    stream_answer_chunks,
)
from services.context_assembler import assemble_conversation_messages, assemble_qa_messages
from services.conversation_service import delete_thread_content, lock_owned_thread, scrub_queries
from services.intent_service import classify_intent
from services.settings_service import get_setting

THREAD_DELETED_DETAIL = "Ta rozmowa została usunięta."


def _validate_team_access(
    db: Session,
    *,
    current_user: User,
    target_user: User,
    active_org_id: int,
    team_id: int,
) -> None:
    """Validate explicit team_id belongs to active_org_id and is accessible for both caller and target."""
    team = (
        db.query(Team)
        .options(selectinload(Team.members))
        .filter(Team.id == team_id)
        .first()
    )
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")
    if team.organization_id != active_org_id or not check_org_access(db, current_user, team.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this team")
    if (
        current_user.role == UserRole.USER
        and not current_user.is_superadmin
        and not any(m.id == current_user.id for m in team.members)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this team")
    if not any(m.id == target_user.id for m in team.members):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target user is not a member of the specified team",
        )

router = APIRouter(prefix="/v1/qa", tags=["qa-v1"])
logger = logging.getLogger(__name__)


def _build_thread_title(question: str, *, max_len: int = 120) -> str:
    collapsed = " ".join(question.split()).strip()
    if not collapsed:
        return "Nowa rozmowa"
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 1].rstrip() + "…"


def _thread_context(thread: ConversationThread, viewer_id: int) -> str:
    if thread.context == "team" or (
        thread.target_user_id is not None and thread.target_user_id != viewer_id
    ):
        return "team"
    return "self"


def _can_access_thread_target(
    db: Session,
    current_user: User,
    thread: ConversationThread,
    access_cache: dict[int, bool] | None = None,
) -> bool:
    """Return True if the thread's target user is accessible to current_user."""
    if thread.target_user_id is None:
        return thread.context == "self"
    if thread.target_user_id == current_user.id:
        return True
    if thread.target_user is None:
        return False
    if access_cache is not None and thread.target_user_id in access_cache:
        return access_cache[thread.target_user_id]
    allowed = check_user_access(db, current_user, thread.target_user)
    if access_cache is not None:
        access_cache[thread.target_user_id] = allowed
    return allowed


def _require_situation_talks() -> None:
    if not settings.situation_talks_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def _reject_team_id(request: QAQueryRequest) -> None:
    """A conversation with a kind is about people, never about a team."""
    if request.team_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Team cannot be set for this conversation kind",
        )


def _resolve_thread_context(
    db: Session,
    *,
    thread_id: int | None,
    current_user: User,
    active_org_id: int,
    request: QAQueryRequest,
) -> tuple[int | None, int, int | None, list[dict[str, str]], str | None]:
    """Validate optional thread_id ownership/org scope and materialize history before db.commit()."""
    if request.kind is not None:
        _require_situation_talks()

    if thread_id is None:
        target_user_id = request.target_user_id or current_user.id
        if request.kind is not None:
            _reject_team_id(request)
            if (request.kind == "self") != (target_user_id == current_user.id):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Target user does not match the conversation kind",
                )
        return None, target_user_id, request.team_id, [], request.kind

    thread = (
        db.query(ConversationThread)
        .options(
            selectinload(ConversationThread.target_user),
            selectinload(ConversationThread.messages),
        )
        .filter(ConversationThread.id == thread_id)
        .first()
    )
    if (
        not thread
        or thread.user_id != current_user.id
        or thread.organization_id != active_org_id
        or not _can_access_thread_target(db, current_user, thread)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found")

    if thread.kind is not None:
        _require_situation_talks()
    if request.kind is not None and request.kind != thread.kind:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversation kind does not match conversation thread",
        )
    if thread.kind is not None:
        _reject_team_id(request)

    if thread.context == "self":
        if request.target_user_id is not None and request.target_user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target user does not match conversation thread",
            )
        effective_target_user_id = thread.target_user_id or current_user.id
    elif request.target_user_id is not None:
        if request.target_user_id != thread.target_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target user does not match conversation thread",
            )
        effective_target_user_id = request.target_user_id
    else:
        if thread.kind is None and request.context == "self" and thread.target_user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Conversation thread belongs to a different target user",
            )
        effective_target_user_id = thread.target_user_id  # type: ignore[assignment]

    if request.team_id is not None and thread.team_id is not None and request.team_id != thread.team_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Team does not match conversation thread",
        )
    effective_team_id = request.team_id if request.team_id is not None else thread.team_id
    history = [{"role": m.role, "content": m.content} for m in thread.messages]
    return thread.id, effective_target_user_id, effective_team_id, history, thread.kind


def _persist_thread_turn(
    db: Session,
    *,
    thread_id: int | None,
    user_id: int,
    organization_id: int,
    target_user_id: int,
    team_id: int | None,
    question: str,
    answer_text: str,
    render_mode: str,
    query_id: int,
    kind: str | None = None,
) -> int | None:
    """Create or append a (user, assistant) turn to ConversationThread."""
    if thread_id is None:
        thread = ConversationThread(
            user_id=user_id,
            organization_id=organization_id,
            context="self" if target_user_id == user_id else "team",
            target_user_id=target_user_id,
            team_id=team_id,
            title=_build_thread_title(question),
            kind=kind,
        )
        db.add(thread)
        db.flush()
    else:
        thread = lock_owned_thread(
            db, thread_id=thread_id, user_id=user_id, organization_id=organization_id
        )
        if not thread:
            return None
        thread.updated_at = datetime.now(timezone.utc)

    db.add(
        ConversationMessage(
            thread_id=thread.id,
            role="user",
            content=question,
            render_mode=None,
            query_id=query_id,
        )
    )
    db.add(
        ConversationMessage(
            thread_id=thread.id,
            role="assistant",
            content=answer_text,
            render_mode=render_mode,
            query_id=query_id,
        )
    )
    return thread.id


def _prepare_llm_call(
    db: Session,
    *,
    kind: str | None,
    current_user: User,
    target_user: User,
    active_org_id: int,
    question: str,
    knowledge_items: list,
    language: str,
    team_id: int | None,
    history_messages: list[dict[str, str]],
) -> tuple[list[dict], str | None, str, str]:
    """Messages, format instruction, render mode and model, shared by both endpoints."""
    if kind is not None:
        messages = assemble_conversation_messages(
            db,
            kind=kind,
            current_user=current_user,
            target_user=target_user,
            question=question,
            knowledge_items=knowledge_items,
            language=language,
            history_messages=history_messages,
        )
        model_name = get_setting(db, "conversation_chat_model") or get_setting(db, "openrouter_chat_model")
        return messages, None, "freeform", model_name

    # Intent classification: classify question → retrieve matching instruction
    intent = classify_intent(db, question, language)
    instruction, render_mode = retrieve_instruction(db, intent, language)
    render_mode = normalize_render_mode(render_mode, default="freeform")
    logger.info(f"--- INTENT: {intent}, RENDER_MODE: {render_mode}, INSTRUCTION: {'found' if instruction else 'none'} ---")

    messages = assemble_qa_messages(
        db,
        current_user=current_user,
        target_user=target_user,
        active_org_id=active_org_id,
        question=question,
        knowledge_items=knowledge_items,
        language=language,
        instruction_content=instruction,
        team_id=team_id,
        history_messages=history_messages,
    )
    return messages, instruction, render_mode, get_setting(db, "openrouter_chat_model")


def parse_structured_answer(text: str) -> QAAnswer:
    """Parse raw LLM text into Talent/Competency/Action structure.
    
    Expected format (roughly):
    Talent: [Talent Name]
    Kompetencja: [Business Competency]
    Akcja:
    1) Step 1
    2) Step 2
    """
    talent = "General"
    competency = "General Management"
    actions = []
    fallback = False

    try:
        logger.info(f"--- PARSING LLM TEXT (chars={len(text)}) ---")
        
        # Proactively detect and parse JSON response format
        cleaned_text = text.strip()
        if cleaned_text.startswith("```"):
            lines = cleaned_text.split("\n")
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines[-1].startswith("```"):
                lines = lines[:-1]
            cleaned_text = "\n".join(lines).strip()
            
        try:
            data = json.loads(cleaned_text)
            if isinstance(data, dict):
                msg_content = ""
                if "response" in data:
                    res_val = data["response"]
                    if isinstance(res_val, dict) and "message" in res_val:
                        msg_content = res_val["message"]
                    elif isinstance(res_val, str):
                        msg_content = res_val
                if not msg_content and "message" in data:
                    msg_content = data["message"]
                
                if msg_content:
                    text = msg_content
                    logger.info(f"--- EXTRACTED JSON MESSAGE (chars={len(text)}) ---")
        except Exception:
            pass

        # Simple regex-based parsing
        talent_match = re.search(r"Talent:\s*(.*)", text, re.IGNORECASE)
        if talent_match:
            talent = talent_match.group(1).split("\n")[0].strip()
        
        comp_match = re.search(r"Kompetencja:\s*(.*)", text, re.IGNORECASE)
        if comp_match:
            competency = comp_match.group(1).split("\n")[0].strip()
            
        # Actions - look for numbered list or bullet points
        action_parts = re.split(r"Akcja:\s*", text, flags=re.IGNORECASE)
        if len(action_parts) > 1:
            actions_text = action_parts[1]
            # Match 1) or - or *
            items = re.findall(r"(?:^\d+[\)\.]\s*|^\-\s*|^[•*]\s*)(.*)", actions_text, re.MULTILINE)
            actions = [i.strip() for i in items if i.strip()]
        
        # Clean up keys if LLM included them in text (sometimes happens with weak models)
        talent = re.sub(r"^\*\*|\*\*$|^\[|\]$", "", talent)
        competency = re.sub(r"^\*\*|\*\*$|^\[|\]$", "", competency)
        
        if not actions:
            # Fallback if parsing fails but text exists
            actions = [line.strip() for line in text.split("\n") if line.strip() and len(line) > 10][:3]
            fallback = True

    except Exception as e:
        logger.error(f"Error parsing structured answer: {e}")
        fallback = True
        actions = ["Nie udało się sformatować odpowiedzi, skontaktuj się z administratorem."]

    return QAAnswer(
        talent=talent,
        competency=competency,
        actions=actions,
        fallback=fallback
    )


@router.post("/query", response_model=QAQueryResponse)
def query_qa(
    request: QAQueryRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    safe_context = request.context if request.context in ("self", "team") else "other"
    logger.info(f"--- QA QUERY START --- user_id={current_user.id}, question_len={len(request.question)}, context={safe_context}")

    language = request.language or current_user.language or "pl"
    resolved_thread_id, target_user_id, effective_team_id, history_messages, kind = _resolve_thread_context(
        db,
        thread_id=request.thread_id,
        current_user=current_user,
        active_org_id=active_org_id,
        request=request,
    )
    target_user = get_accessible_user(db, current_user, target_user_id, active_org_id=active_org_id)
    if effective_team_id is not None:
        _validate_team_access(
            db,
            current_user=current_user,
            target_user=target_user,
            active_org_id=active_org_id,
            team_id=effective_team_id,
        )
    # Cheap pre-check: reject an over-limit user before the paid embedding call.
    enforce_daily_query_limit(db, current_user.id, lock=False)

    # /v1/qa answers depend on the asker's L1 lens, L3 dyadic delta, and L4 team graph,
    # so responses are always generated fresh and never served from cross-user cache.
    question_hash = compute_question_hash(request.question)
    query_embedding = get_embedding(db, request.question)

    # Lock -> count -> insert -> commit with no network I/O in between.
    enforce_daily_query_limit(db, current_user.id)
    user_query = UserQuery(
        user_id=current_user.id,
        target_user_id=target_user.id,
        organization_id=active_org_id,
        question=request.question,
        question_hash=question_hash,
        embedding=query_embedding,
        language=language,
        is_unique=True,
    )
    db.add(user_query)
    db.commit()  # releases the daily-limit lock before the LLM call
    query_id = user_query.id

    try:
        knowledge_items = retrieve_knowledge(db, active_org_id, query_embedding, language)

        messages, instruction, render_mode, model_name = _prepare_llm_call(
            db,
            kind=kind,
            current_user=current_user,
            target_user=target_user,
            active_org_id=active_org_id,
            question=request.question,
            knowledge_items=knowledge_items,
            language=language,
            team_id=effective_team_id,
            history_messages=history_messages,
        )
        answer_text, model_name = generate_answer(
            db,
            request.question,
            [],
            knowledge_items,
            language,
            instruction_content=instruction,
            messages_override=messages,
            model_name=model_name,
        )

        sources = [item.id for item in knowledge_items]
        # Lock the thread before storing anything in it: it may have been
        # deleted while the answer was being generated.
        thread_deleted = resolved_thread_id is not None and not lock_owned_thread(
            db, thread_id=resolved_thread_id, user_id=current_user.id, organization_id=active_org_id
        )
        if not thread_deleted:
            generated_answer = GeneratedAnswer(
                query_id=query_id,
                answer_text=answer_text,
                model_name=model_name,
                sources=sources,
                render_mode=render_mode,
            )
            db.add(generated_answer)
            persisted_thread_id = _persist_thread_turn(
                db,
                thread_id=resolved_thread_id,
                user_id=current_user.id,
                organization_id=active_org_id,
                target_user_id=target_user.id,
                team_id=effective_team_id,
                question=request.question,
                answer_text=answer_text,
                render_mode=render_mode,
                query_id=query_id,
                kind=kind,
            )
            db.commit()
    except Exception:
        discard_unanswered_query(db, query_id)
        raise

    if thread_deleted:
        # Outside the try: the question was paid for, so its row must survive.
        db.rollback()
        scrub_queries(db, [query_id])
        db.commit()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found")

    # Conditional parsing: only parse into structured format for "structured" render mode
    if render_mode == "structured":
        parsed_answer = parse_structured_answer(answer_text)
    else:
        # For freeform/other modes: minimal structured wrapper, raw text drives rendering
        parsed_answer = QAAnswer(
            talent="",
            competency="",
            actions=[],
            fallback=False,
        )

    return QAQueryResponse(
        query_id=query_id,
        answer_id=generated_answer.id,
        thread_id=persisted_thread_id,
        answer=parsed_answer,
        answer_raw=answer_text,
        render_mode=render_mode,
    )


from services.sse import sse_event as _sse_event  # noqa: E402  (shared SSE helper)


@router.post("/query/stream")
def query_qa_stream(
    request: QAQueryRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    """SSE streaming variant of /query.

    Protocol (Server-Sent Events):
      event: meta  -> {query_id, render_mode}
      event: delta -> {text}            (repeated)
      event: done  -> full QAQueryResponse payload
      event: error -> {detail}

    Honors the admin setting `qa_streaming_enabled`: when disabled, the
    answer is generated non-streaming and emitted as a single delta + done,
    so the client uses one protocol either way.
    """
    safe_context = request.context if request.context in ("self", "team") else "other"
    logger.info(f"--- QA STREAM START --- user_id={current_user.id}, question_len={len(request.question)}, context={safe_context}")

    language = request.language or current_user.language or "pl"
    existing_thread_id, target_user_id, effective_team_id, history_messages, kind = _resolve_thread_context(
        db,
        thread_id=request.thread_id,
        current_user=current_user,
        active_org_id=active_org_id,
        request=request,
    )
    target_user = get_accessible_user(db, current_user, target_user_id, active_org_id=active_org_id)
    if effective_team_id is not None:
        _validate_team_access(
            db,
            current_user=current_user,
            target_user=target_user,
            active_org_id=active_org_id,
            team_id=effective_team_id,
        )
    # Cheap pre-check: reject an over-limit user before the paid embedding call.
    enforce_daily_query_limit(db, current_user.id, lock=False)

    # --- All DB pre-work happens here, inside the request-scoped session ---
    question_hash = compute_question_hash(request.question)
    query_embedding = get_embedding(db, request.question)

    # Lock -> count -> insert -> commit with no network I/O in between.
    enforce_daily_query_limit(db, current_user.id)
    user_query = UserQuery(
        user_id=current_user.id,
        target_user_id=target_user.id,
        organization_id=active_org_id,
        question=request.question,
        question_hash=question_hash,
        embedding=query_embedding,
        language=language,
        is_unique=True,
    )
    db.add(user_query)
    db.commit()
    db.refresh(user_query)
    query_id = user_query.id

    current_user_id = current_user.id
    effective_target_user_id = target_user.id

    try:
        knowledge_items = retrieve_knowledge(db, active_org_id, query_embedding, language)
        sources = [item.id for item in knowledge_items]

        streaming_enabled = get_setting(db, "qa_streaming_enabled").lower() == "true"
        messages, instruction, render_mode, model_name = _prepare_llm_call(
            db,
            kind=kind,
            current_user=current_user,
            target_user=target_user,
            active_org_id=active_org_id,
            question=request.question,
            knowledge_items=knowledge_items,
            language=language,
            team_id=effective_team_id,
            history_messages=history_messages,
        )
    except Exception:
        discard_unanswered_query(db, query_id)
        raise

    # --- Generator runs after the request session may be closed: no `db` usage ---
    def event_generator():
        answer_text = ""
        keep_query = False
        try:
            yield _sse_event("meta", {
                "query_id": query_id,
                "render_mode": render_mode,
                "thread_id": existing_thread_id,
            })

            if streaming_enabled:
                for chunk in stream_answer_chunks(model_name, messages):
                    answer_text += chunk
                    yield _sse_event("delta", {"text": chunk})
            else:
                # Toggle off: same protocol, single delta
                session = SessionLocal()
                try:
                    text, _ = generate_answer(
                        session,
                        request.question,
                        [],
                        knowledge_items,
                        language,
                        instruction_content=instruction,
                        messages_override=messages,
                        model_name=model_name,
                    )
                finally:
                    session.close()
                answer_text = text
                yield _sse_event("delta", {"text": answer_text})

            answer_text = answer_text.strip()
            if not answer_text:
                yield _sse_event("error", {"detail": "Pusta odpowiedź modelu. Spróbuj ponownie."})
                return

            # Persist the final answer and conversation turn using a fresh session
            session = SessionLocal()
            try:
                if existing_thread_id is not None and not lock_owned_thread(
                    session,
                    thread_id=existing_thread_id,
                    user_id=current_user_id,
                    organization_id=active_org_id,
                ):
                    # Set first: the paid question's row must not be discarded.
                    keep_query = True
                    session.rollback()
                    scrub_queries(session, [query_id])
                    session.commit()
                    yield _sse_event("error", {"detail": THREAD_DELETED_DETAIL})
                    return
                generated_answer = GeneratedAnswer(
                    query_id=query_id,
                    answer_text=answer_text,
                    model_name=model_name,
                    sources=sources,
                    render_mode=render_mode,
                )
                session.add(generated_answer)
                persisted_thread_id = _persist_thread_turn(
                    session,
                    thread_id=existing_thread_id,
                    user_id=current_user_id,
                    organization_id=active_org_id,
                    target_user_id=effective_target_user_id,
                    team_id=effective_team_id,
                    question=request.question,
                    answer_text=answer_text,
                    render_mode=render_mode,
                    query_id=query_id,
                    kind=kind,
                )
                session.commit()
                keep_query = True
                session.refresh(generated_answer)
                answer_id = generated_answer.id
            finally:
                session.close()

            if render_mode == "structured":
                parsed_answer = parse_structured_answer(answer_text)
            else:
                parsed_answer = QAAnswer(talent="", competency="", actions=[], fallback=False)

            yield _sse_event("done", {
                "query_id": query_id,
                "answer_id": answer_id,
                "thread_id": persisted_thread_id,
                "answer": parsed_answer.model_dump(),
                "answer_raw": answer_text,
                "render_mode": render_mode,
            })
        except OpenAIError as e:
            logger.error(f"OpenRouter streaming error: {e}")
            yield _sse_event("error", {"detail": "Usługa AI jest chwilowo niedostępna. Spróbuj ponownie za chwilę."})
        except Exception as e:
            logger.exception(f"Unexpected error during QA stream: {e}")
            yield _sse_event("error", {"detail": "Wystąpił nieoczekiwany błąd. Spróbuj ponownie."})
        finally:
            # Errors, an empty answer or a client disconnect (GeneratorExit)
            # leave no answer: drop the query so it does not consume the
            # daily limit. The request session is closed by now.
            if not keep_query:
                session = SessionLocal()
                try:
                    discard_unanswered_query(session, query_id)
                finally:
                    session.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # disable buffering on nginx/proxies
        },
    )


@router.post("/feedback")
def save_feedback(
    request: QAFeedbackRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    # Verify ownership/access within the active organization context
    query = db.query(UserQuery).filter(
        UserQuery.id == request.query_id,
        UserQuery.organization_id == active_org_id,
        UserQuery.user_id == current_user.id,
    ).first()
    if not query:
        raise HTTPException(status_code=404, detail="Query not found")

    answer = db.query(GeneratedAnswer).filter(
        GeneratedAnswer.id == request.answer_id,
        GeneratedAnswer.query_id.in_(
            [qid for qid in (query.id, matched_query_id_in_scope(db, query)) if qid is not None]
        ),
    ).first()
    if not answer:
        raise HTTPException(status_code=404, detail="Answer not found")

    feedback = UserFeedback(
        query_id=request.query_id,
        answer_id=request.answer_id,
        user_id=current_user.id,
        rating=request.rating,
        is_effective=request.is_effective,
        comment=request.comment
    )
    db.add(feedback)
    db.commit()
    return {"status": "ok"}


@router.get("/config")
def get_config(current_user=Depends(get_current_user)):
    return {"situation_talks_enabled": settings.situation_talks_enabled}


@router.get("/history", response_model=list[QAHistoryItem])
def get_history(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    # Same rules as a thread view: active organization and access to the person.
    # Resolved before the LIMIT so hidden rows do not crowd out visible ones.
    own_queries = (UserQuery.user_id == current_user.id, UserQuery.organization_id == active_org_id)
    targets = (
        db.query(User)
        .filter(User.id.in_(db.query(UserQuery.target_user_id).filter(*own_queries)))
        .all()
    )
    accessible_ids = [target.id for target in targets if check_user_access(db, current_user, target)]

    # Fetch user's queries joined with answers
    results = (
        db.query(UserQuery, GeneratedAnswer)
        .join(GeneratedAnswer, GeneratedAnswer.query_id == UserQuery.id)
        .filter(*own_queries, UserQuery.target_user_id.in_(accessible_ids))
        .order_by(UserQuery.created_at.desc())
        .limit(20)
        .all()
    )
    
    history = []
    for q, a in results:
        raw_mode = a.render_mode.strip() if isinstance(a.render_mode, str) else ""
        history_default = "structured" if not raw_mode else "freeform"
        mode = normalize_render_mode(a.render_mode, default=history_default)
        if mode == "structured":
            parsed_answer = parse_structured_answer(a.answer_text)
        else:
            parsed_answer = QAAnswer(
                talent="",
                competency="",
                actions=[],
                fallback=False,
            )
        history.append(QAHistoryItem(
            query_id=q.id,
            question=q.question,
            context="self" if q.target_user_id == q.user_id else "team",
            answer=parsed_answer,
            answer_raw=a.answer_text or "",
            render_mode=mode,
            created_at=q.created_at
        ))
    
    return history


@router.get("/threads", response_model=list[QAThreadSummary])
def list_threads(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    """List current user's conversation threads in the active organization."""
    counts_subq = (
        db.query(
            ConversationMessage.thread_id,
            func.count(ConversationMessage.id).label("msg_count"),
        )
        .join(ConversationThread, ConversationThread.id == ConversationMessage.thread_id)
        .filter(
            ConversationThread.user_id == current_user.id,
            ConversationThread.organization_id == active_org_id,
        )
        .group_by(ConversationMessage.thread_id)
        .subquery()
    )
    rows = (
        db.query(ConversationThread, func.coalesce(counts_subq.c.msg_count, 0))
        .outerjoin(counts_subq, ConversationThread.id == counts_subq.c.thread_id)
        .options(selectinload(ConversationThread.target_user))
        .filter(
            ConversationThread.user_id == current_user.id,
            ConversationThread.organization_id == active_org_id,
        )
        .order_by(ConversationThread.updated_at.desc(), ConversationThread.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    access_cache: dict[int, bool] = {}
    summaries: list[QAThreadSummary] = []
    for thread, msg_count in rows:
        if not _can_access_thread_target(db, current_user, thread, access_cache=access_cache):
            # The owner can still delete it, but sees nothing about the person.
            summaries.append(
                QAThreadSummary(
                    id=thread.id,
                    title="",
                    context="team",
                    created_at=thread.created_at,
                    updated_at=thread.updated_at,
                    is_locked=True,
                )
            )
            continue
        target_name = thread.target_user.full_name if thread.target_user is not None else None
        summaries.append(
            QAThreadSummary(
                id=thread.id,
                title=thread.title,
                context=_thread_context(thread, current_user.id),
                target_user_id=thread.target_user_id,
                target_user_name=target_name,
                team_id=thread.team_id,
                kind=thread.kind,
                message_count=int(msg_count or 0),
                created_at=thread.created_at,
                updated_at=thread.updated_at,
            )
        )
    return summaries


@router.get("/threads/{thread_id}", response_model=QAThreadDetail)
def get_thread(
    thread_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    """Fetch a single conversation thread with all messages (owner + active org isolated)."""
    thread = (
        db.query(ConversationThread)
        .options(
            selectinload(ConversationThread.target_user),
            selectinload(ConversationThread.messages),
        )
        .filter(ConversationThread.id == thread_id)
        .first()
    )
    if (
        not thread
        or thread.user_id != current_user.id
        or thread.organization_id != active_org_id
        or not _can_access_thread_target(db, current_user, thread)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found")

    query_ids = [m.query_id for m in thread.messages if m.query_id is not None]
    answer_by_query: dict[int, int] = {}
    feedback_query_ids: set[int] = set()
    if query_ids:
        for ans_id, q_id in (
            db.query(GeneratedAnswer.id, GeneratedAnswer.query_id)
            .filter(GeneratedAnswer.query_id.in_(query_ids))
            .all()
        ):
            answer_by_query[q_id] = ans_id
        feedback_query_ids = {
            row[0]
            for row in db.query(UserFeedback.query_id)
            .filter(
                UserFeedback.query_id.in_(query_ids),
                UserFeedback.user_id == current_user.id,
            )
            .all()
        }

    items: list[QAThreadMessageItem] = []
    for msg in thread.messages:
        parsed_answer = None
        mode = None
        answer_id = None
        feedback_sent = False
        if msg.role == "assistant":
            raw_mode = msg.render_mode.strip() if isinstance(msg.render_mode, str) else ""
            mode = normalize_render_mode(msg.render_mode, default="structured" if not raw_mode else "freeform")
            if mode == "structured":
                parsed_answer = parse_structured_answer(msg.content)
            else:
                parsed_answer = QAAnswer(talent="", competency="", actions=[], fallback=False)
            if msg.query_id is not None:
                answer_id = answer_by_query.get(msg.query_id)
                feedback_sent = msg.query_id in feedback_query_ids

        items.append(
            QAThreadMessageItem(
                id=msg.id,
                role="user" if msg.role == "user" else "assistant",
                content=msg.content,
                render_mode=mode,
                query_id=msg.query_id,
                answer_id=answer_id,
                answer=parsed_answer,
                feedback_sent=feedback_sent,
                created_at=msg.created_at,
            )
        )

    target_name = thread.target_user.full_name if thread.target_user is not None else None

    return QAThreadDetail(
        id=thread.id,
        title=thread.title,
        context=_thread_context(thread, current_user.id),
        target_user_id=thread.target_user_id,
        target_user_name=target_name,
        team_id=thread.team_id,
        kind=thread.kind,
        created_at=thread.created_at,
        updated_at=thread.updated_at,
        messages=items,
    )


@router.delete("/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_thread(
    thread_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    """Delete a conversation thread owned by the current user in the active organization."""
    thread = lock_owned_thread(
        db, thread_id=thread_id, user_id=current_user.id, organization_id=active_org_id
    )
    if not thread:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found")
    delete_thread_content(db, thread)
    db.commit()
    return None
