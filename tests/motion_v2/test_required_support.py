import numpy as np

from exercise_motion_v2.physics import clearance


def test_a_required_support_the_drawn_body_does_not_rest_on_is_refused(monkeypatch):
    class Body:
        def __len__(self):
            return 3

        def frame(self, t):
            triangle = np.array([[0, .3, 0], [.01, .3, 0], [0, .3, .01]])
            faces = np.array([[0, 1, 2]])
            return {"left_wrist": (triangle, faces), "right_wrist": (triangle + [0, .2, 0], faces)}

    monkeypatch.setattr(clearance, "load_movement", lambda payload: (Body(), 0.29, []))

    either, = clearance.required_support_checks({}, (("hand", "either", "floor"),))
    both, = clearance.required_support_checks({}, (("hand", "both", "floor"),))
    bench, = clearance.required_support_checks({}, (("hand", "either", "bench"),))

    assert either.passed and not both.passed
    assert not bench.passed and bench.value == 1.
