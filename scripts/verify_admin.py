"""Verify the local admin login and privileged Streamlit pages."""

from __future__ import annotations

from getpass import getpass
from pathlib import Path

from sqlalchemy import select, text
from streamlit.testing.v1 import AppTest

from km.config import Settings
from km.persistence.database import make_engine, make_session_factory
from km.persistence.models import Job, User
from km.security import authenticate


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def main() -> int:
    password = getpass("Senha de admin para validação (entrada oculta): ")
    if not password:
        raise SystemExit("Senha vazia; validação cancelada.")

    engine = make_engine(Settings().require_database_url())
    factory = make_session_factory(engine)
    new_job_ids = set()
    try:
        with engine.connect() as connection:
            database_user, database_name = connection.execute(
                text("select current_user, current_database()")
            ).one()
        _require((database_user, database_name) == ("km_app", "km"), "Banco inesperado.")

        with factory() as session:
            admin = session.scalar(select(User).where(User.username == "admin"))
            _require(
                admin is not None and admin.role == "admin" and admin.is_active,
                "Administrador ativo não encontrado.",
            )
            _require(
                admin.password_hash.startswith("pbkdf2_sha256$"),
                "O formato de hash do administrador é inesperado.",
            )
            admin_id = str(admin.id)
            admin_uuid = admin.id
            with factory() as auth_session:
                valid_login = authenticate(auth_session, "admin", password) is not None
            with factory() as auth_session:
                invalid_login = authenticate(auth_session, "admin", password + "-invalid") is None
            before_job_ids = set(
                session.scalars(select(Job.id).where(Job.requested_by == admin_uuid))
            )
        _require(valid_login, "A autenticação com a senha informada falhou.")
        _require(invalid_login, "A senha incorreta foi aceita.")
        print("authentication=valid accepted; invalid rejected")
        print("admin_storage=active; PBKDF2 hash confirmed")

        app_file = Path(__file__).resolve().parent.parent / "app.py"
        app = AppTest.from_file(str(app_file))
        app.session_state["km_user_id"] = admin_id
        app.run()
        _require(not app.exception, "A interface reportou uma exceção.")
        _require(bool(app.radio), "Navegação da interface não encontrada.")
        pages = set(app.radio[0].options)
        _require({"Cargos", "Usuários"}.issubset(pages), "Páginas de admin indisponíveis.")

        for page, heading in (
            ("Cargos", "Cargos e mapeamentos"),
            ("Usuários", "Usuários"),
            ("Atualizações", "Atualizações"),
        ):
            app.radio[0].set_value(page).run()
            _require(not app.exception, f"A página {page} reportou uma exceção.")
            headings = {item.value for item in app.header}
            _require(heading in headings, f"A página {page} não foi exibida.")
            if page == "Atualizações":
                request_button = next(
                    (
                        button
                        for button in app.button
                        if button.label == "Registrar solicitação de atualização SAP"
                    ),
                    None,
                )
                _require(request_button is not None, "A ação de solicitação não está disponível.")
                request_button.click().run()
                _require(bool(app.success), "A solicitação de teste não foi confirmada na UI.")
                with factory() as session:
                    after_job_ids = set(
                        session.scalars(
                            select(Job.id).where(Job.requested_by == admin_uuid)
                        )
                    )
                new_job_ids = after_job_ids - before_job_ids
                _require(bool(new_job_ids), "A solicitação não foi gravada no banco.")
            print(f"ui_page={page}:ok")

        return 0
    finally:
        if new_job_ids:
            with factory.begin() as session:
                for job_id in new_job_ids:
                    job = session.get(Job, job_id)
                    if job is not None:
                        session.delete(job)
        engine.dispose()
        password = None


if __name__ == "__main__":
    raise SystemExit(main())
