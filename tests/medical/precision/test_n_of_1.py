from src.medical.precision.n_of_1 import to_personal_fit, update


def test_n_of_1_posterior_moves_toward_personal_data():
    est = update(prior_mean=-5, prior_sd=4, before=[150, 148, 152, 149, 151], after=[138, 137, 140, 136, 139],
                 measurement_sd=6, lower_is_better=True)
    assert est.mean < -5 and est.prob_benefit > 0.95
    assert to_personal_fit(est) > 0.9


def test_n_of_1_no_effect_stays_uncertain():
    est = update(0, 4, [140, 141, 139], [140, 141, 139], measurement_sd=6)
    assert 0.4 < est.prob_benefit < 0.6
