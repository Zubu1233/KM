"""Local KM administration commands."""
import argparse
from getpass import getpass

from km.logging_config import configure_logging
from km.persistence.database import configured_engine, make_session_factory
from km.security import create_initial_admin


def create_first_admin(username: str) -> None:
    configure_logging()
    engine = configured_engine()
    factory = make_session_factory(engine)
    try:
        with factory.begin() as session:
            password = getpass("Senha do administrador (minimo 12 caracteres): ")
            confirmation = getpass("Confirme a senha: ")
            if password != confirmation:
                raise SystemExit("As senhas nao coincidem.")
            create_initial_admin(session, username, password)
        print("Administrador criado.")
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="km-admin")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="Criar o primeiro administrador")
    admin.add_argument("username")
    args = parser.parse_args()
    if args.command == "create-admin":
        create_first_admin(args.username)


if __name__ == "__main__":
    main()
