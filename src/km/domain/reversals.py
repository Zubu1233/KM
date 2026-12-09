"""Reversals are blocked until detailed rules are approved."""
from .measurement import MeasurementRulesPendingError


def apply_reversals(*_args: object, **_kwargs: object) -> None:
    raise MeasurementRulesPendingError(
        "Reversal handling is not specified yet."
    )
