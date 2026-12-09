"""Check local KM database and Streamlit availability without printing secrets."""

from __future__ import annotations

import argparse
from urllib.error import URLError
from urllib.request import urlopen

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from km.logging_config import configure_logging, log_operational_event
from km.persistence.database import configured_engine


def check_database() -> tuple[str, str]:
    engine = configured_engine()
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("select current_user, current_database()")
            ).one()
            revision = connection.execute(
                text("select version_num from alembic_version")
            ).scalar_one()
        if identity != ("km_app", "km"):
            raise RuntimeError("Unexpected configured database identity.")
        return identity[0], revision
    finally:
        engine.dispose()


def check_application(url: str = "http://127.0.0.1:8501/_stcore/health") -> None:
    with urlopen(url, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("Streamlit health endpoint did not return HTTP 200.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-only", action="store_true")
    args = parser.parse_args()
    configure_logging()
    try:
        user, revision = check_database()
        if not args.database_only:
            check_application()
    except (OSError, RuntimeError, SQLAlchemyError, URLError) as exc:
        del exc
        log_operational_event("monitor.health_check_failed", warning=True)
        print("health=failed; consult local KM logs and runbook")
        return 1
    log_operational_event("monitor.health_check_succeeded")
    if args.database_only:
        print(f"database=available; identity={user}; revision={revision}")
    else:
        print(f"database=available; application=HTTP 200; identity={user}; revision={revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
