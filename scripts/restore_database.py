"""Restore a custom dump into a DBA-provisioned empty recovery database."""

from __future__ import annotations

import argparse
import hashlib
import re
import time
from pathlib import Path

from postgres_tools import (
    pg_tool,
    pgpass_environment,
    postgres_client_version,
    run_client,
    source_database_url,
)
from sqlalchemy import inspect, text

from km.logging_config import configure_logging, log_operational_event
from km.persistence.database import make_engine

_RECOVERY_DATABASE = re.compile(r"^km_recovery_[a-zA-Z0-9_]+$")
_APPROVED_RECOVERY_DATABASES = {"km_restore_test"}


def restore_database(
    dump_path: Path,
    target_database: str,
    *,
    allow_empty_km_target: bool = False,
) -> str:
    started = time.perf_counter()
    if target_database == "km" and not allow_empty_km_target:
        raise RuntimeError("Restoring into km requires the explicit empty-target recovery flag.")
    if target_database != "km" and (
        target_database not in _APPROVED_RECOVERY_DATABASES
        and not _RECOVERY_DATABASE.fullmatch(target_database)
    ):
        raise RuntimeError("Target must be an explicitly approved recovery database.")
    dump = dump_path.resolve()
    if not dump.is_file():
        raise RuntimeError("The backup file does not exist.")
    try:
        dump.relative_to(Path(__file__).resolve().parent.parent)
    except ValueError:
        pass
    else:
        raise RuntimeError("Backup files must be stored outside the project repository.")

    source_url = source_database_url()
    target_url = source_url.set(database=target_database)
    engine = make_engine(target_url)
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("""
                    select current_user, current_database(), owner.rolname
                    from pg_database db
                    join pg_roles owner on owner.oid = db.datdba
                    where db.datname = current_database()
                """)
            ).one()
            if identity != ("km_app", target_database, "km_app"):
                raise RuntimeError("Recovery target identity or owner does not match km_app.")
            inspector = inspect(engine)
            public_objects = (
                inspector.get_table_names(schema="public")
                + inspector.get_view_names(schema="public")
                + inspector.get_sequence_names(schema="public")
                + inspector.get_materialized_view_names(schema="public")
                + inspector.get_foreign_table_names(schema="public")
            )
            extra_objects = connection.execute(
                text("""
                    select
                      (select count(*) from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public') +
                      (select count(*) from pg_type t join pg_namespace n on n.oid=t.typnamespace where n.nspname='public' and t.typtype in ('e','d'))
                """)
            ).scalar_one()
        if public_objects or extra_objects:
            raise RuntimeError("Restore target is not empty; no objects were changed.")
    finally:
        engine.dispose()

    restore = pg_tool("pg_restore")
    restore_major, restore_version = postgres_client_version("pg_restore")
    if restore_major != 18:
        raise RuntimeError("KM recovery requires the PostgreSQL 18 pg_restore client.")
    run_client([restore, "--list", str(dump)])
    with dump.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    dump_size = dump.stat().st_size
    with pgpass_environment(source_url, database=target_database) as env:
        run_client(
            [
                restore,
                "--no-password",
                "--host",
                source_url.host or "localhost",
                "--port",
                str(source_url.port or 5432),
                "--username",
                source_url.username or "km_app",
                "--dbname",
                target_database,
                "--no-owner",
                "--no-privileges",
                "--single-transaction",
                str(dump),
            ],
            env,
        )

    restored_engine = make_engine(target_url)
    try:
        with restored_engine.connect() as connection:
            revision = connection.execute(
                text("select version_num from alembic_version")
            ).scalar_one()
        tables = inspect(restored_engine).get_table_names(schema="public")
    finally:
        restored_engine.dispose()
    log_operational_event("backup.database_restored")
    print(
        f"restore=ok; target={target_database}; revision={revision}; tables={len(tables)}; "
        f"bytes={dump_size}; sha256={digest}; elapsed_seconds={time.perf_counter() - started:.3f}; "
        f"pg_restore={restore_version}"
    )
    return revision


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", required=True, type=Path)
    parser.add_argument("--target-database", required=True)
    parser.add_argument(
        "--allow-empty-km-target",
        action="store_true",
        help="Allow target km only after it passes the same empty-database checks.",
    )
    args = parser.parse_args()
    configure_logging()
    try:
        restore_database(
            args.dump,
            args.target_database,
            allow_empty_km_target=args.allow_empty_km_target,
        )
    except Exception:  # noqa: BLE001 - log only a fixed event, never connection details
        log_operational_event("backup.restore_failed", warning=True)
        print("Restore falhou; nenhum diagnóstico com credenciais foi exibido.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
