"""Row locking, content scrubbing and deletion of Q&A conversation threads."""
import logging
from collections.abc import Collection

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import (
    AnswerReview,
    ConversationMessage,
    ConversationThread,
    GeneratedAnswer,
    UserFeedback,
    UserQuery,
)

logger = logging.getLogger(__name__)


def lock_owned_thread(
    db: Session, *, thread_id: int, user_id: int, organization_id: int
) -> ConversationThread | None:
    """Lock the owner's thread row until the transaction ends.

    Every writer and deleter takes this lock first, so a thread cannot be
    deleted while an answer is being stored in it, and the other way round.
    Returns None when the thread is missing or not owned. FOR UPDATE is a no-op
    on SQLite (tests).
    """
    return (
        db.query(ConversationThread)
        .filter(
            ConversationThread.id == thread_id,
            ConversationThread.user_id == user_id,
            ConversationThread.organization_id == organization_id,
        )
        .with_for_update()
        .populate_existing()
        .first()
    )


def scrub_queries(db: Session, query_ids: Collection[int]) -> None:
    """Erase the content of these queries and of the queries that matched them.

    The rows stay because they count towards the 24 h query limit. Does not
    commit.
    """
    if not query_ids:
        return
    db.query(UserQuery).filter(
        or_(UserQuery.id.in_(query_ids), UserQuery.matched_query_id.in_(query_ids))
    ).update(
        {
            UserQuery.question: "",
            UserQuery.question_hash: "",
            UserQuery.embedding: [0.0] * 1536,
            UserQuery.target_user_id: None,
        },
        synchronize_session=False,
    )


def scrub_orphan_query(db: Session, query_id: int) -> None:
    """Erase and commit a question whose thread was deleted before its answer.

    Nothing owns the row any more, so the user could not delete it later:
    a failed attempt is retried once. Rolls back the current transaction.
    """
    for last_attempt in (False, True):
        try:
            db.rollback()
            scrub_queries(db, [query_id])
            db.commit()
            return
        except Exception:
            if last_attempt:
                logger.error("Could not erase orphan query %s", query_id)
                raise


def delete_thread_content(db: Session, thread: ConversationThread) -> None:
    """Delete a thread with everything generated in it. Does not commit.

    ``thread`` must already be locked with ``lock_owned_thread``: the query ids
    are read after the lock so that a turn committed just before is included.
    Child rows are deleted explicitly because SQLite ignores ON DELETE CASCADE.
    """
    query_ids = {
        row.query_id
        for row in db.query(ConversationMessage.query_id).filter(ConversationMessage.thread_id == thread.id)
        if row.query_id is not None
    }
    if query_ids:
        answer_ids = [
            row.id
            for row in db.query(GeneratedAnswer.id).filter(GeneratedAnswer.query_id.in_(query_ids))
        ]
        matched_ids = [
            row.id
            for row in db.query(UserQuery.id).filter(UserQuery.matched_query_id.in_(query_ids))
        ]
        db.query(UserFeedback).filter(
            or_(
                UserFeedback.answer_id.in_(answer_ids),
                UserFeedback.query_id.in_([*query_ids, *matched_ids]),
            )
        ).delete(synchronize_session=False)
        db.query(AnswerReview).filter(AnswerReview.generated_answer_id.in_(answer_ids)).delete(
            synchronize_session=False
        )
        db.query(GeneratedAnswer).filter(GeneratedAnswer.id.in_(answer_ids)).delete(
            synchronize_session=False
        )
        scrub_queries(db, query_ids)
    db.query(ConversationMessage).filter(ConversationMessage.thread_id == thread.id).delete(
        synchronize_session=False
    )
    db.query(ConversationThread).filter(ConversationThread.id == thread.id).delete(
        synchronize_session=False
    )
