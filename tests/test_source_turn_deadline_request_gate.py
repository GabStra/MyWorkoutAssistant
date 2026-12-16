from exercise_motion_pkg.bake_and_rank import remaining_budget_cannot_complete_request as cannot


def test_request_is_refused_only_below_the_fastest_observed_success():
    assert cannot(10.0, 42.0) is True
    assert cannot(42.0, 42.0) is False
    assert cannot(300.0, 42.0) is False


def test_no_observation_means_no_basis_to_refuse():
    assert cannot(0.5, None) is False
