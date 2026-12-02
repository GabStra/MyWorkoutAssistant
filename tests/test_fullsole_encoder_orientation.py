"""Encoder-level controls; not admission of a repaired whole movement."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.controlled_motion import FixedRig, _sampling_payload
from exercise_motion_pkg.foot_geometry import shoe_vertices
from exercise_motion_pkg.joint_plant_initialization import (
    _encode_native_fullsole_material_twists,
)
from exercise_motion_pkg.rig_playback import sample_rig
from exercise_motion_pkg.support_geometry import _NATIVE_SHOE_SOLE_RING_VERTICES
from test_joint_plant_initialization import _stance


def _case():
    names, source = _stance(3)
    rig = FixedRig(source, names)
    q = rig.initial.copy()
    foot, ankle = names.index("right_foot"), names.index("right_ankle")
    world = rig.global_rotations(q)[foot]
    points = rig.decode(q)
    forward = points[:, foot] - points[:, ankle]
    forward /= np.linalg.norm(forward, axis=1, keepdims=True)
    lateral = np.tile([1., 0., 0.], (3, 1))
    lateral -= forward * np.sum(lateral * forward, axis=1, keepdims=True)
    lateral /= np.linalg.norm(lateral, axis=1, keepdims=True)
    local_axis = np.einsum("fji,fj->fi", world, lateral)
    rig.material_frames = {
        "version": 1, "referenceCoordinates": q.tolist(),
        "referenceBoneSides": {
            "right_ankle->right_foot": lateral.tolist(),
            "left_ankle->left_foot": (
                rig.global_rotations(q)[names.index("left_foot")]
                @ np.array([1., 0., 0.])).tolist(),
        }, "stationaryLocalBindings": {},
    }
    fixture = json.loads((Path(__file__).resolve().parents[1] /
        "motion-renderer/src/test/resources/native_foot_profile_v2_binding.json").read_text())
    geometry = fixture["nativeFootGeometry"]["sides"]["right"]

    def mesh(value):
        decoded = rig.decode(value)
        axis = np.einsum("fij,fj->fi", rig.global_rotations(value)[foot], local_axis)
        return shoe_vertices(decoded[:, ankle], decoded[:, foot], axis, None, 1.,
                             native_geometry=geometry)

    vertices = mesh(q)
    sole = vertices[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
    _, _, vectors = np.linalg.svd(sole - sole.mean(axis=1, keepdims=True))
    normal = vectors[0, -1]
    if normal[1] < 0:
        normal = -normal
    local_normal = np.einsum("fji,j->fi", world, normal)
    orientations = {"right": {
        "frames": np.array([0, 1]), "worldRotations": world[:2].copy(),
        "localMaterialAxes": local_axis[:2].copy(),
        "localSoleNormals": local_normal[:2].copy(),
    }}
    return rig, q, orientations, mesh, normal, sole[0, 0]


def test_axial_probe_is_removed_only_where_fullsole_forbids_it():
    rig, q, orientations, mesh, normal, pivot = _case()
    slot = rig.slots[rig.names.index("right_foot")]
    proposal = q.copy()
    proposal[:, slot:slot+3] = (
        Rotation.from_rotvec(q[:, slot:slot+3])
        * Rotation.from_rotvec([0., .1, 0.])).as_rotvec()
    # The reproduced 0.1 rad axial proposal is NOT feasible fullsole motion.
    sole = mesh(proposal)[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
    assert np.max(np.abs((sole[:2] - pivot) @ normal)) > .001
    encoded = _encode_native_fullsole_material_twists(rig, proposal, orientations)
    np.testing.assert_allclose(encoded[:2], q[:2], atol=1e-12)
    np.testing.assert_array_equal(encoded[2], proposal[2])
    np.testing.assert_allclose(rig.decode(encoded), rig.decode(proposal), atol=1e-12)


def test_feasible_stationary_heading_survives_encoder_and_sampled_release(tmp_path):
    rig, q, orientations, mesh, normal, pivot = _case()
    # One rigid change around the material pivot on all keys: anatomy, sole
    # plane and stationary patch are preserved; no contact-dependent motion.
    yaw = Rotation.from_rotvec(.1 * normal)
    proposal = q.copy()
    proposal[:, :3] = pivot + yaw.apply(q[:, :3] - pivot)
    root = rig.slots[rig.root]
    proposal[:, root:root+3] = (
        yaw * Rotation.from_rotvec(q[:, root:root+3])).as_rotvec()
    sole = mesh(proposal)[:, _NATIVE_SHOE_SOLE_RING_VERTICES]
    np.testing.assert_allclose((sole - pivot) @ normal, 0., atol=1e-12)
    np.testing.assert_allclose(sole[1:], np.broadcast_to(sole[0], sole[1:].shape),
                               atol=1e-12)
    legacy = {"right": {key: value for key, value in orientations["right"].items()
                         if key != "localSoleNormals"}}
    old = _encode_native_fullsole_material_twists(rig, proposal, legacy)
    assert np.max(np.abs((mesh(old)[:2, _NATIVE_SHOE_SOLE_RING_VERTICES]
                          - pivot) @ normal)) > 1e-5
    encoded = _encode_native_fullsole_material_twists(rig, proposal, orientations)
    np.testing.assert_allclose(encoded, proposal, atol=1e-12)
    # Real interpolation, including fractional positions at the ownership edge.
    cursors = np.arange(33) / 16.
    payload = _sampling_payload(rig, encoded)
    sampled, sampled_axes = sample_rig(payload, cursors, wrap=False, return_side_axes=True)
    expected = sample_rig(_sampling_payload(rig, proposal), cursors, wrap=False)
    np.testing.assert_allclose(sampled, expected, atol=1e-12)
    np.testing.assert_allclose(mesh(encoded), mesh(proposal), atol=1e-12)
    from exercise_motion_pkg.preview import _build_html

    three = Path(__file__).resolve().parents[1] / "build/exercise_motion/web-assets/three.module.0.169.0.js"
    if not shutil.which("node") or not three.is_file():
        pytest.skip("Python control passed; browser parity requires Node and cached Three.js")
    html = _build_html({"title": "fullsole encoder parity", "frames": [], "jointNames": rig.names})
    start = html.index("    function limitedRigTangent(")
    kernel = tmp_path / "kernel.js"
    kernel.write_text(html[start:html.index("    function getInterpolatedFrame()", start)],
                      encoding="utf-8")
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps({"rig": payload, "queries": cursors.tolist()},
                                    default=lambda value: np.asarray(value).tolist()))
    script = tmp_path / "parity.mjs"
    script.write_text("""
import fs from 'node:fs';
const THREE = await import('data:text/javascript;base64,' + fs.readFileSync(process.argv[2]).toString('base64'));
const input = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const interpolate = new Function('THREE', 'playbackState', fs.readFileSync(process.argv[4], 'utf8')
  + '; return interpolateFixedRig;')(THREE, {loopable:false});
console.log(JSON.stringify(input.queries.map(cursor => {
  const first = Math.floor(cursor), last = Math.min(first + 1, input.rig.coordinates.length - 1);
  const joints = interpolate(input.rig, first, last, cursor - first);
  return {joints, axes:joints.contactSideAxes};
})));
""", encoding="utf-8")
    browser = json.loads(subprocess.check_output(
        ["node", str(script), str(three), str(input_path), str(kernel)],
        text=True, timeout=30))
    np.testing.assert_allclose(
        [[row["joints"][name] for name in rig.names] for row in browser],
        sampled, atol=1e-10)
    for side in ("left", "right"):
        np.testing.assert_allclose(
            [row["axes"][f"{side}_ankle->{side}_foot"] for row in browser],
            sampled_axes[side], atol=1e-10)


@pytest.mark.skipif(not os.environ.get("FULLSOLE_ENCODER_RETAINED"),
                    reason="explicit retained wood producer control")
def test_retained_wood_has_no_eligible_fullsole_encoder_records(monkeypatch):
    from exercise_motion_pkg import joint_plant_initialization as plant
    from exercise_motion_pkg.controlled_motion import fit_controlled_motion

    root = Path(__file__).resolve().parents[1]
    payload = json.loads((root / ".scratch/wood-fix-region/input_payload.json").read_text())
    original = plant._native_fullsole_solver_constraints

    class Captured(BaseException):
        pass

    def inspect(rig, points, coordinates, *args, **kwargs):
        result = original(rig, points, coordinates, *args, **kwargs)
        # This encoder cannot explain the retained wood failure on this path.
        # Stop before solving, rather than spending another restoration budget.
        assert result["orientations"] == {}
        assert result["coverage"] == {}
        raise Captured

    monkeypatch.setattr(plant, "_native_fullsole_solver_constraints", inspect)
    with pytest.raises(Captured):
        fit_controlled_motion(payload, max_evaluations=0, timeout_seconds=30.)


def test_fullsole_producer_supplies_actual_mesh_plane_not_bone_up():
    from exercise_motion_pkg import joint_plant_initialization as plant
    from test_native_fullsole_initializer import _case as native_case

    (names, rig, q, source, targets, pins, tracks,
     geometry, scale, axes, _) = native_case()
    geometry = json.loads((Path(__file__).resolve().parents[1] /
        "motion-renderer/src/test/resources/native_foot_profile_v2_binding.json").read_text()
    )["nativeFootGeometry"]
    result = plant._native_fullsole_solver_constraints(
        rig, rig.decode(q), q, pins, targets, native_foot_tracks=tracks,
        native_foot_geometry=geometry, foot_scale=scale,
        side_axis_by_side={side: axes[:, i] for i, side in enumerate(("left", "right"))})
    values = result["orientations"]["left"]
    normals = np.einsum("fij,fj->fi", values["worldRotations"], values["localSoleNormals"])
    expected = tracks["left"]["episodes"][0]["surfaceNormal"]
    np.testing.assert_allclose(normals, np.broadcast_to(expected, normals.shape), atol=1e-12)
    # This fixture has a genuine native rest-pitch offset. Using the local
    # material frame's nominal up instead would impose a different plane.
    direction = rig.offsets[names.index("left_foot")]
    direction = direction / np.linalg.norm(direction)
    assert np.max(np.abs(values["localSoleNormals"] @ direction)) > .01
