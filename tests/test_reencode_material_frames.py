"""Re-encoding must not treat a native shoe's axial rotation as a gauge."""
import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.native_material_frames import world_rotations
from test_controlled_motion import _articulation_rig, _null_space_twist_coordinates


@pytest.mark.parametrize("side,axis", [
    ("left", [0., 1., 0.]), ("right", [.3, -.4, .5]),
])
def test_reencode_preserves_moving_material_frame_and_removes_unrelated_gauge(side, axis):
    names = ["pelvis", "spine1", "spine2", f"{side}_foot"]
    offsets = [[0., 0., 0.], [0., .2, 0.], [0., .2, 0.], axis]
    reference = np.zeros((9, 15))
    rig = _articulation_rig(names, [-1, 0, 1, 0], offsets, reference)
    candidate = _null_space_twist_coordinates(reference, np.deg2rad(40.))
    # Genuine, changing material twist: joint centers cannot observe it.
    direction = np.asarray(axis) / np.linalg.norm(axis)
    candidate[:, 12:] = np.linspace(-.4, .6, 9)[:, None] * direction
    corrected, receipt = motion.source_guided_local_articulation_reencode(
        candidate, rig, reference, cyclic=False)
    assert receipt["applied"], receipt
    description = dict(jointNames=names, parents=rig.parents, order=rig.order,
                       rotationJointNames=names, coordinates=candidate)
    before = world_rotations(description, candidate)[3]
    after = world_rotations(description, corrected)[3]
    np.testing.assert_allclose(after, before, atol=2e-6, rtol=0.)
    np.testing.assert_allclose(rig.decode(corrected), rig.decode(candidate), atol=1e-5)
    assert np.linalg.norm(after[-1] - after[0]) > .5
    assert receipt["metricsAfter"]["maxExcessDegrees"] < receipt["metricsBefore"]["maxExcessDegrees"]


def test_reencode_keeps_source_owned_material_rotation():
    reference = np.zeros((9, 12))
    reference[4, 10] = .7
    reference[5, 10] = -.7
    rig = _articulation_rig(
        ["pelvis", "right_ankle", "right_foot"], [-1, 0, 1],
        [[0., 0., 0.], [0., -.4, 0.], [0., .2, 0.]], reference)
    corrected, receipt = motion.source_guided_local_articulation_reencode(reference, rig)
    assert not receipt["applied"]
    np.testing.assert_array_equal(corrected, reference)


def test_reencode_rejects_joint_preserving_material_loss(monkeypatch):
    from types import SimpleNamespace
    reference = np.zeros((9, 15))
    rig = _articulation_rig(
        ["pelvis", "spine1", "spine2", "right_foot"], [-1, 0, 1, 0],
        [[0., 0., 0.], [0., .2, 0.], [0., .2, 0.], [0., .2, 0.]], reference)
    candidate = _null_space_twist_coordinates(reference, .7)
    candidate[:, 13] = .5
    # A position-only solve could return the source while destroying shoe roll.
    monkeypatch.setattr(motion, "least_squares",
                        lambda residual, seed, **kwargs: SimpleNamespace(x=seed))
    corrected, receipt = motion.source_guided_local_articulation_reencode(candidate, rig)
    assert receipt["maximumWorldDeviationMeters"] < 1e-12
    assert receipt["reason"] == "material_frame_deviation_exceeds_tolerance"
    np.testing.assert_array_equal(corrected, candidate)


def test_retained_reencode_production_consumer():
    """Opt-in exact retained zero-evaluation consumer; no optimizer/reconstruction."""
    import copy
    import json
    import os
    from pathlib import Path
    from exercise_motion_pkg.contact_interpolation import ContactFootIKUnreachable
    from exercise_motion_pkg.native_material_frames import material_axes
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig

    directory = os.environ.get("REENCODE_MATERIAL_REPLAY")
    if not directory:
        pytest.skip("requires retained production captures")
    directory = Path(directory)

    def load(name):
        return json.loads((directory / name).read_text(encoding="utf-8"))

    initial = load("transition-candidate-plane-owned-transition-clearance-8.json")["export_payload"]
    old = load("capture-zero-evaluation-rejected-0.json")["candidate"]
    new_capture = load("material-preserved-zero-evaluation-rejected-0.json")
    new = new_capture["candidate"]
    base = initial["fixedRig"]
    old_rig = {**base, **old["fixedRig"]}
    new_rig = {**base, **new["fixedRig"]}
    cursors = np.arange(len(base["coordinates"]) * 4) / 4

    def failures(rig):
        try:
            sample_rig(rig, cursors, wrap=True)
            return 0
        except ContactFootIKUnreachable as error:
            return len(error.samples)

    counts = dict(initial=failures(base), old=failures(old_rig), new=failures(new_rig))
    negative = copy.deepcopy(base)
    for side in ("left", "right"):
        negative["contactFootTracks"][side]["sideAxes"] = old_rig["contactFootTracks"][side]["sideAxes"]
    counts["oldAxesOnly"] = failures(negative)
    assert counts == dict(initial=0, old=130, new=0, oldAxesOnly=112)
    assert new_capture["report"]["localArticulationReencode"]["applied"]
    assert new_rig["materialFrames"] == base["materialFrames"]
    axes_before = material_axes(base, np.arange(len(base["coordinates"])))
    axes_after = material_axes(new_rig, np.arange(len(base["coordinates"])))
    for side in axes_before:
        np.testing.assert_allclose(axes_after[side], axes_before[side], atol=2e-6, rtol=0.)
    world_delta = np.linalg.norm(
        decode_rig(new_rig, np.asarray(new_rig["coordinates"])) -
        decode_rig(base, np.asarray(base["coordinates"])), axis=-1).max()
    assert world_delta < 1e-4
    print({"quarterFrameUnreachableCounts": counts, "maximumWorldDeviationMeters": world_delta})


def test_canonical_material_mirror_handles_one_sided_ray_nonfoot_support():
    from exercise_motion_pkg.native_material_frames import (
        apply_canonical_material_reference_mirror,
        material_axes,
    )

    names = ["pelvis", "left_hip", "right_hip", "left_knee", "right_knee",
             "left_ankle", "right_ankle", "left_foot", "right_foot"]
    parents = [-1, 0, 0, 1, 2, 3, 4, 5, 6]
    offsets = [
        [0., 0., 0.],
        [-.1, -.1, 0.], [.1, -.1, 0.],
        [0., -.4, 0.], [0., -.4, 0.],
        [0., -.4, 0.], [0., -.4, 0.],
        [0., -.04, .14], [0., -.04, .14],
    ]
    count = 6
    current = np.zeros((count, 3 + 3 * len(names)), dtype=float)
    current[:, 1] = 1.0
    # Give reference coordinates an asymmetric twist on right_foot while current is mirrored.
    reference = current.copy()
    rf_slot = 3 + 3 * names.index("right_foot")
    reference[:, rf_slot + 2] = 0.45
    rig = {
        "jointNames": names,
        "parents": parents,
        "order": list(range(len(names))),
        "rotationJointNames": list(names),
        "offsets": offsets,
        "coordinates": current.tolist(),
        "materialFrames": {
            "version": 1,
            "referenceCoordinates": reference.tolist(),
            "referenceBoneSides": {
                "left_ankle->left_foot": [[1., 0., 0.]] * count,
                "right_ankle->right_foot": [[1., 0., 0.]] * count,
            },
            "stationaryLocalBindings": {},
        },
    }
    support_evidence = {
        "footPatchEvidence": {
            "feet": {
                "left": {"rayObservations": [{"frame": 0}]},
                "right": {"rayObservations": []},
            }
        }
    }
    changed = apply_canonical_material_reference_mirror(
        rig, {}, {"legs": "mirrored"}, support_evidence=support_evidence,
    )
    assert changed is True
    axes = material_axes(rig, np.arange(count), coordinates=current)
    # Right side axis mirrors left ([+1, 0, 0] -> axial mirror [+1, 0, 0]).
    np.testing.assert_allclose(axes["right"], axes["left"], atol=1e-6)
