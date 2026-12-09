"""Database-backed authorization helpers for application services."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy.orm import Session

from km.persistence.models import User

VALID_USER_ROLES = frozenset({"admin", "operator", "reader"})


class AuthorizationError(PermissionError):
    """Raised when an actor is missing, inactive, or lacks a required role."""


def require_active_user(
    session: Session,
    actor_id: uuid.UUID,
    allowed_roles: Collection[str] | None = None,
) -> User:
    actor = session.get(User, actor_id)
    if actor is None or not actor.is_active or actor.role not in VALID_USER_ROLES:
        raise AuthorizationError("Acesso negado.")
    if allowed_roles is not None and actor.role not in allowed_roles:
        raise AuthorizationError("Acesso negado.")
    return actor
