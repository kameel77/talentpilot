"""Session preparation invites: eligibility, tokens, send limits and delivery.

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md

Never log tokens, links, full email addresses, coach messages or talents.
"""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from models import Organization, SessionPrep, SessionPrepSend, User, UserRole, user_teams
from services.email_service import send_session_prep_email
from utils import as_utc, normalize_email

logger = logging.getLogger(__name__)

LINK_TTL_AFTER_SESSION = timedelta(hours=24)
SEND_WINDOW = timedelta(hours=24)
SEND_LOG_RETENTION = timedelta(hours=48)
# Any constant works, as long as no other advisory lock in the app uses it.
SEND_LOCK_KEY = 7_365_001


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def is_eligible_pair(db: Session, coach: User, participant: User) -> bool:
    """Whether `coach` may invite `participant`.

    Only the coach's own individual client. Deliberately not `check_user_access`,
    which lets superadmins, admins and managers through.
    """
    if coach is None or participant is None:
        return False
    if not coach.is_active or coach.role != UserRole.COACH:
        return False
    if participant.role != UserRole.USER or participant.is_superadmin:
        return False
    if not (participant.is_active or participant.is_ghost):
        return False
    if participant.organization_id != coach.organization_id:
        return False
    organization = db.get(Organization, coach.organization_id)
    if organization is None or not organization.is_workspace:
        return False
    in_team = db.query(user_teams.c.team_id).filter(user_teams.c.user_id == participant.id).first()
    return in_team is None


def _new_token() -> str:
    return secrets.token_urlsafe(32)


def create_prep(
    db: Session,
    *,
    actor: User,
    participant: User,
    coach: User,
    session_at: datetime,
    timezone_name: str,
    message: Optional[str],
) -> tuple[SessionPrep, str]:
    """Add a prep and return it with its raw token. Does not commit."""
    now = datetime.now(timezone.utc)
    earlier = db.query(SessionPrep).filter(
        SessionPrep.participant_id == participant.id,
        SessionPrep.coach_id == coach.id,
        SessionPrep.revoked_at.is_(None),
    )
    for old in earlier:
        if as_utc(old.expires_at) > now:
            old.revoked_at = now

    # An unanswered "is this the right report?" must survive a new invite.
    previous = (
        db.query(SessionPrep)
        .filter(SessionPrep.participant_id == participant.id, SessionPrep.coach_id == coach.id)
        .order_by(SessionPrep.id.desc())
        .first()
    )

    organization = db.get(Organization, participant.organization_id)
    raw_token = _new_token()
    session_at = as_utc(session_at)
    prep = SessionPrep(
        participant_id=participant.id,
        coach_id=coach.id,
        created_by=actor.id,
        token_hash=_sha256(raw_token),
        session_at=session_at,
        timezone=timezone_name,
        message=message,
        language="en" if organization and organization.language == "en" else "pl",
        expires_at=session_at + LINK_TTL_AFTER_SESSION,
        report_name_mismatch=previous is not None and previous.report_name_mismatch,
    )
    db.add(prep)
    db.flush()
    return prep, raw_token


def rotate_token(db: Session, prep: SessionPrep) -> str:
    """Replace the token, which kills the previous link. Does not commit."""
    raw_token = _new_token()
    prep.token_hash = _sha256(raw_token)
    prep.upload_attempts = 0
    db.flush()
    return raw_token


def resolve_active_prep(db: Session, raw_token: str) -> Optional[SessionPrep]:
    """The prep behind a link, or None for every kind of dead link."""
    if not settings.session_prep_active or not raw_token:
        return None
    prep = db.query(SessionPrep).filter(SessionPrep.token_hash == _sha256(raw_token)).first()
    if prep is None or prep.revoked_at is not None:
        return None
    if as_utc(prep.expires_at) <= datetime.now(timezone.utc):
        return None
    coach = db.get(User, prep.coach_id)
    participant = db.get(User, prep.participant_id)
    if not is_eligible_pair(db, coach, participant):
        return None
    return prep


def prep_link(prep: SessionPrep, raw_token: str) -> str:
    base = settings.frontend_url.rstrip("/")
    return f"{base}/prepare?lang={prep.language}#{raw_token}"


def lock_sends(db: Session) -> None:
    """Serialize invites until the caller commits.

    The limits span coaches and recipients, so a row lock is not enough: without
    this, parallel requests all read the same counts, and two invites for one
    person both stay active. Commit right after the changes, before SMTP. SQLite
    (tests) has no advisory locks.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.query(func.pg_advisory_xact_lock(SEND_LOCK_KEY)).all()


def revoke_active_preps(db: Session, participant_id: int) -> None:
    """Kill every link of a participant. Does not commit."""
    # Profile row first, like every other path that touches both rows: the
    # opposite order deadlocks with a report being saved.
    db.query(User.id).filter(User.id == participant_id).with_for_update().first()
    db.query(SessionPrep).filter(
        SessionPrep.participant_id == participant_id,
        SessionPrep.revoked_at.is_(None),
    ).update({SessionPrep.revoked_at: datetime.now(timezone.utc)}, synchronize_session=False)


def reserve_send(db: Session, *, coach_id: int, recipient: str) -> None:
    """Count this send against the daily limits, or raise 429. Does not commit.

    Call `lock_sends` first in the same transaction.
    """
    now = datetime.now(timezone.utc)
    recipient_hash = _sha256(normalize_email(recipient))
    recent = db.query(SessionPrepSend).filter(SessionPrepSend.sent_at > now - SEND_WINDOW)
    limits = (
        (recent.filter(SessionPrepSend.coach_id == coach_id), settings.session_prep_daily_limit_coach),
        (recent.filter(SessionPrepSend.recipient_hash == recipient_hash), settings.session_prep_daily_limit_recipient),
        (recent, settings.session_prep_daily_limit_global),
    )
    for query, limit in limits:
        if query.count() >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={"code": "SEND_LIMIT"},
            )

    db.query(SessionPrepSend).filter(
        SessionPrepSend.sent_at < now - SEND_LOG_RETENTION
    ).delete(synchronize_session=False)
    db.add(SessionPrepSend(coach_id=coach_id, recipient_hash=recipient_hash, sent_at=now))
    db.flush()


def deliver_prep_email(db: Session, prep: SessionPrep, raw_token: str) -> None:
    """Send the invite for a committed prep and store the outcome."""
    participant = db.get(User, prep.participant_id)
    coach = db.get(User, prep.coach_id)
    try:
        sent = send_session_prep_email(
            to_email=participant.email,
            participant_name=participant.full_name,
            coach_name=coach.full_name,
            coach_email=coach.email,
            session_at=prep.session_at,
            timezone_name=prep.timezone,
            message=prep.message,
            link=prep_link(prep, raw_token),
            language=prep.language,
        )
    except Exception as exc:
        # The invite is already committed: report the failure instead of losing
        # the link. Only the exception type, the message may carry an address.
        logger.error("Session prep %s: email failed (%s)", prep.id, type(exc).__name__)
        sent = False
    prep.email_status = "sent" if sent else "failed"
    prep.last_sent_at = datetime.now(timezone.utc)
    db.commit()
