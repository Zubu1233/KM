
from sqlalchemy import text

from km.logging_config import configure_logging, queue_operational_event


def test_persistent_logs_redact_secrets(tmp_path):
    logger = configure_logging(tmp_path / "redaction", max_bytes=4096)
    logger.warning(
        "event password=hidden token=secret-value "
        "postgresql+psycopg://km_app:secret@localhost/km"
    )
    logfile = tmp_path / "redaction" / "km.log"
    contents = logfile.read_text(encoding="utf-8")
    assert "hidden" not in contents
    assert "secret-value" not in contents
    assert "km_app:secret" not in contents
    assert "[REDACTED]" in contents
    assert "[REDACTED_DATABASE_URL]" in contents


def test_persistent_logs_rotate(tmp_path):
    log_dir = tmp_path / "rotation"
    logger = configure_logging(log_dir, max_bytes=120, backup_count=1)
    for index in range(20):
        logger.info("operational event %02d with a bounded diagnostic message", index)
    assert (log_dir / "km.log").exists()
    assert (log_dir / "km.log.1").exists()


def test_operational_events_are_written_only_after_commit(session, admin, tmp_path):
    configure_logging(tmp_path / "transactions")
    session.info.clear()
    session.execute(text("select 1"))
    queue_operational_event(session, "test.rolled_back")
    session.rollback()
    logfile = tmp_path / "transactions" / "km.log"
    assert not logfile.exists()

    session.execute(text("select 1"))
    queue_operational_event(session, "test.committed")
    session.commit()
    assert "test.committed" in logfile.read_text(encoding="utf-8")
    assert "test.rolled_back" not in logfile.read_text(encoding="utf-8")
