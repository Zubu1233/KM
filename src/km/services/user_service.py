"""Authorized user administration operations."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from km.authorization import require_active_user
from km.logging_config import queue_operational_event
from km.persistence.models import User


def list_users(session: Session, actor_id: uuid.UUID) -> list[User]:
    require_active_user(session, actor_id, {"admin"})
    return list(session.scalars(select(User).order_by(User.username)))


def set_user_active(
    session: Session,
    actor_id: uuid.UUID,
    target_id: uuid.UUID,
    is_active: bool,
) -> User:
    require_active_user(session, actor_id, {"admin"})
    target = session.get(User, target_id)
    if target is None:
        raise ValueError("Usuario nao encontrado.")
    if target.role == "admin":
        raise ValueError("A alteracao de contas admin requer o comando local.")
    target.is_active = is_active
    session.flush()
    queue_operational_event(
        session,
        "user.activated" if is_active else "user.deactivated",
    )
    return target
