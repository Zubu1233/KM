"""Valid states for persistent requests."""
from enum import StrEnum


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RECONCILIATION_REQUIRED = "reconciliation_required"


class JobType(StrEnum):
    SAP_UPDATE = "sap_update"


VALID_JOB_STATUSES = frozenset(status.value for status in JobStatus)
VALID_JOB_TYPES = frozenset(job_type.value for job_type in JobType)
VALID_JOB_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR"})
VALID_JOB_EVENT_TYPES = VALID_JOB_STATUSES | {"requested"}


ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset({
        JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED,
        JobStatus.RECONCILIATION_REQUIRED,
    }),
    JobStatus.SUCCEEDED: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
    JobStatus.RECONCILIATION_REQUIRED: frozenset(),
}
