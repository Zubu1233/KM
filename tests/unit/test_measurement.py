import pytest

from km.domain.measurement import MeasurementRulesPendingError, calculate_measurement


def test_measurement_does_not_apply_undocumented_rules():
    with pytest.raises(MeasurementRulesPendingError, match="detailed"):
        calculate_measurement([])
