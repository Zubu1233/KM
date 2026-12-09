"""Redact credential-like data before writing application logs."""

import re

_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_-]?key)\b(\s*[:=]\s*)[^\s,;]+"
)
_BEARER_TOKEN = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+[^\s,;]+")
_DATABASE_URL = re.compile(r"(?i)postgres(?:ql)?(?:\+\w+)?://[^\s,;]+")


def sanitize_log_message(message: str) -> str:
    safe = _DATABASE_URL.sub("[REDACTED_DATABASE_URL]", message)
    safe = _BEARER_TOKEN.sub("authorization: Bearer [REDACTED]", safe)
    safe = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", safe)
    return safe[:1000]
