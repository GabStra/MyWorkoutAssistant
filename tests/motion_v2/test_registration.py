"""Differential checks against pre-cleanup camera receipts."""
from dataclasses import replace
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.source.evidence import load_evidence
from exercise_motion_v2.source.load import SourceError, load_raw_clip
from exercise_motion_v2.source.projection import Pose2D
from exercise_motion_v2.source.registration import register_camera
from exercise_motion_v2.source.skeleton import ALIGNMENT_JOINTS


PAIR = Path(__file__).parents[1] / "fixtures/motion_v2/pair"


@pytest.fixture(params=sorted(PAIR.glob("*/raw/motion.raw.json")), ids=lambda path: path.parents[1].name)
def sample(request):
    path = request.param
    raw = load_raw_clip(path)
    registration = json.loads(path.read_text())["metadata"]["reconstruction"]["cameraRegistration"]
    evidence = load_evidence(path.parents[1] / "cleaned/motion.cleaned.json")
    return raw, evidence, np.asarray(registration["rotationWorldToCamera"])


def test_registration_matches_retained_camera_without_distal_evidence(sample):
    raw, evidence, rotation = sample
    pose = evidence.pose
    joints = pose.joints.copy()
    joints[:, pose.names.index("left_wrist")] += 10
    camera = register_camera(raw, replace(pose, joints=joints), rotation)
    np.testing.assert_array_equal(camera.rotation, evidence.camera.rotation)
    np.testing.assert_allclose(camera.transform, evidence.camera.transform, atol=1e-12, rtol=0)
    assert camera.swap_bilateral == evidence.camera.swap_bilateral


def test_registration_rejects_reflections_and_missing_overlap(sample):
    raw, evidence, rotation = sample
    pose = evidence.pose
    with pytest.raises(SourceError, match="orientation"):
        register_camera(raw, pose, -rotation)
    with pytest.raises(SourceError, match="insufficient"):
        register_camera(raw, replace(pose, times_s=pose.times_s + 100), rotation)


def test_registration_interpolates_on_source_clock_and_ignores_missing_points(sample):
    raw, _, rotation = sample

    left = np.flatnonzero(np.diff(raw.source_time_s) > 0)
    times = (raw.source_time_s[left] + raw.source_time_s[left + 1]) / 2
    points = raw.track.joints[:, [raw.track.joint_names.index(n) for n in ALIGNMENT_JOINTS]]
    plane = ((points[left] + points[left + 1]) / 2) @ rotation[:2].T
    image = 0.75 * plane + [0.2, 0.6]
    image[::2, 1] = np.nan
    pose = Pose2D(times, image, np.isfinite(image[..., 0]).astype(float), ALIGNMENT_JOINTS)
    scale, roll, x, y, u, v = register_camera(raw, pose, rotation).transform
    np.testing.assert_allclose([scale, roll, u - scale * x, v - scale * y], [0.75, 0, 0.2, 0.6], atol=1e-12)


def test_limbs_overrule_a_torso_that_gives_the_wrong_image_scale():
    raw = load_raw_clip(sorted(PAIR.glob("*/raw/motion.raw.json"))[0])
    names = tuple(f"{side}_{part}" for side in ("left", "right")
                  for part in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"))
    times, first = np.unique(raw.source_time_s, return_index=True)
    plane = raw.track.joints[first][:, [raw.track.joint_names.index(n) for n in names]][..., :2]
    image = 0.75 * plane + [0.2, 0.6]
    torso = [names.index(n) for n in ALIGNMENT_JOINTS]
    middle = image[:, torso].mean(axis=1, keepdims=True)
    image[:, torso] = middle + 0.7 * (image[:, torso] - middle)  # the torso reads short
    pose = Pose2D(times, image, np.ones(image.shape[:2]), names)

    def scale(pose):
        return register_camera(raw, pose, np.eye(3)).transform[0]

    torso_only = scale(Pose2D(times, image[:, torso], np.ones((len(times), len(torso))), ALIGNMENT_JOINTS))
    assert torso_only < 0.6
    assert scale(pose) == pytest.approx(0.75, rel=0.1)
    # One limb that does not agree leaves no proof against the torso.
    arm = [names.index(f"left_{part}") for part in ("shoulder", "elbow", "wrist")]
    doubted = image.copy()
    doubted[:, arm[1:]] = doubted[:, arm[:1]] + 0.3 * (doubted[:, arm[1:]] - doubted[:, arm[:1]])
    assert scale(Pose2D(times, doubted, pose.confidence, names)) == pytest.approx(torso_only, abs=1e-12)


@pytest.mark.parametrize("native,reference", list(zip(json.loads((PAIR / "native.json").read_text()),
                                                     json.loads((PAIR / "clips.json").read_text()), strict=True)))
def test_detector_path_replays_source_evidence(native, reference):
    raw = load_raw_clip(native["raw_motion_path"])
    actual = load_evidence(native["registration_path"], native.get("contact_path"), raw=raw)
    expected = load_evidence(reference["registration_path"], reference["contact_path"])
    assert actual.pose.names == expected.pose.names
    for field in ("times_s", "joints", "confidence"):
        np.testing.assert_array_equal(getattr(actual.pose, field), getattr(expected.pose, field))
    np.testing.assert_array_equal(actual.camera.transform, expected.camera.transform)
    assert actual.contacts == expected.contacts


@pytest.mark.parametrize("fault", ["parent", "exposure", "support", "travel", "missing"])
def test_observation_failures_do_not_fall_back_to_inferred_contact(tmp_path, fault):
    entry = next(row for row in json.loads((PAIR / "native.json").read_text()) if "contact_path" not in row)
    raw = load_raw_clip(entry["raw_motion_path"])
    doc = json.loads(Path(entry["registration_path"]).read_text())
    frame = doc["pose"]["frames"][2]
    if fault == "parent":
        doc["clock"]["sourceVideoSha256"] = "different"
    elif fault == "exposure":
        frame["sourceParentFrameIndex"] += 1
    elif fault == "support":
        doc["support"]["sourceVideoSha256"] = "different"
    elif fault == "travel":
        frame["joints"]["left_ankle"][0] += 0.1
    else:
        frame["jointConfidence"]["right_ankle"] = 0
    path = tmp_path / "observations.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(SourceError):
        load_evidence(path, raw=raw)


def test_patch_contacts_follow_parent_exposures_across_duplicate_and_unknown_gap():
    from exercise_motion_v2.source.contact import contact_masks

    row = next(r for r in json.loads((PAIR / "exposures.json").read_text()) if "contact_path" in r)
    raw = load_raw_clip(row["raw_motion_path"])
    evidence = load_evidence(row["registration_path"], row["contact_path"], raw=raw)
    masks = contact_masks(evidence.contacts, raw.track.joint_names, len(raw.source_time_s))
    assert masks["left_foot"].all()
    expected = np.isin(raw.source_frame_index, np.r_[1589:1594, 1597:1651])
    np.testing.assert_array_equal(masks["right_foot"], expected)


def test_standalone_detector_clock_and_sparse_contacts_reuse_geometry(tmp_path, monkeypatch):
    from exercise_motion_v2.orchestrate.clips import load_clips, source_paths
    from exercise_motion_v2.source import build_source, edge
    from exercise_motion_v2.source.build import SourceResult
    from exercise_motion_v2.stages import StageRunner

    row = next(r for r in json.loads((PAIR / "exposures.json").read_text()) if "contact_path" in r)
    data = json.loads(Path(row["registration_path"]).read_text())
    pose = data["pose"]
    pose["sourcePoseEvidenceAudit"] = {"unresolved": pose.pop("unresolved")}
    paths = {key: tmp_path / key for key in ("registration_path", "selected_clock_path", "contact_path")}
    paths["registration_path"].write_text(json.dumps({"sourceVideoSha256": pose["sourceVideoSha256"], "pose": pose}))
    paths["selected_clock_path"].write_text(json.dumps(data["clock"]))
    patch = json.loads(Path(row["contact_path"]).read_text())
    patch["feet"] = {side: {"rayObservations": rows} for side, rows in patch["feet"].items()}
    manifest = tmp_path / "clips.json"
    manifest.write_text(json.dumps([{**row, **{k: str(v) for k, v in paths.items()}}]))
    cache = StageRunner(tmp_path / "cache")

    def refine(raw, evidence, *, input_is_one_repetition):
        assert not evidence.contacts and not evidence.covered_feet
        return SourceResult(raw.track, raw, (), 0, None, None)

    monkeypatch.setattr(edge, "analyze", refine)

    def prepare():
        contacts = {"metrics": {"sourceFootSupportEvidence": {"footPatchEvidence": patch}}}
        paths["contact_path"].write_text(json.dumps(contacts))
        (clip,), inputs = load_clips(manifest)
        result = build_source(*source_paths(clip, inputs), cache=cache)
        return clip, result.track.observed_contact

    first, active = prepare()
    assert active["right_foot"].sum() == 59
    patch["feet"]["right"]["rayObservations"] = []
    second, empty = prepare()
    assert not empty["right_foot"].any() and empty["left_foot"].all()
    assert first.clock_sha == second.clock_sha and first.contact_sha != second.contact_sha
    assert [r.hit for r in cache.receipts] == [False, True]
    data["clock"]["outputVideoSha256"] = "different"
    paths["selected_clock_path"].write_text(json.dumps(data["clock"]))
    with pytest.raises(SourceError, match="identity"):
        prepare()
