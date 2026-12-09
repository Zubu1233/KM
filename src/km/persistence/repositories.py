"""Consultas de leitura compartilhadas pela interface."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from km.persistence.models import CanonicalRole, Job, RoleAlias, User


def find_user(session: Session, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == username.strip().casefold()))


def list_jobs(session: Session, limit: int = 100) -> list[Job]:
    return list(session.scalars(select(Job).order_by(Job.requested_at.desc()).limit(limit)))


def list_roles(session: Session) -> list[CanonicalRole]:
    return list(session.scalars(select(CanonicalRole).where(CanonicalRole.is_active.is_(True)).order_by(CanonicalRole.name)))


def list_aliases(session: Session) -> list[RoleAlias]:
    return list(session.scalars(select(RoleAlias).where(RoleAlias.is_active.is_(True)).order_by(RoleAlias.source_title)))
