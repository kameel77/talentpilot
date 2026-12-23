"""Compare router — 1:1 talent comparison between two users."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session

from auth import check_user_access, get_current_active_org_id, get_current_user
from database import get_db
from models import User
from schemas import CompareResponse, UserResponse
from services.compare_service import compare_users

router = APIRouter()


@router.get("/compare/{user_a_id}/{user_b_id}", response_model=CompareResponse)
def compare_two_users(
    user_a_id: int,
    user_b_id: int,
    language: Optional[str] = Query(None, description="Language for talent names"),
    current_user: User = Depends(get_current_user),
    _active_org_id: int = Depends(get_current_active_org_id),
    db: Session = Depends(get_db),
):
    """Compare talents of two accessible users.

    Returns shared talents, unique strengths, domain balance,
    synergy verdict, and collaboration tips.
    """
    language = language or current_user.language or "pl"

    if user_a_id == user_b_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nie można porównać użytkownika z samym sobą.",
        )

    user_a = db.query(User).filter(User.id == user_a_id).first()
    user_b = db.query(User).filter(User.id == user_b_id).first()

    if not user_a:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Użytkownik A (id={user_a_id}) nie został znaleziony.",
        )

    if not user_b:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Użytkownik B (id={user_b_id}) nie został znaleziony.",
        )

    # Both users must be individually accessible to the caller — allows coaches
    # to work across client organizations while restricting USER-role callers to
    # self/teammates even within the same coach-workspace organization.
    if not check_user_access(db, current_user, user_a) or not check_user_access(db, current_user, user_b):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Brak dostępu do porównania wybranych użytkowników.",
        )

    result = compare_users(db, user_a, user_b, language=language)

    return CompareResponse(
        user_a=UserResponse.model_validate(user_a),
        user_b=UserResponse.model_validate(user_b),
        **result,
    )
