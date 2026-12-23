"""SQLAlchemy models for the TalentPilot application."""
from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    ForeignKey,
    Table,
    Text,
    JSON,
    DateTime,
    Enum as SQLEnum,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
from database import Base
import enum


# Enum for user roles
class UserRole(str, enum.Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    COACH = "coach"
    USER = "user"


class InvitationStatus(str, enum.Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


# Enum for Gallup domains
class GallupDomain(str, enum.Enum):
    EXECUTING = "executing"
    INFLUENCING = "influencing"
    RELATIONSHIP_BUILDING = "relationship_building"
    STRATEGIC_THINKING = "strategic_thinking"


# Billing (Phase 1 — provider-agnostic domain, see docs/BRIEF_BILLING_TRIAL.md §4-5).
# No Stripe integration in this phase: these columns are a cache that a future
# webhook-driven sync (Phase 2) will keep in sync with the payment provider.
class PlanTier(str, enum.Enum):
    FREE = "free"
    PRO = "pro"
    STUDIO = "studio"


class SubscriptionStatus(str, enum.Enum):
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    FREE = "free"


# Stored as their lowercase .value (not member name) — matches the literal
# strings in docs/BRIEF_BILLING_TRIAL.md §4 and keeps DB rows human-readable.
PLAN_TIER_ENUM = SQLEnum(
    PlanTier,
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
    name="plantier",
)

SUBSCRIPTION_STATUS_ENUM = SQLEnum(
    SubscriptionStatus,
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
    name="subscriptionstatus",
)


# Association table for user-team many-to-many relationship
user_teams = Table(
    'user_teams',
    Base.metadata,
    Column('user_id', Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
    Column('team_id', Integer, ForeignKey('teams.id', ondelete='CASCADE'), nullable=False),
    UniqueConstraint('user_id', 'team_id', name='uq_user_teams_user_team'),
)


class Organization(Base):
    """Organization model for multi-tenancy."""
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    address = Column(String(500), nullable=True)  # legacy single-line address; superseded by structured fields below
    street = Column(String(255), nullable=True)
    postal_code = Column(String(20), nullable=True)
    city = Column(String(120), nullable=True)
    tax_id = Column(String(32), nullable=True)  # NIP
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    language = Column(String(10), nullable=False, default="pl")
    is_workspace = Column(Boolean, nullable=False, default=False, server_default='false')
    name_confirmed = Column(Boolean, nullable=False, default=True, server_default='true')

    # Billing (Phase 1 — provider-agnostic; see docs/BRIEF_BILLING_TRIAL.md §4-5).
    # Column names deliberately omit any `stripe_` prefix so the domain model
    # stays provider-agnostic; Stripe integration lands in Phase 2.
    plan = Column(PLAN_TIER_ENUM, nullable=False, default=PlanTier.FREE, server_default=PlanTier.FREE.value)
    subscription_status = Column(
        SUBSCRIPTION_STATUS_ENUM,
        nullable=False,
        default=SubscriptionStatus.FREE,
        server_default=SubscriptionStatus.FREE.value,
    )
    trial_ends_at = Column(DateTime(timezone=True), nullable=True)  # manually set for design partners (90 days)
    current_period_end = Column(DateTime(timezone=True), nullable=True)  # cache from the payment provider
    billing_customer_id = Column(String(64), nullable=True, unique=True)
    billing_subscription_id = Column(String(64), nullable=True, unique=True)
    payment_method_last4 = Column(String(4), nullable=True)  # display only

    # Relationships
    users = relationship("User", back_populates="organization", cascade="all, delete-orphan")
    teams = relationship("Team", back_populates="organization", cascade="all, delete-orphan")


class User(Base):
    """User model with role-based access control."""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    job_title = Column(String(255), nullable=True)
    job_title_en = Column(String(255), nullable=True)
    role = Column(SQLEnum(UserRole), nullable=False, default=UserRole.USER)
    is_superadmin = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_active = Column(Boolean, default=True)
    is_ghost = Column(Boolean, default=False)
    avatar_url = Column(Text, nullable=True)
    
    # Multi-tenancy
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    
    phone = Column(String(50), nullable=True)
    linkedin_url = Column(String(500), nullable=True)

    # User Manual fields (editable by user)
    superpowers = Column(Text, nullable=True)  # "Moje Supermoce"
    motivators = Column(Text, nullable=True)   # "Wyzwalacze"
    blockers = Column(Text, nullable=True)     # "Blokady"
    feedback_style = Column(Text, nullable=True)  # "Jak mi dawać feedback"
    
    superpowers_en = Column(Text, nullable=True)
    motivators_en = Column(Text, nullable=True)
    blockers_en = Column(Text, nullable=True)
    feedback_style_en = Column(Text, nullable=True)

    # User language preference
    language = Column(String(10), nullable=False, default="pl")
    invited_at = Column(DateTime(timezone=True), nullable=True)

    # Public profile (wizytówka)
    public_token = Column(String(64), unique=True, nullable=True, index=True)
    public_slug = Column(String(64), unique=True, nullable=True, index=True)  # custom vanity slug
    public_profile_settings = Column(JSON, nullable=True)  # privacy toggles

    # Gallup certification (coach only)
    gallup_certified = Column(Boolean, nullable=False, default=False, server_default='false')
    gallup_profile_url = Column(String(500), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
    # Relationships
    organization = relationship("Organization", back_populates="users")
    teams = relationship("Team", secondary=user_teams, back_populates="members")
    user_talents = relationship("UserTalent", back_populates="user", cascade="all, delete-orphan")
    managed_teams = relationship("Team", back_populates="manager", foreign_keys="Team.manager_id")
    invitations = relationship(
        "TeamInvitation",
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="TeamInvitation.user_id",
    )

    __table_args__ = (
        Index("uq_users_email_lower", func.lower(email), unique=True),
    )


class OrganizationAccess(Base):
    """Guest access for coaches into different organizations."""
    __tablename__ = "organization_access"
    __table_args__ = (
        UniqueConstraint("user_id", "organization_id", name="uq_organization_access"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    granted_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", foreign_keys=[user_id])
    organization = relationship("Organization")
    granter = relationship("User", foreign_keys=[granted_by])


class Team(Base):
    """Team model for grouping users."""
    __tablename__ = "teams"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    presentation_token = Column(String(64), unique=True, index=True, nullable=True)
    presentation_anonymized = Column(Boolean, nullable=False, default=False, server_default="false")
    presentation_show_risks = Column(Boolean, nullable=False, default=False, server_default="false")
    presentation_created_at = Column(DateTime(timezone=True), nullable=True)
    
    # Multi-tenancy
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    
    # Manager of the team
    manager_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
    # Relationships
    organization = relationship("Organization", back_populates="teams")
    manager = relationship("User", back_populates="managed_teams", foreign_keys=[manager_id])
    members = relationship("User", secondary=user_teams, back_populates="teams")
    invitations = relationship("TeamInvitation", back_populates="team", cascade="all, delete-orphan")


INVITATION_STATUS_ENUM = SQLEnum(
    InvitationStatus,
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
    name="invitationstatus",
)


class TeamInvitation(Base):
    """Invitation for a user to join a team."""
    __tablename__ = "team_invitations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    team_id = Column(Integer, ForeignKey('teams.id', ondelete='CASCADE'), nullable=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    status = Column(INVITATION_STATUS_ENUM, nullable=False, default=InvitationStatus.ACTIVE)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="invitations", foreign_keys=[user_id])
    team = relationship("Team", back_populates="invitations")
    created_by_user = relationship("User", foreign_keys=[created_by])


class PasswordResetToken(Base):
    """Token for password reset functionality."""
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User")


class Talent(Base):
    """Talent model representing the 34 CliftonStrengths talents."""
    __tablename__ = "talents"
    
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(100), unique=True, nullable=False)  # e.g., "achiever"
    domain = Column(SQLEnum(GallupDomain), nullable=False)
    
    # Relationships
    user_talents = relationship("UserTalent", back_populates="talent")
    translations = relationship(
        "TalentTranslation",
        back_populates="talent",
        cascade="all, delete-orphan",
    )


class TalentTranslation(Base):
    """Talent translations for multi-language support."""
    __tablename__ = "talent_translations"
    __table_args__ = (
        UniqueConstraint("talent_id", "language", name="uq_talent_translation_language"),
    )

    id = Column(Integer, primary_key=True, index=True)
    talent_id = Column(Integer, ForeignKey('talents.id', ondelete='CASCADE'), nullable=False)
    language = Column(String(10), nullable=False)  # e.g., "en", "pl"
    name = Column(String(100), nullable=False)
    short_description = Column(String(500), nullable=True)
    description = Column(Text, nullable=True)

    talent = relationship("Talent", back_populates="translations")


class UserTalent(Base):
    """Association model for User-Talent with ranking (Top 5)."""
    __tablename__ = "user_talents"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    talent_id = Column(Integer, ForeignKey('talents.id', ondelete='CASCADE'), nullable=False)
    rank = Column(Integer, nullable=False)  # 1-5 for top 5 talents
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationships
    user = relationship("User", back_populates="user_talents")
    talent = relationship("Talent", back_populates="user_talents")


# NOTE: KnowledgeBase model removed - replaced by KnowledgeItem with pgvector embeddings


class AITip(Base):
    """AI-generated tips with user feedback."""
    __tablename__ = "ai_tips"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    tip_content = Column(Text, nullable=False)
    talent_focus = Column(String(100), nullable=True)  # Which talent the tip focuses on
    context = Column(String(100), nullable=True)  # e.g., "motivation", "feedback", "conflict"
    
    # User feedback
    helpful = Column(Boolean, nullable=True)  # True/False/NULL (not rated yet)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AppSetting(Base):
    """Key-value settings for superadmin configuration."""
    __tablename__ = "app_settings"
    __table_args__ = (
        UniqueConstraint("key", name="uq_app_settings_key"),
    )

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), nullable=False)
    value = Column(Text, nullable=False)
    updated_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    updated_by_user = relationship("User", foreign_keys=[updated_by])


class KnowledgeItem(Base):
    """Curated knowledge items for RAG with embeddings."""
    __tablename__ = "knowledge_items"
    __table_args__ = (
        Index(
            "ix_knowledge_items_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False, default="Wpis bez tytułu")
    category = Column(String(120), nullable=False, default="Ogólne")
    tags = Column(JSON, nullable=False, default=list)
    section = Column(String(40), nullable=False, default="merytoryka")
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1536), nullable=False)
    language = Column(String(10), nullable=False, default="pl")
    is_active = Column(Boolean, default=True)

    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=True)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    source_query_id = Column(Integer, ForeignKey('user_queries.id', ondelete='SET NULL'), nullable=True)
    metadata_json = Column(JSON, nullable=False, default=dict)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    created_by_user = relationship("User", foreign_keys=[created_by])


class UserQuery(Base):
    """User queries stored for learning and analytics."""
    __tablename__ = "user_queries"
    __table_args__ = (
        Index(
            "ix_user_queries_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index(
            "ix_user_queries_scope",
            "organization_id",
            "target_user_id",
            "language",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    target_user_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    question = Column(Text, nullable=False)
    question_hash = Column(String(64), nullable=False, index=True)
    embedding = Column(Vector(1536), nullable=False)
    language = Column(String(10), nullable=False, default="pl")
    is_unique = Column(Boolean, default=True)
    matched_query_id = Column(Integer, ForeignKey('user_queries.id', ondelete='SET NULL'), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", foreign_keys=[user_id])
    target_user = relationship("User", foreign_keys=[target_user_id])
    matched_query = relationship("UserQuery", remote_side=[id])


ALLOWED_RENDER_MODES = frozenset({"structured", "freeform"})


class GeneratedAnswer(Base):
    """Answers generated by LLM for a given query."""
    __tablename__ = "generated_answers"

    id = Column(Integer, primary_key=True, index=True)
    query_id = Column(Integer, ForeignKey('user_queries.id', ondelete='CASCADE'), nullable=False)
    answer_text = Column(Text, nullable=False)
    model_name = Column(String(200), nullable=False)
    sources = Column(JSON, nullable=False, default=list)
    render_mode = Column(String(32), nullable=False, default="structured", server_default="structured")

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    query = relationship("UserQuery")


REVIEW_STATUS_ENUM = SQLEnum(
    ReviewStatus,
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
    name="reviewstatus",
)


class AnswerReview(Base):
    """Review entries for generated answers."""
    __tablename__ = "answer_reviews"
    __table_args__ = (
        UniqueConstraint("generated_answer_id", name="uq_answer_reviews_generated_answer"),
    )

    id = Column(Integer, primary_key=True, index=True)
    generated_answer_id = Column(Integer, ForeignKey('generated_answers.id', ondelete='CASCADE'), nullable=False)
    reviewed_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    status = Column(REVIEW_STATUS_ENUM, nullable=False, default=ReviewStatus.PENDING)
    edited_text = Column(Text, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    generated_answer = relationship("GeneratedAnswer")
    reviewer = relationship("User", foreign_keys=[reviewed_by])


class UserFeedback(Base) :
    """User feedback for generated answers (1-5 scale)."""
    __tablename__ = "user_feedbacks"

    id = Column(Integer, primary_key=True, index=True)
    query_id = Column(Integer, ForeignKey('user_queries.id', ondelete='CASCADE'), nullable=False)
    answer_id = Column(Integer, ForeignKey('generated_answers.id', ondelete='CASCADE'), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    
    rating = Column(Integer, nullable=True)  # 1-5
    is_effective = Column(Boolean, nullable=True)  # Tak/Nie
    comment = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    query = relationship("UserQuery")
    answer = relationship("GeneratedAnswer")
    user = relationship("User")


class ProcessedBillingEvent(Base):
    """Idempotency ledger for payment-provider webhook events (Phase 2).

    Created in Phase 1 so Phase 2 (Stripe webhook integration) only needs to
    insert into an existing table instead of shipping a migration alongside
    the integration itself. Not written to anywhere in Phase 1.
    """
    __tablename__ = "processed_billing_events"

    event_id = Column(String(255), primary_key=True)
    provider = Column(String(32), nullable=False)
    processed_at = Column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    """API keys for external applications."""
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, index=True, nullable=False)
    name = Column(String(255), nullable=False)  # e.g. "External App 1"
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=True)
    is_active = Column(Boolean, default=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    organization = relationship("Organization")


class ConversationThread(Base):
    """Multi-turn Q&A Copilot conversation thread scoped to owner and organization."""
    __tablename__ = "conversation_threads"
    __table_args__ = (
        Index(
            "ix_conversation_threads_owner_org_updated",
            "user_id",
            "organization_id",
            "updated_at",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    context = Column(String(20), nullable=False, default="self", server_default="self")
    target_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(255), nullable=False, default="")
    kind = Column(String(20), nullable=True)  # NULL = ordinary Q&A

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user = relationship("User", foreign_keys=[user_id])
    target_user = relationship("User", foreign_keys=[target_user_id])
    organization = relationship("Organization")
    team = relationship("Team")
    messages = relationship(
        "ConversationMessage",
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.id.asc()",
    )


class ConversationMessage(Base):
    """Individual turn message inside a ConversationThread."""
    __tablename__ = "conversation_messages"
    __table_args__ = (
        Index("ix_conversation_messages_thread_id", "thread_id", "id"),
    )

    id = Column(Integer, primary_key=True, index=True)
    thread_id = Column(Integer, ForeignKey("conversation_threads.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False)  # "user" | "assistant"
    content = Column(Text, nullable=False)
    render_mode = Column(String(32), nullable=True)
    query_id = Column(Integer, ForeignKey("user_queries.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    thread = relationship("ConversationThread", back_populates="messages")
    query = relationship("UserQuery", foreign_keys=[query_id])


class SessionPrep(Base):
    """A coach's invitation for a participant to prepare for a session.

    No back-reference on `User` on purpose: deleting a user must rely on the
    database cascade, not on the ORM nulling NOT NULL columns.
    """
    __tablename__ = "session_preps"

    id = Column(Integer, primary_key=True, index=True)
    participant_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    coach_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    session_at = Column(DateTime(timezone=True), nullable=False)
    timezone = Column(String(64), nullable=False)
    message = Column(Text, nullable=True)
    language = Column(String(10), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    email_status = Column(String(20), nullable=False, default="pending", server_default="pending")
    last_sent_at = Column(DateTime(timezone=True), nullable=True)
    upload_attempts = Column(Integer, nullable=False, default=0, server_default="0")
    report_uploaded_at = Column(DateTime(timezone=True), nullable=True)
    report_name_mismatch = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    participant = relationship("User", foreign_keys=[participant_id])
    coach = relationship("User", foreign_keys=[coach_id])


class SessionPrepSend(Base):
    """Send log behind the daily limits.

    Deliberately has no foreign keys, so it survives deletion of preps,
    profiles and coaches.
    """
    __tablename__ = "session_prep_sends"

    id = Column(Integer, primary_key=True, index=True)
    coach_id = Column(Integer, nullable=False, index=True)
    recipient_hash = Column(String(64), nullable=False, index=True)
    sent_at = Column(DateTime(timezone=True), nullable=False, index=True)
