"""A bar constraint of the simulation is kept unless leaving it out brings the movement back to its input."""
from types import SimpleNamespace

import numpy as np
import pytest

from exercise_motion_v2.contracts import SMPL_NAMES
from exercise_motion_v2.dynamics import simulate


def arms(bend):
    """Joint tracks whose elbows bend from ``bend`` degrees to straight and back."""
    angle = np.radians(np.linspace(bend, 180., 40))
    tracks = {name: np.zeros((40, 3)) for name in SMPL_NAMES}
    tracks["neck"][:, 1] = .5
    for side in ("left", "right"):
        tracks[f"{side}_elbow"][:, 0] = .3
        tracks[f"{side}_wrist"] = tracks[f"{side}_elbow"] + .3 * np.stack(
            (-np.cos(angle), np.sin(angle), np.zeros(40)), axis=1)
    return tracks


@pytest.mark.parametrize("culprit, dropped", [(None, []), ("arm_plane", ["arm_plane"]), ("neither", [])])
def test_only_the_constraint_that_straightens_the_arms_is_dropped(monkeypatch, culprit, dropped):
    wanted, straight = arms(40.), arms(175.)

    def build(*args):
        spec = args[4]
        return SimpleNamespace(spec=spec, axes=None), wanted, 30., []

    def reference(M, targets, *args, **kwargs):
        broken = culprit == "neither" or culprit in M.spec
        return {"J": straight if broken else wanted}

    monkeypatch.setattr(simulate, "build", build)
    monkeypatch.setattr(simulate, "build_reference", reference)
    spec = {"arm_plane": (2, 0.), "bar_axis": [0, 0, 1], "objects": []}
    *_, record = simulate.retargeted(None, None, (), None, spec, (), None, 0., set())
    assert record["dropped"] == dropped
    assert set(spec) == {"arm_plane", "bar_axis", "objects"} - set(dropped)
