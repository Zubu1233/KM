import pytest
from sqlalchemy.exc import IntegrityError

from km.persistence.models import Job, JobEvent, JobLog, User
from km.security import create_initial_admin, create_user


@pytest.mark.parametrize("role", ["root", "guest", "worker"])
def test_user_role_check_constraint(session, admin, role):
    session.add(User(username=f"bad-{role}", password_hash="not-a-real-hash", role=role))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize("status", ["pending", "unknown", "done"])
def test_job_status_check_constraint(session, admin, status):
    session.add(Job(requested_by=admin.id, status=status))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_job_type_and_event_and_log_constraints(session, admin):
    session.add(Job(requested_by=admin.id, job_type="unknown"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    job = Job(requested_by=admin.id)
    session.add(job)
    session.flush()
    session.add(JobEvent(job_id=job.id, event_type="unknown", detail="test"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

    admin = create_initial_admin(session, "admin", "test-admin-password-123")
    operator = create_user(session, admin.id, "operator", "operator-test-password", "operator")
    job = Job(requested_by=operator.id)
    session.add(job)
    session.flush()
    session.add(JobLog(job_id=job.id, level="TRACE", message="test"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
