import pytest

from km.authorization import AuthorizationError
from km.security import (
    authenticate,
    create_initial_admin,
    create_user,
    hash_password,
    verify_password,
)


def test_password_hash_is_salted_and_verifiable():
    first = hash_password("a-long-test-password")
    second = hash_password("a-long-test-password")
    assert first != second
    assert verify_password("a-long-test-password", first)
    assert not verify_password("wrong-password", first)


def test_password_policy_rejects_short_password():
    try:
        hash_password("short")
    except ValueError as exc:
        assert "12 caracteres" in str(exc)
    else:
        raise AssertionError("Senha curta foi aceita")


def test_authentication_respects_active_flag(session, admin):
    user = create_user(session, admin.id, "Operator", "a-long-test-password", "operator")
    session.flush()
    assert authenticate(session, "operator", "a-long-test-password").id == user.id
    assert authenticate(session, "operator", "wrong-password") is None
    user.is_active = False
    assert authenticate(session, "operator", "a-long-test-password") is None


def test_admin_bootstrap_only_works_when_no_admin_exists(session, admin):
    with pytest.raises(AuthorizationError):
        create_initial_admin(session, "second-admin", "another-admin-password")


def test_regular_user_cannot_create_an_admin(session, admin):
    operator = create_user(session, admin.id, "operator", "a-long-test-password", "operator")
    with pytest.raises(AuthorizationError):
        create_user(session, operator.id, "intruder", "another-long-password", "reader")
    with pytest.raises(AuthorizationError):
        create_user(session, admin.id, "second-admin", "another-long-password", "admin")
