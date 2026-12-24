"""Application configuration using Pydantic Settings."""
from typing import List
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from utils import parse_superadmin_emails

_ALLOWED_BILLING_PROVIDERS = {"disabled", "fake", "stripe"}


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # Database
    database_url: str
    
    # JWT
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 1440  # 24 hours
    
    # OpenAI (legacy)
    openai_api_key: str

    # OpenRouter (optional - for AI assistant functionality)
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    
    # Integration
    talentpilot_team_url: str | None = None
    external_api_key: str | None = None
    
    # Application
    environment: str = "development"
    debug: bool = True
    cors_origins: str = "http://localhost:3000"
    frontend_url: str = "http://localhost:3000"
    superadmin_emails: str = ""
    
    # Email / SMTP
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "Manager Copilot"
    
    # Redis (optional)
    redis_url: str | None = None

    # Billing (docs/BRIEF_BILLING_TRIAL.md §5-6). "disabled" is the valid,
    # supported state in production today — there is no billing infra live
    # yet. See the boot guard below for what's NOT allowed.
    billing_provider: str = "disabled"
    billing_webhook_secret: str | None = None

    # Product-led trial (docs/BRIEF_BILLING_TRIAL.md §3). A freshly
    # registered workspace starts TRIALING immediately, with no card, and
    # falls back to Free limits when `trial_ends_at` passes. Coaches get a
    # longer runway because their value moment (importing client reports,
    # running the first sessions) takes longer than a manager's.
    billing_trial_days_default: int = 14
    billing_trial_days_coach: int = 30

    # When true, the app asks for a card up front instead of letting the
    # product-led trial run card-free — the literal reading of §1's "karta
    # wymagana przy starcie okresu testowego". Kept as a switch rather than
    # a hardcoded decision so the signup funnel can be A/B'd without a
    # deploy of new logic. Only the frontend acts on this today; the
    # backend never blocks a trialing org on a missing card.
    billing_require_card_at_signup: bool = False

    # Session preparation invites
    # (docs/superpowers/specs/2026-12-22-session-prep-invite-design.md).
    # Off until the release conditions in the spec are met. The daily limits
    # are counted over a rolling 24 h window from the send log.
    session_prep_enabled: bool = False
    session_prep_daily_limit_coach: int = 20
    session_prep_daily_limit_recipient: int = 3
    session_prep_daily_limit_global: int = 300

    # Situation conversations in Q&A
    # (docs/superpowers/specs/2026-12-23-situation-conversations-design.md).
    situation_talks_enabled: bool = False

    @property
    def session_prep_active(self) -> bool:
        """The flag alone is not enough: an empty FRONTEND_URL would mail dead links."""
        return self.session_prep_enabled and self.frontend_url.startswith(("http://", "https://"))

    # Stripe (docs/BRIEF_BILLING_TRIAL.md §6). Only read when
    # billing_provider="stripe" — see the boot guard below. Price IDs are
    # deliberately the only pricing knob in this codebase: amounts (Pro 249
    # PLN, Studio 499 PLN monthly + yearly discount) live in the Stripe
    # Dashboard, never hardcoded here (backend/services/billing/stripe_provider.py).
    stripe_secret_key: str | None = None
    stripe_webhook_secret: str | None = None
    stripe_price_pro_monthly: str | None = None
    stripe_price_pro_yearly: str | None = None
    stripe_price_studio_monthly: str | None = None
    stripe_price_studio_yearly: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )
    
    @field_validator("cors_origins")
    @classmethod
    def _validate_cors_origins(cls, raw: str) -> str:
        cleaned = raw.strip().strip('"').strip("'")
        if not cleaned:
            raise ValueError("CORS_ORIGINS must not be empty")
        origins = [o.strip().rstrip("/") for o in cleaned.split(",") if o.strip()]
        for origin in origins:
            if not (origin.startswith("http://") or origin.startswith("https://")):
                raise ValueError(
                    f"CORS_ORIGINS entry '{origin}' must start with http:// or https://"
                )
        return cleaned

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse CORS origins string into list."""
        clean_origins = self.cors_origins.strip().strip('"').strip("'")
        return [origin.strip().rstrip("/") for origin in clean_origins.split(",") if origin.strip()]

    @property
    def superadmin_emails_set(self) -> set[str]:
        """Normalized lowercase emails granted Platform Superadmin privileges."""
        return parse_superadmin_emails(self.superadmin_emails)

    @field_validator("billing_provider")
    @classmethod
    def _validate_billing_provider_value(cls, raw: str) -> str:
        cleaned = (raw or "").strip().lower()
        if cleaned not in _ALLOWED_BILLING_PROVIDERS:
            raise ValueError(
                f"BILLING_PROVIDER must be one of {sorted(_ALLOWED_BILLING_PROVIDERS)}, got {raw!r}"
            )
        return cleaned

    @model_validator(mode="after")
    def _billing_provider_boot_guard(self) -> "Settings":
        """Billing provider boot guard (docs/BRIEF_BILLING_TRIAL.md §5-6).

        A `model_validator`, not a FastAPI `@app.on_event("startup")` hook:
        this file already has a `field_validator` for `cors_origins`
        following the same pattern, and — more importantly — it runs on
        every `Settings()` construction, which happens once at import time
        via the module-level `settings = Settings()` below. That means
        every entry point that ever imports `config` (uvicorn via
        `main.py`, pytest via `tests/conftest.py`, one-off scripts under
        `backend/scripts/`) gets this guard for free. A startup hook would
        only fire for the uvicorn process and silently skip scripts.

        Two — and only two — configurations are refused:

        1. `environment="production"` and `billing_provider="fake"`.
           `"disabled"` remains a fully valid production value (today's
           live deploy runs with no billing at all) — this guard is
           deliberately narrower than "prod must be stripe". Silently
           running fake billing in production would give every customer
           Pro for free with no signal until month-end reconciliation, so
           this raises instead of logging a warning.
        2. `billing_provider="stripe"` without both `stripe_secret_key` and
           `stripe_webhook_secret` set. The Stripe adapter
           (`backend/services/billing/stripe_provider.py`) exists as of
           Phase 2b, but it cannot authenticate to Stripe or verify webhook
           signatures without these two secrets — better to fail loud at
           boot than start into a provider that 500s on the first request.
        """
        if self.environment == "production" and self.billing_provider == "fake":
            raise RuntimeError(
                "billing_provider='fake' is not allowed when environment='production'. "
                "Use 'disabled' (no billing yet) or 'stripe' (with STRIPE_SECRET_KEY / "
                "STRIPE_WEBHOOK_SECRET set)."
            )
        if self.billing_provider == "stripe":
            missing = [
                env_name
                for env_name, value in (
                    ("STRIPE_SECRET_KEY", self.stripe_secret_key),
                    ("STRIPE_WEBHOOK_SECRET", self.stripe_webhook_secret),
                )
                if not value
            ]
            if missing:
                raise RuntimeError(
                    "billing_provider='stripe' requires "
                    + ", ".join(missing)
                    + " to be set — see docs/BRIEF_BILLING_TRIAL.md §6."
                )
        return self


# Global settings instance
settings = Settings()
