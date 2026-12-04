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


def test_source_seed_publishes_immutable_full_fk_material_axes():
    from exercise_motion_pkg.native_material_frames import material_axes

    original = candidate()
    names = original["jointNames"]
    points = np.asarray([[f["joints"][n] for n in names]
                         for f in original["frames"]])
    rig = FixedRig(points, names)
    original["fixedRig"].update(
        jointNames=names, parents=list(rig.parents), order=list(rig.order),
        rotationJointNames=[names[j] for j in rig.active])
    # Deliberately different side calibrations: publication is not permission
    # to mirror an unobserved side or erase source-supported asymmetry.
    sides = {}
    for side, axis in (("left", [1., 0., 0.]), ("right", [1., .2, 0.])):
        key = f"{side}_ankle->{side}_foot"
        sides[key] = [axis] * len(points)
        for frame in original["frames"]:
            frame.setdefault("boneSides", {})[key] = axis.copy()
    original["fixedRig"]["materialFrames"] = {
        "version": 1, "referenceCoordinates": rig.initial.tolist(),
        "referenceBoneSides": sides,
    }
    source_q = rig.initial.copy()
    slot = rig.slots[names.index("left_ankle")]
    source_q[:, slot:slot + 3] += [0., .3, .2]
    for frame, row in zip(original["frames"], rig.decode(source_q)):
        frame["sourceJoints"] = dict(zip(names, row.tolist()))
    before = deepcopy(original)
    result = source_initialized_candidate(original)
    expected = material_axes(result["fixedRig"], np.arange(len(points)))
    assert original == before
    assert result["fixedRig"]["materialFrames"] == before["fixedRig"]["materialFrames"]
    assert result["sourceFootSupportEvidence"] == before["sourceFootSupportEvidence"]
    for side in ("left", "right"):
        key = f"{side}_ankle->{side}_foot"
        np.testing.assert_allclose(
            [f["boneSides"][key] for f in result["frames"]], expected[side],
            atol=1e-10)
        np.testing.assert_allclose(
            [f["shoeOrientation"][side]["side"] for f in result["frames"]],
            expected[side], atol=1e-10)
