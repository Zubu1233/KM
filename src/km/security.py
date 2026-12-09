"""Password hashing and local authentication."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from km.authorization import VALID_USER_ROLES, AuthorizationError, require_active_user
from km.logging_config import log_operational_event, queue_operational_event
from km.persistence.models import User
from km.persistence.repositories import find_user

_ITERATIONS = 600_000
_ALGORITHM = "pbkdf2_sha256"
_MIN_PASSWORD_LENGTH = 12


def hash_password(password: str) -> str:
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise ValueError(f"A senha deve ter ao menos {_MIN_PASSWORD_LENGTH} caracteres.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)
    return f"{_ALGORITHM}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != _ALGORITHM:
            return False
        iterations = int(iterations_text)
        if not 100_000 <= iterations <= 2_000_000:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations)
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = find_user(session, username)
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        log_operational_event("authentication.rejected", warning=True)
        return None
    log_operational_event("authentication.accepted")
    return user


def _insert_user(session: Session, username: str, password: str, role: str) -> User:
    normalized_username = username.strip().casefold()
    if not normalized_username or len(normalized_username) > 128:
        raise ValueError("Informe um nome de usuario valido.")
    if role not in VALID_USER_ROLES:
        raise ValueError("Perfil invalido.")
    if find_user(session, normalized_username):
        raise ValueError("Ja existe um usuario com esse nome.")
    user = User(username=normalized_username, password_hash=hash_password(password), role=role)
    session.add(user)
    session.flush()
    queue_operational_event(session, "user.created")
    return user


def create_initial_admin(session: Session, username: str, password: str) -> User:
    """Bootstrap the first administrator; normal services cannot create admins."""
    existing_admin = session.scalar(select(User.id).where(User.role == "admin").limit(1))
    if existing_admin:
        raise AuthorizationError("Ja existe um administrador.")
    user = _insert_user(session, username, password, "admin")
    queue_operational_event(session, "user.admin_bootstrapped")
    return user


def create_user(
    session: Session,
    actor_id: uuid.UUID,
    username: str,
    password: str,
    role: str,
) -> User:
    require_active_user(session, actor_id, {"admin"})
    if role == "admin":
        raise AuthorizationError("Administradores so podem ser criados pelo bootstrap local.")
    return _insert_user(session, username, password, role)
