"""Validation and retention rules for completed encrypted backups."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def backup_manifest_path(backup: Path) -> Path:
    return backup.with_name(f"{backup.name}.json")


def read_backup_metadata(backup: Path) -> dict[str, Any] | None:
    manifest_path = backup_manifest_path(backup)
    if not backup.is_file() or not manifest_path.is_file():
        return None
    try:
        record = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            record.get("result") != "success"
            or record.get("complete") is not True
            or record.get("file") != backup.name
            or record.get("format") != "postgres-custom-aes256-gcm"
            or record.get("size_bytes") != backup.stat().st_size
        ):
            return None
        created = datetime.fromisoformat(record["completed_at_utc"])
        if created.tzinfo is None:
            return None
        return record
    except (OSError, ValueError, KeyError, TypeError):
        return None


def read_valid_backup(backup: Path) -> dict[str, Any] | None:
    record = read_backup_metadata(backup)
    if record is None:
        return None
    try:
        with backup.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != record.get("sha256"):
            return None
        return record
    except OSError:
        return None


def list_valid_backups(directory: Path) -> list[tuple[Path, dict[str, Any]]]:
    valid = []
    for backup in directory.glob("km-*.dump.gcm"):
        record = read_valid_backup(backup)
        if record is not None:
            valid.append((backup, record))
    return sorted(valid, key=lambda item: item[1]["completed_at_utc"])


def retention_candidates(
    directory: Path, days: int, now: datetime | None = None
) -> list[Path]:
    if days < 1:
        raise ValueError("Retention days must be positive.")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    expired = []
    for backup in directory.glob("km-*.dump.gcm"):
        record = read_backup_metadata(backup)
        if record is None:
            continue
        created = datetime.fromisoformat(record["completed_at_utc"])
        if created.astimezone(UTC) < cutoff and read_valid_backup(backup) is not None:
            expired.append(backup)
    return sorted(expired)


def prune_expired_backups(
    directory: Path,
    days: int,
    *,
    verified_new_backup: Path,
    now: datetime | None = None,
) -> list[Path]:
    root = directory.resolve()
    newest = verified_new_backup.resolve()
    new_record = read_valid_backup(newest)
    if newest.parent != root or new_record is None:
        raise RuntimeError("Retention requires a newly completed and verified backup in the target directory.")

    expired = retention_candidates(root, days, now)
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    if datetime.fromisoformat(new_record["completed_at_utc"]).astimezone(UTC) < cutoff:
        raise RuntimeError("The verified backup supplied to retention is not recent.")
    if not expired:
        return []
    expired = [path for path in expired if path != newest]
    removed = []
    for backup in expired:
        if read_valid_backup(backup) is None:
            continue
        backup.unlink()
        backup_manifest_path(backup).unlink(missing_ok=True)
        removed.append(backup)
    return removed
