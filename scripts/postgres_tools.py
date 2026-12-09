"""Safe PostgreSQL client helpers for local backup and recovery tools."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy.engine import URL, make_url

from km.config import Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PG_BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")


def pg_tool(name: str) -> str:
    candidate = PG_BIN / f"{name}.exe"
    if candidate.is_file():
        return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"PostgreSQL client tool unavailable: {name}")


def postgres_client_version(name: str) -> tuple[int, str]:
    result = subprocess.run(
        [pg_tool(name), "--version"], capture_output=True, check=False, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"Could not read {name} version; output withheld.")
    match = re.search(r"PostgreSQL\)\s+(\d+)\.(\d+)", result.stdout)
    if not match:
        raise RuntimeError(f"Could not parse {name} version safely.")
    return int(match.group(1)), result.stdout.strip()


def source_database_url() -> URL:
    url = make_url(Settings().require_database_url())
    if (
        url.get_backend_name() != "postgresql"
        or url.username != "km_app"
        or url.host not in {"localhost", "127.0.0.1"}
        or url.database != "km"
    ):
        raise RuntimeError("Configured source is not the approved local km_app/km database.")
    if url.password is None:
        raise RuntimeError("Database password is missing from local settings.")
    return url


def _pgpass_escape(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise RuntimeError("Unsupported newline in a connection field.")
    return value.replace("\\", "\\\\").replace(":", "\\:")


def restrict_windows_acl(path: Path) -> None:
    identity = subprocess.run(
        ["whoami"], capture_output=True, check=False, text=True
    )
    if identity.returncode != 0 or not identity.stdout.strip():
        raise RuntimeError("Unable to determine the current Windows account for ACL setup.")
    acl = subprocess.run(
        [
            "icacls",
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"{identity.stdout.strip()}:(F)",
        ],
        capture_output=True,
        check=False,
        text=True,
    )
    if acl.returncode != 0:
        raise RuntimeError("Could not restrict the temporary file ACL.")


@contextmanager
def pgpass_environment(url: URL, database: str | None = None) -> Iterator[dict[str, str]]:
    password = url.password
    if password is None:
        raise RuntimeError("Database password is missing from local settings.")
    fd, name = tempfile.mkstemp(prefix="km-pgpass-", suffix=".conf")
    path = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            fields = (
                url.host or "localhost",
                str(url.port or 5432),
                database or url.database or "km",
                url.username or "km_app",
                password,
            )
            stream.write(":".join(_pgpass_escape(field) for field in fields) + "\n")
        restrict_windows_acl(path)
        env = os.environ.copy()
        env.pop("PGPASSWORD", None)
        env["PGPASSFILE"] = str(path)
        yield env
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise RuntimeError("Could not remove temporary PostgreSQL credential file.") from exc


def run_client(args: list[str], env: dict[str, str] | None = None) -> None:
    result = subprocess.run(
        args,
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"{Path(args[0]).name} failed with exit code {result.returncode}; output withheld."
        )


def backup_database(output_path: Path) -> tuple[int, str]:
    url = source_database_url()
    major, _ = postgres_client_version("pg_dump")
    if major != 18:
        raise RuntimeError("KM backups require the PostgreSQL 18 pg_dump client.")
    destination = output_path.resolve()
    try:
        destination.relative_to(PROJECT_ROOT)
    except ValueError:
        pass
    else:
        raise RuntimeError("Backup output must be outside the project repository.")
    if destination.exists():
        raise RuntimeError("Backup output already exists; refusing to overwrite it.")
    destination.parent.mkdir(parents=True, exist_ok=True)

    dump = pg_tool("pg_dump")
    restore = pg_tool("pg_restore")
    restore_major, _ = postgres_client_version("pg_restore")
    if restore_major != 18:
        raise RuntimeError("KM backup validation requires the PostgreSQL 18 pg_restore client.")
    try:
        with pgpass_environment(url) as env:
            run_client(
                [
                    dump,
                    "--no-password",
                    "--host",
                    url.host or "localhost",
                    "--port",
                    str(url.port or 5432),
                    "--username",
                    url.username or "km_app",
                    "--dbname",
                    url.database or "km",
                    "--format=custom",
                    f"--file={destination}",
                ],
                env,
            )
    except Exception:
        # The output path was confirmed absent above; remove only this failed partial artifact.
        destination.unlink(missing_ok=True)
        raise
    try:
        restrict_windows_acl(destination)
        run_client([restore, "--list", str(destination)])
        with destination.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return destination.stat().st_size, digest
    except Exception:
        destination.unlink(missing_ok=True)
        raise
