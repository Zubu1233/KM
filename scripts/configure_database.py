"""Configure the local KM PostgreSQL URL without displaying the password."""

from __future__ import annotations

import os
import re
import tempfile
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
DATABASE_SETTING = re.compile(r"^\s*KM_DATABASE_URL\s*=")


def main() -> int:
    password = getpass("Senha PostgreSQL de km_app (entrada oculta): ")
    if not password:
        print("Senha vazia; .env não foi alterado.")
        return 1

    encoded_password = quote(password, safe="")
    database_url = (
        "postgresql+psycopg://km_app:"
        f"{encoded_password}@localhost:5432/km"
    )
    password = encoded_password = None

    existing = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    lines = existing.splitlines(keepends=True)
    updated: list[str] = []
    replaced = False

    for line in lines:
        if DATABASE_SETTING.match(line):
            if not replaced:
                updated.append(f"KM_DATABASE_URL={database_url}\n")
                replaced = True
        else:
            updated.append(line)

    if not replaced:
        if updated and not updated[-1].endswith(("\n", "\r")):
            updated[-1] += "\n"
        updated.append(f"KM_DATABASE_URL={database_url}\n")

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=PROJECT_ROOT,
            prefix=".env.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.writelines(updated)
        os.replace(temporary_path, ENV_FILE)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()

    print("Arquivo .env criado/atualizado com KM_DATABASE_URL; conteúdo ocultado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
