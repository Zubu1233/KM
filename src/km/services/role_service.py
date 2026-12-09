"""Maintain canonical roles and reviewed aliases."""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from km.authorization import require_active_user
from km.domain.roles import normalize_role_label
from km.logging_config import queue_operational_event
from km.persistence.models import CanonicalRole, RoleAlias
from km.persistence.repositories import list_roles as _list_roles


def list_roles(session: Session, actor_id: uuid.UUID) -> list[CanonicalRole]:
    require_active_user(session, actor_id)
    return _list_roles(session)


def list_role_aliases(session: Session, actor_id: uuid.UUID) -> list[RoleAlias]:
    require_active_user(session, actor_id)
    return list(
        session.scalars(
            select(RoleAlias)
            .where(RoleAlias.is_active.is_(True))
            .order_by(RoleAlias.source_title)
        )
    )


def add_canonical_role(session: Session, actor_id: uuid.UUID, name: str) -> CanonicalRole:
    require_active_user(session, actor_id, {"admin"})
    label = name.strip()
    normalized = normalize_role_label(label)
    if not normalized:
        raise ValueError("Informe o nome do cargo canonico.")
    exists = session.scalar(select(CanonicalRole.id).where(CanonicalRole.normalized_name == normalized))
    if exists:
        raise ValueError("Esse cargo canonico ja existe.")
    role = CanonicalRole(name=label, normalized_name=normalized)
    session.add(role)
    session.flush()
    queue_operational_event(session, "role.created")
    return role


def add_role_alias(
    session: Session,
    actor_id: uuid.UUID,
    source_title: str,
    canonical_role_id: uuid.UUID,
) -> RoleAlias:
    require_active_user(session, actor_id, {"admin"})
    label = source_title.strip()
    normalized = normalize_role_label(label)
    if not normalized:
        raise ValueError("Informe o cargo recebido na origem.")
    exists = session.scalar(select(RoleAlias.id).where(RoleAlias.normalized_source == normalized))
    if exists:
        raise ValueError("Esse rotulo de origem ja esta mapeado.")
    canonical_role = session.get(CanonicalRole, canonical_role_id)
    if canonical_role is None or not canonical_role.is_active:
        raise ValueError("Cargo canonico nao encontrado ou inativo.")
    alias = RoleAlias(
        source_title=label,
        normalized_source=normalized,
        canonical_role_id=canonical_role.id,
    )
    session.add(alias)
    session.flush()
    queue_operational_event(session, "role.alias_created")
    return alias
