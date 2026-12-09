from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

SCRIPT_DIRECTORY = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPT_DIRECTORY))

import continuous_backup
import postgres_tools

from km.backup_policy import (
    backup_manifest_path,
    list_valid_backups,
    prune_expired_backups,
    retention_candidates,
)


def _write_valid_backup(directory: Path, name: str, completed: datetime) -> Path:
    path = directory / name
    content = f"fixture:{name}".encode()
    path.write_bytes(content)
    record = {
        "complete": True,
        "completed_at_utc": completed.isoformat(),
        "duration_seconds": 1.25,
        "file": path.name,
        "format": "postgres-custom-aes256-gcm",
        "pg_dump_version": "pg_dump (PostgreSQL) 18.7",
        "result": "success",
        "sha256": hashlib.sha256(content).hexdigest(),
        "size_bytes": len(content),
    }
    backup_manifest_path(path).write_text(json.dumps(record), encoding="utf-8")
    return path


def test_retention_deletes_only_verified_expired_backups_and_keeps_newest(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 12, 9, tzinfo=UTC)
    expired = _write_valid_backup(tmp_path, "km-old.dump.gcm", now - timedelta(days=100))
    recent = _write_valid_backup(tmp_path, "km-recent.dump.gcm", now - timedelta(days=2))
    incomplete = tmp_path / "km-incomplete.dump.gcm"
    incomplete.write_bytes(b"partial")
    corrupt = _write_valid_backup(tmp_path, "km-corrupt.dump.gcm", now - timedelta(days=120))
    corrupt.write_bytes(b"changed after manifest")

    assert retention_candidates(tmp_path, 90, now) == [expired]
    assert [path for path, _ in list_valid_backups(tmp_path)] == [expired, recent]
    deleted = prune_expired_backups(
        tmp_path, 90, verified_new_backup=recent, now=now
    )

    assert deleted == [expired]
    assert not expired.exists()
    assert not backup_manifest_path(expired).exists()
    assert recent.exists() and backup_manifest_path(recent).exists()
    assert incomplete.exists()
    assert corrupt.exists() and backup_manifest_path(corrupt).exists()


def test_retention_requires_a_recent_verified_backup(tmp_path: Path) -> None:
    now = datetime(2026, 12, 9, tzinfo=UTC)
    old = _write_valid_backup(tmp_path, "km-old.dump.gcm", now - timedelta(days=120))
    with pytest.raises(RuntimeError):
        prune_expired_backups(tmp_path, 90, verified_new_backup=old, now=now)
    assert old.exists() and backup_manifest_path(old).exists()


def test_failed_pg_dump_removes_only_its_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    @contextmanager
    def fake_pgpass(*_args, **_kwargs):
        yield {}

    def fail_after_partial_write(args: list[str], _env: dict[str, str]) -> None:
        output = Path(next(arg.split("=", 1)[1] for arg in args if arg.startswith("--file=")))
        output.write_bytes(b"partial dump")
        raise RuntimeError("simulated pg_dump failure")

    monkeypatch.setattr(
        postgres_tools,
        "source_database_url",
        lambda: make_url("postgresql+psycopg://km_app:unused@localhost/km"),
    )
    monkeypatch.setattr(postgres_tools, "postgres_client_version", lambda _name: (18, "18.7"))
    monkeypatch.setattr(postgres_tools, "pgpass_environment", fake_pgpass)
    monkeypatch.setattr(postgres_tools, "run_client", fail_after_partial_write)
    partial_path = tmp_path / "failed.dump"

    with pytest.raises(RuntimeError, match="simulated"):
        postgres_tools.backup_database(partial_path)
    assert not partial_path.exists()


def test_backup_refuses_to_overwrite_an_existing_file(tmp_path: Path) -> None:
    existing = tmp_path / "keep.dump"
    existing.write_bytes(b"previous backup")
    with pytest.raises(RuntimeError, match="already exists"):
        postgres_tools.backup_database(existing)
    assert existing.read_bytes() == b"previous backup"


def test_operational_backup_destination_rejects_project_and_temp_paths() -> None:
    project = SCRIPT_DIRECTORY.parent
    temporary = Path(tempfile.gettempdir()) / "KM-test-backups"
    with pytest.raises(RuntimeError, match="repository or temporary"):
        continuous_backup._reject_temporary_or_project_directory(project / "backups")
    with pytest.raises(RuntimeError, match="repository or temporary"):
        continuous_backup._reject_temporary_or_project_directory(temporary)


def test_backup_run_history_records_metadata_without_secret_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(continuous_backup, "restrict_windows_acl", lambda _path: None)
    continuous_backup._append_run_record(
        tmp_path,
        {
            "completed_at_utc": "2026-12-09T00:00:00+00:00",
            "duration_seconds": 2.5,
            "result": "success",
            "size_bytes": 1024,
            "sha256": "a" * 64,
        },
    )
    history = tmp_path / "backup-history.jsonl"
    record = json.loads(history.read_text(encoding="utf-8"))
    assert record["result"] == "success"
    assert record["duration_seconds"] == 2.5
    assert record["size_bytes"] == 1024
    assert "password" not in record
