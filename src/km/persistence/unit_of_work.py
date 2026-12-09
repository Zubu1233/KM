"""Compatibility import for explicit transaction scopes."""
from km.persistence.database import session_scope

__all__ = ["session_scope"]
