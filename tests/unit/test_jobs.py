import pytest

from km.domain.jobs import JobStatus
from km.persistence.models import Job, LoadEvidence
from km.security import create_user
from km.services.job_service import (
    append_job_log,
    claim_next_job,
    create_update_request,
    sanitize_log_message,
    transition_job,
)


def test_update_request_is_persisted_with_event(session, admin):
    user = create_user(session, admin.id, "operator", "a-long-test-password", "operator")
    job = create_update_request(session, user.id)
    session.flush()
    assert job.status == JobStatus.QUEUED.value
    assert job.job_type == "sap_update"


def test_success_requires_verified_load_evidence(session, admin):
    user = create_user(session, admin.id, "operator", "a-long-test-password", "operator")
    job = Job(requested_by=user.id, status=JobStatus.RUNNING.value)
    session.add(job)
    session.flush()
    with pytest.raises(ValueError, match="carga verificada"):
        transition_job(session, job, JobStatus.SUCCEEDED, user.id, "ok")

    session.add(LoadEvidence(
        job_id=job.id,
        evidence_type="test",
        reference="test-record",
        verified=True,
    ))
    session.flush()
    transition_job(session, job, JobStatus.SUCCEEDED, user.id, "evidencia validada")
    assert job.status == JobStatus.SUCCEEDED.value


def test_only_one_job_of_a_type_can_be_running(session, admin):
    user = create_user(session, admin.id, "operator", "a-long-test-password", "operator")
    first = create_update_request(session, user.id)
    second = create_update_request(session, user.id)
    session.commit()

    claimed = claim_next_job(session, user.id, "worker-one")
    assert claimed is not None
    assert claimed.id == first.id
    session.commit()

    assert claim_next_job(session, user.id, "worker-two") is None
    session.expire_all()
    assert session.get(Job, first.id).status == JobStatus.RUNNING.value
    assert session.get(Job, second.id).status == JobStatus.QUEUED.value


def test_job_logs_redact_sensitive_values(session, admin):
    user = create_user(session, admin.id, "operator", "a-long-test-password", "operator")
    job = create_update_request(session, user.id)
    log = append_job_log(
        session,
        user.id,
        job.id,
        "warning",
        "password=sample-value authorization: Bearer sample-token",
    )
    assert "sample-value" not in log.message
    assert "sample-token" not in log.message
    assert "[REDACTED]" in log.message
    assert "sample-value" not in sanitize_log_message("password=sample-value")
