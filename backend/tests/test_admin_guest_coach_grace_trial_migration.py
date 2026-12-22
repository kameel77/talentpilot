"""Tests for alembic/versions/b8c9d0e1f2a3_grant_admin_orgs_with_guest_coach_grace_trial.py (KAM-532)."""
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
    / "b8c9d0e1f2a3_grant_admin_orgs_with_guest_coach_grace_trial.py"
)


def _load_migration_module():
    spec = importlib.util.spec_from_file_location("grant_admin_guest_coach_grace_trial_migration", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


migration = _load_migration_module()


@pytest.fixture
def scratch_db(tmp_path):
    """Throwaway SQLite DB with the current ORM schema."""
    db_path = tmp_path / "scratch_admin_guest_coach_grace_trial.db"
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


def test_admin_org_with_active_guest_coach_gets_30_day_grace_and_others_untouched(scratch_db):
    engine, Session = scratch_db
    db = Session()

    coach_ws = Organization(
        name="Coach WS",
        is_workspace=True,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    company_with_guest_coach = Organization(
        name="Company With Admin And Active Guest Coach",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
        trial_ends_at=None,
        billing_customer_id=None,
    )
    company_without_coach = Organization(
        name="Company With Admin And No Coach",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    company_with_inactive_coach = Organization(
        name="Company With Admin And Inactive Coach",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    coach_client_no_admin = Organization(
        name="Coach Client Without Admin",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    superadmin_only_org = Organization(
        name="Superadmin Only Org",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    manager_only_org = Organization(
        name="Manager Only Org",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    admin_workspace = Organization(
        name="Personal Admin Workspace",
        is_workspace=True,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    paid_customer_org = Organization(
        name="Admin Org With Billing Customer",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
        billing_customer_id="cus_existing_admin",
    )
    db.add_all([
        coach_ws,
        company_with_guest_coach,
        company_without_coach,
        company_with_inactive_coach,
        coach_client_no_admin,
        superadmin_only_org,
        manager_only_org,
        admin_workspace,
        paid_customer_org,
    ])
    db.flush()

    coach = User(
        email="coach-m@example.com",
        hashed_password="x",
        full_name="Coach",
        role=UserRole.COACH,
        is_active=True,
        organization_id=coach_ws.id,
    )
    inactive_coach = User(
        email="inactive-coach-m@example.com",
        hashed_password="x",
        full_name="Inactive Coach",
        role=UserRole.COACH,
        is_active=False,
        organization_id=coach_ws.id,
    )
    company_admin = User(
        email="co-admin@example.com",
        hashed_password="x",
        full_name="Company Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=company_with_guest_coach.id,
    )
    no_coach_admin = User(
        email="no-coach-admin@example.com",
        hashed_password="x",
        full_name="No Coach Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=company_without_coach.id,
    )
    inactive_co_admin = User(
        email="inactive-co-admin@example.com",
        hashed_password="x",
        full_name="Inactive Co Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=company_with_inactive_coach.id,
    )
    superadmin_user = User(
        email="sa-only@example.com",
        hashed_password="x",
        full_name="SA",
        role=UserRole.ADMIN,
        is_superadmin=True,
        organization_id=superadmin_only_org.id,
    )
    manager_user = User(
        email="mgr-only@example.com",
        hashed_password="x",
        full_name="Mgr",
        role=UserRole.MANAGER,
        is_superadmin=False,
        organization_id=manager_only_org.id,
    )
    ws_admin = User(
        email="ws-admin@example.com",
        hashed_password="x",
        full_name="WS Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=admin_workspace.id,
    )
    paid_admin = User(
        email="paid-admin@example.com",
        hashed_password="x",
        full_name="Paid Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=paid_customer_org.id,
    )
    db.add_all([
        coach,
        inactive_coach,
        company_admin,
        no_coach_admin,
        inactive_co_admin,
        superadmin_user,
        manager_user,
        ws_admin,
        paid_admin,
    ])
    db.flush()

    db.add_all([
        OrganizationAccess(user_id=coach.id, organization_id=company_with_guest_coach.id),
        OrganizationAccess(user_id=inactive_coach.id, organization_id=company_with_inactive_coach.id),
        OrganizationAccess(user_id=coach.id, organization_id=coach_client_no_admin.id),
        OrganizationAccess(user_id=coach.id, organization_id=superadmin_only_org.id),
        OrganizationAccess(user_id=coach.id, organization_id=manager_only_org.id),
        OrganizationAccess(user_id=coach.id, organization_id=admin_workspace.id),
        OrganizationAccess(user_id=coach.id, organization_id=paid_customer_org.id),
    ])
    db.commit()

    ids = {
        "company_with_guest_coach": company_with_guest_coach.id,
        "company_without_coach": company_without_coach.id,
        "company_with_inactive_coach": company_with_inactive_coach.id,
        "coach_client_no_admin": coach_client_no_admin.id,
        "superadmin_only_org": superadmin_only_org.id,
        "manager_only_org": manager_only_org.id,
        "admin_workspace": admin_workspace.id,
        "paid_customer_org": paid_customer_org.id,
    }
    db.close()

    _run_upgrade(engine)

    db = Session()
    migrated = db.query(Organization).filter(Organization.id == ids["company_with_guest_coach"]).first()
    assert migrated.subscription_status == SubscriptionStatus.TRIALING
    assert migrated.trial_ends_at is not None
    expected = datetime.now(timezone.utc) + timedelta(days=30)
    assert abs((_utc(migrated.trial_ends_at) - expected).total_seconds()) < 60

    for untouched_key in (
        "company_without_coach",
        "company_with_inactive_coach",
        "coach_client_no_admin",
        "superadmin_only_org",
        "manager_only_org",
        "admin_workspace",
        "paid_customer_org",
    ):
        org_row = db.query(Organization).filter(Organization.id == ids[untouched_key]).first()
        assert org_row.subscription_status == SubscriptionStatus.FREE, untouched_key
        assert org_row.trial_ends_at is None, untouched_key
    db.close()


def test_running_upgrade_twice_is_idempotent(scratch_db):
    engine, Session = scratch_db
    db = Session()
    coach_ws = Organization(name="Coach WS Idemp", is_workspace=True)
    org = Organization(
        name="Admin Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    db.add_all([coach_ws, org])
    db.flush()
    coach = User(
        email="idemp-coach@example.com",
        hashed_password="x",
        full_name="Coach",
        role=UserRole.COACH,
        is_active=True,
        organization_id=coach_ws.id,
    )
    admin = User(
        email="idemp-admin@example.com",
        hashed_password="x",
        full_name="Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=org.id,
    )
    db.add_all([coach, admin])
    db.flush()
    db.add(OrganizationAccess(user_id=coach.id, organization_id=org.id))
    db.commit()
    org_id = org.id
    db.close()

    _run_upgrade(engine)
    db = Session()
    first_trial_end = db.query(Organization).filter(Organization.id == org_id).first().trial_ends_at
    assert first_trial_end is not None
    db.close()

    _run_upgrade(engine)
    db = Session()
    org_after = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_after.trial_ends_at == first_trial_end
    assert org_after.subscription_status == SubscriptionStatus.TRIALING
    db.close()


def test_downgrade_reverts_only_admin_with_guest_coach_and_preserves_other_trials(scratch_db):
    engine, Session = scratch_db
    db = Session()

    coach_ws = Organization(name="Coach WS Down", is_workspace=True)
    admin_company_with_coach = Organization(
        name="Admin Migrated Company",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    admin_company_no_coach_trial = Organization(
        name="Admin Company From Registration Or A7B8",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.TRIALING,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    coach_client_trial = Organization(
        name="Coach Client With Manual Trial",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.TRIALING,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=14),
    )
    paid_customer = Organization(
        name="Paid Admin Customer",
        is_workspace=False,
        plan=PlanTier.PRO,
        subscription_status=SubscriptionStatus.TRIALING,
        trial_ends_at=datetime.now(timezone.utc) + timedelta(days=14),
        billing_customer_id="cus_stripe_admin_1",
    )
    db.add_all([
        coach_ws,
        admin_company_with_coach,
        admin_company_no_coach_trial,
        coach_client_trial,
        paid_customer,
    ])
    db.flush()

    coach = User(
        email="coach-down@example.com",
        hashed_password="x",
        full_name="Coach",
        role=UserRole.COACH,
        is_active=True,
        organization_id=coach_ws.id,
    )
    db.add_all([
        coach,
        User(
            email="adm-down@example.com",
            hashed_password="x",
            full_name="Admin",
            role=UserRole.ADMIN,
            is_superadmin=False,
            organization_id=admin_company_with_coach.id,
        ),
        User(
            email="adm-nocoach-down@example.com",
            hashed_password="x",
            full_name="Admin No Coach",
            role=UserRole.ADMIN,
            is_superadmin=False,
            organization_id=admin_company_no_coach_trial.id,
        ),
        User(
            email="paid-down@example.com",
            hashed_password="x",
            full_name="Paid Admin",
            role=UserRole.ADMIN,
            is_superadmin=False,
            organization_id=paid_customer.id,
        ),
    ])
    db.flush()
    db.add_all([
        OrganizationAccess(user_id=coach.id, organization_id=admin_company_with_coach.id),
        OrganizationAccess(user_id=coach.id, organization_id=coach_client_trial.id),
        OrganizationAccess(user_id=coach.id, organization_id=paid_customer.id),
    ])
    db.commit()
    ids = {
        "admin_company_with_coach": admin_company_with_coach.id,
        "admin_company_no_coach_trial": admin_company_no_coach_trial.id,
        "coach_client_trial": coach_client_trial.id,
        "paid_customer": paid_customer.id,
    }
    db.close()

    _run_upgrade(engine)
    _run_downgrade(engine)

    db = Session()
    reverted = db.query(Organization).filter(Organization.id == ids["admin_company_with_coach"]).first()
    assert reverted.subscription_status == SubscriptionStatus.FREE
    assert reverted.trial_ends_at is None

    no_coach_preserved = db.query(Organization).filter(Organization.id == ids["admin_company_no_coach_trial"]).first()
    assert no_coach_preserved.subscription_status == SubscriptionStatus.TRIALING
    assert no_coach_preserved.trial_ends_at is not None

    coach_client = db.query(Organization).filter(Organization.id == ids["coach_client_trial"]).first()
    assert coach_client.subscription_status == SubscriptionStatus.TRIALING
    assert coach_client.trial_ends_at is not None

    customer = db.query(Organization).filter(Organization.id == ids["paid_customer"]).first()
    assert customer.subscription_status == SubscriptionStatus.TRIALING
    assert customer.trial_ends_at is not None
    db.close()


def test_alembic_upgrade_head_from_a7b8c9d0e1f2_on_sqlite(tmp_path, monkeypatch):
    """Run real `alembic upgrade head` / `downgrade` from `a7b8c9d0e1f2` on SQLite."""
    db_file = tmp_path / "alembic_admin_guest_coach_grace.sqlite"
    db_url = f"sqlite:///{db_file}"
    engine = sa.create_engine(db_url)
    Base.metadata.create_all(bind=engine)

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(sa.text("INSERT INTO alembic_version (version_num) VALUES ('a7b8c9d0e1f2')"))

    Session = sessionmaker(bind=engine)
    db = Session()
    coach_ws = Organization(name="Alembic Coach WS", is_workspace=True)
    org = Organization(
        name="Alembic Admin Guest Coach Co",
        is_workspace=False,
        plan=PlanTier.FREE,
        subscription_status=SubscriptionStatus.FREE,
    )
    db.add_all([coach_ws, org])
    db.flush()
    coach = User(
        email="alembic-coach@example.com",
        hashed_password="x",
        full_name="Coach",
        role=UserRole.COACH,
        is_active=True,
        organization_id=coach_ws.id,
    )
    admin = User(
        email="alembic-co-admin@example.com",
        hashed_password="x",
        full_name="Co Admin",
        role=UserRole.ADMIN,
        is_superadmin=False,
        organization_id=org.id,
    )
    db.add_all([coach, admin])
    db.flush()
    db.add(OrganizationAccess(user_id=coach.id, organization_id=org.id))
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

    command.upgrade(cfg, "b8c9d0e1f2a3")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "b8c9d0e1f2a3"

    db = Session()
    org_after = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_after.subscription_status == SubscriptionStatus.TRIALING
    assert org_after.trial_ends_at is not None
    db.close()

    command.downgrade(cfg, "a7b8c9d0e1f2")
    with engine.connect() as conn:
        ver = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
        assert ver == "a7b8c9d0e1f2"

    db = Session()
    org_reverted = db.query(Organization).filter(Organization.id == org_id).first()
    assert org_reverted.subscription_status == SubscriptionStatus.FREE
    assert org_reverted.trial_ends_at is None
    db.close()
    engine.dispose()
