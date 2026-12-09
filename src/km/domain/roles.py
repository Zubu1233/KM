"""Technical label normalization; role equivalence requires an approved mapping."""
import re
import unicodedata


def normalize_role_label(value: str | None) -> str:
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    return re.sub(r"\s+", " ", normalized)
