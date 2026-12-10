"""Whole-native nonpenetration on bound body-surface support planes."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_body_surface_geometry import _poses

from exercise_motion_pkg.body_surface_geometry import (
    bind_body_surface_contact_to_plane,
    body_surface_primitive_meshes,
    evaluate_contact_patch,
    native_min_signed_distance,
)
from exercise_motion_pkg.support_geometry import (
    TOLERANCE_METERS,
    _body_surface_contact_residuals,
    geometry_errors,
)


_SHA = "a" * 64
_PRIMITIVES = (
    "wearSphere:left_knee",
    "wearSegment:left_knee->left_ankle",
    "wearSphere:left_shoulder",
)


def _single_frame():
    names, points = _poses()
    return names, points[:1]


def _record(primitive_id, mode, triangle_index, barycentric, estimate):
    return {
        "schemaVersion": 1,
        "contactId": "native-nonpenetration",
        "bodyRegion": {"name": "knee", "side": "left"},
        "contactMode": mode,
        "sourceEvidence": {
            "sourceVideoSha256": _SHA,
            "sourcePosePayloadSha256": _SHA,
            "sourceFrameClockReceiptSha256": _SHA,
            "observations": [{
                "sampleId": "sample-0",
                "sourceTimeSec": 0.,
                "sourcePoseFrameIndex": 0,
                "sourceFrameIndex": 0,
                "sourceFps": 30.,
                "contactState": "direct_contact",
                "visible": True,
                "surfaceId": "mat",
            }],
        },
        "patchBinding": {
            "primitiveId": primitive_id,
            "points": [{"triangleIndex": int(triangle_index),
                        "barycentric": list(barycentric)}],
        },
        "surfaceEstimate": estimate,
        "geometryProvenance": {"kind": "inferred"},
    }


def _nonparallel_support(vertices, triangles):
    """Deterministic native support-facing, nonparallel plane and facet."""
    best = None
    for index, triangle in enumerate(triangles):
        corners = vertices[triangle]
        face = np.cross(corners[1] - corners[0], corners[2] - corners[0])
        length = float(np.linalg.norm(face))
        if length <= 1e-9:
            continue
        outward = face / length
        axis = np.eye(3)[int(np.argmin(np.abs(outward)))]
        tangent = np.cross(outward, axis)
        tangent /= np.linalg.norm(tangent)
        normal = -outward + 2. * tangent
        normal /= np.linalg.norm(normal)
        signed = corners @ normal
        spread = float(signed.mean() - signed.min())
        if best is None or spread > best[0]:
            best = (spread, index, normal, float(signed.mean()))
    assert best is not None and best[0] > TOLERANCE_METERS
    return best[1], best[2], best[3], best[0]


def _tangent_frame(normal):
    axis = np.eye(3)[int(np.argmin(np.abs(normal)))]
    first = np.cross(normal, axis)
    first /= np.linalg.norm(first)
    return first, np.cross(normal, first)


def _plane_polygon(normal, offset, first, second, low, high):
    corners = [(low[0], low[1]), (high[0], low[1]),
               (high[0], high[1]), (low[0], high[1])]
    origin = offset * normal
    return np.asarray([origin + u * first + v * second for u, v in corners])


def _projected_triangle(vertices, triangle, normal, first, second):
    projected = np.stack((vertices[triangle] @ first, vertices[triangle] @ second), axis=1)
    return projected.min(axis=0), projected.max(axis=0)


@pytest.mark.parametrize("primitive_id", _PRIMITIVES)
@pytest.mark.parametrize("mode", ["stationary", "sliding"])
def test_centroid_binding_penetration_is_rejected(primitive_id, mode):
    names, points = _single_frame()
    meshes = body_surface_primitive_meshes(points, names)
    mesh = meshes[primitive_id]
    triangle, normal, offset, spread = _nonparallel_support(
        mesh["vertices"][0], mesh["triangles"])
    # Control: the provided plane is not world-up and the centroid binding is
    # nonparallel, so its lower native vertices must penetrate after the bind.
    assert abs(normal[1]) < .99
    estimate = {"normal": normal.tolist(), "offsetMeters": offset}
    record = _record(primitive_id, mode, triangle, [1. / 3.] * 3, estimate)
    sampled = evaluate_contact_patch(meshes, record["patchBinding"])
    assert abs(float(sampled[0, 0] @ normal) - offset) < 1e-9

    residuals = geometry_errors(points, names, {"bodySurfaceContacts": [record]})
    assert np.min(residuals) < -TOLERANCE_METERS


@pytest.mark.parametrize("primitive_id", _PRIMITIVES)
def test_extremal_binding_fit_leaves_no_native_penetration(primitive_id):
    names, points = _single_frame()
    meshes = body_surface_primitive_meshes(points, names)
    mesh = meshes[primitive_id]
    _, normal, offset, _ = _nonparallel_support(mesh["vertices"][0], mesh["triangles"])
    estimate = {"normal": normal.tolist(), "offsetMeters": offset}

    bound = bind_body_surface_contact_to_plane(
        _record(primitive_id, "stationary", 0, [1. / 3.] * 3, estimate),
        meshes, primitive_id, estimate,
        frame_map={0: 0})
    sampled = evaluate_contact_patch(meshes, bound["patchBinding"])
    shift = offset - float(sampled[0, 0] @ normal)
    # A whole-body translation keeps every native primitive rigid while the
    # fit places the bound material point on the plane.
    shifted_points = points + shift * normal
    shifted = body_surface_primitive_meshes(shifted_points, names)[primitive_id]
    assert float(np.min(shifted["vertices"][0] @ normal) - offset) >= -1e-9

    residuals = geometry_errors(
        shifted_points, names, {"bodySurfaceContacts": [bound]})
    np.testing.assert_allclose(residuals, 0., atol=1e-9)


def test_finite_support_ignores_legitimate_bench_overhang():
    # Controlled overhang geometry: the body only meets the small support
    # patch with its high face, while a disconnected low face hangs far
    # outside the footprint.  A footprint that is a genuine local patch (not a
    # projection column through a closed tube) must ignore that low material,
    # whereas the unbounded plane still sees it.
    normal = np.asarray([0., 1., 0.])
    vertices = np.asarray([[
        [-.02, .03, -.02], [.02, .03, -.02], [0., .03, .02],
        [.6, -.25, .6], [.9, -.25, .6], [.75, -.25, .9],
    ]])
    triangles = np.asarray([[0, 1, 2], [3, 4, 5]])
    polygon = np.asarray([[-.05, 0., -.05], [.05, 0., -.05],
                          [.05, 0., .05], [-.05, 0., .05]])
    assert native_min_signed_distance(
        vertices, triangles, normal, 0., polygon)[0] >= -1e-9
    assert native_min_signed_distance(
        vertices, triangles, normal, 0., None)[0] < -TOLERANCE_METERS

    # A finite support that covers the whole projected primitive must behave
    # like the unbounded plane: after the fit places every material point on
    # or above the support, the finite-support residual is exactly zero.
    names, points = _single_frame()
    meshes = body_surface_primitive_meshes(points, names)
    mesh = meshes["wearSegment:left_knee->left_ankle"]
    vertices, triangles = mesh["vertices"][0], mesh["triangles"]
    _, normal, _, _ = _nonparallel_support(vertices, triangles)
    signed = vertices @ normal
    offset = float(signed.min() + .3 * (signed.max() - signed.min()))
    first, second = _tangent_frame(normal)
    projected = np.stack((vertices @ first, vertices @ second), axis=1)
    polygon = _plane_polygon(
        normal, offset, first, second,
        projected.min(axis=0) - .01, projected.max(axis=0) + .01)
    estimate = {"normal": normal.tolist(), "offsetMeters": offset,
                "polygonWorld": polygon.tolist()}

    record = _record(
        "wearSegment:left_knee->left_ankle", "stationary", 0,
        [1. / 3.] * 3, estimate)
    bound = bind_body_surface_contact_to_plane(
        record, meshes, "wearSegment:left_knee->left_ankle", estimate,
        frame_map={0: 0})
    sampled = evaluate_contact_patch(meshes, bound["patchBinding"])
    shifted_points = points + (offset - float(sampled[0, 0] @ normal)) * normal
    residuals = geometry_errors(
        shifted_points, names, {"bodySurfaceContacts": [bound]})
    np.testing.assert_allclose(residuals, 0., atol=1e-9)


def test_finite_support_rejects_penetration_inside_footprint():
    names, points = _single_frame()
    meshes = body_surface_primitive_meshes(points, names)
    mesh = meshes["wearSegment:left_knee->left_ankle"]
    vertices, triangles = mesh["vertices"][0], mesh["triangles"]
    triangle, normal, offset, _ = _nonparallel_support(vertices, triangles)
    first, second = _tangent_frame(normal)
    low, high = _projected_triangle(vertices, triangles[triangle], normal, first, second)
    polygon = _plane_polygon(normal, offset, first, second, low - .005, high + .005)
    estimate = {"normal": normal.tolist(), "offsetMeters": offset,
                "polygonWorld": polygon.tolist()}
    # The whole triangle sits inside the finite footprint, so clipping must
    # find the same centroid-on-plane penetration as the unbounded plane.
    assert native_min_signed_distance(
        vertices[None], triangles, normal, offset, polygon)[0] < -TOLERANCE_METERS

    record = _record(
        "wearSegment:left_knee->left_ankle", "sliding", triangle,
        [1. / 3.] * 3, estimate)
    residuals = geometry_errors(points, names, {"bodySurfaceContacts": [record]})
    assert np.min(residuals) < -TOLERANCE_METERS


def test_finite_clipping_catches_triangle_crossing_with_all_vertices_outside():
    normal = np.asarray([0., 1., 0.])
    vertices = np.asarray([[[-1., -.1, -1.], [1., -.1, -1.], [0., .05, 1.]]])
    triangle = np.asarray([[0, 1, 2]])
    polygon = np.asarray([[-.1, 0., -.1], [.1, 0., -.1],
                          [.1, 0., .1], [-.1, 0., .1]])
    inside = np.stack((vertices[0] @ np.asarray([1., 0., 0.]),
                       vertices[0] @ np.asarray([0., 0., 1.])), axis=1)
    assert np.all(np.max(np.abs(inside), axis=1) > .1)
    assert native_min_signed_distance(
        vertices, triangle, normal, 0., polygon)[0] < -.01


def test_finite_clipping_fast_classification_matches_exhaustive_reference():
    from exercise_motion_pkg.body_surface_geometry import (
        _oriented_polygon_2d, _triangle_polygon_weights,
    )

    rng = np.random.default_rng(814)
    normal = np.array([0., 1., 0.])
    polygon = np.array([[-.3, 0., -.2], [.3, 0., -.2],
                        [.3, 0., .2], [-.3, 0., .2]])
    vertices = rng.uniform(-.7, .7, size=(3, 90, 3))
    triangles = np.arange(90).reshape(-1, 3)
    first, second, projected, scale = _oriented_polygon_2d(polygon, normal)
    tolerance = 1e-9 * scale * scale
    expected = []
    for frame in vertices:
        values = []
        for triangle in triangles:
            signed = frame[triangle] @ normal
            values.extend(float(weights @ signed) for weights in
                          _triangle_polygon_weights(frame[triangle], projected,
                                                    first, second, tolerance))
        expected.append(min(values, default=np.inf))
    np.testing.assert_allclose(
        native_min_signed_distance(vertices, triangles, normal, 0., polygon),
        expected, atol=1e-12, rtol=0.)


def test_finite_clipping_preserves_near_boundary_tolerance():
    from exercise_motion_pkg.body_surface_geometry import _oriented_polygon_2d, _triangle_polygon_weights

    normal = np.array([0., 1., 0.])
    polygon = np.array([[-.3, 0., -.2], [.3, 0., -.2],
                        [.3, 0., .2], [-.3, 0., .2]])
    vertices = np.array([[[-.3 - 1e-10, -.03, 0.], [-.3 + 1e-10, .02, .1],
                          [.4, .04, -.1], [-.5, -.02, .2], [.5, .03, .2],
                          [0., -.04, -.4], [.3 + 1e-8, -.2, 0.],
                          [.4, -.1, .1], [.4, -.1, -.1]]])
    triangles = np.arange(9).reshape(-1, 3)
    first, second, projected, scale = _oriented_polygon_2d(polygon, normal)
    values = [float(weight @ (vertices[0, triangle] @ normal))
              for triangle in triangles
              for weight in _triangle_polygon_weights(vertices[0, triangle], projected,
                                                      first, second, 1e-9 * scale * scale)]
    assert native_min_signed_distance(vertices, triangles, normal, 0., polygon)[0] == pytest.approx(min(values), abs=1e-12)


def _fake_rolling_mesh(vertices, triangles):
    return {"support": {
        "vertices": np.asarray(vertices, dtype=float)[None],
        "triangles": np.asarray(triangles, dtype=np.int64),
    }}


def _rolling_record(estimate):
    return _record("support", "rolling", 0, [1. / 3.] * 3, estimate)


def test_rolling_finite_support_ignores_material_outside_footprint(monkeypatch):
    # One triangle descends far below the plane at +x, well outside the local
    # footprint; the footprint itself only touches the high (+y) end.
    mesh = _fake_rolling_mesh(
        [[-1., .05, -1.], [-.5, .05, -1.], [3., -.5, 3.]], [[0, 1, 2]])
    import exercise_motion_pkg.body_surface_geometry as bsg
    monkeypatch.setattr(
        bsg, "body_surface_primitive_meshes",
        lambda points, names, binding=None: mesh)
    polygon = np.asarray([[-1.05, 0., -1.05], [-.45, 0., -1.05],
                          [-.45, 0., -.9], [-1.05, 0., -.9]])
    record = _rolling_record({
        "normal": [0., 1., 0.], "offsetMeters": 0.,
        "polygonWorld": polygon.tolist()})

    residuals, errors = _body_surface_contact_residuals(
        np.zeros((1, 3)), ["pelvis"], {"bodySurfaceContacts": [record]})

    assert errors == []
    assert residuals.shape == (1, 1)
    # Legitimate overhang past the bench edge must not read as penetration.
    assert residuals[0, 0] >= -1e-9
    # Control: the unbounded plane would punish the same overhang.
    assert native_min_signed_distance(
        mesh["support"]["vertices"], mesh["support"]["triangles"],
        np.asarray([0., 1., 0.]), 0., None)[0] < -TOLERANCE_METERS


def test_rolling_finite_support_catches_penetration_inside_footprint(monkeypatch):
    mesh = _fake_rolling_mesh(
        [[-1., -.1, -1.], [-.5, -.1, -1.], [-.75, -.1, -.3]], [[0, 1, 2]])
    import exercise_motion_pkg.body_surface_geometry as bsg
    monkeypatch.setattr(
        bsg, "body_surface_primitive_meshes",
        lambda points, names, binding=None: mesh)
    polygon = np.asarray([[-1.2, 0., -1.2], [-.3, 0., -1.2],
                          [-.3, 0., .5], [-1.2, 0., .5]])
    record = _rolling_record({
        "normal": [0., 1., 0.], "offsetMeters": 0.,
        "polygonWorld": polygon.tolist()})

    residuals, errors = _body_surface_contact_residuals(
        np.zeros((1, 3)), ["pelvis"], {"bodySurfaceContacts": [record]})

    assert errors == []
    assert residuals[0, 0] < -TOLERANCE_METERS


def test_rolling_finite_support_fails_closed_when_material_misses_footprint(monkeypatch):
    mesh = _fake_rolling_mesh(
        [[-1., .05, -1.], [-.5, .05, -1.], [-.6, .05, -.4]], [[0, 1, 2]])
    import exercise_motion_pkg.body_surface_geometry as bsg
    monkeypatch.setattr(
        bsg, "body_surface_primitive_meshes",
        lambda points, names, binding=None: mesh)
    polygon = np.asarray([[9., 0., 9.], [10., 0., 9.],
                          [10., 0., 10.], [9., 0., 10.]])
    record = _rolling_record({
        "normal": [0., 1., 0.], "offsetMeters": 0.,
        "polygonWorld": polygon.tolist()})

    residuals, errors = _body_surface_contact_residuals(
        np.zeros((1, 3)), ["pelvis"], {"bodySurfaceContacts": [record]})

    # A frame whose material never meets the footprint must not silently pass.
    assert errors
    np.testing.assert_allclose(residuals[0, 0], 2. * TOLERANCE_METERS)
