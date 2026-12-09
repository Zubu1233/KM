"""Rotating local operational logs with a final secret-redaction filter."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

from km.log_sanitizer import sanitize_log_message

_LOGGER_NAME = "km.operational"
_EVENT_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")


class SecretRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            safe_message = sanitize_log_message(record.getMessage())
        except (TypeError, ValueError, RuntimeError):
            safe_message = "[REDACTED_LOG_MESSAGE]"
        record.msg = safe_message
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        return True


def configure_logging(
    log_dir: Path | None = None,
    *,
    max_bytes: int = 2_000_000,
    backup_count: int = 5,
) -> logging.Logger:
    destination = (log_dir or (Path.cwd() / "logs")).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    logfile = destination / "km.log"
    logger = logging.getLogger(_LOGGER_NAME)

    for handler in list(logger.handlers):
        if getattr(handler, "_km_managed", False):
            if Path(handler.baseFilename).resolve() == logfile:
                return logger
            logger.removeHandler(handler)
            handler.close()

    handler = RotatingFileHandler(
        logfile,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
        delay=True,
    )
    handler._km_managed = True  # type: ignore[attr-defined]
    handler.addFilter(SecretRedactionFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def log_operational_event(event: str, *, warning: bool = False) -> None:
    if not _EVENT_PATTERN.fullmatch(event):
        raise ValueError("Invalid operational event name.")
    logger = logging.getLogger(_LOGGER_NAME)
    if warning:
        logger.warning(event)
    else:
        logger.info(event)


def queue_operational_event(session: Session, event_name: str) -> None:
    if not _EVENT_PATTERN.fullmatch(event_name):
        raise ValueError("Invalid operational event name.")
    session.info.setdefault("km.operational_events", []).append(event_name)


@event.listens_for(Session, "after_commit")
def _log_committed_events(session: Session) -> None:
    for event_name in session.info.pop("km.operational_events", []):
        log_operational_event(event_name)


@event.listens_for(Session, "after_rollback")
def _discard_rolled_back_events(session: Session) -> None:
    session.info.pop("km.operational_events", None)
