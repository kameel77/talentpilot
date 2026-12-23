"""Pydantic schemas for request/response validation."""
from urllib.parse import urlparse

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from typing import Dict, List, Literal, Optional
from datetime import datetime
from enum import Enum

from models import ALLOWED_RENDER_MODES, ReviewStatus, PlanTier, SubscriptionStatus
from utils import as_utc


def _validate_knowledge_metadata(value: Optional[dict]) -> Optional[dict]:
    """Validate and normalize metadata_json.render_mode against ALLOWED_RENDER_MODES."""
    if value is None or "render_mode" not in value:
        return value
    raw = value["render_mode"]
    if raw is None or raw == "":
        return value
    if not isinstance(raw, str):
        raise ValueError("metadata_json.render_mode must be a string ('structured' or 'freeform')")
    normalized = raw.strip().lower()
    if normalized not in ALLOWED_RENDER_MODES:
        raise ValueError("metadata_json.render_mode must be 'structured' or 'freeform'")
    copied = dict(value)
    copied["render_mode"] = normalized
    return copied


def _validate_gallup_profile_url(value: Optional[str]) -> Optional[str]:
    """Shared validation for Gallup profile links.

    Accepts None/empty. Otherwise requires an https:// URL whose host is
    gallup.com or a subdomain of gallup.com.
    """
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed:
        return None
    parsed = urlparse(trimmed)
    if parsed.scheme != "https":
        raise ValueError("Gallup profile URL must start with https://")
    host = (parsed.hostname or "").lower()
    if host != "gallup.com" and not host.endswith(".gallup.com"):
        raise ValueError("Gallup profile URL must point to gallup.com or a gallup.com subdomain")
    return trimmed


# Enums
class UserRole(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    COACH = "coach"
    USER = "user"


class GallupDomain(str, Enum):
    EXECUTING = "executing"
    INFLUENCING = "influencing"
    RELATIONSHIP_BUILDING = "relationship_building"
    STRATEGIC_THINKING = "strategic_thinking"


# Organization Schemas
class OrganizationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    street: Optional[str] = Field(default=None, max_length=255)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    city: Optional[str] = Field(default=None, max_length=120)
    tax_id: Optional[str] = Field(default=None, max_length=32)


class OrganizationUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    address: Optional[str] = Field(default=None, max_length=500)
    street: Optional[str] = Field(default=None, max_length=255)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    city: Optional[str] = Field(default=None, max_length=120)
    tax_id: Optional[str] = Field(default=None, max_length=32)
    language: Optional[str] = Field(default=None, pattern=r'^(pl|en)$')
    name_confirmed: Optional[bool] = None


class OrganizationUpgradeRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)


class OrganizationTeamSimple(BaseModel):
    id: int
    name: str
    
    model_config = {"from_attributes": True}


class OrganizationResponse(BaseModel):
    id: int
    name: str
    address: Optional[str] = None
    street: Optional[str] = None
    postal_code: Optional[str] = None
    city: Optional[str] = None
    tax_id: Optional[str] = None
    language: str = "pl"
    is_workspace: bool = False
    name_confirmed: bool = True
    created_at: datetime
    teams: Optional[List[OrganizationTeamSimple]] = None

    # Billing (Phase 1 — read-only cache, see docs/BRIEF_BILLING_TRIAL.md §4)
    plan: PlanTier = PlanTier.FREE
    subscription_status: SubscriptionStatus = SubscriptionStatus.FREE
    trial_ends_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class AdminBillingOverride(BaseModel):
    """Admin override for design-partner trials / manual plan grants.

    See docs/BRIEF_BILLING_TRIAL.md §8 (frontend point 5) — lets an admin
    grant e.g. 90 trial days without touching the DB. Both fields optional
    and independent: set only what you mean to change.
    """
    plan: Optional[PlanTier] = None
    trial_ends_at: Optional[datetime] = None


# Billing Schemas (Phase 2 — provider abstraction + fake provider,
# see docs/BRIEF_BILLING_TRIAL.md §5-6. No Stripe calls anywhere yet.)
class BillingCheckoutRequest(BaseModel):
    plan: PlanTier = PlanTier.PRO
    # "monthly" default matches every pre-Stripe caller/test that doesn't
    # send this field — see services/billing/base.py's docstring on
    # `create_checkout_session`'s `interval` parameter.
    interval: Literal["monthly", "yearly"] = "monthly"


class BillingCheckoutResponse(BaseModel):
    url: str
    session_id: str


class BillingPortalResponse(BaseModel):
    url: str


class BillingCheckoutCallbackRequest(BaseModel):
    """Bridge for the fake-provider checkout stub page (§3, §7).

    Only meaningful when `BILLING_PROVIDER=fake` — see
    `routers/billing.py::checkout_callback`.
    """
    session_id: str
    organization_id: int
    outcome: Literal["success", "failed"]


class BillingPlanPrice(BaseModel):
    """One purchasable plan/interval, priced by the provider (never hardcoded)."""
    plan: PlanTier
    interval: Literal["monthly", "yearly"]
    amount_minor: int
    currency: str


class BillingStatusResponse(BaseModel):
    """Everything the billing screen needs in one call.

    Returned even when `BILLING_PROVIDER=disabled` — the subscription and
    trial fields are ours, not the provider's, so the app can still show a
    trial countdown with no payment infrastructure live. `enabled=False`
    simply means checkout and the portal are unavailable.
    """
    enabled: bool
    managed_by_coach: bool = False
    limits_enforced: bool = True
    plan: PlanTier
    subscription_status: SubscriptionStatus
    trial_ends_at: Optional[datetime] = None
    trial_days_left: int = 0
    require_card_at_signup: bool = False
    payment_method_last4: Optional[str] = None
    current_period_end: Optional[datetime] = None
    plans: List[BillingPlanPrice] = []


class DevBillingActionRequest(BaseModel):
    """Shared request body for backend/routers/dev_billing.py actions."""
    organization_id: int


# User Schemas
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str = Field(..., min_length=1, max_length=255)
    role: UserRole = UserRole.USER


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    job_title: Optional[str] = Field(default=None, max_length=255)
    job_title_en: Optional[str] = Field(default=None, max_length=255)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=50)
    linkedin_url: Optional[str] = Field(default=None, max_length=500)
    avatar_url: Optional[str] = None
    is_active: Optional[bool] = None
    superpowers: Optional[str] = None
    motivators: Optional[str] = None
    blockers: Optional[str] = None
    feedback_style: Optional[str] = None
    superpowers_en: Optional[str] = None
    motivators_en: Optional[str] = None
    blockers_en: Optional[str] = None
    feedback_style_en: Optional[str] = None
    public_profile_settings: Optional[dict] = None
    public_slug: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=64,
        pattern=r'^[a-z0-9][a-z0-9\-]*[a-z0-9]$',
        description="Custom vanity slug for /aboutme/{slug}. Lowercase letters, numbers and hyphens only.",
    )
    language: Optional[str] = Field(default=None, pattern=r'^(pl|en)$')
    gallup_certified: Optional[bool] = None
    gallup_profile_url: Optional[str] = Field(default=None, max_length=500)

    @field_validator("gallup_profile_url")
    @classmethod
    def _validate_gallup_profile_url_field(cls, value: Optional[str]) -> Optional[str]:
        return _validate_gallup_profile_url(value)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=8, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    job_title: Optional[str] = None
    job_title_en: Optional[str] = None
    role: UserRole
    is_superadmin: bool = False
    is_active: bool
    is_ghost: bool
    avatar_url: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: Optional[str] = None
    organization_id: int
    created_at: datetime
    public_token: Optional[str] = None
    public_slug: Optional[str] = None
    language: str = "pl"
    gallup_certified: bool = False
    gallup_profile_url: Optional[str] = None

    # Relationships for admins
    organizations_access: Optional[List[int]] = None

    model_config = {"from_attributes": True}


class UserDetailResponse(UserResponse):
    """Extended user response with User Manual fields."""
    superpowers: Optional[str] = None
    motivators: Optional[str] = None
    blockers: Optional[str] = None
    feedback_style: Optional[str] = None
    superpowers_en: Optional[str] = None
    motivators_en: Optional[str] = None
    blockers_en: Optional[str] = None
    feedback_style_en: Optional[str] = None
    public_profile_settings: Optional[dict] = None


# Admin Management Schemas
class AdminRoleUpdate(BaseModel):
    role: UserRole

class AdminOrgAccessToggle(BaseModel):
    organization_id: int
    has_access: bool


class AdminUserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str = Field(..., min_length=1, max_length=255)
    role: UserRole = UserRole.USER
    organization_id: Optional[int] = None


# Invitation Schemas
class GhostInviteTalent(BaseModel):
    talent_id: int
    rank: int = Field(..., ge=1, le=34)


class GhostInviteCreate(BaseModel):
    email: Optional[EmailStr] = None
    full_name: str = Field(..., min_length=1, max_length=255)
    job_title: Optional[str] = None
    team_id: Optional[int] = None
    organization_id: Optional[int] = None
    talents: Optional[List[GhostInviteTalent]] = None

    @model_validator(mode="after")
    def require_team_or_organization(self):
        if self.team_id is None and self.organization_id is None:
            raise ValueError("Either team_id or organization_id is required")
        return self


class GhostInviteResponse(BaseModel):
    invitation_id: int
    user_id: int
    invite_token: str
    expires_at: datetime
    status: str
    public_token: Optional[str] = None
    public_slug: Optional[str] = None


class MoveOrganizationRequest(BaseModel):
    organization_id: int
    team_id: Optional[int] = None


class InvitationAcceptRequest(BaseModel):
    token: str = Field(..., min_length=1)
    password: str = Field(..., min_length=8, max_length=72)


# Team Schemas
class TeamCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    manager_id: Optional[int] = None
    organization_id: Optional[int] = None


class TeamUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    manager_id: Optional[int] = None


class TeamResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    organization_id: int
    organization_name: Optional[str] = None
    manager_id: Optional[int] = None
    members_count: Optional[int] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# Talent Schemas
class TalentTranslationResponse(BaseModel):
    language: str
    name: str
    description: Optional[str] = None
    short_description: Optional[str] = None

    model_config = {"from_attributes": True}


class TalentResponse(BaseModel):
    id: int
    code: str
    domain: GallupDomain
    translation: TalentTranslationResponse

    model_config = {"from_attributes": True}


class AdminTalentResponse(BaseModel):
    id: int
    code: str
    domain: GallupDomain
    translations: list[TalentTranslationResponse]

    model_config = {"from_attributes": True}


class AdminTalentTranslationUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    short_description: Optional[str] = Field(None, max_length=500)
    description: Optional[str] = None


class UserTalentCreate(BaseModel):
    talent_id: int
    rank: int = Field(..., ge=1, le=34)


class UserTalentResponse(BaseModel):
    id: int
    talent_id: int
    rank: int
    talent: TalentResponse
    
    model_config = {"from_attributes": True}


class DomainDistribution(BaseModel):
    """Distribution of user's talents across 4 Gallup domains."""
    executing: int = 0
    influencing: int = 0
    relationship_building: int = 0
    strategic_thinking: int = 0


# Auth Schemas
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str = Field(..., min_length=1, max_length=255)
    organization_name: Optional[str] = Field(None, min_length=1, max_length=255)


class RegisterCoachRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str = Field(..., min_length=1, max_length=255)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=72)



# AI Tip Schemas
class AITipResponse(BaseModel):
    id: int
    tip_content: str
    talent_focus: Optional[str] = None
    context: Optional[str] = None
    helpful: Optional[bool] = None
    created_at: datetime
    
    model_config = {"from_attributes": True}


class AITipFeedback(BaseModel):
    helpful: bool


class GallupPdfParseResponse(BaseModel):
    page_index: Optional[int] = None
    rankings: dict[str, int]  # Internal code -> rank
    translated_rankings: dict[str, int]  # Translated name -> rank
    language: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None


class AssistantQueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    target_user_id: Optional[int] = None
    language: str = Field(default="pl", min_length=2, max_length=10)


class AssistantQueryResponse(BaseModel):
    query_id: int
    answer_id: int
    answer_text: str
    model_name: str

    model_config = {
        "from_attributes": True,
        "protected_namespaces": (),
    }


class KnowledgeItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    category: str = Field(..., min_length=1, max_length=120)
    tags: List[str] = Field(default_factory=list)
    section: str = Field(..., min_length=1, max_length=40)
    content: str = Field(..., min_length=1)
    language: str = Field(default="pl", min_length=2, max_length=10)
    metadata_json: dict = Field(default_factory=dict)

    @field_validator("metadata_json")
    @classmethod
    def validate_metadata_json(cls, value: dict) -> dict:
        return _validate_knowledge_metadata(value) or {}


class KnowledgeItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, min_length=1, max_length=120)
    tags: Optional[List[str]] = None
    section: Optional[str] = Field(default=None, min_length=1, max_length=40)
    content: Optional[str] = Field(default=None, min_length=1)
    language: Optional[str] = Field(default=None, min_length=2, max_length=10)
    is_active: Optional[bool] = None
    metadata_json: Optional[dict] = None

    @field_validator("metadata_json")
    @classmethod
    def validate_metadata_json(cls, value: Optional[dict]) -> Optional[dict]:
        return _validate_knowledge_metadata(value)


class KnowledgeItemResponse(BaseModel):
    id: int
    title: str
    category: str
    tags: List[str]
    section: str
    content: str
    language: str
    is_active: bool
    metadata_json: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class KnowledgeItemBulkCreate(BaseModel):
    items: List[KnowledgeItemCreate]


class KnowledgeItemBulkResponse(BaseModel):
    created: int
    errors: List[str] = []
    items: List[KnowledgeItemResponse]


class AdminSettingUpdate(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str = Field(..., max_length=10000)


class AdminSettingsResponse(BaseModel):
    settings: dict[str, str]


# ReviewStatus imported from models.py


class QueryReviewResponse(BaseModel):
    query_id: int
    question: str
    language: str
    created_at: datetime
    answer_id: int
    answer_text: str
    model_name: str
    status: ReviewStatus
    edited_text: Optional[str] = None

    model_config = {
        "protected_namespaces": (),
    }


class ReviewUpdate(BaseModel):
    status: ReviewStatus
    edited_text: Optional[str] = None


# QA v1 Schemas
class QAQueryRequest(BaseModel):
    context: str = Field(..., description="'self' or 'team'")
    question: str = Field(..., min_length=1, max_length=2000)
    target_user_id: Optional[int] = None
    team_id: Optional[int] = None
    language: str = Field(default="pl", min_length=2, max_length=10)
    thread_id: Optional[int] = None


class QAAction(BaseModel):
    action: str


class QAAnswer(BaseModel):
    talent: str
    competency: str
    actions: List[str]
    fallback: bool = False


class QAQueryResponse(BaseModel):
    query_id: int
    answer_id: int
    thread_id: Optional[int] = None
    answer: QAAnswer
    answer_raw: str = ""
    render_mode: str = "structured"
    source: str = "ai+talent-mapping"


class QAFeedbackRequest(BaseModel):
    query_id: int
    answer_id: int
    rating: Optional[int] = Field(None, ge=1, le=5)
    is_effective: Optional[bool] = None
    comment: Optional[str] = None


class QAHistoryItem(BaseModel):
    query_id: int
    question: str
    context: str
    answer: QAAnswer
    answer_raw: str = ""
    render_mode: str = "structured"
    created_at: datetime

    model_config = {"from_attributes": True}


class QAThreadSummary(BaseModel):
    id: int
    title: str
    context: Literal["self", "team"]
    target_user_id: Optional[int] = None
    target_user_name: Optional[str] = None
    team_id: Optional[int] = None
    message_count: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class QAThreadMessageItem(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    render_mode: Optional[str] = None
    query_id: Optional[int] = None
    answer_id: Optional[int] = None
    answer: Optional[QAAnswer] = None
    feedback_sent: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class QAThreadDetail(BaseModel):
    id: int
    title: str
    context: Literal["self", "team"]
    target_user_id: Optional[int] = None
    target_user_name: Optional[str] = None
    team_id: Optional[int] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    messages: List[QAThreadMessageItem]

    model_config = {"from_attributes": True}


# External API Schemas
class ExternalPersonInfo(BaseModel):
    first_name: Optional[str] = Field(default=None, description="First name extracted from the Gallup report header")
    last_name: Optional[str] = Field(default=None, description="Last name extracted from the Gallup report header")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"first_name": "Kamil", "last_name": "Tonkowicz"},
                {"first_name": "Anna Maria", "last_name": "Kowalska"},
            ]
        }
    }


class ExternalTalentName(BaseModel):
    pl: Optional[str] = Field(default=None, description="Talent name in Polish (present when language=pl or pl+en)")
    en: Optional[str] = Field(default=None, description="Talent name in English (present when language=en or pl+en)")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"pl": "Osiąganie", "en": "Achiever"},
                {"pl": "Osiąganie", "en": None},
                {"pl": None, "en": "Achiever"},
            ]
        }
    }


class ExternalDomain(BaseModel):
    number: int = Field(description="Domain index: Executing=1, Influencing=2, Relationship Building=3, Strategic Thinking=4")
    pl: Optional[str] = Field(default=None, description="Domain name in Polish (present when language=pl or pl+en)")
    en: Optional[str] = Field(default=None, description="Domain name in English (present when language=en or pl+en)")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"number": 1, "pl": "Wykonywanie", "en": "Executing"},
                {"number": 2, "pl": "Wywieranie wpływu", "en": None},
                {"number": 3, "pl": None, "en": "Relationship Building"},
            ]
        }
    }


class ExternalTalent(BaseModel):
    rank: int = Field(description="Talent position in the Gallup report (1–34). Lower = stronger talent.")
    talent: str = Field(description="Internal talent code (e.g. 'achiever', 'learner')")
    domain: ExternalDomain
    name: ExternalTalentName

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "rank": 1,
                    "talent": "achiever",
                    "domain": {"number": 1, "pl": "Wykonywanie", "en": "Executing"},
                    "name": {"pl": "Osiąganie", "en": "Achiever"},
                }
            ]
        }
    }


class ExternalGallupResponse(BaseModel):
    language: str = Field(description="Language filter used in this response: pl, en, or pl+en")
    person: Optional[ExternalPersonInfo] = Field(default=None, description="Person info (first/last name) extracted from the PDF header")
    talents: List[ExternalTalent] = Field(description="Talents parsed from the PDF, sorted by rank ascending")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "language": "pl+en",
                    "talents": [
                        {
                            "rank": 1,
                            "talent": "achiever",
                            "domain": {"number": 1, "pl": "Wykonywanie", "en": "Executing"},
                            "name": {"pl": "Osiąganie", "en": "Achiever"},
                        },
                        {
                            "rank": 2,
                            "talent": "learner",
                            "domain": {"number": 4, "pl": "Myślenie strategiczne", "en": "Strategic Thinking"},
                            "name": {"pl": "Uczenie się", "en": "Learner"},
                        },
                    ],
                },
                {
                    "language": "pl",
                    "talents": [
                        {
                            "rank": 1,
                            "talent": "achiever",
                            "domain": {"number": 1, "pl": "Wykonywanie", "en": None},
                            "name": {"pl": "Osiąganie", "en": None},
                        }
                    ],
                },
                {
                    "language": "en",
                    "talents": [
                        {
                            "rank": 1,
                            "talent": "achiever",
                            "domain": {"number": 1, "pl": None, "en": "Executing"},
                            "name": {"pl": None, "en": "Achiever"},
                        }
                    ],
                },
            ],
        }
    }


# -------- Compare Schemas --------

class TalentCompareItem(BaseModel):
    """A single talent in comparison context."""
    code: str
    name: str
    domain: str
    rank: int


class SharedTalent(BaseModel):
    """A talent shared by both users (bridge)."""
    code: str
    name: str
    domain: str
    rank_a: int
    rank_b: int


class DomainBalance(BaseModel):
    """Domain talent count for both users."""
    domain: str
    domain_label: str
    count_a: int
    count_b: int


class SynergyDomain(BaseModel):
    """Per-domain reason behind a synergy verdict."""
    domain: str
    lead: Optional[Literal["a", "b"]] = None
    gap: bool = False


class SynergyResult(BaseModel):
    """Synergy verdict for a pair; percentiles are 0-100."""
    verdict: Literal["synergy", "alignment", "potential", "neutral", "insufficient_data"]
    common_ground: Optional[int] = None
    gain: Optional[int] = None
    domains: List[SynergyDomain] = []


class CompareResponse(BaseModel):
    """Full comparison result between two users."""
    user_a: UserResponse
    user_b: UserResponse
    shared_talents: List[SharedTalent]
    unique_a: List[TalentCompareItem]
    unique_b: List[TalentCompareItem]
    domain_balance: List[DomainBalance]
    synergy: SynergyResult
    collaboration_tips: List[str]


# -------- Tips Schemas --------

class DailyTipResponse(BaseModel):
    """AI-generated daily tip."""
    tip_id: Optional[int] = None
    content: str
    talent_focus: str
    context: str


class SynergyTipResponse(BaseModel):
    """Synergy tip for team interaction."""
    tip_id: Optional[int] = None
    content: str
    target_user_name: Optional[str] = None
    shared_talents: List[SharedTalent] = []
    synergy: SynergyResult = SynergyResult(verdict="insufficient_data")
    collaboration_tips: List[str] = []
    domain_balance: List[DomainBalance] = []


class TipFeedbackRequest(BaseModel):
    """Feedback on a tip."""
    tip_id: int
    helpful: bool


# -------- Public Profile (Wizytówka) --------

class PublicTalentItem(BaseModel):
    rank: int
    code: str
    name_pl: str
    name_en: Optional[str] = None
    domain: str

    model_config = {"from_attributes": True}


class PublicCoachSignature(BaseModel):
    """"Prepared by" footer on client-facing artefacts (see services/coach_signature.py)."""
    full_name: str
    avatar_url: Optional[str] = None
    gallup_certified: bool = False
    gallup_profile_url: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: Optional[str] = None
    # Slug or token of the coach's own public business card (/aboutme/{handle}).
    profile_handle: Optional[str] = None


class PublicPresentationCoach(BaseModel):
    """Minimal coach signature for team presentations — keeps the endpoint's
    zero-PII contract: no contact fields; contact lives on the coach's card."""
    full_name: str
    gallup_certified: bool = False
    profile_handle: Optional[str] = None


class PublicProfileResponse(BaseModel):
    """Public business card — only fields permitted by owner's privacy settings."""
    full_name: str
    job_title: Optional[str] = None
    job_title_en: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    avatar_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    talents: Optional[List[PublicTalentItem]] = None
    superpowers: Optional[str] = None
    motivators: Optional[str] = None
    blockers: Optional[str] = None
    feedback_style: Optional[str] = None
    superpowers_en: Optional[str] = None
    motivators_en: Optional[str] = None
    blockers_en: Optional[str] = None
    feedback_style_en: Optional[str] = None
    gallup_certified: bool = False
    gallup_profile_url: Optional[str] = None
    prepared_by: Optional[PublicCoachSignature] = None


# -------- External Provision --------

class ExternalProvisionOrgTeamRequest(BaseModel):
    org_name: str = Field(..., min_length=1, max_length=255)
    org_id: Optional[int] = None
    team_name: str = Field(..., min_length=1, max_length=255)
    team_id: Optional[int] = None


class ExternalProvisionOrgTeamResponse(BaseModel):
    org_id: int
    team_id: int
    org_created: bool
    team_created: bool


class ExternalProvisionUserTalent(BaseModel):
    talent_code: str = Field(..., description="Talent code, e.g. 'achiever'")
    rank: int = Field(..., ge=1, le=34)


class ExternalProvisionUser(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=255)
    talents: Optional[List[ExternalProvisionUserTalent]] = None


class ExternalProvisionUsersRequest(BaseModel):
    org_id: int
    team_id: int
    users: List[ExternalProvisionUser] = Field(..., min_length=1)


class ExternalProvisionUserResult(BaseModel):
    email: str
    full_name: str
    status: str  # "created" | "existing" | "error"
    user_id: Optional[int] = None
    error: Optional[str] = None


class ExternalProvisionUsersResponse(BaseModel):
    total: int
    created: int
    existing: int
    errors: int
    results: List[ExternalProvisionUserResult]


# -------- Public Team Presentation --------

class PresentationTalentResult(BaseModel):
    id: str
    rank: int
    talent: str
    domain: str


class PresentationMember(BaseModel):
    id: str
    name: str
    email: Optional[str] = None
    role: Optional[str] = None
    is_leader: bool = False
    is_ghost: bool = False
    invited_at: Optional[datetime] = None
    invitation_status: str = "active"
    results: List[PresentationTalentResult]


class PresentationOrg(BaseModel):
    id: str
    name: str


class PublicTeamPresentationResponse(BaseModel):
    id: str
    name: str
    organization: PresentationOrg
    members: List[PresentationMember]


# -------- Public Team Presentation (Zero PII) --------

class PublicPresentationTalent(BaseModel):
    rank: int
    talent: str
    domain: str


class PublicPresentationMember(BaseModel):
    display_name: str
    is_leader: bool
    results: List[PublicPresentationTalent]


class PublicPresentationResponse(BaseModel):
    team_name: str
    organization_name: Optional[str] = None
    anonymized: bool
    show_risks: bool = False
    members: List[PublicPresentationMember]
    talents: List[TalentResponse]
    prepared_by: Optional[PublicPresentationCoach] = None


# -------- Team Presentation Link Management --------

class TeamPresentationLinkResponse(BaseModel):
    token: Optional[str] = None
    url: Optional[str] = None
    anonymized: Optional[bool] = None
    show_risks: Optional[bool] = None
    created_at: Optional[datetime] = None


class TeamPresentationLinkCreate(BaseModel):
    anonymized: bool = False
    show_risks: bool = False


class TeamPresentationLinkUpdate(BaseModel):
    anonymized: Optional[bool] = None
    show_risks: Optional[bool] = None


# ─────────────────────────────────────────────────────────────────────
# Dashboard overview — replaces N+1 fetch pattern on /dashboard
# ─────────────────────────────────────────────────────────────────────

class TeamDomainCounts(BaseModel):
    """Count of talents per Gallup domain across visible team members."""
    executing: int = 0
    influencing: int = 0
    relationship_building: int = 0
    strategic_thinking: int = 0


class DashboardMember(BaseModel):
    """Compact user info for dashboard member cards."""
    id: int
    full_name: str
    email: str
    role: str

    model_config = {"from_attributes": True}


class DashboardOverview(BaseModel):
    """Single-call aggregate for the dashboard landing page."""
    total_users: int
    users_with_talents: int
    team_domains: TeamDomainCounts
    members: List[DashboardMember]


class CoachClientOverview(BaseModel):
    """Per-client-organization stats for the coach dashboard."""
    id: int
    name: str
    members: int
    teams: int
    users_with_talents: int


class CoachDashboardTotals(BaseModel):
    """Aggregate totals across client orgs and individual clients."""
    clients: int
    teams: int
    people: int
    users_with_talents: int


class CoachSuggestedTeam(BaseModel):
    """The client team a coach should open next (largest team across client orgs)."""
    id: int
    organization_id: int
    name: str
    members: int


class CoachFirstSteps(BaseModel):
    """Data behind the coach dashboard "First steps" checklist.

    Only facts the backend already stores; client-side signals (e.g. a copied
    profile link) are tracked in the browser until funnel analytics exist.
    """
    coach_has_talents: bool = False
    presentation_links: int = 0
    qa_queries: int = 0
    suggested_team: Optional[CoachSuggestedTeam] = None


class CoachDashboardOverview(BaseModel):
    """Single-call aggregate for the coach dashboard landing page."""
    clients: List[CoachClientOverview]
    individual_clients: int
    individual_clients_with_talents: int
    totals: CoachDashboardTotals
    first_steps: CoachFirstSteps = CoachFirstSteps()


# ─── Team Intelligence (S1.1 team_graph_service) ─────────────────────────────

class IntelligenceBucketStats(BaseModel):
    top_5: int
    top_10: int
    mid: int
    bottom_5: int


class IntelligenceDomainScore(BaseModel):
    domain: str
    score: float
    max_possible: float
    percentage: int


class IntelligenceTalentRank(BaseModel):
    talent: str
    geometric_mean: float
    team_rank: int
    avg_rank: float
    buckets: IntelligenceBucketStats


class IntelligenceWeakness(BaseModel):
    talent_code: str
    bottom_count: int
    total_members: int
    percentage: int


class IntelligenceSPOF(BaseModel):
    talent_code: str
    user_id: int
    full_name: str
    member_rank: int


class IntelligencePairCoverage(BaseModel):
    talent_code: str
    covering_rank: int
    covered_rank: int


class IntelligenceComplementaryPair(BaseModel):
    member_a_id: int
    member_a_name: str
    member_b_id: int
    member_b_name: str
    a_covers_b: List[IntelligencePairCoverage]
    b_covers_a: List[IntelligencePairCoverage]
    strength: int


class IntelligenceResilience(BaseModel):
    percentage: int
    covered_count: int
    total_count: int


class IntelligenceDomainSpecialist(BaseModel):
    is_specialist: bool
    specialist_domain: Optional[str] = None
    count: int


class IntelligenceUniqueTalent(BaseModel):
    talent_code: str
    rank: int


class IntelligenceMemberSummary(BaseModel):
    user_id: int
    full_name: str
    profile_type: str
    dominant_domain: Optional[str] = None
    top5_counts: Dict[str, int]
    domain_specialist: IntelligenceDomainSpecialist
    unique_contributions: List[IntelligenceUniqueTalent]


class TeamIntelligenceResponse(BaseModel):
    team_id: int
    team_name: str
    member_count: int
    analyzed_member_count: int = 0
    full_34_member_count: int
    top5_only_member_count: int
    domain_scores: List[IntelligenceDomainScore]
    talent_ranks: List[IntelligenceTalentRank]
    weaknesses: List[IntelligenceWeakness] = Field(
        ...,
        description="Computed over full_34 profiles only (including single full_34 member teams; UI gates display at >= 2).",
    )
    spof: List[IntelligenceSPOF]
    complementary_pairs: List[IntelligenceComplementaryPair]
    resilience: IntelligenceResilience
    members: List[IntelligenceMemberSummary]



# ---------------------------------------------------------------------------
# Session preparation (coach API)
# ---------------------------------------------------------------------------


class SessionPrepConfig(BaseModel):
    enabled: bool


class SessionPrepCreate(BaseModel):
    participant_id: int
    # Offset is required; checked in the router to return a coded error.
    session_at: datetime
    timezone: str = "Europe/Warsaw"
    message: Optional[str] = Field(None, max_length=500)
    coach_id: Optional[int] = None


class SessionPrepResponse(BaseModel):
    id: int
    participant_id: int
    session_at: datetime
    timezone: str
    message: Optional[str] = None
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    email_status: str
    last_sent_at: Optional[datetime] = None
    has_report: bool
    report_uploaded_at: Optional[datetime] = None
    report_name_mismatch: bool
    status: str

    @field_validator(
        "session_at", "expires_at", "revoked_at", "last_sent_at", "report_uploaded_at"
    )
    @classmethod
    def _as_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return as_utc(value)


class SessionPrepWithLink(SessionPrepResponse):
    link: str


# ---------------------------------------------------------------------------
# Session preparation (public participant API)
# ---------------------------------------------------------------------------


class PrepareTalent(BaseModel):
    rank: int
    code: str
    name: str
    domain: str


class PreparePayload(BaseModel):
    participant_first_name: str
    coach_name: str
    coach_certified: bool
    session_at: datetime
    timezone: str
    message: Optional[str] = None
    language: str
    expires_at: datetime
    has_report: bool
    report_uploaded_at: Optional[datetime] = None
    top5: List[PrepareTalent]

    @field_validator("session_at", "expires_at", "report_uploaded_at")
    @classmethod
    def _as_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return as_utc(value)


class PrepareReportResult(BaseModel):
    saved: bool
    name_mismatch: bool
    detected_name: Optional[str] = None
    top5: List[PrepareTalent]
