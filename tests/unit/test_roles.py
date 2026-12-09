from km.domain.roles import normalize_role_label
from km.services.role_service import add_canonical_role, add_role_alias


def test_role_normalization_is_case_and_whitespace_insensitive():
    label = "  T" + chr(0x00C9) + "CNICO   DE CAMPO "
    expected = "t" + chr(0x00E9) + "cnico de campo"
    assert normalize_role_label(label) == expected


def test_canonical_role_and_alias_are_persistable(session, admin):
    name = "T" + chr(0x00E9) + "cnico"
    role = add_canonical_role(session, admin.id, name)
    alias = add_role_alias(session, admin.id, "Tec. Campo", role.id)
    session.flush()
    assert alias.canonical_role_id == role.id


def test_duplicate_normalized_canonical_role_is_rejected(session, admin):
    add_canonical_role(session, admin.id, "Operador")
    try:
        add_canonical_role(session, admin.id, "  OPERADOR ")
    except ValueError:
        pass
    else:
        raise AssertionError("Duplicate role was accepted")
