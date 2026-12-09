"""Add database checks for application roles and job enums."""

from alembic import op
from sqlalchemy import inspect

revision = "0002_integrity_checks"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _create_check_if_missing(name: str, table: str, expression: str) -> None:
    inspector = inspect(op.get_bind())
    existing = {item["name"] for item in inspector.get_check_constraints(table)}
    if name not in existing:
        op.create_check_constraint(name, table, expression)


def upgrade() -> None:
    _create_check_if_missing(
        "ck_users_role_valid",
        "users",
        "role IN ('admin', 'operator', 'reader')",
    )
    _create_check_if_missing(
        "ck_jobs_type_valid",
        "jobs",
        "job_type IN ('sap_update')",
    )
    _create_check_if_missing(
        "ck_jobs_status_valid",
        "jobs",
        "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', "
        "'reconciliation_required')",
    )
    _create_check_if_missing(
        "ck_job_events_type_valid",
        "job_events",
        "event_type IN ('requested', 'queued', 'running', 'succeeded', 'failed', "
        "'cancelled', 'reconciliation_required')",
    )
    _create_check_if_missing(
        "ck_job_logs_level_valid",
        "job_logs",
        "level IN ('DEBUG', 'INFO', 'WARNING', 'ERROR')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_job_logs_level_valid", "job_logs", type_="check")
    op.drop_constraint("ck_job_events_type_valid", "job_events", type_="check")
    op.drop_constraint("ck_jobs_status_valid", "jobs", type_="check")
    op.drop_constraint("ck_jobs_type_valid", "jobs", type_="check")
    op.drop_constraint("ck_users_role_valid", "users", type_="check")
