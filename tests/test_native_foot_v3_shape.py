import copy
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg.foot_geometry import (
    DISPLAY_FOOT_PROFILE_VERSION, display_foot_profile_version,
    native_foot_shell_vertices, shoe_vertices)
from exercise_motion_pkg.material_region_support import shoe_triangles
from exercise_motion_pkg.native_foot_geometry import (
    native_foot_marker_world, validated_native_foot_geometry, with_native_foot_profile)


ROOT = Path(__file__).resolve().parents[1]
V2_BINDING = ROOT / "motion-renderer/src/test/resources/native_foot_profile_v2_binding.json"
CONTACT_VERTICES = (5, 6, 13, 14, 21, 22)


def _fixture():
    return json.loads(V2_BINDING.read_text(encoding="utf-8"))


def _upgraded():
    fixture = _fixture()
    geometry = with_native_foot_profile(fixture["nativeFootGeometry"])
    assert geometry is not None
    return fixture, geometry


def _vertices(geometry, sample):
    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    return shoe_vertices(ankle, foot, np.asarray(sample["sideAxis"], dtype=float), None,
                         float(sample["footScaleMeters"]), native_geometry=geometry["sides"]["right"])


def _sole_frame(geometry, sample):
    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    side = np.asarray(sample["sideAxis"], dtype=float)
    heel, toe = native_foot_marker_world(ankle, foot, side, geometry["sides"]["right"])
    forward = toe - heel
    length = np.linalg.norm(forward)
    forward /= length
    lateral = side - forward * np.dot(side, forward)
    lateral /= np.linalg.norm(lateral)
    up = np.cross(lateral, forward)
    up /= np.linalg.norm(up)
    if np.dot(up, np.asarray(sample["ankle"], dtype=float) - heel) < 0.:
        up = -up
    return heel, forward, lateral, up, length


def test_v3_upgrade_preserves_sole_contact_and_material_binding():
    fixture, geometry = _upgraded()
    sample = fixture["sample"]
    assert geometry["sides"]["right"]["footProfile"]["version"] == 4
    assert validated_native_foot_geometry(geometry) == geometry
    # v2 receipts keep their version and shape.
    assert fixture["nativeFootGeometry"]["sides"]["right"]["footProfile"]["version"] == 2

    old = fixture["nativeFootGeometry"]
    old_vertices = _vertices(old, sample)
    new_vertices = _vertices(geometry, sample)
    for index in CONTACT_VERTICES:
        np.testing.assert_array_equal(new_vertices[index], old_vertices[index])

    triangles = shoe_triangles()
    old_triangle = triangles[int(sample["triangleIndex"])]
    point = np.asarray(sample["barycentric"]) @ old_vertices[old_triangle]
    binding = None
    for index, triangle in enumerate(triangles):
        a, b, c = new_vertices[triangle]
        uv, _, rank, _ = np.linalg.lstsq(np.stack([b - a, c - a], axis=1), point - a, rcond=None)
        barycentric = np.array([1. - uv.sum(), uv[0], uv[1]])
        if (rank == 2 and barycentric.min() >= -1e-9 and barycentric.max() <= 1. + 1e-9
                and np.linalg.norm(barycentric @ new_vertices[triangle] - point) <= 1e-8):
            binding = index, barycentric
            break
    assert binding is not None
    assert binding[0] == int(sample["triangleIndex"])
    np.testing.assert_allclose(binding[1], sample["barycentric"], atol=1e-9)


def test_v3_silhouette_has_high_heel_plateau_low_toe_and_centered_ankle_plane():
    fixture, geometry = _upgraded()
    sample = fixture["sample"]
    vertices = _vertices(geometry, sample)
    heel, forward, lateral, up, length = _sole_frame(geometry, sample)
    local = np.stack([(vertices - heel) @ forward, (vertices - heel) @ lateral,
                      (vertices - heel) @ up], axis=1)
    ankle = np.asarray(sample["ankle"], dtype=float)
    ankle_height = float(np.dot(ankle - heel, up))
    ankle_fraction = float(np.dot(ankle - heel, forward) / length)

    heel_top = local[[1, 2], 2].mean()
    mid_top = local[[9, 10], 2].mean()
    toe_top = local[[17, 18], 2].mean()
    # Contract: a compact faceted foot whose ankle socket opens just below the
    # joint centre and a thick blunt toe. These are qualitative ordering
    # invariants, not tuned reference-pixel thresholds.
    assert mid_top > toe_top > 0.
    assert heel_top > toe_top * .95
    assert heel_top < ankle_height
    # The foot crown over the ankle must open below the joint centre so the
    # shared sphere is buried symmetrically in foot and shin, but not so far
    # below that the foot stops supporting the ball.
    station0 = float(np.dot(local[5] - heel, forward) / length)
    station1 = float(np.dot(local[13] - heel, forward) / length)
    blend = (ankle_fraction - station0) / (station1 - station0)
    ankle_top = heel_top + (mid_top - heel_top) * blend
    assert ankle_top < ankle_height
    assert ankle_height - ankle_top < ankle_height * .35

    # Compact tapered plan: the ball is widest; both ends remain non-degenerate.
    heel_width = np.ptp(local[[4, 7], 1])
    mid_width = np.ptp(local[[12, 15], 1])
    toe_width = np.ptp(local[[20, 23], 1])
    assert mid_width > heel_width and mid_width > toe_width
    assert heel_width > 0. and toe_width > 0.
    # The visible upper is symmetric about the ankle lateral axis in front view.
    ankle_lat = float(np.dot(ankle - heel, lateral))
    upper_lat = local[[0, 1, 2, 3, 4, 7], 1]
    assert abs(float(upper_lat.mean()) - ankle_lat) < 1e-9


def test_v2_profile_renders_approved_display_shell_without_migrating_physical_profile():
    fixture = _fixture()
    v2_geometry = fixture["nativeFootGeometry"]
    v4_geometry = with_native_foot_profile(v2_geometry)
    sample = fixture["sample"]
    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    side = np.asarray(sample["sideAxis"], dtype=float)
    radius = 0.023812467595699154

    def shell(geometry):
        return native_foot_shell_vertices(
            ankle, foot, side, float(sample["footScaleMeters"]),
            geometry["sides"]["right"], ankle_radius=radius)

    v2_rings, v2_rear_tip, v2_toe_tip = shell(v2_geometry)
    v4_rings, v4_rear_tip, v4_toe_tip = shell(v4_geometry)
    np.testing.assert_allclose(np.concatenate(v2_rings), np.concatenate(v4_rings), atol=1e-9)
    np.testing.assert_allclose(v2_rear_tip, v4_rear_tip, atol=1e-9)
    np.testing.assert_allclose(v2_toe_tip, v4_toe_tip, atol=1e-9)

    # Reading the older profile must not migrate it or rebuild its physical
    # cage: the sole contact is identical while the dorsal cage stays v2.
    assert v2_geometry["sides"]["right"]["footProfile"]["version"] == 2
    assert v4_geometry["sides"]["right"]["footProfile"]["version"] == 4
    v2_cage = _vertices(v2_geometry, sample)
    v4_cage = _vertices(v4_geometry, sample)
    for index in CONTACT_VERTICES:
        np.testing.assert_array_equal(v2_cage[index], v4_cage[index])
    assert float(np.abs(v2_cage - v4_cage).max()) > 1e-3


def test_v4_display_shell_is_compact_and_keeps_contact_sole():
    fixture, geometry = _upgraded()
    sample = fixture["sample"]
    cage = _vertices(geometry, sample)
    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    ankle_radius = 0.023812467595699154
    rings, rear_tip, toe_tip = native_foot_shell_vertices(
        ankle, foot, np.asarray(sample["sideAxis"], dtype=float),
        float(sample["footScaleMeters"]), geometry["sides"]["right"],
        ankle_radius=ankle_radius)
    heel, forward, lateral, up, length = _sole_frame(geometry, sample)
    axes = np.stack([forward, lateral, up], axis=1)
    shell_local = (rings - heel) @ axes
    assert len(rings) <= 12
    # The displayed sole strip stays on the measured contact polyline: every
    # 5/6 vertex is coplanar with the physical sole and the displayed span is
    # clamped to the measured heel-to-toe span (no tip overshoot).
    cage_local = (cage - heel) @ axes
    np.testing.assert_allclose(shell_local[:, [5, 6], 2], 0., atol=1e-9)
    contact = [5, 6, 13, 14, 21, 22]
    assert np.concatenate(rings)[:, 1].min() >= cage[contact, 1].min() - 1e-9
    assert abs(shell_local[:, [5, 6], 0].min() - cage_local[contact, 0].min()) < 1e-9
    assert abs(shell_local[:, [5, 6], 0].max() - cage_local[contact, 0].max()) < 1e-9
    # The visible upper is symmetric about the ankle lateral axis in both views.
    ankle_lat = float(np.dot(ankle - heel, lateral))
    for ring in shell_local:
        upper = [i for i in range(ring.shape[0]) if i not in (5, 6)]
        assert abs(float(ring[upper, 1].mean()) - ankle_lat) < 1e-9
        # Contact corners must not protrude beyond the visible sidewall and
        # create the pointed terminal flanges seen in production.
        assert ring[4, 1] < min(ring[[5, 6], 1])
        assert ring[7, 1] > max(ring[[5, 6], 1])
    # Compact rounded plan: width peaks mid-foot and tapers to blunt ends.
    widths = np.ptp(shell_local[:, [4, 7], 1], axis=1)
    assert widths.argmax() not in (0, len(widths) - 1)
    assert widths[0] < widths[3] and widths[-1] < widths[3]
    # Single convex heel-to-toe crown: the ankle seat is the highest station, the
    # crown never rises above it (no instep dome or heel lip) and falls
    # monotonically toward the toe (no saddle / recessed socket).
    heights = shell_local[:, [0, 11], 2].mean(axis=1)
    assert np.all(heights > 0.)
    # Preserve forefoot fullness, not only peak height: v29 kept the peak
    # unchanged while reducing the toe to 38%, producing a flattened blade.
    assert heights[-1] >= 0.58 * heights.max() - 1e-9
    ankle_height = float(np.dot(ankle - heel, up))
    ankle_fraction = float(np.dot(ankle - heel, forward) / length)
    seat_ring = min(range(len(shell_local)), key=lambda i: abs(
        float(shell_local[i, :, 0].mean()) - ankle_fraction * length))
    assert seat_ring == int(np.argmax(heights))
    assert np.all(np.diff(heights[seat_ring:]) <= 1e-9)
    assert np.all(np.diff(heights[:seat_ring + 1]) >= -1e-9)
    # The flat ankle seat is anchored on the fixed skeletal ankle joint, not on
    # the heel-skin marker prior. It parks just above the joint equator;
    # the shin end stops 0.70r above the centre, while the body keeps a
    # fuller low-poly volume rather than the old 0.40r-below blade.
    np.testing.assert_allclose(
        heights[seat_ring], ankle_height + .15 * ankle_radius, atol=1e-9)
    assert ankle_height < heights[seat_ring] < ankle_height + .40 * ankle_radius
    for ring in shell_local:
        assert min(ring[[1, 10], 2]) <= ring[[0, 11], 2].mean()


def _profileless(geometry):
    result = copy.deepcopy(geometry)
    for side in result["sides"].values():
        side.pop("footProfile", None)
    source = result.get("anatomyCalibration", {}).get("sourceGeometry")
    if source is not None:
        for side in source["sides"].values():
            side.pop("footProfile", None)
    return result


def test_valid_no_profile_native_geometry_uses_approved_display_shell():
    fixture = _fixture()
    geometry = _profileless(fixture["nativeFootGeometry"])
    sample = fixture["sample"]
    assert validated_native_foot_geometry(geometry) == geometry
    assert all("footProfile" not in side for side in geometry["sides"].values())
    assert display_foot_profile_version(None) == DISPLAY_FOOT_PROFILE_VERSION
    # An explicitly malformed profile still keeps the legacy display safely.
    assert display_foot_profile_version({"version": 0}) == 0

    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    side = np.asarray(sample["sideAxis"], dtype=float)
    rings, _, _ = native_foot_shell_vertices(
        ankle, foot, side, float(sample["footScaleMeters"]),
        geometry["sides"]["right"])
    # Approved v4 display stations, not the legacy Catmull shell.
    assert len(rings) <= 12 and len(rings[0]) == 12
    # The physical 26-vertex cage is untouched; its measured sole contact
    # points remain the displayed sole polyline.
    cage = _vertices(geometry, sample)
    contact = np.stack([ring[[5, 6]] for ring in rings]).reshape(-1, 3)
    for point in cage[[5, 6, 13, 14, 21, 22]]:
        assert np.min(np.linalg.norm(contact - point, axis=1)) <= 1e-9


@pytest.mark.parametrize("geometry_source", ("v2", "v4", "none"))
@pytest.mark.parametrize("side_name", ("left", "right"))
@pytest.mark.parametrize("sole_up_y", (None, 1e-4, -1e-4, -1.))
def test_js_display_shell_matches_python_shared_mesh(tmp_path, side_name, geometry_source, sole_up_y):
    if not shutil.which("node"):
        pytest.skip("Requires Node.js for renderer parity")
    three = ROOT / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not three.is_file():
        pytest.skip("Requires the cached production Three.js module")
    fixture = _fixture()
    geometry = (fixture["nativeFootGeometry"] if geometry_source == "v2"
                else _upgraded()[1] if geometry_source == "v4"
                else _profileless(fixture["nativeFootGeometry"]))
    sample = copy.deepcopy(fixture["sample"])
    if sole_up_y is not None:
        from scipy.spatial.transform import Rotation
        _, _, _, up, _ = _sole_frame(geometry, sample)
        desired = [np.sqrt(max(0., 1. - sole_up_y ** 2)), sole_up_y, 0.]
        rotation, _ = Rotation.align_vectors([desired], [up])
        for key in ("direction", "sideAxis"):
            sample[key] = rotation.apply(sample[key]).tolist()
    case_path = tmp_path / f"native-foot-{geometry_source}.json"
    case_path.write_text(json.dumps({"sample": sample, "geometry": geometry}), encoding="utf-8")
    script = tmp_path / f"native-foot-{geometry_source}.mjs"
    script.write_text('''
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,' + fs.readFileSync(process.argv[2]).toString('base64'));
const source = fs.readFileSync(process.argv[3], 'utf8');
const kernel = source.slice(0, source.indexOf('    function wearColor('));
const api = new Function('THREE', 'scene', kernel + 'return {shoe:wearShoe, mesh:wearMeshData, ball:wearAnkleBall};')(THREE, new THREE.Scene());
const input = JSON.parse(fs.readFileSync(process.argv[4]));
const s = input.sample, mesh = api.mesh(), vec = v => new THREE.Vector3(...v);
const ankle = vec(s.ankle);
const foot = ankle.clone().addScaledVector(vec(s.direction), s.boneLengthMeters);
const side = vec(s.sideAxis);
const forward = foot.clone().sub(ankle).normalize();
const lateral = side.clone().addScaledVector(forward, -side.dot(forward)).normalize();
const up = lateral.clone().cross(forward).normalize();
api.shoe(mesh, ankle, foot, {forward, side: lateral, up}, s.footScaleMeters,
  'primary', null, lateral, null, {forward: s.direction, side: s.sideAxis}, input.geometry.sides[process.argv[6]]);
const shell = mesh.vertices.slice(-Number(process.argv[5])).map(v => v.toArray());
const ball = api.mesh();
api.ball(ball, ankle, {side:lateral, up, forward}, .024, 'joint');
console.log(JSON.stringify({shell, ball:ball.vertices.map(v=>v.toArray())}));
''', encoding="utf-8")
    ankle = np.asarray(sample["ankle"], dtype=float)
    foot = ankle + np.asarray(sample["direction"], dtype=float) * float(sample["boneLengthMeters"])
    rings, rear_tip, toe_tip = native_foot_shell_vertices(
        ankle, foot, np.asarray(sample["sideAxis"], dtype=float),
        float(sample["footScaleMeters"]), geometry["sides"][side_name])
    expected = np.concatenate([ring for ring in rings])
    # Display geometry must remain on the scale of its physical foot at all
    # orientations, including either side of horizontal shoe-up. A projection
    # divided by up.y creates metre-scale spikes for this unchanged rigid cage.
    physical = shoe_vertices(
        ankle, foot, np.asarray(sample["sideAxis"]), None,
        float(sample["footScaleMeters"]), native_geometry=geometry["sides"][side_name])
    physical_extent = np.linalg.norm(np.ptp(physical, axis=0))
    assert np.max(np.linalg.norm(expected - ankle, axis=1)) < physical_extent * 2.
    sole_floor = physical[list(CONTACT_VERTICES), 1].min()
    # An inverted sole is not a support envelope; retain that original branch
    # rather than flattening a legitimately rotated shoe onto an invented plane.
    if sole_up_y is None or sole_up_y > 0.:
        assert expected[:, 1].min() >= sole_floor - 1e-9
    display_contact = np.concatenate([ring[[5, 6]] for ring in rings])
    for point in physical[list(CONTACT_VERTICES)]:
        assert np.min(np.linalg.norm(display_contact - point, axis=1)) < 1e-9
    actual = json.loads(subprocess.check_output(
        ["node", str(script), str(three), str(ROOT / "exercise_motion_pkg/wear_exact_mesh.js"),
         str(case_path), str(len(expected)), side_name], text=True, timeout=30))
    np.testing.assert_allclose(actual["shell"], expected, atol=1e-9)
    from exercise_motion_pkg.body_surface_geometry import _ankle_ball_mesh
    forward = (foot - ankle) / np.linalg.norm(foot - ankle)
    lateral = np.asarray(sample["sideAxis"], dtype=float)
    lateral = lateral - forward * np.dot(lateral, forward)
    lateral /= np.linalg.norm(lateral)
    up = np.cross(lateral, forward)
    ball, _ = _ankle_ball_mesh(ankle[None], np.asarray([[lateral, up, forward]]), [.024])
    np.testing.assert_allclose(actual["ball"], ball[0], atol=1e-9)
    np.testing.assert_allclose(np.mean(actual["ball"], axis=0), ankle, atol=1e-9)
