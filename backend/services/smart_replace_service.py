"""Shared service for Smart Replace (ghost replacement and duplicate user merge)."""
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from auth import accessible_org_ids
from models import ConversationThread, Team, User, UserRole, UserTalent

_MANUAL_FIELDS = (
    "superpowers",
    "motivators",
    "blockers",
    "feedback_style",
    "superpowers_en",
    "motivators_en",
    "blockers_en",
    "feedback_style_en",
    "job_title",
    "job_title_en",
)


def perform_smart_replace(
    db: Session,
    current_user: User,
    ghost_user: User,
    existing_user: User,
    *,
    is_pending_ghost: bool,
) -> list[Team]:
    """Execute Smart Replace atomically across all teams and talents.

    Enforces:
    - Fail-closed 403 if ghost belongs to (or manages) any team outside caller's accessible orgs
      (unless caller is Platform Superadmin).
    - 409 EXISTING_USER_HAS_TALENTS if both ghost and existing_user have talents and caller is
      neither Platform Superadmin nor a same-org ADMIN.
    - All ghost teams and manager assignments are transferred to existing_user before archiving/deleting ghost.
    """
    ghost_teams = db.query(Team).filter(Team.members.any(User.id == ghost_user.id)).all()
    managed_teams = db.query(Team).filter(Team.manager_id == ghost_user.id).all()

    if not getattr(current_user, "is_superadmin", False):
        accessible = accessible_org_ids(db, current_user)
        if any(
            team.organization_id not in accessible
            for team in (*ghost_teams, *managed_teams)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Ghost belongs to teams outside your organizations",
            )

    ghost_talents = db.query(UserTalent).filter(UserTalent.user_id == ghost_user.id).all()
    if ghost_talents:
        existing_has_talents = (
            db.query(UserTalent.id).filter(UserTalent.user_id == existing_user.id).first()
            is not None
        )
        can_overwrite_talents = bool(
            getattr(current_user, "is_superadmin", False)
            or (
                current_user.role == UserRole.ADMIN
                and current_user.organization_id == existing_user.organization_id
            )
        )
        if existing_has_talents and not can_overwrite_talents:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "EXISTING_USER_HAS_TALENTS",
                    "message": (
                        "Target user already has talents and cannot be overwritten by your role"
                    ),
                },
            )

        db.query(UserTalent).filter(UserTalent.user_id == existing_user.id).delete()
        for ut in ghost_talents:
            ut.user_id = existing_user.id
        db.flush()

    for field in _MANUAL_FIELDS:
        ghost_val = getattr(ghost_user, field, None)
        existing_val = getattr(existing_user, field, None)
        if ghost_val and not existing_val:
            setattr(existing_user, field, ghost_val)

    for team in ghost_teams:
        if existing_user not in team.members:
            team.members.append(existing_user)
        if team.manager_id == ghost_user.id:
            team.manager = existing_user
            team.manager_id = existing_user.id
        if ghost_user in team.members:
            team.members.remove(ghost_user)

    for team in managed_teams:
        if team.manager_id == ghost_user.id:
            team.manager = existing_user
            team.manager_id = existing_user.id

    db.query(ConversationThread).filter(
        ConversationThread.target_user_id == ghost_user.id
    ).update({ConversationThread.target_user_id: existing_user.id}, synchronize_session=False)

    db.flush()

    if is_pending_ghost:
        db.delete(ghost_user)
    else:
        ghost_user.is_active = False

    db.commit()
    return ghost_teams
