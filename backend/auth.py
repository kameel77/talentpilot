"""Authentication utilities for JWT tokens and password hashing."""
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import User, ApiKey

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# HTTP Bearer token
security = HTTPBearer()

# API Key token
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_password(password: str) -> str:
    """Hash a plain password."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against hashed password."""
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Create a JWT access token.
    
    Args:
        data: Dictionary of claims to encode in the token
        expires_delta: Optional expiration time delta
    
    Returns:
        Encoded JWT token string
    """
    to_encode = data.copy()
    if "sub" in to_encode:
        to_encode["sub"] = str(to_encode["sub"])
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.jwt_expiration_minutes)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    
    return encoded_jwt


def decode_access_token(token: str) -> dict:
    """
    Decode and validate JWT token.
    
    Args:
        token: JWT token string
    
    Returns:
        Decoded token payload
    
    Raises:
        HTTPException: If token is invalid or expired
    """
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """
    Dependency to get current authenticated user.
    
    Usage:
        @app.get("/protected")
        def protected_route(current_user: User = Depends(get_current_user)):
            return {"user": current_user.email}
    """
    token = credentials.credentials
    payload = decode_access_token(token)
    
    raw_sub = payload.get("sub")
    if raw_sub is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )
    try:
        user_id = int(raw_sub)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
        )
    
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )
    
    return user


def require_role(allowed_roles: list):
    """
    Dependency factory for role-based access control.
    
    Usage:
        @app.delete("/users/{user_id}")
        def delete_user(
            user_id: int,
            current_user: User = Depends(require_role(["admin"]))
        ):
            # Only admins can access this
    """
    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role.value not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required roles: {allowed_roles}",
            )
        return current_user
    
    return role_checker


def require_superadmin(current_user: User = Depends(get_current_user)) -> User:
    """Dependency requiring Platform Superadmin (`User.is_superadmin == True`)."""
    if not getattr(current_user, "is_superadmin", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Superadmin privileges required.",
        )
    return current_user


def sync_superadmins_from_env(db: Session) -> int:
    """Idempotently promote pre-existing active non-ghost accounts in `SUPERADMIN_EMAILS`.

    Called exclusively at application startup (`main.py` lifespan), never at
    `login()`, so newly self-registered accounts cannot claim superadmin during
    a running session. Ghost and inactive accounts are skipped. Adding
    `SUPERADMIN_EMAILS` in Coolify + restarting the container promotes
    pre-existing founder accounts without lockout.

    To demote a superadmin: remove their email from `SUPERADMIN_EMAILS` and run
    `UPDATE users SET is_superadmin = false WHERE lower(email) = '<email>';`.
    """
    emails = settings.superadmin_emails_set
    if not emails:
        return 0
    matching = (
        db.query(User)
        .filter(
            func.lower(func.trim(User.email)).in_(emails),
            User.is_superadmin.is_(False),
            User.is_active.is_(True),
            User.is_ghost.is_(False),
        )
        .all()
    )
    if not matching:
        return 0
    for user in matching:
        user.is_superadmin = True
    db.commit()
    return len(matching)


def verify_api_key(
    api_key: str = Depends(api_key_header),
    db: Session = Depends(get_db)
) -> ApiKey:
    """Validate external API key."""
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API Key",
        )
    
    key_record = db.query(ApiKey).filter(ApiKey.key == api_key, ApiKey.is_active == True).first()
    if not key_record:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or inactive API Key",
        )
    
    return key_record


def get_current_active_org_id(
    x_organization_id: Optional[int] = Header(None, alias="X-Organization-Id"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
) -> int:
    """
    Returns the active organization ID for the request.
    - If X-Organization-Id is provided, checks if user has access.
    - If not provided, defaults to user's main organization_id.
    """
    if not x_organization_id:
        return current_user.organization_id
        
    if x_organization_id == current_user.organization_id:
        return x_organization_id

    # Platform superadmin can switch into any existing organization context
    if getattr(current_user, "is_superadmin", False):
        from models import Organization
        exists = db.query(Organization.id).filter(Organization.id == x_organization_id).first()
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found",
            )
        return x_organization_id
        
    # Check if coach has cross-org access via OrganizationAccess
    if current_user.role.value == "coach":
        from models import OrganizationAccess
        access = db.query(OrganizationAccess).filter(
            OrganizationAccess.user_id == current_user.id,
            OrganizationAccess.organization_id == x_organization_id
        ).first()
        if access:
            return x_organization_id
            
    # Deny access (including non-superadmin Org ADMINs trying to cross into another org)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this organization context"
    )


def accessible_org_ids(db: Session, user: User) -> set[int]:
    """Return the set of organization IDs the user can access for team operations."""
    from models import Organization, OrganizationAccess, UserRole

    if getattr(user, "is_superadmin", False):
        return {org_id for (org_id,) in db.query(Organization.id).all()}
    org_ids = {user.organization_id}
    if user.role == UserRole.COACH:
        access_rows = db.query(OrganizationAccess.organization_id).filter(
            OrganizationAccess.user_id == user.id
        ).all()
        org_ids.update(org_id for (org_id,) in access_rows)
    return org_ids


def check_org_access(db: Session, user: User, organization_id: int) -> bool:
    """
    Check if a user has access to the given organization.

    Returns True if:
    - User is Platform Superadmin (`user.is_superadmin == True`)
    - organization_id matches user's home organization
    - User is COACH with OrganizationAccess record for that org

    This is a read-only check — does NOT raise exceptions.
    """
    from models import UserRole, OrganizationAccess

    if getattr(user, "is_superadmin", False):
        return True
    if user.organization_id == organization_id:
        return True
    if user.role == UserRole.COACH:
        access = db.query(OrganizationAccess).filter(
            OrganizationAccess.user_id == user.id,
            OrganizationAccess.organization_id == organization_id
        ).first()
        return access is not None
    return False


def shares_team(db: Session, user_a_id: int, user_b_id: int) -> bool:
    """
    Check if two users share at least one team.

    Used to scope USER-role visibility in coach workspaces, where
    multiple unrelated individual clients (strangers) can share the
    same organization but must not see each other.
    """
    from models import Team, user_teams

    my_team_ids = db.query(user_teams.c.team_id).filter(
        user_teams.c.user_id == user_a_id
    )
    shared = db.query(Team).join(
        user_teams, Team.id == user_teams.c.team_id
    ).filter(
        user_teams.c.user_id == user_b_id,
        user_teams.c.team_id.in_(my_team_ids)
    ).first()

    return shared is not None


def check_user_access(db: Session, current_user: User, target_user: User) -> bool:
    """
    Check if current_user can access target_user's profile.

    Returns True if:
    - current_user is Platform Superadmin (`is_superadmin == True`)
    - target_user is current_user (self)
    - current_user is a USER: only self or a teammate (shared team) is visible.
      This prevents strangers sharing a coach workspace organization from
      seeing each other.
    - target_user is in an org that current_user has access to (home or guest)
    - target_user shares a team in any org that current_user has access to

    This handles cross-org users who were merged via Smart Replace.
    """
    from models import UserRole, OrganizationAccess, Team, user_teams

    if getattr(current_user, "is_superadmin", False):
        return True

    if current_user.id == target_user.id:
        return True

    # USER role: restrict to teammates only, even within the same org
    # (coach-workspace orgs can contain unrelated individual clients).
    if current_user.role == UserRole.USER:
        if current_user.organization_id != target_user.organization_id:
            return False
        return shares_team(db, current_user.id, target_user.id)

    # Check home org match
    if check_org_access(db, current_user, target_user.organization_id):
        return True

    # For coaches: check if target_user is a member of any team
    # in an org that the coach has access to
    if current_user.role == UserRole.COACH:
        # Get all org IDs the coach can access
        coach_org_ids = {current_user.organization_id}
        accesses = db.query(OrganizationAccess).filter(
            OrganizationAccess.user_id == current_user.id
        ).all()
        for a in accesses:
            coach_org_ids.add(a.organization_id)

        # Check if target user is in any team belonging to those orgs
        team_in_accessible_org = db.query(Team).join(
            user_teams, Team.id == user_teams.c.team_id
        ).filter(
            user_teams.c.user_id == target_user.id,
            Team.organization_id.in_(coach_org_ids)
        ).first()

        return team_in_accessible_org is not None

    # For managers: check if they share an org
    if current_user.organization_id == target_user.organization_id:
        return True

    return False


def require_smart_replace_role(current_user: User = Depends(get_current_user)) -> User:
    """Allow Platform Superadmin or ADMIN/COACH roles to perform Smart Replace."""
    from models import UserRole

    if not getattr(current_user, "is_superadmin", False) and current_user.role not in (
        UserRole.ADMIN,
        UserRole.COACH,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Required roles: ['admin', 'coach']",
        )
    return current_user


def validate_smart_replace_targets(
    db: Session, current_user: User, ghost_user: User, existing_user: User
) -> bool:
    """Enforce tenant, superadmin, self, and ADMIN-only non-ghost invariants for Smart Replace.

    Returns True when `ghost_user` is a pending ghost (`is_ghost=True, is_active=False`),
    which callers hard-delete; returns False for non-ghost/active duplicate accounts merged
    by an org ADMIN or Platform Superadmin, which callers soft-archive (`is_active=False`).
    """
    from models import UserRole

    if not check_org_access(db, current_user, ghost_user.organization_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if not check_user_access(db, current_user, existing_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to target user")
    if not getattr(current_user, "is_superadmin", False) and (
        existing_user.organization_id not in accessible_org_ids(db, current_user)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to target user")
    if existing_user.is_superadmin or ghost_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot replace or overwrite a superadmin account",
        )
    if (
        existing_user.id == current_user.id
        or ghost_user.id == current_user.id
        or ghost_user.id == existing_user.id
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid replacement target")

    is_pending_ghost = bool(ghost_user.is_ghost and not ghost_user.is_active)
    if (
        not is_pending_ghost
        and not getattr(current_user, "is_superadmin", False)
        and current_user.role != UserRole.ADMIN
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization admins can replace or deactivate non-ghost accounts",
        )
    return is_pending_ghost

