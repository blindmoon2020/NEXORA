from nexora.testing.recovery_metrics import _percentile


def test_percentile_interpolates_and_handles_empty_samples():
    assert _percentile([], 95) is None
    assert _percentile([10.0], 99) == 10.0
    assert _percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert _percentile([1.0, 2.0, 3.0, 4.0], 95) == 3.85
