"""Coach endpoints for session preparation invites.

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md
"""
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import get_current_user
from config import settings
from database import get_db
from models import Organization, SessionPrep, User, UserRole, UserTalent
from schemas import SessionPrepConfig, SessionPrepCreate, SessionPrepResponse, SessionPrepWithLink
from services.session_prep_service import (
    create_prep,
    deliver_prep_email,
    is_eligible_pair,
    lock_sends,
    prep_link,
    reserve_send,
    rotate_token,
)
from utils import as_utc, is_placeholder_email

router = APIRouter()

MAX_SESSION_AHEAD = timedelta(days=365)
RESEND_COOLDOWN = timedelta(seconds=60)
# Mail clients turn bare domains and addresses into links too. One-letter labels
# pass unless a path follows, so that "m.in." is not taken for a domain. File
# names such as "raport.pdf" pass as well.
_LINK_PATTERN = re.compile(
    r"(?i:https?://|www\.)|@"
    r"|[\w-]{2,}\.(?!(?i:pdf|docx?|xlsx?|pptx?|jpe?g|png|txt)(?!\w))(?:[a-z]{2,24}|[A-Z]{2,24})(?!\w)"
    r"|\w\.[A-Za-z]{2,24}/"
)


def require_enabled() -> None:
    if not settings.session_prep_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


# Route-level dependencies run before authentication, so a disabled feature
# answers 404 to everyone.
ENABLED = [Depends(require_enabled)]


def require_inviter(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.COACH and not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return current_user


def _error(status_code: int, code: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code})


def _require_email(participant: User) -> None:
    email = (participant.email or "").strip()
    if not email or is_placeholder_email(email):
        raise _error(400, "PARTICIPANT_EMAIL_REQUIRED")


def _get_own_prep(db: Session, prep_id: int, current_user: User) -> SessionPrep:
    prep = db.get(SessionPrep, prep_id)
    if prep is None or (prep.coach_id != current_user.id and not current_user.is_superadmin):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session preparation not found")
    return prep


def _serialize(db: Session, prep: SessionPrep) -> dict:
    has_report = (
        db.query(UserTalent.id).filter(UserTalent.user_id == prep.participant_id).first() is not None
    )
    # The report outlives the link, so a dead link must not hide its state.
    if has_report and prep.report_name_mismatch:
        state = "check_report"
    elif has_report:
        state = "report_ready"
    elif prep.revoked_at is not None:
        state = "revoked"
    elif as_utc(prep.expires_at) <= datetime.now(timezone.utc):
        state = "expired"
    elif prep.email_status == "failed":
        state = "email_failed"
    else:
        state = "awaiting_report"
    fields = (
        "id", "participant_id", "session_at", "timezone", "message", "expires_at", "revoked_at",
        "email_status", "last_sent_at", "report_uploaded_at", "report_name_mismatch",
    )
    return {**{name: getattr(prep, name) for name in fields}, "has_report": has_report, "status": state}


def _send_and_serialize(db: Session, prep: SessionPrep, raw_token: str) -> dict:
    # Set before SMTP, so a parallel resend already sees the cooldown.
    prep.last_sent_at = datetime.now(timezone.utc)
    db.commit()
    deliver_prep_email(db, prep, raw_token)
    return {**_serialize(db, prep), "link": prep_link(prep, raw_token)}


@router.get("/config", response_model=SessionPrepConfig)
def get_config(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Whether this user can invite; the UI keeps the old invitation otherwise."""
    organization = db.get(Organization, current_user.organization_id) if current_user.organization_id else None
    return SessionPrepConfig(
        enabled=bool(
            settings.session_prep_active
            and current_user.role == UserRole.COACH
            and organization is not None
            and organization.is_workspace
        )
    )


@router.post(
    "",
    response_model=SessionPrepWithLink,
    status_code=status.HTTP_201_CREATED,
    dependencies=ENABLED,
)
def create_session_prep(
    data: SessionPrepCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_inviter),
):
    coach_id: Optional[int] = data.coach_id
    if coach_id is None:
        if current_user.role != UserRole.COACH:
            raise _error(400, "COACH_REQUIRED")
        coach_id = current_user.id
    if coach_id != current_user.id and not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if data.session_at.tzinfo is None:
        raise _error(400, "SESSION_DATE_INVALID")
    try:
        session_at = as_utc(data.session_at)
    except OverflowError:
        raise _error(400, "SESSION_DATE_INVALID")
    now = datetime.now(timezone.utc)
    if not now < session_at <= now + MAX_SESSION_AHEAD:
        raise _error(400, "SESSION_DATE_INVALID")

    if len(data.timezone) > 64:
        raise _error(400, "TIMEZONE_INVALID")
    try:
        ZoneInfo(data.timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise _error(400, "TIMEZONE_INVALID")

    message = (data.message or "").strip() or None
    if message and _LINK_PATTERN.search(message):
        raise _error(400, "MESSAGE_HAS_LINK")

    # Send lock, then profile, then preps: the same order everywhere. Locking the
    # profile also keeps its email from changing until the invite is saved.
    lock_sends(db)
    coach = db.get(User, coach_id)
    participant = (
        db.query(User)
        .filter(User.id == data.participant_id)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if not is_eligible_pair(db, coach, participant):
        raise _error(400, "PARTICIPANT_NOT_ELIGIBLE")
    _require_email(participant)

    reserve_send(db, coach_id=coach.id, recipient=participant.email)
    prep, raw_token = create_prep(
        db,
        actor=current_user,
        participant=participant,
        coach=coach,
        session_at=session_at,
        timezone_name=data.timezone,
        message=message,
    )
    return _send_and_serialize(db, prep, raw_token)


@router.get("", response_model=List[SessionPrepResponse], dependencies=ENABLED)
def list_session_preps(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_inviter),
):
    """Newest prep per participant of the calling coach, eligible pairs only."""
    newest = (
        db.query(func.max(SessionPrep.id))
        .filter(SessionPrep.coach_id == current_user.id)
        .group_by(SessionPrep.participant_id)
    )
    preps = db.query(SessionPrep).filter(SessionPrep.id.in_(newest)).order_by(SessionPrep.id.desc()).all()
    return [
        _serialize(db, prep)
        for prep in preps
        if is_eligible_pair(db, current_user, db.get(User, prep.participant_id))
    ]


@router.post("/{prep_id}/resend", response_model=SessionPrepWithLink, dependencies=ENABLED)
def resend_session_prep(
    prep_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_inviter),
):
    lock_sends(db)
    prep = _get_own_prep(db, prep_id, current_user)
    now = datetime.now(timezone.utc)
    if prep.revoked_at is not None or as_utc(prep.expires_at) <= now:
        raise _error(409, "PREP_NOT_ACTIVE")
    coach = db.get(User, prep.coach_id)
    participant = db.get(User, prep.participant_id)
    if not is_eligible_pair(db, coach, participant):
        raise _error(400, "PARTICIPANT_NOT_ELIGIBLE")
    _require_email(participant)
    if prep.last_sent_at is not None and now - as_utc(prep.last_sent_at) < RESEND_COOLDOWN:
        raise _error(429, "RESEND_TOO_SOON")

    reserve_send(db, coach_id=coach.id, recipient=participant.email)
    raw_token = rotate_token(db, prep)
    return _send_and_serialize(db, prep, raw_token)


@router.post("/{prep_id}/confirm-report", response_model=SessionPrepResponse, dependencies=ENABLED)
def confirm_report(
    prep_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_inviter),
):
    prep = _get_own_prep(db, prep_id, current_user)
    prep.report_name_mismatch = False
    db.commit()
    return _serialize(db, prep)


@router.delete("/{prep_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=ENABLED)
def revoke_session_prep(
    prep_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_inviter),
):
    prep = _get_own_prep(db, prep_id, current_user)
    if prep.revoked_at is None:
        prep.revoked_at = datetime.now(timezone.utc)
        db.commit()
