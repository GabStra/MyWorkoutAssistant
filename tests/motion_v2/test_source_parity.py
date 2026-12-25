"""Source stage: same-input differentials vs legacy owners, retained-clip end-to-end bounds, invariants.

Legacy imports are allowed here only. Retained fixtures live under /var/tmp (override MOTION_V2_PAIR_DIR);
tests skip when absent.
"""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_v2.source import analyze, build_source, load_raw_clip, propose_cycles, slice_track, whole_clip_cycle
from exercise_motion_v2.source import articulation
from exercise_motion_v2.source import clean as C
from exercise_motion_v2.source.evidence import load_evidence
from exercise_motion_v2.source.load import SourceError
from exercise_motion_v2.source.skeleton import bones

PAIR = Path(os.environ.get("MOTION_V2_PAIR_DIR", str(Path(__file__).resolve().parents[1] / "fixtures/motion_v2/pair")))
CLIPS = {"incline": "incline-dumbbell-bench-press-001-luxwvgrpwrk",
         "lateral": "dumbbell-lateral-raise-001-c-54btu2cic-window-02-10983-20983"}
# Measured with 2D-guided refinement + head plausibility: median 0.73/0.52 mm, max 12.5/3.4 mm (lateral/incline).
# Not ported (sub-mm effect): legacy core/limb temporal smoothing and distal foot heading.
E2E_BOUND_MM = {"incline": (2.0, 8.0), "lateral": (2.0, 20.0)}
LEGACY_INITIAL_OBJECTIVE = {"incline": 8911.043782815064, "lateral": 3017.0647333775482}
FULL_BAKED = "wear/skeleton.baked.full-input.adaptive-baseline.json"
RETAINED = PAIR  # baked payloads now live in tests/fixtures/motion_v2/pair/*/wear


def _baked(name):
    for root in (PAIR, RETAINED):
        if (root / name / FULL_BAKED).exists():
            return root / name / FULL_BAKED
    pytest.skip("baked foot-contact evidence unavailable")
STAGE_TOL_M = 1e-9


@pytest.fixture(scope="module", params=sorted(CLIPS))
def clip(request):
    raw = PAIR / CLIPS[request.param] / "raw" / "motion.raw.json"
    if not raw.exists():
        pytest.skip("retained fixture unavailable")
    base = raw.parent.parent
    loaded = load_raw_clip(raw)
    evidence = load_evidence(base / "cleaned" / "motion.cleaned.json", _baked(base.name), raw=loaded)
    # Parity runs use legacy's solver cap and omit what legacy lacks: the visible-extension correction and
    # the smoothing of the fit's correction.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(articulation, "correction_stiffness", lambda times: 0.0)
        result = _analyze(loaded, evidence, request.param)
    return request.param, raw, result


def _analyze(loaded, evidence, key):
    return analyze(loaded, evidence, max_evaluations=80, visible_extension=False,
                   input_is_one_repetition=key == "lateral")


def _legacy_points(path, names):
    doc = json.loads(Path(path).read_text())
    return np.array([[f["joints"][n] for n in names] for f in doc["frames"]])


def test_anatomy_chain_matches_legacy_on_same_input(clip):
    from exercise_motion_pkg.fitting.recovery import anatomical_repair as A
    _, _, result = clip
    pts, names = result.raw.track.joints, list(result.raw.track.joint_names)
    p, _ = A.enforce_socket_centering(pts, names)
    p, _ = A.enforce_bilateral_chain_symmetry(p, names)
    p, _ = A.enforce_bilateral_span_rigidity(p, names)
    p, _ = A.enforce_bilateral_chain_symmetry(p, names)
    p, _ = A.enforce_bilateral_span_rigidity(p, names)
    p, _ = A.enforce_spine_axis_alignment(p, names)
    legacy = A.enforce_rigid_bone_lengths(p, names)
    assert np.abs(C.enforce_anatomy(pts, names) - legacy).max() < STAGE_TOL_M


def test_root_smoothing_matches_legacy_on_same_input(clip):
    from exercise_motion_pkg.reconstruction.cleanup import smooth_root_translation
    from exercise_motion_pkg.contracts.models import MotionClip, MotionFrame
    _, _, result = clip
    t = result.raw.track
    frames = [MotionFrame(float(ts), {n: tuple(map(float, row[i])) for i, n in enumerate(t.joint_names)})
              for ts, row in zip(t.times_s, t.joints)]
    legacy = smooth_root_translation(MotionClip(30.0, list(t.joint_names), frames), root_joint="pelvis",
                                     min_cutoff=0.6, beta=0.05, derivative_cutoff=1.0)
    expected = np.array([[f.joints[n] for n in t.joint_names] for f in legacy.frames])
    assert np.abs(C.smooth_root_xz(t.joints, t.joint_names, t.times_s, **C.ONE_EURO) - expected).max() < STAGE_TOL_M


def test_outlier_repair_matches_legacy_on_injected_spike(clip):
    from exercise_motion_pkg.reconstruction.cleanup import repair_isolated_joint_position_outliers
    from exercise_motion_pkg.contracts.models import MotionClip, MotionFrame
    _, _, result = clip
    t, pts = result.raw.track, result.raw.track.joints.copy()
    j = list(t.joint_names).index("left_wrist")
    pts[10, j] += [0.0, 0.6, 0.0]  # one sample leaves and returns to the path
    frames = [MotionFrame(float(ts), {n: tuple(map(float, row[i])) for i, n in enumerate(t.joint_names)})
              for ts, row in zip(t.times_s, pts)]
    legacy, repairs = repair_isolated_joint_position_outliers(MotionClip(30.0, list(t.joint_names), frames))
    expected = np.array([[f.joints[n] for n in t.joint_names] for f in legacy.frames])
    repaired, mask = C.repair_isolated_outliers(pts, t.joint_names)
    assert repairs and mask.sum() == len(repairs) and np.abs(repaired - expected).max() < STAGE_TOL_M


def test_end_to_end_distance_to_legacy_cleaned_is_bounded_and_reported(clip, record_property):
    key, raw, result = clip
    legacy = _legacy_points(raw.parent.parent / "cleaned" / "motion.cleaned.json", result.track.joint_names)
    err_mm = np.linalg.norm(result.track.joints - legacy, axis=-1) * 1e3
    record_property("median_mm", float(np.median(err_mm)))
    record_property("max_mm", float(err_mm.max()))
    # The incline legs follow the video, not legacy (approved): every other joint still has to agree with it.
    held = [not (key == "incline" and any(part in name for part in ("knee", "ankle", "foot")))
            for name in result.track.joint_names]
    assert np.median(err_mm) <= E2E_BOUND_MM[key][0] and err_mm[:, held].max() <= E2E_BOUND_MM[key][1]


def test_correction_smoothing_leaves_less_jitter_than_the_unsmoothed_fit(clip):
    key, raw, unsmoothed = clip
    base = raw.parent.parent
    loaded = load_raw_clip(raw)
    evidence = load_evidence(base / "cleaned" / "motion.cleaned.json", _baked(base.name), raw=loaded)
    smoothed = _analyze(loaded, evidence, key)

    def jitter(result):
        return np.sqrt((np.diff(result.track.joints, n=2, axis=0) ** 2).sum(-1).mean())

    assert jitter(smoothed) < jitter(unsmoothed)


def test_cleaned_track_invariants(clip):
    _, _, result = clip
    t = result.track
    names = list(t.joint_names)
    for c, p in bones(names):
        length = np.linalg.norm(t.joints[:, c] - t.joints[:, p], axis=-1)
        assert np.ptp(length) < 1e-9, names[c]
    assert np.all(np.diff(t.times_s) > 0) and np.isfinite(t.joints).all()
    assert np.median(t.joints[:, names.index("head"), 1] - t.joints[:, 0, 1]) > 0  # +y up


def test_cycle_ranking_matches_legacy_ranker_on_legacy_cleaned_input(clip):
    from exercise_motion_pkg.source_validation.loop_cycles import rank_loop_cycles
    key, raw, result = clip
    doc = json.loads((raw.parent.parent / "cleaned" / "motion.cleaned.json").read_text())
    legacy = rank_loop_cycles({"frames": doc["frames"], "jointNames": doc["jointNames"], "fps": doc["fps"]})
    mine = propose_cycles(_legacy_points(raw.parent.parent / "cleaned" / "motion.cleaned.json", result.track.joint_names),
                          result.track.joint_names, result.raw.fps)
    assert [(c.start, c.stop) for c in mine] == [(c["startFrame"], c["stopFrameExclusive"]) for c in legacy]
    assert abs(mine[0].score - legacy[0]["score"]) < 0.1


def test_guided_fit_starts_from_the_legacy_objective(clip):
    key, _, result = clip
    assert result.fit.applied and result.fit.evaluations == 80
    assert abs(result.fit.initial_cost - LEGACY_INITIAL_OBJECTIVE[key]) / LEGACY_INITIAL_OBJECTIVE[key] < 2e-3
    assert result.fit.final_cost < 0.5 * result.fit.initial_cost


def test_observed_contact_follows_source_evidence(clip):
    key, _, result = clip
    contact = result.track.observed_contact
    assert contact is not None and all(m.shape == result.track.times_s.shape for m in contact.values())
    if key == "incline":
        assert contact["left_foot"].all() and 55 <= contact["right_foot"].sum() <= 62  # legacy: 59-60 frames
    sliced = slice_track(result.track, whole_clip_cycle(result.track.joints, result.track.joint_names, 30.0))
    assert all(np.array_equal(sliced.observed_contact[j], contact[j]) for j in contact)


def test_source_phase_signal_and_whole_clip_authority(clip):
    key, _, result = clip
    assert result.phase is not None and np.ptp(result.phase) > 0.2
    if key == "lateral":
        assert (result.cycles[0].start, result.cycles[0].stop) == (0, 71)
    else:  # legacy (14,120): the same stop, valid but ranked below (16,120) by the v2 seam score
        assert result.cycles[0].stop == 120 and abs(result.cycles[0].start - 14) <= 2


def test_cycle_slice_is_rezeroed(clip):
    _, _, result = clip
    if not result.cycles:
        pytest.skip("no cycle")
    s = slice_track(result.track, result.cycles[0])
    assert s.times_s[0] == 0.0 and len(s.joints) == result.cycles[0].stop - result.cycles[0].start


def test_loader_rejects_non_world_and_nonuniform(tmp_path):
    doc = {"fps": 30.0, "jointNames": ["pelvis"], "source": {"coordinateSpace": "camera"},
           "frames": [{"timeSec": 0.0, "joints": {"pelvis": [0, 0, 0]}}, {"timeSec": 0.033, "joints": {"pelvis": [0, 0, 0]}}]}
    p = tmp_path / "a.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(SourceError, match="coordinateSpace"):
        load_raw_clip(p)
    doc["source"]["coordinateSpace"] = "world"
    doc["frames"][1]["timeSec"] = 0.2
    p.write_text(json.dumps(doc))
    with pytest.raises(SourceError, match="non-uniform"):
        load_raw_clip(p)
