"""Public preparation page API: a participant with a personal link, no account.

docs/superpowers/specs/2026-12-22-session-prep-invite-design.md

The token travels only in the `X-Prepare-Token` header. Never log it, the
report contents or the names found in it.
"""
import logging
import os
import re
import tempfile
import unicodedata
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from database import get_db
from models import SessionPrep, TalentTranslation, User, UserTalent
from rate_limiter import public_rate_limiter
from schemas import PreparePayload, PrepareReportResult
from services.gallup_pdf_parser import extract_gallup_rankings
from services.session_prep_service import resolve_active_prep
from services.talent_import import import_rankings, load_talents

logger = logging.getLogger(__name__)

MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_ATTEMPTS = 20

router = APIRouter(dependencies=[Depends(public_rate_limiter)])


def _error(status_code: int, code: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code})


def _require_prep(db: Session, token: Optional[str]) -> SessionPrep:
    prep = resolve_active_prep(db, token or "")
    if prep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preparation link not found")
    return prep


def _private_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


def _has_report(db: Session, user_id: int) -> bool:
    return db.query(UserTalent.id).filter(UserTalent.user_id == user_id).first() is not None


def _top5(db: Session, ranked, language: str) -> list[dict]:
    """`ranked` is (talent, rank) pairs; names come from backend translations."""
    top = sorted((pair for pair in ranked if 1 <= pair[1] <= 5), key=lambda pair: pair[1])[:5]
    names = dict(
        db.query(TalentTranslation.talent_id, TalentTranslation.name).filter(
            TalentTranslation.talent_id.in_([talent.id for talent, _ in top]),
            TalentTranslation.language == language,
        )
    )
    return [
        {
            "rank": rank,
            "code": talent.code,
            "name": names.get(talent.id, talent.code),
            "domain": talent.domain.value,
        }
        for talent, rank in top
    ]


def _name_tokens(name: str) -> list[str]:
    # "ł" has no Unicode decomposition, so it is mapped explicitly.
    folded = unicodedata.normalize("NFKD", name.casefold().replace("ł", "l"))
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return sorted(token for token in re.split(r"[\s\-]+", plain) if token)


@router.get("", response_model=PreparePayload)
def get_preparation(
    response: Response,
    x_prepare_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    prep = _require_prep(db, x_prepare_token)
    participant = db.get(User, prep.participant_id)
    coach = db.get(User, prep.coach_id)
    ranked = [
        (row.talent, row.rank)
        for row in db.query(UserTalent).filter(UserTalent.user_id == participant.id)
    ]
    settings = coach.public_profile_settings or {}
    first_name = (participant.full_name or "").split()
    _private_headers(response)
    return {
        "participant_first_name": first_name[0] if first_name else "",
        "coach_name": coach.full_name,
        "coach_certified": bool(coach.gallup_certified and settings.get("show_certification", True)),
        "session_at": prep.session_at,
        "timezone": prep.timezone,
        "message": prep.message,
        "language": prep.language,
        "expires_at": prep.expires_at,
        "has_report": bool(ranked),
        "report_uploaded_at": prep.report_uploaded_at,
        "top5": _top5(db, ranked, prep.language),
    }


def _claim_attempt(db: Session, token: Optional[str]) -> None:
    """Check the link and count the attempt before any byte of the body is read."""
    prep = _require_prep(db, token)
    # One atomic UPDATE, so parallel uploads cannot exceed the limit.
    claimed = (
        db.query(SessionPrep)
        .filter(SessionPrep.id == prep.id, SessionPrep.upload_attempts < MAX_UPLOAD_ATTEMPTS)
        .update(
            {SessionPrep.upload_attempts: SessionPrep.upload_attempts + 1},
            synchronize_session=False,
        )
    )
    db.commit()
    if not claimed:
        raise _error(429, "UPLOAD_LIMIT")


async def _read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_REPORT_BYTES:
            raise _error(413, "FILE_TOO_LARGE")
    return bytes(body)


def _parse_report(content: bytes):
    """Return (rankings, person), using a temp file that is always removed."""
    path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as handle:
            path = handle.name
            handle.write(content)
        rankings, _, person = extract_gallup_rankings(path)
    except Exception as exc:
        logger.warning("Session prep report could not be parsed (%s)", type(exc).__name__)
        raise _error(422, "REPORT_UNREADABLE")
    finally:
        if path and os.path.exists(path):
            os.remove(path)
    return rankings, person


def _process_report(db: Session, token: str, content: bytes, confirm: bool) -> dict:
    prep = _require_prep(db, token)
    participant_id = prep.participant_id
    if _has_report(db, participant_id):
        raise _error(409, "REPORT_EXISTS")

    # Give the database connection back while the file is parsed.
    db.rollback()
    rankings, person = _parse_report(content)
    if not {1, 2, 3, 4, 5} <= set(rankings.values()):
        raise _error(422, "REPORT_UNREADABLE")

    if confirm:
        # Parsing takes a while: lock the profile, then check the link and the
        # existing talents again.
        db.query(User).filter(User.id == participant_id).with_for_update().first()

    prep = _require_prep(db, token)
    if _has_report(db, participant_id):
        raise _error(409, "REPORT_EXISTS")
    try:
        talents = load_talents(db, rankings)
    except ValueError:
        raise _error(422, "REPORT_UNREADABLE")

    participant = db.get(User, participant_id)
    detected_name = " ".join(filter(None, (person.first_name, person.last_name))) or None
    name_mismatch = detected_name is not None and _name_tokens(detected_name) != _name_tokens(
        participant.full_name
    )
    top5 = _top5(db, [(talents[code], rank) for code, rank in rankings.items()], prep.language)

    if confirm:
        import_rankings(db, participant_id, rankings)
        prep.report_uploaded_at = datetime.now(timezone.utc)
        prep.report_name_mismatch = name_mismatch
        db.commit()

    return {
        "saved": confirm,
        "name_mismatch": name_mismatch,
        "detected_name": detected_name,
        "top5": top5,
    }


# No File, Form or Body parameter here: FastAPI would read the body to disk
# before the token is checked.
@router.post("/report", response_model=PrepareReportResult)
async def upload_report(
    request: Request,
    response: Response,
    confirm: bool = False,
    x_prepare_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    await run_in_threadpool(_claim_attempt, db, x_prepare_token)

    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_REPORT_BYTES:
        raise _error(413, "FILE_TOO_LARGE")
    content = await _read_body(request)
    if not content.startswith(b"%PDF-"):
        raise _error(400, "NOT_A_PDF")

    result = await run_in_threadpool(_process_report, db, x_prepare_token, content, confirm)
    _private_headers(response)
    return result
