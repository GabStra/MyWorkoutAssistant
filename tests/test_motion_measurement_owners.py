"""Shared measurements must remain identical through historical imports."""
from copy import deepcopy

import numpy as np
import pytest

from exercise_motion_pkg import motion_metrics, pose_fidelity, positional_range, rig_playback
from exercise_motion_pkg.contracts import source_pose_digest
from exercise_motion_pkg.fitting.anatomy import motion_geometry, playback_references
from exercise_motion_pkg.fitting.contacts import reach_sampling


def test_measurement_exports():
    for name in ("body_local_head_direction", "body_orientation_axes", "refresh_motion_bounds", "transport_side"):
        assert getattr(motion_metrics, name) is getattr(motion_geometry, name)
    assert positional_range.positional_spans is motion_geometry.positional_spans
    assert rig_playback.playback_reference_samples is playback_references.playback_reference_samples
    assert rig_playback.sample_contact_reach_margins is reach_sampling.sample_contact_reach_margins
    assert pose_fidelity._payload_digest is source_pose_digest._payload_digest
    assert pose_fidelity._canonical_source_pose_sha256 is source_pose_digest._canonical_source_pose_sha256


def test_pose_digest_preserves_authority_and_serialized_values():
    key = pose_fidelity._SOURCE_PHASE_ASSOCIATION_KEY
    token = pose_fidelity._SOURCE_PHASE_ASSOCIATION_AUTHORITY
    plain = {"frames": [{"time": 0.0}]}
    digest = source_pose_digest._canonical_source_pose_sha256(plain)
    payload = {"frames": [{"time": 0.0, key: token}], "sourceVideoSha256": "bound separately"}
    assert source_pose_digest._canonical_source_pose_sha256(deepcopy(payload)) == digest
    payload["frames"][0][key] = True
    assert source_pose_digest._canonical_source_pose_sha256(payload) != digest
    payload["frames"][0]["time"] = float("nan")
    with pytest.raises(ValueError):
        source_pose_digest._canonical_source_pose_sha256(payload)


def test_torso_coordinates_and_bounds_are_independent_of_floor():
    names = ["left_hip", "right_hip", "pelvis", "neck", "head"]
    points = np.array([[[-1., 0, 0], [1., 0, 0], [0., 0, 0], [0., 1, 0], [0., 1, 1]]])
    np.testing.assert_array_equal(motion_geometry.body_local_head_direction(points, names), [[0., 0, 1]])
    assert motion_geometry.body_local_head_direction(points, names[:-1]) is None
    payload = {"frames": [{"joints": dict(zip(names, points[0].tolist()))}], "floor": -1.0}
    motion_geometry.refresh_motion_bounds(payload)
    assert payload["bounds"]["size"] == [2., 1., 1.]
    assert payload["floor"] == -1.0
    side, axis = np.eye(3)[:2]
    assert motion_geometry.transport_side(side, axis, -axis) is None
