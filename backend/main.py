"""Main FastAPI application."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from config import settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Idempotently sync SUPERADMIN_EMAILS at process boot when configured."""
    if settings.superadmin_emails_set:
        from database import SessionLocal
        from auth import sync_superadmins_from_env
        session = SessionLocal()
        try:
            sync_superadmins_from_env(session)
        except Exception as exc:
            session.rollback()
            logger.warning("Skipping startup superadmin sync: %s", exc)
        finally:
            session.close()
    yield


# Create FastAPI app
app = FastAPI(
    title="TalentPilot API",
    description="Manager Copilot powered by CliftonStrengths",
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def read_root():
    """Root endpoint."""
    return {
        "message": "Welcome to TalentPilot API",
        "version": "0.1.0",
        "docs": "/docs"
    }


@app.get("/health")
def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "environment": settings.environment
    }


# Import routers
from routers import auth, organizations, teams, users, talents, gallup, invitations, assistant, admin, qa, compare, tips, public, dashboard, billing, session_preps, prepare

app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(organizations.router, prefix="/api/organizations", tags=["Organizations"])
app.include_router(teams.router, prefix="/api/teams", tags=["Teams"])
app.include_router(users.router, prefix="/api/users", tags=["Users"])
app.include_router(talents.router, prefix="/api", tags=["Talents"])
app.include_router(gallup.router, prefix="/api", tags=["Gallup"])
app.include_router(invitations.router, prefix="/api/invitations", tags=["Invitations"])
app.include_router(assistant.router, prefix="/api", tags=["Assistant"])
app.include_router(admin.router, prefix="/api/admin", tags=["Admin"])
app.include_router(qa.router, prefix="/api", tags=["QA v1"])
app.include_router(compare.router, prefix="/api", tags=["Compare"])
app.include_router(tips.router, prefix="/api", tags=["Tips"])
app.include_router(public.router, prefix="/api/public", tags=["Public Profile"])
app.include_router(dashboard.router, prefix="/api/dashboard", tags=["Dashboard"])
app.include_router(billing.router, prefix="/api/billing", tags=["Billing"])
app.include_router(session_preps.router, prefix="/api/session-preps", tags=["Session Prep"])
# Not under /api/public: its GET /{slug_or_token} would swallow this path.
app.include_router(prepare.router, prefix="/api/prepare", tags=["Session Prep (public)"])

# Dev-only billing simulation endpoints (docs/BRIEF_BILLING_TRIAL.md §5).
# Physically not registered in production — the module isn't even imported
# outside this branch, not just gated behind a runtime flag.
if settings.environment != "production":
    from routers import dev_billing
    app.include_router(dev_billing.router, prefix="/api/dev/billing", tags=["Dev Billing"])

# External API — mounted as an isolated sub-application.
# Has its own CORS policy, sanitized error handler, and Swagger docs at /api/external/docs.
from external_app import external_app
app.mount("/api/external", external_app)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
