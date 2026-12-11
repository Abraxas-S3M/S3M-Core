from src.medical.rpm.personal_baseline_drift import DriftConfig, detect


def test_sustained_rise_detected_against_personal_baseline():
    vals = [128, 130, 127, 129, 131, 128, 130, 129, 128, 130] + [136, 137, 138, 137, 139, 138]
    res = detect(vals, DriftConfig(min_baseline=7))
    kinds = {a.kind for a in res.alerts}
    assert "sustained_rise" in kinds or "spike_high" in kinds


def test_stable_series_no_alerts_and_insufficient_baseline_flag():
    assert detect([120, 121, 119, 120, 121, 120, 119, 120, 121, 120]).alerts == []
    assert detect([120, 121, 122]).insufficient_baseline


def test_absolute_threshold_independent_of_baseline():
    res = detect([150] * 10, DriftConfig(abs_high=140))
    assert any(a.kind == "absolute_high" for a in res.alerts)
