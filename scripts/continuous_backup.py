"""Create an encrypted custom dump and report retention candidates.

Retention removal is opt-in and is intentionally not enabled by this project yet.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import msvcrt
import os
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from postgres_tools import (
    PROJECT_ROOT,
    backup_database,
    postgres_client_version,
    restrict_windows_acl,
)

from km.backup_policy import (
    backup_manifest_path,
    prune_expired_backups,
    retention_candidates,
)
from km.logging_config import configure_logging, log_operational_event

_POWERSHELL = "powershell.exe"
_CRYPTO_SCRIPT = Path(__file__).with_name("cms_backup.ps1")


def restrict_directory(path: Path) -> None:
    identity = subprocess.run(
        ["whoami"], capture_output=True, check=False, text=True
    )
    if identity.returncode != 0 or not identity.stdout.strip():
        raise RuntimeError("Unable to determine the Windows account for backup ACL setup.")
    result = subprocess.run(
        [
            "icacls",
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"{identity.stdout.strip()}:(OI)(CI)(F)",
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError("Could not restrict the backup directory ACL.")


def _reject_temporary_or_project_directory(path: Path) -> None:
    resolved = path.resolve()
    forbidden = [PROJECT_ROOT.resolve(), Path(tempfile.gettempdir()).resolve()]
    forbidden.extend(
        Path(value).resolve()
        for name in ("TEMP", "TMP")
        if (value := os.environ.get(name))
    )
    for root in forbidden:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        raise RuntimeError("Backup destination cannot be in the repository or temporary storage.")


@contextmanager
def backup_directory_lock(directory: Path) -> Iterator[None]:
    lock_path = directory / ".km-backup.lock"
    with lock_path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"0")
            lock_file.flush()
        lock_file.seek(0)
        try:
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Another KM backup/retention run holds the directory lock.") from exc
        try:
            yield
        finally:
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _write_manifest(path: Path, record: dict[str, object]) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, sort_keys=True) + "\n")
    restrict_windows_acl(path)


def _append_run_record(directory: Path, record: dict[str, object]) -> None:
    history = directory / "backup-history.jsonl"
    handler = RotatingFileHandler(
        history,
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
        delay=True,
    )
    try:
        handler.setFormatter(logging.Formatter("%(message)s"))
        entry = logging.LogRecord(
            "km.backup_history",
            logging.INFO,
            "",
            0,
            json.dumps(record, sort_keys=True),
            (),
            None,
        )
        handler.handle(entry)
        handler.flush()
    finally:
        handler.close()
    restrict_windows_acl(history)


def _append_failure_record(directory: Path, record: dict[str, object]) -> None:
    try:
        resolved = directory.resolve()
        _reject_temporary_or_project_directory(resolved)
        resolved.mkdir(parents=True, exist_ok=True)
        restrict_directory(resolved)
        _append_run_record(resolved, record)
    except Exception:  # noqa: BLE001 - failure diagnostics must not expose path/client errors
        return


def create_backup(
    directory: Path,
    recipient_certificate: Path,
    retention_days: int,
    *,
    apply_retention: bool = False,
    ) -> tuple[Path, int, str, list[Path], list[Path], dict[str, object]]:
    output_dir = directory.resolve()
    _reject_temporary_or_project_directory(output_dir)
    certificate = recipient_certificate.resolve()
    if not certificate.is_file():
        raise RuntimeError("Recipient certificate file was not found.")
    if retention_days < 1:
        raise ValueError("Retention days must be positive.")
    output_dir.mkdir(parents=True, exist_ok=True)
    restrict_directory(output_dir)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = output_dir / f"km-{stamp}-{os.urandom(4).hex()}.dump.gcm"
    if destination.exists():
        raise RuntimeError("Backup destination already exists; refusing to overwrite it.")
    manifest_destination = backup_manifest_path(destination)
    if manifest_destination.exists():
        raise RuntimeError("Backup manifest destination already exists; refusing to overwrite it.")

    with backup_directory_lock(output_dir):
        started_at = datetime.now(UTC)
        clock_started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix=".km-backup-work-", dir=output_dir) as work:
            plaintext = Path(work) / "km.dump"
            _, _ = backup_database(plaintext)
            encrypted_work = Path(work) / "km.dump.gcm"
            result = subprocess.run(
                [
                    _POWERSHELL,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_CRYPTO_SCRIPT),
                    "-Mode",
                    "Protect",
                    "-InputPath",
                    str(plaintext),
                    "-OutputPath",
                    str(encrypted_work),
                    "-CertificatePath",
                    str(certificate),
                ],
                capture_output=True,
                check=False,
                text=True,
            )
            if result.returncode != 0 or not encrypted_work.is_file():
                raise RuntimeError("AES-GCM encryption failed; output details withheld.")
            if encrypted_work.stat().st_size == 0:
                raise RuntimeError("AES-GCM encryption produced an empty output.")
            container_validation = subprocess.run(
                [
                    _POWERSHELL,
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_CRYPTO_SCRIPT),
                    "-Mode",
                    "Validate",
                    "-InputPath",
                    str(encrypted_work),
                ],
                capture_output=True,
                check=False,
                text=True,
            )
            if container_validation.returncode != 0:
                raise RuntimeError("Encrypted backup container validation failed.")
            with encrypted_work.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            size = encrypted_work.stat().st_size
            completed_at = datetime.now(UTC)
            client_major, client_version = postgres_client_version("pg_dump")
            if client_major != 18:
                raise RuntimeError("KM backups require the PostgreSQL 18 pg_dump client.")
            restore_major, restore_version = postgres_client_version("pg_restore")
            if restore_major != 18:
                raise RuntimeError("KM backup validation requires the PostgreSQL 18 pg_restore client.")
            record: dict[str, object] = {
                "complete": True,
                "completed_at_utc": completed_at.isoformat(),
                "duration_seconds": round(time.perf_counter() - clock_started, 3),
                "file": destination.name,
                "format": "postgres-custom-aes256-gcm",
                "pg_dump_version": client_version,
                "pg_restore_version": restore_version,
                "result": "success",
                "sha256": digest,
                "size_bytes": size,
                "started_at_utc": started_at.isoformat(),
                "source_database": "km",
                "source_role": "km_app",
            }
            manifest_work = Path(work) / "backup.json"
            _write_manifest(manifest_work, record)
            encrypted_work.rename(destination)
            manifest_work.rename(manifest_destination)

        log_operational_event("backup.created")
        expired = retention_candidates(output_dir, retention_days)
        log_operational_event("backup.retention_checked")
        _append_run_record(
            output_dir,
            {
                **record,
                "expired_valid_candidates": len(expired),
                "retention_applied": apply_retention,
            },
        )
        deleted: list[Path] = []
        if apply_retention:
            try:
                deleted = prune_expired_backups(
                    output_dir,
                    retention_days,
                    verified_new_backup=destination,
                )
            except Exception:
                log_operational_event("backup.retention_failed", warning=True)
                _append_run_record(
                    output_dir,
                    {
                        "completed_at_utc": datetime.now(UTC).isoformat(),
                        "result": "retention_failed",
                    },
                )
                raise
            if deleted:
                log_operational_event("backup.retention_applied")
            _append_run_record(
                output_dir,
                {
                    "completed_at_utc": datetime.now(UTC).isoformat(),
                    "deleted_valid_backups": len(deleted),
                    "result": "retention_applied",
                },
            )
        return destination, size, digest, expired, deleted, record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--recipient-certificate", type=Path, required=True)
    parser.add_argument("--retention-days", type=int, required=True)
    parser.add_argument(
        "--apply-retention",
        action="store_true",
        help="Delete expired encrypted dumps. Requires an approved retention policy.",
    )
    args = parser.parse_args()
    configure_logging()
    started_at = datetime.now(UTC)
    clock_started = time.perf_counter()
    try:
        path, size, digest, expired, deleted, record = create_backup(
            args.directory,
            args.recipient_certificate,
            args.retention_days,
            apply_retention=args.apply_retention,
        )
    except Exception:  # noqa: BLE001 - suppress external DB/crypto details from output
        log_operational_event("backup.failed", warning=True)
        _append_failure_record(
            args.directory,
            {
                "completed_at_utc": datetime.now(UTC).isoformat(),
                "duration_seconds": round(time.perf_counter() - clock_started, 3),
                "result": "failed",
                "size_bytes": None,
                "started_at_utc": started_at.isoformat(),
            },
        )
        print("backup=failed; consult logs/km.log; diagnostic details withheld")
        return 1
    print(
        f"backup=encrypted; file={path}; bytes={size}; sha256={digest}; "
        f"duration_seconds={record['duration_seconds']}; pg_dump={record['pg_dump_version']}"
    )
    print(
        f"retention_candidates={len(expired)}; "
        f"deleted={len(deleted)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
