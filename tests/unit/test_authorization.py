import pytest

from km.authorization import AuthorizationError
from km.domain.jobs import JobStatus
from km.persistence.models import Job, User
from km.security import create_user
from km.services.job_service import (
    claim_next_job,
    create_update_request,
    list_jobs_for_actor,
)
from km.services.role_service import (
    add_canonical_role,
    add_role_alias,
    list_roles,
)
from km.services.user_service import list_users, set_user_active


def test_reader_cannot_write_or_manage_access(session, admin):
    operator = create_user(session, admin.id, "operator", "operator-test-password", "operator")
    reader = create_user(session, admin.id, "reader", "reader-test-password", "reader")

    with pytest.raises(AuthorizationError):
        create_update_request(session, reader.id)
    with pytest.raises(AuthorizationError):
        add_canonical_role(session, reader.id, "Restricted")
    with pytest.raises(AuthorizationError):
        list_users(session, reader.id)
    with pytest.raises(AuthorizationError):
        set_user_active(session, reader.id, operator.id, False)
    with pytest.raises(AuthorizationError):
        claim_next_job(session, reader.id, "test-worker")


def test_operator_cannot_manage_users_or_roles(session, admin):
    operator = create_user(session, admin.id, "operator", "operator-test-password", "operator")
    with pytest.raises(AuthorizationError):
        add_canonical_role(session, operator.id, "Restricted")
    with pytest.raises(AuthorizationError):
        list_users(session, operator.id)
    with pytest.raises(AuthorizationError):
        create_user(session, operator.id, "another", "another-test-password", "reader")


def test_admin_can_manage_users_and_roles(session, admin):
    reader = create_user(session, admin.id, "reader", "reader-test-password", "reader")
    role = add_canonical_role(session, admin.id, "Operador")
    alias = add_role_alias(session, admin.id, "Tec. Campo", role.id)

    assert reader in list_users(session, admin.id)
    assert role in list_roles(session, admin.id)
    assert alias.canonical_role_id == role.id
    set_user_active(session, admin.id, reader.id, False)
    assert session.get(User, reader.id).is_active is False


def test_reader_sees_only_own_jobs(session, admin):
    operator = create_user(session, admin.id, "operator", "operator-test-password", "operator")
    reader = create_user(session, admin.id, "reader", "reader-test-password", "reader")
    admin_job = create_update_request(session, admin.id)
    operator_job = create_update_request(session, operator.id)
    reader_job = Job(requested_by=reader.id, status=JobStatus.QUEUED.value)
    session.add(reader_job)
    session.flush()

    assert {job.id for job in list_jobs_for_actor(session, reader.id)} == {reader_job.id}
    assert {job.id for job in list_jobs_for_actor(session, operator.id)} == {
        admin_job.id,
        operator_job.id,
        reader_job.id,
    }


def test_inactive_admin_cannot_use_services(session, admin):
    admin.is_active = False
    with pytest.raises(AuthorizationError):
        add_canonical_role(session, admin.id, "Denied")
    with pytest.raises(AuthorizationError):
        list_jobs_for_actor(session, admin.id)
