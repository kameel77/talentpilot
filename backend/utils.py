"""Utility functions and shared constants for TalentPilot backend."""
from typing import Optional
from datetime import datetime, timezone, timedelta

PLACEHOLDER_EMAIL_DOMAIN = "placeholder.talentpilot.local"
INVITE_TTL_DAYS = 7


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Return `value` in UTC, treating naive datetimes as already UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def normalize_email(email: Optional[str]) -> str:
    """Normalize an email address for case-insensitive lookup and storage."""
    return (email or "").strip().lower()


def parse_superadmin_emails(raw: Optional[str]) -> set[str]:
    """Parse comma-separated SUPERADMIN_EMAILS string into normalized lowercase emails."""
    cleaned = (raw or "").strip().strip('"').strip("'")
    return {normalize_email(email) for email in cleaned.split(",") if email.strip()}


def is_placeholder_email(email: Optional[str]) -> bool:
    """Check if an email address is a synthetic placeholder domain."""
    if not email:
        return False
    parts = email.split("@")
    if len(parts) == 2:
        domain = parts[1].lower()
        return domain == PLACEHOLDER_EMAIL_DOMAIN or domain.endswith(f".{PLACEHOLDER_EMAIL_DOMAIN}")
    return False


def mask_email(email: Optional[str]) -> str:
    """Mask an email address for safe logging (e.g. 'kamil@example.com' -> 'k***@example.com')."""
    cleaned = (email or "").strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    if not domain:
        return "***"
    if len(local) <= 1:
        return f"***@{domain}"
    return f"{local[0]}***@{domain}"


def compute_invitation_status(user) -> str:
    """Compute invitation status string for a user."""
    if user.is_active:
        return "active"
    if user.invited_at is None:
        return "not_invited"
    invited = user.invited_at
    if invited.tzinfo is None:
        invited = invited.replace(tzinfo=timezone.utc)
    if invited < datetime.now(timezone.utc) - timedelta(days=INVITE_TTL_DAYS):
        return "expired"
    return "invited"
