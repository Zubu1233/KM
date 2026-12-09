"""Persistent requests; this version does not execute SAP."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from km.authorization import require_active_user
from km.domain.jobs import ALLOWED_TRANSITIONS, VALID_JOB_LOG_LEVELS, JobStatus, JobType
from km.log_sanitizer import sanitize_log_message
from km.logging_config import queue_operational_event
from km.persistence.models import Job, JobEvent, JobLog, LoadEvidence


def append_job_log(
    session: Session,
    actor_id: uuid.UUID,
    job_id: uuid.UUID,
    level: str,
    message: str,
) -> JobLog:
    require_active_user(session, actor_id, {"admin", "operator"})
    normalized_level = level.upper()
    if normalized_level not in VALID_JOB_LOG_LEVELS:
        raise ValueError("Invalid job log level.")
    log = JobLog(
        job_id=job_id,
        level=normalized_level,
        message=sanitize_log_message(message),
    )
    session.add(log)
    return log


def create_update_request(session: Session, actor_id: uuid.UUID) -> Job:
    actor = require_active_user(session, actor_id, {"admin", "operator"})
    job = Job(
        requested_by=actor.id,
        job_type=JobType.SAP_UPDATE.value,
        status=JobStatus.QUEUED.value,
    )
    session.add(job)
    session.flush()
    session.add(JobEvent(
        job_id=job.id,
        actor_id=actor.id,
        event_type="requested",
        detail="Request recorded; SAP worker is not available.",
    ))
    append_job_log(session, actor.id, job.id, "INFO", "Request recorded in queue.")
    queue_operational_event(session, "job.requested")
    return job


def claim_next_job(session: Session, actor_id: uuid.UUID, worker_id: str) -> Job | None:
    """Claim a job; the partial index prevents concurrent workers of the same type."""
    actor = require_active_user(session, actor_id, {"admin", "operator"})
    job = session.scalar(
        select(Job)
        .where(Job.status == JobStatus.QUEUED.value)
        .order_by(Job.requested_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    current = JobStatus(job.status)
    if JobStatus.RUNNING not in ALLOWED_TRANSITIONS[current]:
        return None
    job.status = JobStatus.RUNNING.value
    job.started_at = datetime.now(UTC)
    job.worker_id = worker_id[:128]
    session.add(JobEvent(
        job_id=job.id,
        actor_id=actor.id,
        event_type=JobStatus.RUNNING.value,
        detail="Job reivindicado pelo worker.",
    ))
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return None
    return job


def transition_job(
    session: Session,
    job: Job,
    new_status: JobStatus,
    actor_id: uuid.UUID,
    detail: str,
) -> None:
    require_active_user(session, actor_id, {"admin", "operator"})
    current = JobStatus(job.status)
    if new_status not in ALLOWED_TRANSITIONS[current]:
        raise ValueError(f"Transicao invalida: {current.value} -> {new_status.value}.")
    if new_status is JobStatus.SUCCEEDED:
        evidence = session.scalar(select(LoadEvidence.id).where(
            LoadEvidence.job_id == job.id,
            LoadEvidence.verified.is_(True),
        ).limit(1))
        if evidence is None:
            raise ValueError("Sucesso exige evidencia de carga verificada.")
    now = datetime.now(UTC)
    job.status = new_status.value
    if new_status is JobStatus.RUNNING:
        job.started_at = now
    if new_status in {
        JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED,
        JobStatus.RECONCILIATION_REQUIRED,
    }:
        job.finished_at = now
    job.safe_message = sanitize_log_message(detail)[:500]
    session.add(JobEvent(
        job_id=job.id,
        actor_id=actor_id,
        event_type=new_status.value,
        detail=sanitize_log_message(detail)[:500],
    ))
    append_job_log(session, actor_id, job.id, "INFO", f"{new_status.value}: {detail}")
    queue_operational_event(session, "job.status_changed")


def list_jobs_for_actor(
    session: Session,
    actor_id: uuid.UUID,
    limit: int = 100,
) -> list[Job]:
    actor = require_active_user(session, actor_id)
    query = select(Job).order_by(Job.requested_at.desc()).limit(limit)
    if actor.role == "reader":
        query = query.where(Job.requested_by == actor.id)
    return list(session.scalars(query))
