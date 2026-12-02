from copy import deepcopy
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import FixedRig
from exercise_motion_pkg.source_initialization import source_initialized_candidate


def candidate():
    fixture = json.loads((Path(__file__).parent / "fixtures" /
                          "sequence_stabilization_stance.json").read_text())
    names = list(fixture["joints"])
    points = np.tile(list(fixture["joints"].values()), (4, 1, 1))
    rig = FixedRig(points, names)
    source_q = rig.initial.copy()
    source_q[:, 0] += np.linspace(0., .02, 4)
    source_q[:, rig.slots[names.index("left_elbow")]] += .1
    source = rig.decode(source_q)
    frames = [{"joints": dict(zip(names, row.tolist())),
               "sourceJoints": dict(zip(names, source[i].tolist())),
               "controlledArticulationReferenceJoints": dict(zip(names, row.tolist()))}
              for i, row in enumerate(points)]
    return {"jointNames": names, "frames": frames, "fps": 30.,
            "fixedRig": {"offsets": rig.offsets.tolist(),
                         "coordinates": rig.initial.tolist()},
            "sourceFootSupportEvidence": {"unchangedObservation": 1}}


def test_source_seed_moves_root_and_upper_body_without_rewriting_authority():
    original = candidate()
    before = deepcopy(original)
    result = source_initialized_candidate(original)
    assert original == before
    assert result["fixedRig"]["offsets"] == original["fixedRig"]["offsets"]
    assert result["sourceFootSupportEvidence"] == original["sourceFootSupportEvidence"]
    assert result["fixedRig"]["coordinates"] != original["fixedRig"]["coordinates"]
    for old, new in zip(original["frames"], result["frames"]):
        assert new["sourceJoints"] == old["sourceJoints"]
        assert new["controlledArticulationReferenceJoints"] == old[
            "controlledArticulationReferenceJoints"]
        # Re-encoding the source on retained offsets is an approximation, not
        # permission to replace those offsets with a newly reconstructed rig.
        np.testing.assert_allclose(list(new["joints"].values()),
                                   list(old["sourceJoints"].values()), atol=1e-5)
    assert (result["frames"][0]["joints"]["left_wrist"] !=
            original["frames"][0]["joints"]["left_wrist"])


def test_source_seed_refuses_conditioned_fallback():
    original = candidate()
    del original["frames"][1]["sourceJoints"]
    with pytest.raises(ValueError, match="requires sourceJoints"):
        source_initialized_candidate(original)
