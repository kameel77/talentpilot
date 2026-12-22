"""Saving a parsed Gallup ranking onto a profile."""
from sqlalchemy.orm import Session

from models import Talent, UserTalent


def load_talents(db: Session, codes) -> dict[str, Talent]:
    """Talents keyed by code. Raises ValueError if any code is unknown."""
    wanted = set(codes)
    talents = {t.code: t for t in db.query(Talent).filter(Talent.code.in_(wanted))}
    if len(talents) != len(wanted):
        raise ValueError("Unknown talent code")
    return talents


def import_rankings(db: Session, user_id: int, rankings: dict[str, int]) -> None:
    """Add `rankings` (talent code -> rank) to a user's profile. Does not commit.

    The caller makes sure the user has no talents yet.
    """
    talents = load_talents(db, rankings)
    for code, rank in sorted(rankings.items(), key=lambda item: item[1]):
        db.add(UserTalent(user_id=user_id, talent_id=talents[code].id, rank=rank))
