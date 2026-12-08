"""Invitations router for ghost user onboarding."""
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import hash_password, require_role, create_access_token, check_org_access, check_user_access
from config import settings
from database import get_db
from models import (
    InvitationStatus,
    Organization,
    Team,
    TeamInvitation,
    Talent,
    User,
    UserRole,
    UserTalent,
)
from schemas import (
    GhostInviteCreate,
    GhostInviteResponse,
    GhostInviteTalent,
    InvitationAcceptRequest,
    Token,
)

import uuid
from utils import PLACEHOLDER_EMAIL_DOMAIN, is_placeholder_email, compute_invitation_status, INVITE_TTL_DAYS, normalize_email
from services.plan_limits import assert_within_limit

router = APIRouter()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _validate_talents(talents: List[GhostInviteTalent], db: Session) -> None:
    if len(talents) < 1 or len(talents) > 34:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must assign between 1 and 34 talents",
        )
    # Ranks must be unique positive integers
    ranks = [t.rank for t in talents]
    if len(set(ranks)) != len(ranks):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Talent ranks must be unique",
        )
    if any(r < 1 or r > 34 for r in ranks):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Talent ranks must be between 1 and 34",
        )
    talent_ids = [t.talent_id for t in talents]
    existing = db.query(Talent).filter(Talent.id.in_(talent_ids)).all()
    if len(existing) != len(talents):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One or more talent IDs are invalid",
        )


def _assign_talents(
    db: Session,
    user_id: int,
    talents: List[GhostInviteTalent],
) -> None:
    db.query(UserTalent).filter(UserTalent.user_id == user_id).delete()
    for talent_data in talents:
        db.add(
            UserTalent(
                user_id=user_id,
                talent_id=talent_data.talent_id,
                rank=talent_data.rank,
            )
        )


@router.post("/ghost", response_model=GhostInviteResponse, status_code=status.HTTP_201_CREATED)
def create_ghost_invite(
    data: GhostInviteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(["admin", "manager", "coach"])),
):
    team = None
    if data.team_id is not None:
        team = db.query(Team).filter(Team.id == data.team_id).first()
        if not team:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Team not found",
            )
        if team.organization.is_workspace:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot invite into a workspace team",
            )
        target_org_id = team.organization_id
    else:
        target_org_id = data.organization_id
        if not db.query(Organization).filter(Organization.id == target_org_id).first():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found",
            )

    if not check_org_access(db, current_user, target_org_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this organization",
        )

    raw_email = normalize_email(data.email)
    if not raw_email:
        user_email = f"ghost+{uuid.uuid4().hex}@{PLACEHOLDER_EMAIL_DOMAIN}"
        existing_user = None
    else:
        if raw_email in settings.superadmin_emails_set and not current_user.is_superadmin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot invite a reserved superadmin email",
            )
        user_email = raw_email
        existing_user = db.query(User).filter(func.lower(User.email) == user_email).first()

    if existing_user and existing_user.is_superadmin and not current_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot invite or modify a superadmin account",
        )

    if existing_user and existing_user.organization_id != target_org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User belongs to a different organization",
        )

    if existing_user:
        if not existing_user.is_ghost or existing_user.is_active:
            is_active_real = bool(existing_user.is_active and not existing_user.is_ghost)
            detail: dict = {
                "code": "ACTIVE_USER_EXISTS" if is_active_real else "USER_EXISTS_NOT_ADDABLE",
                "message": (
                    "User with this email already exists and is active"
                    if is_active_real
                    else "User with this email already exists and cannot be added directly"
                ),
            }
            # defense-in-depth: never expose existing_user across org/access boundaries
            if (
                is_active_real
                and existing_user.organization_id == target_org_id
                and check_user_access(db, current_user, existing_user)
            ):
                detail["existing_user"] = {
                    "id": existing_user.id,
                    "full_name": existing_user.full_name,
                    "email": existing_user.email,
                }
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=detail,
            )
        user = existing_user
    else:
        # A new profile is about to be created — enforce the plan limit
        # before writing anything. Only coaches carry a billing org in
        # Phase 1 (see docs/BRIEF_BILLING_TRIAL.md §4); admin/manager
        # invites bypass, matching create_organization's convention.
        if current_user.role == UserRole.COACH and current_user.organization is not None:
            assert_within_limit(db, current_user.organization, "profiles")

        random_password = secrets.token_urlsafe(24)
        user = User(
            email=user_email,
            hashed_password=hash_password(random_password),
            full_name=data.full_name,
            job_title=data.job_title,
            role=UserRole.USER,
            is_active=False,
            is_ghost=True,
            organization_id=target_org_id,
            public_token=str(uuid.uuid4()).replace("-", ""),
        )
        db.add(user)
        db.flush()

    if team is not None and user not in team.members:
        team.members.append(user)

    if data.talents:
        _validate_talents(data.talents, db)
        _assign_talents(db, user.id, data.talents)

    revoke_q = db.query(TeamInvitation).filter(
        TeamInvitation.user_id == user.id,
        TeamInvitation.status == InvitationStatus.ACTIVE,
    )
    if team is not None:
        revoke_q = revoke_q.filter(TeamInvitation.team_id == team.id)
    else:
        revoke_q = revoke_q.filter(TeamInvitation.team_id.is_(None))
    revoke_q.update(
        {
            TeamInvitation.status: InvitationStatus.REVOKED,
            TeamInvitation.revoked_at: datetime.now(timezone.utc),
        }
    )

    invite_token = secrets.token_urlsafe(32)
    invitation = TeamInvitation(
        user_id=user.id,
        team_id=team.id if team is not None else None,
        token_hash=_hash_token(invite_token),
        status=InvitationStatus.ACTIVE,
        expires_at=datetime.now(timezone.utc) + timedelta(days=INVITE_TTL_DAYS),
        created_by=current_user.id,
    )
    db.add(invitation)
    db.commit()
    db.refresh(invitation)

    return GhostInviteResponse(
        invitation_id=invitation.id,
        user_id=user.id,
        invite_token=invite_token,
        expires_at=invitation.expires_at,
        status=invitation.status.value,
        public_token=user.public_token,
        public_slug=user.public_slug,
    )


@router.post("/accept", response_model=Token, status_code=status.HTTP_200_OK)
def accept_invitation(
    data: InvitationAcceptRequest,
    db: Session = Depends(get_db),
):
    """Accept an invitation and activate the user account.

    - Verifies token and expiry
    - Sets password, activates user (is_active=True, is_ghost=False)
    - Returns JWT for auto-login
    """
    token_hash = _hash_token(data.token)

    invitation = (
        db.query(TeamInvitation)
        .filter(
            TeamInvitation.token_hash == token_hash,
            TeamInvitation.status == InvitationStatus.ACTIVE,
        )
        .first()
    )

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired invitation link.",
        )

    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        invitation.status = InvitationStatus.EXPIRED
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This invitation has expired.",
        )

    user = db.query(User).filter(User.id == invitation.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    if not user.is_ghost or user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Account is already active.",
        )

    if normalize_email(user.email) in settings.superadmin_emails_set:
        inviter = (
            db.query(User).filter(User.id == invitation.created_by).first()
            if invitation.created_by is not None
            else None
        )
        if not inviter or not inviter.is_superadmin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot activate a reserved superadmin email from a non-superadmin invitation.",
            )

    # Activate user
    user.hashed_password = hash_password(data.password)
    user.is_active = True
    user.is_ghost = False

    # Mark invitation as consumed
    invitation.status = InvitationStatus.REVOKED
    invitation.revoked_at = datetime.now(timezone.utc)

    db.commit()

    # Return JWT for auto-login
    access_token = create_access_token(data={"sub": user.id})
    return Token(access_token=access_token)
