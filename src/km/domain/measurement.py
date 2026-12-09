"""Measurement is blocked until detailed rules are approved."""


class MeasurementRulesPendingError(NotImplementedError):
    """No approved business rule is available for measurement."""


def calculate_measurement(*_args: object, **_kwargs: object) -> None:
    raise MeasurementRulesPendingError(
        "Measurement calculation awaits detailed KM business rules."
    )
