"""Tests for alembic/versions/a7b8c9d0e1f2_grant_non_coach_orgs_30_day_grace_trial.py (KAM-531)."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config import settings
from database import Base
from models import Organization, OrganizationAccess, PlanTier, SubscriptionStatus, User, UserRole

_MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "a7b8c9d0e1f2_grant_non_coach_orgs_30_day_grace_trial.py"
)


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("grant_non_coach_grace_trial_migration", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


migration = _load_migration_module()


@pytest.fixture
def scratch_db(tmp_path):
    """Throwaway SQLite DB with the current ORM schema."""
    db_path = tmp_path / "scratch_non_coach_grace_trial.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    yield engine, Session
    engine.dispose()


def _run_upgrade(engine):
    with engine.connect() as connection:
        ctx = MigrationContext.configure(connection)
        with Operations.context(ctx):
            migration.upgrade()
        connection.commit()


def _run_downgrade(engine):
    with engine.connect() as connection:
        ctx = MigrationContext.configure(connection)
        with Operations.context(ctx):
            migration.downgrade()
        connection.commit()


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def test_non_coach_free_org_gets_30_day_grace_trial(scratch_db):
    engine, Session = scratch_db
    db = Session()
    org = Organization(
        name="Existing Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
        trial_ends_at=None,
        billing_customer_id=None,
    )
    db.add(org)
    db.commit()
    org_id = org.id
    db.close()

    _run_upgrade(engine)

    db = Session()
    org_after = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_after.subscription_status == SubscriptionStatus.TRIALING
    assert org_after.plan == PlanTier.FREE
    assert org_after.trial_ends_at is not None
    expected = datetime.now(timezone.utc) + timedelta(days=30)
    assert abs((_utc(org_after.trial_ends_at) - expected).total_seconds()) < 60
    db.close()


def test_coach_client_org_workspace_and_billing_customer_orgs_untouched(scratch_db):
    engine, Session = scratch_db
    db = Session()

    coach_workspace = Organization(
        name="Coach Workspace",
        is_workspace=True,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    coach_client = Organization(
        name="Coach Client Org",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    billing_customer_org = Organization(
        name="Customer With Stripe ID",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
        billing_customer_id="cus_existing_123",
    )
    non_coach_with_admin_access = Organization(
        name="Company With Non-Coach Access",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    company_with_inactive_coach = Organization(
        name="Company With Inactive Coach",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    db.add_all([
        coach_workspace,
        coach_client,
        billing_customer_org,
        non_coach_with_admin_access,
        company_with_inactive_coach,
    ])
    db.flush()

    coach_user = User(
        email="coach@example.com",
        hashed_password="x",
        full_name="Coach",
        role=UserRole.COACH,
        is_active=True,
        organization_id=coach_workspace.id,
    )
    inactive_coach_user = User(
        email="inactive-coach@example.com",
        hashed_password="x",
        full_name="Inactive Coach",
        role=UserRole.COACH,
        is_active=False,
        organization_id=coach_workspace.id,
    )
    admin_user = User(
        email="admin@example.com",
        hashed_password="x",
        full_name="Admin",
        role=UserRole.ADMIN,
        organization_id=non_coach_with_admin_access.id,
    )
    db.add_all([coach_user, inactive_coach_user, admin_user])
    db.flush()

    db.add(OrganizationAccess(user_id=coach_user.id, organization_id=coach_client.id))
    db.add(OrganizationAccess(user_id=inactive_coach_user.id, organization_id=company_with_inactive_coach.id))
    db.add(OrganizationAccess(user_id=admin_user.id, organization_id=non_coach_with_admin_access.id))
    db.commit()

    ids = {
        "coach_workspace": coach_workspace.id,
        "coach_client": coach_client.id,
        "billing_customer_org": billing_customer_org.id,
        "non_coach_with_admin_access": non_coach_with_admin_access.id,
        "company_with_inactive_coach": company_with_inactive_coach.id,
    }
    db.close()

    _run_upgrade(engine)

    db = Session()
    ws_after = db.query(Organization).filter(Organization.id == ids["coach_workspace"]).first()
    assert ws_after.subscription_status == SubscriptionStatus.FREE
    assert ws_after.trial_ends_at is None

    client_after = db.query(Organization).filter(Organization.id == ids["coach_client"]).first()
    assert client_after.subscription_status == SubscriptionStatus.FREE
    assert client_after.trial_ends_at is None

    cust_after = db.query(Organization).filter(Organization.id == ids["billing_customer_org"]).first()
    assert cust_after.subscription_status == SubscriptionStatus.FREE
    assert cust_after.trial_ends_at is None

    company_after = db.query(Organization).filter(Organization.id == ids["non_coach_with_admin_access"]).first()
    assert company_after.subscription_status == SubscriptionStatus.TRIALING
    assert company_after.trial_ends_at is not None

    inactive_coach_co_after = db.query(Organization).filter(Organization.id == ids["company_with_inactive_coach"]).first()
    assert inactive_coach_co_after.subscription_status == SubscriptionStatus.TRIALING
    assert inactive_coach_co_after.trial_ends_at is not None
    db.close()


def test_running_upgrade_twice_is_noop(scratch_db):
    engine, Session = scratch_db
    db = Session()
    org = Organization(
        name="Existing Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    db.add(org)
    db.commit()
    org_id = org.id
    db.close()

    _run_upgrade(engine)
    db = Session()
    first_trial_end = db.query(Organization).filter(Organization.id == org_id).first().trial_ends_at
    db.close()

    _run_upgrade(engine)
    db = Session()
    org_after = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_after.trial_ends_at == first_trial_end
    assert org_after.subscription_status == SubscriptionStatus.TRIALING
    db.close()


def test_downgrade_reverts_grace_trial_and_preserves_paid_customer(scratch_db):
    engine, Session = scratch_db
    db = Session()
    company = Organization(
        name="Migrated Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    real_customer = Organization(
        name="Stripe Trial Company",
        is_workspace=False,
        plan=PlanTier.PRO,
        subscription_status=SubscriptionStatus.TRIALING,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=14),
        billing_customer_id="cus_stripe_999",
    )
    db.add_all([company, real_customer])
    db.commit()
    company_id = company.id
    customer_id = real_customer.id
    db.close()

    _run_upgrade(engine)
    _run_downgrade(engine)

    db = Session()
    company_after = db.query(Organization).filter(Organization.id == company_id).first()
    assert company_after.subscription_status == SubscriptionStatus.FREE
    assert company_after.trial_ends_at is None

    customer_after = db.query(Organization).filter(Organization.id == customer_id).first()
    assert customer_after.subscription_status == SubscriptionStatus.TRIALING
    assert customer_after.trial_ends_at is not None
    db.close()


def test_alembic_upgrade_head_from_down_revision_on_sqlite(tmp_path, monkeypatch):
    """Run real `alembic upgrade head` / `downgrade` from `h8c9d0e1f2a3` on SQLite."""
    db_file = tmp_path / "alembic_grace_trial.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('h8c9d0e1f2a3')"))

    Session = sessionmaker(bind=engine)
    db = Session()
    org = Organization(
        name="Alembic Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    db.add(org)
    db.commit()
    org_id = org.id
    db.close()

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setattr(settings, "database_url", db_url)
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.config_file_name = None
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "a7b8c9d0e1f2")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "a7b8c9d0e1f2"

    db = Session()
    org_after = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_after.subscription_status == SubscriptionStatus.TRIALING
    assert org_after.trial_ends_at is not None
    db.close()

    command.downgrade(cfg, "h8c9d0e1f2a3")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "h8c9d0e1f2a3"

    db = Session()
    org_reverted = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_reverted.subscription_status == SubscriptionStatus.FREE
    assert org_reverted.trial_ends_at is None
    db.close()
    engine.dispose()
