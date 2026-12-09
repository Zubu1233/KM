"""Run non-destructive authorization and persistence checks against local KM."""

from __future__ import annotations

from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from streamlit.testing.v1 import AppTest

from km.authorization import AuthorizationError
from km.config import Settings
from km.logging_config import configure_logging
from km.persistence.database import make_engine, make_session_factory
from km.persistence.models import CanonicalRole, Job, JobLog, User
from km.security import authenticate, create_user
from km.services.job_service import (
    append_job_log,
    create_update_request,
    list_jobs_for_actor,
)
from km.services.role_service import add_canonical_role
from km.services.user_service import list_users, set_user_active


def _expect_constraint(engine, statement: str, parameters: dict[str, object]) -> None:
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(statement), parameters)
        except IntegrityError:
            transaction.rollback()
            return
        transaction.rollback()
    raise RuntimeError("An invalid database value passed a CHECK constraint.")


def _verify_ui_permissions(user_ids: dict[str, UUID]) -> None:
    app_file = str(Path(__file__).resolve().parent.parent / "app.py")
    for role, user_id in user_ids.items():
        app = AppTest.from_file(app_file)
        app.session_state["km_user_id"] = str(user_id)
        app.run()
        if app.exception:
            raise RuntimeError(f"Streamlit UI failed to render for {role}.")
        pages = set(app.radio[0].options)
        is_admin = role == "admin"
        if (("Cargos" in pages) != is_admin) or (("Usuários" in pages) != is_admin):
            raise RuntimeError(f"Admin page visibility is wrong for {role}.")
        app.radio[0].set_value("Atualizações").run()
        can_create = any(
            button.label == "Registrar solicitação de atualização SAP"
            for button in app.button
        )
        if can_create != (role in {"admin", "operator"}):
            raise RuntimeError(f"Request creation visibility is wrong for {role}.")
        expected_rows = 1 if role == "reader" else 2
        if len(app.expander) < expected_rows:
            raise RuntimeError(f"Request row visibility is wrong for {role}.")
        if role == "admin":
            next(button for button in app.button if button.label == "Sair").click().run()
            if "km_user_id" in app.session_state or app.radio or len(app.text_input) != 2:
                raise RuntimeError("Streamlit logout did not clear the session.")
        print(f"ui_permissions_{role}=ok")


def main() -> int:
    configure_logging()
    engine = make_engine(Settings().require_database_url())
    factory = make_session_factory(engine)
    suffix = uuid4().hex
    temporary_users: dict[str, tuple[str, str, UUID]] = {}
    temporary_jobs: set[UUID] = set()
    temporary_role_id = None

    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("select current_user, current_database()")
            ).one()
            head = connection.execute(text("select version_num from alembic_version")).scalar_one()
            admin_id = connection.execute(
                text("select id from users where username='admin' and role='admin' and is_active")
            ).scalar_one_or_none()
        if identity != ("km_app", "km") or head != "0002_integrity_checks" or admin_id is None:
            raise RuntimeError("Local KM PostgreSQL preconditions were not met.")

        checks = {
            table: {item["name"] for item in inspect(engine).get_check_constraints(table)}
            for table in ("users", "jobs", "job_events", "job_logs")
        }
        expected = {
            "users": {"ck_users_role_valid"},
            "jobs": {"ck_jobs_type_valid", "ck_jobs_status_valid"},
            "job_events": {"ck_job_events_type_valid"},
            "job_logs": {"ck_job_logs_level_valid"},
        }
        if any(not constraints.issubset(checks[table]) for table, constraints in expected.items()):
            raise RuntimeError("The live KM database is missing a required check constraint.")

        _expect_constraint(
            engine,
            "insert into users (id, username, password_hash, role, is_active, created_at) "
            "values (:id, :username, 'test', 'root', true, now())",
            {"id": str(uuid4()), "username": f"__invalid_{uuid4().hex}"},
        )
        _expect_constraint(
            engine,
            "insert into jobs (id, requested_by, job_type, status, request_payload, requested_at) "
            "values (:id, :requested_by, 'sap_update', 'unknown', '{}'::json, now())",
            {"id": str(uuid4()), "requested_by": str(admin_id)},
        )

        with factory.begin() as session:
            for role in ("operator", "reader"):
                username = f"__km_stage6_{role}_{suffix}"
                password = token_urlsafe(32)
                user = create_user(session, admin_id, username, password, role)
                temporary_users[role] = (username, password, user.id)
        for role, (username, password, _) in temporary_users.items():
            with factory() as session:
                if authenticate(session, username, password) is None:
                    raise RuntimeError(f"Valid {role} authentication failed.")
                if authenticate(session, username, password + "-wrong") is not None:
                    raise RuntimeError(f"Invalid {role} authentication was accepted.")

        operator_id = temporary_users["operator"][2]
        reader_id = temporary_users["reader"][2]
        with factory.begin() as session:
            operator_job = create_update_request(session, operator_id)
            temporary_jobs.add(operator_job.id)
            reader_job = Job(requested_by=reader_id, status="queued")
            session.add(reader_job)
            session.flush()
            temporary_jobs.add(reader_job.id)
            redacted_log = append_job_log(
                session,
                operator_id,
                operator_job.id,
                "WARNING",
                "password=stage6-test-sentinel",
            )
            session.flush()
            log_id = redacted_log.id
        _verify_ui_permissions(
            {
                "admin": admin_id,
                "operator": operator_id,
                "reader": reader_id,
            }
        )
        with factory.begin() as session:
            saved_log = session.get(JobLog, log_id)
            if saved_log is None or "stage6-test-sentinel" in saved_log.message:
                raise RuntimeError("Sensitive log data was not redacted.")
            reader_jobs = list_jobs_for_actor(session, reader_id)
            operator_jobs = list_jobs_for_actor(session, operator_id)
            if {job.id for job in reader_jobs} != {reader_job.id}:
                raise RuntimeError("Reader job visibility is not restricted to its own rows.")
            if not {operator_job.id, reader_job.id}.issubset({job.id for job in operator_jobs}):
                raise RuntimeError("Operator job visibility is unexpectedly restricted.")
            if session.scalar(select(User.id).where(User.id == admin_id)) is None:
                raise RuntimeError("Admin record disappeared during integration checks.")
        with factory() as session:
            try:
                list_users(session, operator_id)
            except AuthorizationError:
                pass
            else:
                raise RuntimeError("Operator was allowed to list users.")
            try:
                add_canonical_role(session, reader_id, f"Denied {suffix}")
            except AuthorizationError:
                pass
            else:
                raise RuntimeError("Reader was allowed to create a canonical role.")
            try:
                create_update_request(session, reader_id)
            except AuthorizationError:
                pass
            else:
                raise RuntimeError("Reader was allowed to create an update request.")
            if admin_id not in {user.id for user in list_users(session, admin_id)}:
                raise RuntimeError("Admin service listing did not return the administrator.")
            role = add_canonical_role(session, admin_id, f"__km_stage6_role_{suffix}")
            temporary_role_id = role.id
        with factory.begin() as session:
            set_user_active(session, admin_id, operator_id, False)
        with factory() as session:
            username, password, _ = temporary_users["operator"]
            if authenticate(session, username, password) is not None:
                raise RuntimeError("Deactivated operator remained authenticated.")
        print("postgres=km_app/km; migration=0002_integrity_checks")
        print("authorization=admin/operator/reader service checks passed")
        print("authentication=persisted temporary users accepted/rejected as expected")
        print("persistence=temporary jobs/logs stored and reader scope enforced")
        print("integrity=invalid role/status rejected; log redaction verified")
        return 0
    finally:
        if temporary_jobs:
            with factory.begin() as session:
                for job_id in temporary_jobs:
                    job = session.get(Job, job_id)
                    if job is not None:
                        session.delete(job)
        if temporary_role_id is not None:
            with factory.begin() as session:
                role = session.get(CanonicalRole, temporary_role_id)
                if role is not None:
                    session.delete(role)
        for _, _, user_id in temporary_users.values():
            with factory.begin() as session:
                user = session.get(User, user_id)
                if user is not None:
                    session.delete(user)
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
