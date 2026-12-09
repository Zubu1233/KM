"""Create and validate a protected custom-format PostgreSQL backup."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from postgres_tools import (
    PROJECT_ROOT,
    backup_database,
    postgres_client_version,
    restrict_windows_acl,
)

from km.logging_config import configure_logging, log_operational_event


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    configure_logging()
    started_at = datetime.now(UTC)
    clock_started = time.perf_counter()
    output = args.output.resolve()
    forbidden_roots = [PROJECT_ROOT.resolve(), Path(tempfile.gettempdir()).resolve()]
    forbidden_roots.extend(
        Path(value).resolve()
        for name in ("TEMP", "TMP")
        if (value := os.environ.get(name))
    )
    if any(
        _is_within(output, root)
        for root in forbidden_roots
    ):
        log_operational_event("backup.failed", warning=True)
        print("Backup não iniciado: use um destino persistente fora do repositório e da pasta temporária.")
        return 1
    manifest = output.with_name(f"{output.name}.json")
    if manifest.exists():
        log_operational_event("backup.failed", warning=True)
        print("Backup não iniciado: o manifesto já existe; nenhum arquivo foi sobrescrito.")
        return 1
    temporary_manifest = manifest.with_name(f".{manifest.name}.{uuid4().hex}.tmp")
    try:
        major, version = postgres_client_version("pg_dump")
        if major != 18:
            raise RuntimeError("KM backups require the PostgreSQL 18 pg_dump client.")
        restore_major, restore_version = postgres_client_version("pg_restore")
        if restore_major != 18:
            raise RuntimeError("KM backup validation requires PostgreSQL 18 pg_restore.")
        size, digest = backup_database(output)
        completed_at = datetime.now(UTC)
        record = {
            "complete": True,
            "completed_at_utc": completed_at.isoformat(),
            "duration_seconds": round(time.perf_counter() - clock_started, 3),
            "file": output.name,
            "format": "postgres-custom",
            "pg_dump_version": version,
            "pg_restore_version": restore_version,
            "result": "success",
            "sha256": digest,
            "size_bytes": size,
            "started_at_utc": started_at.isoformat(),
        }
        with temporary_manifest.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
        restrict_windows_acl(temporary_manifest)
        temporary_manifest.rename(manifest)
    except Exception:  # noqa: BLE001 - redact local client and database failures
        temporary_manifest.unlink(missing_ok=True)
        log_operational_event("backup.failed", warning=True)
        print("Backup falhou; consulte logs/km.log. Diagnóstico sensível foi ocultado.")
        return 1
    log_operational_event("backup.created")
    print(
        "Backup custom validado; "
        f"tamanho={size} bytes; SHA-256={digest}; "
        f"duração={record['duration_seconds']} s; pg_dump={version}; "
        f"pg_restore={restore_version}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
