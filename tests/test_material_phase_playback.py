import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest
from scipy.interpolate import CubicSpline
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.equipment_constraints import sample_shared_object_points
from exercise_motion_pkg.material_phase_playback import (
    compact_translation_coefficients, compile_compact_rotation_track, compile_phase_track, sample_phase_track,
    source_binding, validate_rigid_object_phase, validate_source_binding,
)
from exercise_motion_pkg.rig_interpolation import frame_boundary_velocity_jump
from exercise_motion_pkg.rig_playback import sample_rig_coordinates


def test_three_key_object_reversal_is_c1_for_local_material_points():
    translations = [[0., 0., 0.], [1., 0., 0.], [0., 0., 0.]]
    rotations = Rotation.from_rotvec([[0., 0., 0.], [0., 1., 0.], [0., 0., 0.]]).as_quat()
    obj = {"geometryProvenance": "inferred", "inferenceBasis": "test fixture",
           "poses": [{"translation": t, "quaternionXYZW": q.tolist()}
                     for t, q in zip(translations, rotations)]}
    contacts = {"origin": [0., 0., 0.], "lever": [0., 0., 0.2]}

    def sample(cursors):
        return np.stack(list(sample_shared_object_points(obj, cursors, contacts).values()), axis=1)

    legacy = sample([0., 1., 2.])
    assert frame_boundary_velocity_jump(sample, [1.], 30.) > 50.
    fractional = np.array([.37, 1.68])
    for with_phase in (False, True):
        if with_phase:
            obj["materialPhaseTrack"] = compile_phase_track(
                np.column_stack((translations, rotations)), wrap=False)
        poses, rates = sample_shared_object_points(obj, fractional, contacts, with_velocity=True)
        derivative = (sample(fractional + 1e-5) - sample(fractional - 1e-5))/2e-5
        np.testing.assert_allclose(np.stack(list(poses.values()), axis=1), sample(fractional),
                                   atol=1e-12)
        np.testing.assert_allclose(np.stack(list(rates.values()), axis=1), derivative, atol=1e-9)
    np.testing.assert_allclose(sample([0., 1., 2.]), legacy, atol=1e-12)
    assert frame_boundary_velocity_jump(sample, [1.], 30.) < 1e-5


@pytest.mark.parametrize("wrap,count", [(False, 90), (True, 7)])
def test_serialized_clock_and_browser_coordinate_parity(wrap, count):
    keys = np.arange(count)
    coords = np.column_stack((np.sin(keys), np.zeros((count, 4)), .3 * np.cos(keys)))
    values = np.column_stack((coords[:, :3], Rotation.from_rotvec(coords[:, 3:]).as_quat()))
    track = json.loads(json.dumps(compile_phase_track(values, wrap=wrap), allow_nan=False))
    rig = {"coordinates": coords.tolist(), "materialPhaseTrack": track}
    cursors = [0., .125, 4.25, count - 1.]
    if wrap:
        cursors.extend([-.25, count - .25, count, count + .125])
        assert frame_boundary_velocity_jump(
            lambda t: sample_rig_coordinates(rig, t, wrap=True)[:, :3], [0.], 30.) < 1e-5
    else:
        with pytest.raises(ValueError, match="outside nonloop"):
            sample_rig_coordinates(rig, [count - .25])
        with pytest.raises(ValueError, match="loop mode"):
            sample_rig_coordinates(rig, [.25], wrap=True)
    sampled = sample_rig_coordinates(rig, cursors, wrap=wrap)
    np.testing.assert_allclose(sampled[[0, 3]], coords[[0, -1]], atol=1e-12)
    if wrap:
        np.testing.assert_allclose(sampled[[4, 6, 7]], sampled[[5, 0, 1]], atol=1e-12)
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for browser sampler parity")
    js = Path("exercise_motion_pkg/wear_exact_mesh.js").read_text(encoding="utf-8")
    sampler = js.split("// Direct JavaScript port", 1)[0]
    script = sampler + """
    const [track, cursors, wrap, count] = JSON.parse(require("fs").readFileSync(0, "utf8"));
    console.log(JSON.stringify(cursors.map(t => sampleSerializedMaterialPhase(track, t, wrap, count, 7))));
    """
    browser = subprocess.run([node, "-e", script], input=json.dumps([track, cursors, wrap, count]),
                             text=True, capture_output=True, check=True, timeout=10)
    expected = sample_phase_track(track, cursors, wrap=wrap, count=count, width=7)
    np.testing.assert_allclose(json.loads(browser.stdout), expected, atol=1e-12)


def test_material_phase_binding_cannot_be_retargeted_or_retimed():
    payload = {"sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a" * 64}},
               "frames": [{"sourceFrameIndex": 11, "sourceTimeSec": 1.},
                          {"sourceFrameIndex": 12, "sourceTimeSec": 1.04}]}
    payload["fixedRig"] = {"materialPhaseTrack": {"sourceBinding": source_binding(payload)}}
    validate_source_binding(payload)
    payload["frames"][1]["sourceTimeSec"] += .001
    with pytest.raises(ValueError, match="source binding mismatch"):
        validate_source_binding(payload)


def test_rigid_phase_admission_rejects_wire_coercion_and_checks_both_interval_endpoints():
    payload = {"sourcePoseCameraReference": {"sourcePose": {"sourceVideoSha256": "a" * 64}},
               "frames": [{"sourceFrameIndex": 11, "sourceTimeSec": 1.},
                          {"sourceFrameIndex": 12, "sourceTimeSec": 1.04}],
               "loop": {"enabled": True}}
    values = np.array([[0., 0, 0, 0, 0, 0, 1], [.1, 0, 0, 0, 0, 0, 1]])
    track = compile_phase_track(values, wrap=True)
    obj = {"materialPhaseTrack": track, "geometryProvenance": "inferred",
           "inferenceBasis": "test fixture", "localContacts": {"a": [0, 0, 0], "b": [0, 0, 1]},
           "poses": [{"translation": key[:3].tolist(), "quaternionXYZW": key[3:].tolist()}
                     for key in values]}
    payload["equipmentConstraints"] = {"sharedObject": obj}
    validate_rigid_object_phase(payload)

    row = track["coefficients"][-1][0]
    original = row[0]
    row[0] = str(original)
    with pytest.raises(ValueError, match="numeric rows"):
        validate_rigid_object_phase(payload)
    # Quarter samples and the wrapped key can be sampled despite a bad left limit.
    row[0] = original + .001
    with pytest.raises(ValueError, match="reproduce its pose keys"):
        validate_rigid_object_phase(payload)


@pytest.mark.parametrize("wrap", [False, True])
def test_compact_world_rotations_survive_export_on_irregular_clock(wrap):
    clock = np.array([4., 4.031, 4.068, 4.1, 4.14, 4.171])
    key_clock = clock[:-1] if wrap else clock
    controls = np.array([[.2, 0., 0., 0., 0., .1],
                         [0., -.4, 0., .3, 0., 0.],
                         [0., 0., .3, 0., -.2, 0.]])
    knots = [0, 3, 4, 5] if wrap else [0, 3, 5]
    weights = np.vstack((np.eye(3), np.eye(3)[0])) if wrap else np.eye(3)
    basis = CubicSpline(clock[knots], weights, bc_type="periodic" if wrap else "natural")
    bases = Rotation.from_rotvec([[.1, .2, 0.], [0., .1, -.3]])

    def expected(times):
        increments = (basis(times) @ controls).reshape(-1, 2, 3)
        parent = Rotation.from_rotvec(increments[:, 0]) * bases[0]
        child = Rotation.from_rotvec(increments[:, 1]) * bases[1]
        return np.column_stack((parent.as_quat(), (parent.inv() * child).as_quat()))

    track = compile_compact_rotation_track(
        np.c_[np.zeros((len(key_clock), 3)), expected(key_clock)], wrap=wrap,
        translation_delta=None,
        rotation_delta=compact_translation_coefficients(basis, clock, controls).reshape(-1, 4, 2, 3),
        topology=[[0, -1], [1, 0]])
    cursors = np.arange(5 * 64 + (not wrap)) / 64
    exposure = np.interp(cursors, np.arange(len(clock)), clock)
    sampled = sample_phase_track(track, cursors, wrap=wrap, count=len(key_clock), width=11)
    np.testing.assert_allclose(sampled[:, 3:], expected(exposure), atol=1e-12)
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for browser sampler parity")
    script = Path("exercise_motion_pkg/wear_exact_mesh.js").read_text(encoding="utf-8").split(
        "// Direct JavaScript port", 1)[0] + """
    const [track, cursors, wrap, count] = JSON.parse(require("fs").readFileSync(0, "utf8"));
    console.log(JSON.stringify(cursors.map(t => sampleSerializedMaterialPhase(track, t, wrap, count, 11))));
    """
    browser = subprocess.run([node, "-e", script],
                             input=json.dumps([track, cursors.tolist(), wrap, len(key_clock)]),
                             text=True, capture_output=True, check=True, timeout=10)
    np.testing.assert_allclose(json.loads(browser.stdout), sampled, atol=1e-12)


@pytest.mark.parametrize("wrap", [False, True])
def test_export_retains_compact_translation_on_fractional_exposure_clock(wrap):
    clock = np.array([4., 4.031, 4.068, 4.1, 4.14, 4.171])
    key_clock = clock[:-1] if wrap else clock
    controls = np.array([[0., 0., 0.], [1., -.2, .5], [0., 0., 0.]])
    knots = [0, 3, 4, 5] if wrap else [0, 3, 5]
    weights = np.vstack((np.eye(3), np.eye(3)[0])) if wrap else np.eye(3)
    basis = CubicSpline(clock[knots], weights,
                        bc_type="periodic" if wrap else "natural")
    values = np.c_[basis(key_clock) @ controls, np.tile([0., 0., 0., 1.], (len(key_clock), 1))]
    compact = compact_translation_coefficients(basis, clock, controls)
    track = compile_phase_track(values, wrap=wrap, translation_delta=compact)
    cursors = np.arange(5 * 64 + (not wrap)) / 64
    sample = lambda track: sample_phase_track(track, cursors, wrap=wrap, count=len(values), width=7)[:, :3]
    exposure = np.interp(cursors, np.arange(len(clock)), clock)
    expected = basis(exposure) @ controls
    np.testing.assert_allclose(sample(track), expected, atol=1e-12)
    assert np.max(np.abs(sample(compile_phase_track(values, wrap=wrap)) - expected)) > .01


@pytest.mark.parametrize("conflicting_active", [False, True])
def test_unknown_contact_interval_keeps_unprojected_fixed_length_leg(conflicting_active):
    from test_continuous_contact_transition import _fixture_rig
    from exercise_motion_pkg.rig_playback import decode_rig, sample_rig, sample_rig_pose_coordinates

    rig = _fixture_rig()
    tracks = rig["contactFootTracks"]
    tracks["projectionMode"] = "continuous"
    values = np.asarray(rig["coordinates"])
    quaternions = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_quat()
    rig["materialPhaseTrack"] = compile_phase_track(
        np.column_stack((values[:, :3], quaternions.reshape(len(values), -1))), wrap=False)
    exercised = False
    for side in ("left", "right"):
        active = np.asarray(tracks[side]["active"])
        if conflicting_active:
            if side != "right":
                continue
            from exercise_motion_pkg.contact_interpolation import _native_episode_by_frame
            episodes = _native_episode_by_frame(tracks[side])
            assert active[39] and active[40]
            assert [episodes[i]["mode"] for i in (39, 40)] == ["stationary", "verticalOnly"]
            intervals = np.array([39])
        else:
            intervals = np.flatnonzero(active[:-1] != active[1:])
        if not len(intervals):
            continue
        exercised = True
        cursors = (intervals[:, None] + np.array([.125, .5, .875])).ravel()
        points = sample_rig(rig, cursors)
        free = decode_rig(rig, sample_rig_pose_coordinates(rig, cursors))
        joints = [rig["jointNames"].index(f"{side}_{part}") for part in ("knee", "ankle", "foot")]
        np.testing.assert_allclose(points[:, joints], free[:, joints], atol=1e-12)
        for joint in joints:
            lengths = np.linalg.norm(points[:, joint] - points[:, rig["parents"][joint]], axis=1)
            np.testing.assert_allclose(lengths, np.linalg.norm(rig["offsets"][joint]), atol=1e-12)
    assert exercised, "fixture must contain a supported/unknown boundary"


def test_phase_mirror_has_no_exact_key_hole_in_supported_interval(monkeypatch):
    from test_continuous_contact_transition import _fixture_rig
    from exercise_motion_pkg import contact_interpolation
    from exercise_motion_pkg.rig_playback import sample_rig

    rig = _fixture_rig()
    tracks = rig["contactFootTracks"]
    del tracks["left"]
    rig["_canonicalExecutionForSampling"] = {"legs": "mirrored"}
    # Isolate evaluation under existing exact-mirror authority. The fixture
    # has independent raw leg poses, as a perturbed phase proposal can have.
    monkeypatch.setattr(contact_interpolation, "_native_mirrored_leg_sampling_authority",
                        lambda *_: ("right", True))
    values = np.asarray(rig["coordinates"])
    quaternions = Rotation.from_rotvec(values[:, 3:].reshape(-1, 3)).as_quat()
    rig["materialPhaseTrack"] = compile_phase_track(
        np.c_[values[:, :3], quaternions.reshape(len(values), -1)], wrap=True)
    active = np.asarray(tracks["right"]["active"])
    key = np.flatnonzero(active[1:-1] & active[:-2] & active[2:])[0] + 1
    left = rig["jointNames"].index("left_knee")
    h = 1e-6
    poses, material = sample_rig(
        rig, [key-h, key, key+h], wrap=True, return_side_axes=True)
    for channel in (poses[:, left], material["left"]):
        np.testing.assert_allclose(channel[1], (channel[0] + channel[2]) / 2, atol=1e-7)
    parent = rig["parents"][left]
    np.testing.assert_allclose(np.linalg.norm(poses[:, left] - poses[:, parent], axis=1),
                               np.linalg.norm(rig["offsets"][left]), atol=1e-12)
