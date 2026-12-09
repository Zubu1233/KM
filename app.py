"""Interface local Streamlit do KM; autenticação e estado ficam no PostgreSQL."""
from __future__ import annotations

import uuid

import streamlit as st
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from km.authorization import AuthorizationError
from km.config import Settings
from km.logging_config import configure_logging, log_operational_event
from km.persistence.database import make_engine, make_session_factory
from km.persistence.models import CanonicalRole, JobEvent, JobLog, User
from km.reports.pdf import parse_normalized_csv
from km.security import authenticate, create_user
from km.services.job_service import create_update_request, list_jobs_for_actor
from km.services.report_service import generate_reports
from km.services.role_service import (
    add_canonical_role,
    add_role_alias,
    list_role_aliases,
    list_roles,
)
from km.services.user_service import list_users, set_user_active

st.set_page_config(page_title="KM", page_icon="📊", layout="wide")


@st.cache_resource
def _session_factory():
    factory = make_session_factory(make_engine(Settings().require_database_url()))
    log_operational_event("application.database_engine_created")
    return factory


def _database_ready() -> bool:
    try:
        with _session_factory()() as session:
            session.execute(select(1))
        return True
    except (SQLAlchemyError, RuntimeError):
        log_operational_event("database.connection_failed", warning=True)
        st.error(
            "Não foi possível acessar o PostgreSQL. Verifique a configuração local e "
            "aplique as migrações. Detalhes técnicos e credenciais não são exibidos."
        )
        return False


def _login(factory) -> None:
    st.title("KM")
    with st.form("login_form"):
        username = st.text_input("Usuário", autocomplete="username")
        password = st.text_input("Senha", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("Entrar", type="primary")
    if submitted:
        try:
            with factory() as session:
                user = authenticate(session, username, password)
                if user:
                    st.session_state["km_user_id"] = str(user.id)
                    st.rerun()
                st.error("Usuário ou senha inválidos, ou conta inativa.")
        except SQLAlchemyError:
            log_operational_event("authentication.database_error", warning=True)
            st.error("Não foi possível validar o acesso. Verifique a configuração do banco.")


def _current_user(factory) -> User | None:
    value = st.session_state.get("km_user_id")
    if not value:
        return None
    try:
        with factory() as session:
            user = session.get(User, uuid.UUID(value))
            if user and user.is_active:
                return User(
                    id=user.id, username=user.username, password_hash="",
                    role=user.role, is_active=user.is_active,
                )
    except (ValueError, SQLAlchemyError):
        pass
    st.session_state.pop("km_user_id", None)
    return None


def _dashboard(factory, user: User) -> None:
    st.header("Visão geral")
    with factory() as session:
        jobs = list_jobs_for_actor(session, user.id, limit=200)
    first, second = st.columns(2)
    first.metric("Solicitações registradas", len(jobs))
    second.metric("Aguardando worker SAP", sum(job.status == "queued" for job in jobs))
    st.warning(
        "A integração SAP ainda não está implementada. Solicitações são registradas "
        "no PostgreSQL, mas não são executadas nesta versão."
    )
    st.info(
        "O cálculo de medição aguarda as regras de elegibilidade, período, limite de "
        "0,1 HH, reversões e exclusões por embarque."
    )
    st.caption(f"Sessão autenticada como {user.username} ({user.role}).")


def _measurement_page() -> None:
    st.header("Medição de contratos")
    st.info("O cálculo está bloqueado até a aprovação das regras detalhadas.")
    st.markdown(
        "- Elegibilidade\n"
        "- Per" + chr(0x00ed) + "odos de medi" + chr(0x00e7) + chr(0x00e3) + "o\n"
        "- Horas superiores a 0,1\n"
        "- Estornos e revers" + chr(0x00f5) + "es\n"
        "- Exclus" + chr(0x00e3) + "o de registros ligados a embarques"
    )
    st.warning("Nenhum resultado de medi" + chr(0x00e7) + chr(0x00e3) + "o pode ser calculado nesta vers" + chr(0x00e3) + "o.")


def _jobs_page(factory, user: User) -> None:
    st.header("Atualizações")
    if user.role in {"admin", "operator"}:
        if st.button("Registrar solicitação de atualização SAP", type="primary"):
            try:
                with factory.begin() as session:
                    job = create_update_request(session, user.id)
                    job_id = str(job.id)
                st.success(f"Solicitação {job_id} registrada na fila.")
            except AuthorizationError:
                st.error("Sua conta nao tem permissao para registrar solicitacoes.")
            except SQLAlchemyError:
                st.error("Não foi possível registrar a solicitação no banco.")
        st.caption("O worker SAP ainda não está disponível; jobs permanecem na fila.")
    else:
        st.caption("Você pode consultar as solicitações que abriu.")

    with factory() as session:
        jobs = list_jobs_for_actor(session, user.id, limit=200)
        names = {item.id: item.username for item in session.scalars(select(User))}
    labels = {
        "queued": "Na fila (aguardando worker)", "running": "Em execução",
        "succeeded": "Concluída com evidência", "failed": "Falhou",
        "cancelled": "Cancelada", "reconciliation_required": "Precisa de reconciliação",
    }
    if not jobs:
        st.info("Nenhuma solicitação encontrada.")
    for job in jobs:
        with st.expander(f"{job.requested_at:%Y-%m-%d %H:%M UTC} · {job.id}"):
            st.write(f"**Estado:** {labels.get(job.status, job.status)}")
            st.write(f"**Solicitante:** {names.get(job.requested_by, 'desconhecido')}")
            if job.safe_message:
                st.write(job.safe_message)
            with factory() as session:
                events = list(session.scalars(
                    select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.created_at)
                ))
            with factory() as session:
                logs = list(session.scalars(
                    select(JobLog).where(JobLog.job_id == job.id).order_by(JobLog.created_at)
                ))
            if logs:
                st.caption("Logs desta solicitacao")
                for item in logs:
                    st.text(f"{item.created_at:%Y-%m-%d %H:%M:%S UTC} ? {item.level} ? {item.message}")
            for event in events:
                st.text(
                    f"{event.created_at:%Y-%m-%d %H:%M:%S UTC} · "
                    f"{event.event_type} · {event.detail}"
                )


def _role_maps(session, actor_id: uuid.UUID) -> tuple[dict[str, str], dict[str, str]]:
    canonical = {role.normalized_name: role.name for role in list_roles(session, actor_id)}
    aliases: dict[str, str] = {}
    for alias in list_role_aliases(session, actor_id):
        role = session.get(CanonicalRole, alias.canonical_role_id)
        if role and role.is_active:
            aliases[alias.normalized_source] = role.name
    return canonical, aliases


def _reports_page(factory, actor_id: uuid.UUID) -> None:
    st.header("Relatórios PDF")
    st.write(
        "O CSV deve conter HH já calculadas e aprovadas. Esta tela não calcula medições "
        "nem importa dados diretamente do SAP."
    )
    st.code(
        "empresa,plataforma,cargo,hh\nEmpresa A,Plataforma 1,Operador,12.5",
        language="csv",
    )
    upload = st.file_uploader("CSV UTF-8", type=["csv"])
    if upload is None:
        return
    try:
        rows = parse_normalized_csv(upload.getvalue())
        with factory() as session:
            canonical, aliases = _role_maps(session, actor_id)
        archive, count, unknown_count = generate_reports(rows, canonical, aliases)
    except ValueError as exc:
        st.error(str(exc))
        return
    except AuthorizationError:
        st.error("Sessao sem permissao para consultar mapeamentos.")
        return
    except (SQLAlchemyError, OSError):
        st.error("Não foi possível preparar os relatórios. Verifique o banco e o arquivo.")
        return
    st.success(f"PDFs gerados: {count} (um por empresa e plataforma).")
    if unknown_count:
        st.warning(
            f"{unknown_count} registro(s) com cargo ausente ou sem mapeamento aprovado "
            "foram agrupados em ‘Não informado’."
        )
    st.download_button(
        "Baixar PDFs (.zip)", data=archive, file_name="km_relatorios.zip",
        mime="application/zip", type="primary",
    )


def _users_page(factory, current_user: User) -> None:
    st.header("Usuários")
    st.caption("Crie o primeiro administrador com: python -m km.cli create-admin NOME.")
    with st.form("create_user"):
        username = st.text_input("Novo usuário")
        role = st.selectbox("Perfil", ["operator", "reader"])
        password = st.text_input("Senha inicial (mínimo 12 caracteres)", type="password")
        confirmation = st.text_input("Confirme a senha", type="password")
        submitted = st.form_submit_button("Criar usuário")
    if submitted:
        if password != confirmation:
            st.error("As senhas não coincidem.")
        else:
            try:
                with factory.begin() as session:
                    create_user(session, current_user.id, username, password, role)
                st.success("Usuário criado.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except AuthorizationError:
                st.error("Sua conta nao tem permissao para administrar usuarios.")
            except IntegrityError:
                st.error("Não foi possível criar o usuário; verifique se o nome já existe.")

    with factory() as session:
        users = list_users(session, current_user.id)
    for item in users:
        left, middle, right = st.columns([3, 2, 2])
        left.write(item.username)
        middle.write(f"{item.role} · {'ativa' if item.is_active else 'inativa'}")
        if item.id != current_user.id and item.role != "admin":
            with right:
                label = "Desativar" if item.is_active else "Reativar"
                if st.button(label, key=f"toggle_{item.id}"):
                    try:
                        with factory.begin() as session:
                            set_user_active(
                                session,
                                current_user.id,
                                item.id,
                                not item.is_active,
                            )
                        st.rerun()
                    except AuthorizationError:
                        st.error("Sua conta nao tem permissao para administrar usuarios.")
                    except ValueError as exc:
                        st.error(str(exc))
                    except SQLAlchemyError:
                        st.error("Não foi possível atualizar o usuário.")


def _roles_page(factory, current_user: User) -> None:
    st.header("Cargos e mapeamentos")
    st.caption(
        "O sistema não infere equivalências. Cargos sem mapeamento aprovado aparecem "
        "como ‘Não informado’."
    )
    with st.form("canonical_role"):
        name = st.text_input("Novo cargo canônico")
        add = st.form_submit_button("Adicionar cargo")
    if add:
        try:
            with factory.begin() as session:
                add_canonical_role(session, current_user.id, name)
            st.success("Cargo canônico adicionado.")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
        except AuthorizationError:
            st.error("Sua conta nao tem permissao para administrar cargos.")
        except IntegrityError:
            st.error("Não foi possível salvar o cargo.")

    with factory() as session:
        roles = list_roles(session, current_user.id)
        aliases = list_role_aliases(session, current_user.id)
        alias_rows = []
        for alias in aliases:
            canonical = session.get(CanonicalRole, alias.canonical_role_id)
            alias_rows.append({
                "Origem": alias.source_title,
                "Cargo canônico": canonical.name if canonical else "—",
            })
    if not roles:
        st.info("Cadastre os cargos canônicos aprovados antes de mapear rótulos.")
        return
    st.subheader("Cargos canônicos")
    st.dataframe([{"Cargo": role.name} for role in roles], use_container_width=True, hide_index=True)
    if alias_rows:
        st.subheader("Mapeamentos aprovados")
        st.dataframe(alias_rows, use_container_width=True, hide_index=True)
    with st.form("role_alias"):
        source = st.text_input("Rótulo recebido na origem")
        selected_name = st.selectbox("Cargo canônico", [role.name for role in roles])
        add_alias = st.form_submit_button("Mapear rótulo")
    if add_alias:
        try:
            with factory.begin() as session:
                role = session.scalar(select(CanonicalRole).where(CanonicalRole.name == selected_name))
                if role is None:
                    raise ValueError("Cargo canônico não encontrado.")
                add_role_alias(session, current_user.id, source, role.id)
            st.success("Mapeamento adicionado.")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
        except AuthorizationError:
            st.error("Sua conta nao tem permissao para administrar cargos.")
        except IntegrityError:
            st.error("Não foi possível salvar o mapeamento.")


def main() -> None:
    configure_logging()
    st.title("KM")
    if not _database_ready():
        st.stop()
    factory = _session_factory()
    user = _current_user(factory)
    if user is None:
        _login(factory)
        return
    st.sidebar.write(f"**{user.username}** · {user.role}")
    if st.sidebar.button("Sair"):
        st.session_state.pop("km_user_id", None)
        log_operational_event("authentication.logout")
        st.rerun()
    pages = ['Visão geral', 'Medição de contratos', 'Relatórios PDF', 'Atualizações']
    if user.role == "admin":
        pages.extend(["Cargos", "Usuários"])
    page = st.sidebar.radio("Navegação", pages)
    if page == "Visão geral":
        _dashboard(factory, user)
    elif page == 'Medição de contratos':
        _measurement_page()
    elif page == "Relatórios PDF":
        _reports_page(factory, user.id)
    elif page == "Atualizações":
        _jobs_page(factory, user)
    elif page == "Cargos" and user.role == "admin":
        _roles_page(factory, user)
    elif page == "Usuários" and user.role == "admin":
        _users_page(factory, user)


if __name__ == "__main__":
    main()
