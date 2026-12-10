import copy
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.controlled_motion import apply_canonical_stance_targets
from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices


def _case():
    names = [
        "left_hip", "left_knee", "left_ankle", "left_foot",
        "right_hip", "right_knee", "right_ankle", "right_foot",
        "left_shoulder", "right_shoulder",
    ]
    row = np.asarray([
        [-0.2, 1.0, 0.0], [-0.2, 0.55, 0.0], [-0.2, 0.12, 0.0],
        [-0.02, 0.08, 0.0], [0.2, 1.0, 0.0], [0.2, 0.55, 0.0],
        [0.2, 0.12, 0.0], [0.38, 0.08, 0.0], [-0.25, 1.4, 0.0],
        [0.25, 1.4, 0.0],
    ])
    targets = np.repeat(row[None, :, :], 3, axis=0)
    frames = [{
        "sourceTimeSec": float(index) / 30.,
        "joints": dict(zip(names, targets[index].tolist())),
        "boneSides": {
            "left_ankle->left_foot": [0., 0., 1.],
            "right_ankle->right_foot": [0., 0., -1.],
        },
    } for index in range(len(targets))]
    geometry_fixture = json.loads((
        Path(__file__).parent / "fixtures/native_foot_geometry_v1.json"
    ).read_text(encoding="utf-8"))
    payload = {
        "jointNames": names,
        "frames": frames,
        "canonicalExecution": {"stance": "stationary_bilateral"},
        "renderFloorY": 0.0,
        "nativeFootGeometry": geometry_fixture["reference"],
        "sourceFootSupportEvidence": {
            "contacts": [{"jointName": "left_foot", "contactState": "toe_only"}],
            "supportContacts": [],
        },
    }
    return names, targets, payload


def test_inferred_toe_anchor_places_native_shoe_on_floor_and_respects_owned_targets():
    names, targets, payload = _case()
    original_targets = targets.copy()
    original_contacts = copy.deepcopy(payload["sourceFootSupportEvidence"])
    active_right_track = {"episodes": [{"kind": "native_material"}],
                          "active": np.ones(len(targets), dtype=bool)}
    original_track = copy.deepcopy(active_right_track)
    pinned = np.zeros(targets.shape[:2], dtype=bool)
    left_toe = names.index("left_foot")
    pinned[:, left_toe] = True  # Canonical toe-only target; ankle remains free.

    result = apply_canonical_stance_targets(
        payload, targets, names, pinned,
        native_foot_tracks={"right": active_right_track},
    )

    right_toe = names.index("right_foot")
    left_ankle = names.index("left_ankle")
    np.testing.assert_array_equal(targets, original_targets)
    np.testing.assert_allclose(result[:, left_toe, (0, 2)],
                               original_targets[:, left_toe, (0, 2)])
    assert np.all(result[:, left_toe, 1] > 0.)  # Toe joint is above the floor.
    np.testing.assert_allclose(
        result[:, left_toe] - result[:, left_ankle],
        original_targets[:, left_toe] - original_targets[:, left_ankle],
        atol=1e-12,
    )
    np.testing.assert_array_equal(result[:, right_toe], original_targets[:, right_toe])

    from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes

    axes = resolved_foot_side_axes(result, names, payload["frames"])
    scale = foot_scale_from_pose(result[0], names)
    native = payload["nativeFootGeometry"]["sides"]["left"]
    for frame in range(len(result)):
        vertices = shoe_vertices(
            result[frame, left_ankle], result[frame, left_toe],
            axes["left"][frame], None, scale, native_geometry=native)
        assert float(vertices[:, 1].min()) == pytest.approx(0., abs=1e-9)

    # A full-sole evidence state also owns the target pair, even without a
    # native material track.
    payload["sourceFootSupportEvidence"]["_fitFrameFootPatchStatesBySide"] = {
        "left": ["full_sole"] * len(targets),
        "right": ["unknown"] * len(targets),
    }
    full_sole_contacts = copy.deepcopy(payload["sourceFootSupportEvidence"])
    full_sole_result = apply_canonical_stance_targets(
        payload, targets, names, pinned,
        native_foot_tracks={"right": active_right_track},
    )
    np.testing.assert_array_equal(full_sole_result, original_targets)

    # An explicit ankle+toe pair owns its original non-floor target in full.
    explicit_pair = np.zeros_like(pinned)
    explicit_pair[:, names.index("left_ankle")] = True
    explicit_pair[:, left_toe] = True
    explicit_result = apply_canonical_stance_targets(
        payload, targets, names, explicit_pair,
        native_foot_tracks={"right": active_right_track},
    )
    np.testing.assert_array_equal(explicit_result, original_targets)
    assert payload["sourceFootSupportEvidence"] == full_sole_contacts
    assert original_contacts["contacts"] == payload["sourceFootSupportEvidence"]["contacts"]
    assert np.array_equal(active_right_track["active"], original_track["active"])
    assert active_right_track["episodes"] == original_track["episodes"]


def test_inferred_material_height_and_model_planar_rows_have_independent_ownership():
    from exercise_motion_pkg.contact_interpolation import (
        build_native_foot_contact_tracks, native_height_material_plane_residuals,
    )
    from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
    from exercise_motion_pkg.sequence_stabilization import (
        fit_contact_mask, model_intent_planar_mask, stance_contact_residuals,
    )

    names, points, item = _case()
    item.update(groundContactMode="continuous", sourceFootSupportEvidence={})
    axes = resolved_foot_side_axes(points, names, item["frames"])
    geometry = item["nativeFootGeometry"]
    scale = foot_scale_from_pose(points[0], names)
    ankle, toe = (names.index(name) for name in ("left_ankle", "left_foot"))
    vertices = shoe_vertices(points[0, ankle], points[0, toe], axes["left"][0],
                             None, scale, native_geometry=geometry["sides"]["left"])
    floor = float(vertices[:, 1].min()) - .01
    keys = {"left": {0: {"regionRole": "full_sole"}, 2: {"regionRole": "full_sole"}}}
    model_xyz = fit_contact_mask(item, names, 3, support_evidence={})
    source_xyz = fit_contact_mask(
        item, names, 3, support_evidence={}, include_model_intent=False)

    def bind(pins, evidence=None):
        return build_native_foot_contact_tracks(
            {"jointNames": names}, points, pins, axes, evidence or {}, geometry,
            floor=floor, inferred_floor_keys=keys)

    assert not bind(model_xyz)[1].any()
    tracks, owned = bind(source_xyz)
    np.testing.assert_array_equal(owned[:, toe], [True, False, True])
    protected_xyz = source_xyz.copy()
    protected_xyz[0, ankle] = True
    _, protected_owned = bind(protected_xyz)
    np.testing.assert_array_equal(protected_owned[:, toe], [False, False, True])
    _, airborne_owned = bind(source_xyz, {
        "_fitFrameFootPatchStatesBySide": {"left": ["airborne", "unknown", "unknown"]},
    })
    np.testing.assert_array_equal(airborne_owned[:, toe], [False, False, True])
    assert all(ep["mode"] == "verticalOnly" and "targetWorld" not in ep
               for ep in tracks["left"]["episodes"])
    planar = model_intent_planar_mask(item, names, 3, tracks, support_evidence={})
    assert planar[:, toe].all()
    seed = points.copy()
    seed[[0, 2], ankle, 1] -= .01
    seed[[0, 2], toe, 1] -= .01
    cursors = [0., .5, 1., 1.5, 2., 2.5]
    samples = seed[[0, 0, 1, 1, 2, 2]]
    sample_axes = {side: values[[0, 0, 1, 1, 2, 2]] for side, values in axes.items()}
    _, metrics = native_height_material_plane_residuals(
        samples, names, tracks, cursors, side_axes=sample_axes,
        native_geometry=geometry, foot_scale=scale, wrap=True, return_metrics=True)
    assert metrics["sampleCount"] == 2  # Neither gap nor unverified seam is owned.
    assert metrics["maximumErrorMeters"] < 1e-10
    assert not stance_contact_residuals(
        seed, points, source_xyz, planar, points[0]).any()
