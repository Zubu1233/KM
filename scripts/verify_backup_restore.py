"""Back up KM, restore to a temporary schema, migrate it, and verify checks."""

from __future__ import annotations

import argparse
import os
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from postgres_tools import (
    PROJECT_ROOT,
    backup_database,
    pg_tool,
    pgpass_environment,
    restrict_windows_acl,
    run_client,
    source_database_url,
)
from sqlalchemy import MetaData, Table, func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from km.config import Settings
from km.logging_config import configure_logging, log_operational_event
from km.persistence.database import make_engine


def _table_counts(engine, schema: str) -> dict[str, int]:
    tables = sorted(inspect(engine).get_table_names(schema=schema))
    metadata = MetaData()
    counts = {}
    with engine.connect() as connection:
        for name in tables:
            table = Table(name, metadata, schema=schema, autoload_with=engine)
            counts[name] = connection.scalar(select(func.count()).select_from(table))
    return counts


def _expect_check_violation(engine, statement: str, parameters) -> None:
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(statement), parameters)
        except IntegrityError:
            transaction.rollback()
            return
        transaction.rollback()
    raise RuntimeError("An invalid value was accepted by a database check constraint.")


def _verify_constraints(engine, schema: str) -> None:
    expected = {
        "users": {"ck_users_role_valid"},
        "jobs": {"ck_jobs_type_valid", "ck_jobs_status_valid"},
        "job_events": {"ck_job_events_type_valid"},
        "job_logs": {"ck_job_logs_level_valid"},
    }
    inspector = inspect(engine)
    for table, wanted in expected.items():
        present = {
            item["name"]
            for item in inspector.get_check_constraints(table, schema=schema)
        }
        if not wanted.issubset(present):
            raise RuntimeError(f"Database checks missing from table {table}.")

    with engine.connect() as connection:
        foreign_keys = connection.execute(
            text("""
                select count(*)
                from pg_constraint constraint_row
                join pg_namespace schema_row on schema_row.oid = constraint_row.connamespace
                where schema_row.nspname = :schema
                  and constraint_row.contype = 'f'
                  and constraint_row.convalidated
            """),
            {"schema": schema},
        ).scalar_one()
    if foreign_keys != 6:
        raise RuntimeError("The restored schema does not have six validated foreign keys.")

    with engine.begin() as connection:
        admin_id = connection.execute(
            text(f'SELECT id FROM "{schema}".users WHERE role = \'admin\' LIMIT 1')
        ).scalar_one_or_none()
        if admin_id is None:
            raise RuntimeError("The restored schema has no administrator row.")
        job_id = uuid4()
        connection.execute(
            text(
                f'INSERT INTO "{schema}".jobs '
                "(id, requested_by, job_type, status, request_payload, requested_at) "
                "VALUES (:id, :requested_by, 'sap_update', 'queued', '{}'::json, now())"
            ),
            {"id": str(job_id), "requested_by": str(admin_id)},
        )

    invalid_user = (
        f'INSERT INTO "{schema}".users '
        "(id, username, password_hash, role, is_active, created_at) "
        "VALUES (:id, :username, 'not-used', 'unknown', true, now())"
    )
    invalid_job_status = (
        f'INSERT INTO "{schema}".jobs '
        "(id, requested_by, job_type, status, request_payload, requested_at) "
        "VALUES (:id, :requested_by, 'sap_update', 'unknown', '{}'::json, now())"
    )
    invalid_job_type = (
        f'INSERT INTO "{schema}".jobs '
        "(id, requested_by, job_type, status, request_payload, requested_at) "
        "VALUES (:id, :requested_by, 'unknown', 'queued', '{}'::json, now())"
    )
    invalid_event = (
        f'INSERT INTO "{schema}".job_events '
        "(id, job_id, event_type, detail, created_at) "
        "VALUES (:id, :job_id, 'unknown', 'test', now())"
    )
    invalid_log = (
        f'INSERT INTO "{schema}".job_logs '
        "(id, job_id, level, message, created_at) "
        "VALUES (:id, :job_id, 'TRACE', 'test', now())"
    )
    for statement, parameters in (
        (invalid_user, {"id": str(uuid4()), "username": f"__invalid_role_{uuid4().hex}"}),
        (invalid_job_status, {"id": str(uuid4()), "requested_by": str(admin_id)}),
        (invalid_job_type, {"id": str(uuid4()), "requested_by": str(admin_id)}),
        (invalid_event, {"id": str(uuid4()), "job_id": str(job_id)}),
        (invalid_log, {"id": str(uuid4()), "job_id": str(job_id)}),
    ):
        _expect_check_violation(engine, statement, parameters)

    with engine.begin() as connection:
        connection.execute(text(f'DELETE FROM "{schema}".jobs WHERE id = :id'), {"id": str(job_id)})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-database", required=True)
    parser.add_argument("--work-directory", required=True, type=Path)
    args = parser.parse_args()
    if args.target_database != "km_restore_test":
        raise RuntimeError("Recovery verification is restricted to km_restore_test.")
    work_directory = args.work_directory.resolve()
    forbidden_roots = [PROJECT_ROOT.resolve(), Path(tempfile.gettempdir()).resolve()]
    forbidden_roots.extend(
        Path(value).resolve()
        for name in ("TEMP", "TMP")
        if (value := os.environ.get(name))
    )
    for root in forbidden_roots:
        try:
            work_directory.relative_to(root)
        except ValueError:
            continue
        raise RuntimeError("Recovery test work files must stay outside the repo and temporary paths.")
    if not work_directory.is_dir():
        raise RuntimeError("Create the dedicated recovery-test work directory before running the test.")
    configure_logging()
    recovery_started = time.perf_counter()
    stage_times = {"backup": 0.0, "extract": 0.0, "restore": 0.0, "validation": 0.0}
    source_engine = make_engine(Settings().require_database_url())
    target_engine = None
    test_schema: str | None = None
    try:
        with source_engine.connect() as connection:
            identity = connection.execute(
                text("select current_user, current_database()")
            ).one()
            revision = connection.execute(
                text("select version_num from alembic_version")
            ).scalar_one()
        if identity != ("km_app", "km"):
            raise RuntimeError("The configured source is not km_app/km.")
        target_url = source_engine.url.set(database=args.target_database)
        target_engine = make_engine(target_url)
        with target_engine.connect() as connection:
            target_identity = connection.execute(
                text("select current_user, current_database()")
            ).one()
            target_owner = connection.execute(
                text("""
                    select owner.rolname
                    from pg_database db
                    join pg_roles owner on owner.oid = db.datdba
                    where db.datname = current_database()
                """)
            ).scalar_one()
        if target_identity != ("km_app", "km_restore_test") or target_owner != "km_app":
            raise RuntimeError("The recovery target identity or owner is not approved.")
        source_counts = _table_counts(source_engine, "public")

        with tempfile.TemporaryDirectory(
            prefix="km-stage7-recovery-", dir=work_directory
        ) as temporary:
            root = Path(temporary)
            dump = root / "km-stage6-test.dump"
            restore_sql = root / "km-stage6-test.sql"
            stage_started = time.perf_counter()
            size, digest = backup_database(dump)
            stage_times["backup"] = time.perf_counter() - stage_started
            restrict_windows_acl(dump)
            stage_started = time.perf_counter()
            run_client(
                [
                    pg_tool("pg_restore"),
                    "--no-password",
                    "--no-owner",
                    "--no-privileges",
                    f"--file={restore_sql}",
                    str(dump),
                ]
            )
            restrict_windows_acl(restore_sql)
            stage_times["extract"] = time.perf_counter() - stage_started

            schema_name = f"km_restore_{uuid4().hex}"
            with target_engine.begin() as connection:
                exists = connection.execute(
                    text("select 1 from information_schema.schemata where schema_name = :name"),
                    {"name": schema_name},
                ).scalar_one_or_none()
                if exists:
                    raise RuntimeError("Generated recovery schema name already exists.")
                connection.execute(text(f'CREATE SCHEMA "{schema_name}" AUTHORIZATION km_app'))
            test_schema = schema_name

            remapped_sql = root / "km-stage6-restore-schema.sql"
            _remap_public_schema(restore_sql, remapped_sql, schema_name)
            stage_started = time.perf_counter()
            with pgpass_environment(
                source_database_url(), database=args.target_database
            ) as env:
                run_client(
                    [
                        pg_tool("psql"),
                        "--no-password",
                        "--host",
                        "localhost",
                        "--port",
                        "5432",
                        "--username",
                        "km_app",
                        "--dbname",
                        args.target_database,
                        "--set=ON_ERROR_STOP=1",
                        f"--file={remapped_sql}",
                    ],
                    env,
                )
            stage_times["restore"] = time.perf_counter() - stage_started

            stage_started = time.perf_counter()
            restored_counts = _table_counts(target_engine, schema_name)
            if restored_counts != source_counts:
                raise RuntimeError("Restored table counts do not match the source backup.")

            config = Config(str(PROJECT_ROOT / "alembic.ini"))
            config.set_main_option(
                "script_location", str(PROJECT_ROOT / "migrations").replace("%", "%%")
            )
            with target_engine.connect() as connection:
                connection.exec_driver_sql(f'SET search_path TO "{schema_name}", public')
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
                connection.commit()
                migrated_revision = connection.execute(
                    text("select version_num from alembic_version")
                ).scalar_one()
            if migrated_revision != "0002_integrity_checks":
                raise RuntimeError("The isolated migration did not reach head.")
            _verify_constraints(target_engine, schema_name)
            if _table_counts(target_engine, schema_name) != restored_counts:
                raise RuntimeError("Migration unexpectedly changed restored row counts.")
            stage_times["validation"] = time.perf_counter() - stage_started

        log_operational_event("backup.restore_test_succeeded")
        print(
            f"backup=custom ok; bytes={size}; sha256={digest}; source_revision={revision}"
        )
        print("restore=temporary schema in km_restore_test; original km untouched; row_counts=matched")
        print("migration=0002 applied; five CHECK constraints and six foreign keys validated")
        print("integrity=invalid enum values rejected")
        print(
            "timings_seconds="
            + ",".join(f"{name}:{seconds:.3f}" for name, seconds in stage_times.items())
            + f",total_to_validated:{time.perf_counter() - recovery_started:.3f}"
        )
        return 0
    finally:
        if test_schema is not None:
            with target_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{test_schema}" CASCADE'))
        if target_engine is not None:
            target_engine.dispose()
        source_engine.dispose()


def _remap_public_schema(source: Path, destination: Path, schema_name: str) -> None:
    in_copy_data = False
    quote_state: str | None = None
    dollar_tag: str | None = None
    block_comment_depth = 0

    with (
        source.open("r", encoding="utf-8", errors="strict") as input_stream,
        destination.open("w", encoding="utf-8", newline="") as output_stream,
    ):
        for line in input_stream:
            if in_copy_data:
                output_stream.write(line)
                if line.rstrip("\r\n") == r"\.":
                    in_copy_data = False
                continue

            if line.lstrip().startswith("COPY ") and " FROM stdin;" in line:
                output_stream.write(
                    _rewrite_schema_tokens(
                        line, schema_name, quote_state, dollar_tag, block_comment_depth
                    )
                )
                in_copy_data = True
                continue

            rewritten = _rewrite_schema_tokens(
                line, schema_name, quote_state, dollar_tag, block_comment_depth
            )
            output_stream.write(rewritten)
            quote_state, dollar_tag, block_comment_depth = _sql_lexical_state(
                line, quote_state, dollar_tag, block_comment_depth
            )
    restrict_windows_acl(destination)


def _sql_lexical_state(
    line: str,
    quote_state: str | None,
    dollar_tag: str | None,
    block_comment_depth: int,
) -> tuple[str | None, str | None, int]:
    index = 0
    while index < len(line):
        if block_comment_depth:
            if line.startswith("/*", index):
                block_comment_depth += 1
                index += 2
            elif line.startswith("*/", index):
                block_comment_depth -= 1
                index += 2
            else:
                index += 1
            continue
        if dollar_tag:
            end = line.find(dollar_tag, index)
            if end < 0:
                break
            index = end + len(dollar_tag)
            dollar_tag = None
            continue
        if quote_state:
            quote = quote_state
            if line[index] == "\\" and quote == "'":
                index += 2
            elif line[index] == quote:
                if index + 1 < len(line) and line[index + 1] == quote:
                    index += 2
                else:
                    quote_state = None
                    index += 1
            else:
                index += 1
            continue
        if line.startswith("--", index):
            break
        if line.startswith("/*", index):
            block_comment_depth = 1
            index += 2
        elif line[index] in {"'", '"'}:
            quote_state = line[index]
            index += 1
        elif line[index] == "$":
            tag_end = line.find("$", index + 1)
            if tag_end >= 0:
                candidate = line[index : tag_end + 1]
                if all(char.isalnum() or char == "_" for char in candidate[1:-1]):
                    dollar_tag = candidate
                    index = tag_end + 1
                else:
                    index += 1
            else:
                index += 1
        else:
            index += 1
    return quote_state, dollar_tag, block_comment_depth


def _rewrite_schema_tokens(
    line: str,
    schema_name: str,
    quote_state: str | None,
    dollar_tag: str | None,
    block_comment_depth: int,
) -> str:
    output: list[str] = []
    index = 0
    while index < len(line):
        if block_comment_depth:
            if line.startswith("/*", index):
                block_comment_depth += 1
                output.append("/*")
                index += 2
            elif line.startswith("*/", index):
                block_comment_depth -= 1
                output.append("*/")
                index += 2
            else:
                output.append(line[index])
                index += 1
            continue
        if dollar_tag:
            end = line.find(dollar_tag, index)
            if end < 0:
                output.append(line[index:])
                break
            output.append(line[index : end + len(dollar_tag)])
            index = end + len(dollar_tag)
            dollar_tag = None
            continue
        if quote_state:
            quote = quote_state
            output.append(line[index])
            if line[index] == "\\" and quote == "'" and index + 1 < len(line):
                output.append(line[index + 1])
                index += 2
            elif line[index] == quote:
                if index + 1 < len(line) and line[index + 1] == quote:
                    output.append(line[index + 1])
                    index += 2
                else:
                    quote_state = None
                    index += 1
            else:
                index += 1
            continue
        if line.startswith("--", index):
            output.append(line[index:])
            break
        if line.startswith("/*", index):
            block_comment_depth = 1
            output.append("/*")
            index += 2
        elif line[index] in {"'", '"'}:
            quote_state = line[index]
            output.append(line[index])
            index += 1
        elif line[index] == "$":
            tag_end = line.find("$", index + 1)
            candidate = line[index : tag_end + 1] if tag_end >= 0 else ""
            if candidate and all(char.isalnum() or char == "_" for char in candidate[1:-1]):
                dollar_tag = candidate
                output.append(candidate)
                index = tag_end + 1
            else:
                output.append(line[index])
                index += 1
        elif (
            line.startswith("public.", index)
            and (index == 0 or not (line[index - 1].isalnum() or line[index - 1] in "_$"))
        ):
            output.append(f'"{schema_name}".')
            index += len("public.")
        else:
            output.append(line[index])
            index += 1
    return "".join(output)


if __name__ == "__main__":
    raise SystemExit(main())
