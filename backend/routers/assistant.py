"""Assistant routes for LLM-powered tips and answers."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from auth import get_current_active_org_id, get_current_user
from database import get_db
from models import AnswerReview, GeneratedAnswer, ReviewStatus, UserQuery
from schemas import AssistantQueryRequest, AssistantQueryResponse
from services.assistant_service import (
    compute_question_hash,
    discard_unanswered_query,
    enforce_daily_query_limit,
    find_similar_query,
    generate_answer,
    get_accessible_user,
    get_embedding,
    get_user_talents,
    retrieve_knowledge,
)

router = APIRouter()


def latest_answer_for(db: Session, query: UserQuery) -> GeneratedAnswer | None:
    """Answer of a query row: its own, else the one of the row it matched.

    The matched row is followed only when it has the same organization,
    target user and language. Rows written before f6b9f84 can point at a row
    about another target user (find_similar_query then filtered by
    organization and language only), and that person's answer must never be
    served for this one.
    """
    query_ids = [query.id]
    if query.matched_query_id is not None:
        matched = (
            db.query(UserQuery.id)
            .filter(
                UserQuery.id == query.matched_query_id,
                UserQuery.organization_id == query.organization_id,
                UserQuery.target_user_id == query.target_user_id,
                UserQuery.language == query.language,
            )
            .first()
        )
        if matched:
            query_ids.append(matched.id)
    for query_id in query_ids:
        answer = (
            db.query(GeneratedAnswer)
            .filter(GeneratedAnswer.query_id == query_id)
            .order_by(GeneratedAnswer.created_at.desc())
            .first()
        )
        if answer:
            return answer
    return None


def pick_answer_text(db: Session, generated_answer: GeneratedAnswer) -> str:
    review = (
        db.query(AnswerReview)
        .filter(AnswerReview.generated_answer_id == generated_answer.id)
        .first()
    )
    if review and review.status == ReviewStatus.APPROVED and review.edited_text:
        return review.edited_text
    return generated_answer.answer_text


@router.post("/assistant/query", response_model=AssistantQueryResponse)
def query_assistant(
    request: AssistantQueryRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    active_org_id: int = Depends(get_current_active_org_id),
):
    language = request.language or "pl"
    target_user_id = request.target_user_id or current_user.id
    target_user = get_accessible_user(db, current_user, target_user_id, active_org_id=active_org_id)
    # Cheap pre-check: reject an over-limit user before the paid embedding call.
    enforce_daily_query_limit(db, current_user.id, lock=False)
    question_hash = compute_question_hash(request.question)
    existing_query = (
        db.query(UserQuery)
        .filter(
            UserQuery.organization_id == active_org_id,
            UserQuery.target_user_id == target_user.id,
            UserQuery.question_hash == question_hash,
            UserQuery.language == language,
        )
        .order_by(UserQuery.created_at.desc())
        .first()
    )
    existing_answer = latest_answer_for(db, existing_query) if existing_query else None
    if existing_answer:
        # Record the asker's own query: it counts toward the daily limit
        # and gives feedback a query_id owned by the current user.
        enforce_daily_query_limit(db, current_user.id)
        cached_query = UserQuery(
            user_id=current_user.id,
            target_user_id=target_user.id,
            organization_id=active_org_id,
            question=request.question,
            question_hash=question_hash,
            embedding=existing_query.embedding,
            language=language,
            is_unique=False,
            matched_query_id=existing_answer.query_id,
        )
        db.add(cached_query)
        db.commit()  # releases the daily-limit lock
        return AssistantQueryResponse(
            query_id=cached_query.id,
            answer_id=existing_answer.id,
            answer_text=pick_answer_text(db, existing_answer),
            model_name=existing_answer.model_name,
        )

    query_embedding = get_embedding(db, request.question)
    similar_query = find_similar_query(
        db,
        active_org_id,
        query_embedding,
        language,
        target_user_id=target_user.id,
        threshold=0.9,
    )
    similar_answer = latest_answer_for(db, similar_query) if similar_query else None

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
        is_unique=similar_answer is None,
        matched_query_id=similar_answer.query_id if similar_answer else None,
    )
    db.add(user_query)
    db.commit()  # releases the daily-limit lock before the LLM call

    if similar_answer:
        return AssistantQueryResponse(
            query_id=user_query.id,
            answer_id=similar_answer.id,
            answer_text=pick_answer_text(db, similar_answer),
            model_name=similar_answer.model_name,
        )

    query_id = user_query.id
    try:
        talents = get_user_talents(db, target_user.id, language)
        knowledge_items = retrieve_knowledge(
            db,
            active_org_id,
            query_embedding,
            language,
        )
        answer_text, model_name = generate_answer(
            db,
            request.question,
            talents,
            knowledge_items,
            language,
        )
        sources = [item.id for item in knowledge_items]
        generated_answer = GeneratedAnswer(
            query_id=query_id,
            answer_text=answer_text,
            model_name=model_name,
            sources=sources,
        )
        db.add(generated_answer)
        db.flush()

        review = AnswerReview(
            generated_answer_id=generated_answer.id,
            status=ReviewStatus.PENDING,
        )
        db.add(review)

        db.commit()
    except Exception:
        discard_unanswered_query(db, query_id)
        raise

    return AssistantQueryResponse(
        query_id=query_id,
        answer_id=generated_answer.id,
        answer_text=answer_text,
        model_name=model_name,
    )
