import json
from pathlib import Path

from exercise_motion_pkg import bake_and_rank as bake


class _Request:
    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.body_model_root = self.llama_cpp_model = self.llama_cpp_mmproj = None
        self.authoritative_exercise_motion_context = None

    def __getattr__(self, name):
        return None


def _alias(root: Path, key: str, window: tuple[float, float], media: bytes = b"cut", clock_path: str = "a"):
    ranked = bake.RankedCandidate(
        exercise_index=0, candidate_rank=0, exercise_id="ex", exercise_name="Pull-Up", exercise_slug="ex",
        candidate={"videoId": "v", "sourceWindowAttemptKey": key,
                   "sourceWindowAttemptIndex": int(key[1:]),
                   "sourceChunkHint": {"startSeconds": window[0], "endSeconds": window[1]}},
    )
    workspace = root / ranked.workspace_slug
    (workspace / "input").mkdir(parents=True)
    (workspace / "segment_detection").mkdir()
    (workspace / "input" / "selected_segment.mp4").write_bytes(media)
    (workspace / "input" / "selected_segment.source_frame_clock.json").write_text(
        json.dumps({"sourceVideoPath": clock_path, "frames": [{"sourceTimeSec": 0.0}]}), encoding="utf-8")
    (workspace / "segment_detection" / "exact_source_pose_reference.json").write_text(
        json.dumps({"pose": {"frames": [{"joints": {"a": [0, 0]}}]}}), encoding="utf-8")
    return ranked, workspace


def _effective(root, alias):
    ranked, workspace = alias
    return bake.candidate_decision_identity(
        ranked, _Request(root), workspace / "input" / "selected_segment.mp4", effective_input=True)


def test_aliases_with_identical_inputs_share_identity_but_media_change_invalidates(tmp_path):
    first = _alias(tmp_path, "w1", (0, 10), clock_path="x")
    second = _alias(tmp_path, "w2", (3.7, 13.7), clock_path="y")
    changed = _alias(tmp_path, "w3", (4, 12), media=b"different")
    assert _effective(tmp_path, first) == _effective(tmp_path, second) is not None
    assert _effective(tmp_path, changed) != _effective(tmp_path, first)
    legacy = [bake.candidate_decision_identity(r, _Request(tmp_path), w / "input" / "selected_segment.mp4")
              for r, w in (first, second)]
    assert legacy[0] != legacy[1]


GATE = {"passed": False, "rejectionReasons": ["raw_reconstruction_kinematic_artifact"]}


def test_receipts_are_exact_and_rejection_only(tmp_path):
    current = _alias(tmp_path, "w1", (0, 10))
    identity = _effective(tmp_path, current)
    assert bake.load_effective_input_rejection(current[1], identity) is None
    bake.store_effective_input_rejection(current[1], identity, GATE)
    assert bake.load_effective_input_rejection(current[1], identity)["gate"] == GATE
    assert bake.load_effective_input_rejection(current[1], "other") is None
    bake.store_effective_input_rejection(current[1], "accepted-identity", {"passed": True})
    assert bake.load_effective_input_rejection(current[1], "accepted-identity") is None  # never an acceptance


def test_shared_generate_boundary_reuses_a_sibling_rejection_before_any_preparation(tmp_path, monkeypatch):
    prior = _alias(tmp_path, "w2", (4, 12))
    current = _alias(tmp_path, "w1", (0, 10))
    bake.store_effective_input_rejection(prior[1], _effective(tmp_path, prior), GATE)

    def forbidden(*args, **kwargs):
        raise AssertionError("reconstruction input preparation must not run on a reused rejection")

    monkeypatch.setattr(bake, "prepare_reconstruction_inference_video", forbidden)
    ranked, workspace = current
    try:
        bake.generate_candidate_motion(
            ranked, request=_Request(tmp_path), prepared_video_path=workspace / "input" / "selected_segment.mp4")
    except bake.RawMotionRejected as rejected:
        assert rejected.gate == GATE and rejected.reused_from and rejected.effective_input_identity
    else:
        raise AssertionError("expected the sibling rejection to be reused")


def _planned(tmp_path, monkeypatch, key, span, *, exact=False, source=b"parent", duration=100.0):
    from types import SimpleNamespace

    monkeypatch.setattr(bake, "read_basic_video_metadata", lambda path: SimpleNamespace(duration_seconds=duration))
    ranked, workspace = _alias(tmp_path, key, (0, 10))
    parent = tmp_path / f"parent-{key}.mp4"
    parent.write_bytes(source)
    selection = {"selectedSpan": {"startSeconds": span[0], "endSeconds": span[1]},
                 "detectionSourceVideoPath": str(parent)}
    if exact:
        selection["connectedExactCutReview"] = {"productionCheckpoint": {"sha": "x"}, "reviewPath": f"/{key}"}
    (workspace / "segment_detection" / "segment_selection.json").write_text(json.dumps(selection), encoding="utf-8")
    return _effective(tmp_path, (ranked, workspace))


def test_identical_cut_bytes_do_not_match_when_the_reconstruction_input_differs(tmp_path, monkeypatch):
    base = _planned(tmp_path, monkeypatch, "w1", (10, 20))
    assert _planned(tmp_path, monkeypatch, "w2", (10, 20)) == base                      # same padded interval
    assert _planned(tmp_path, monkeypatch, "w3", (11, 21)) != base                      # different context padding
    assert _planned(tmp_path, monkeypatch, "w4", (10, 20), exact=True) != base          # connected exact cut path
    assert _planned(tmp_path, monkeypatch, "w5", (10, 20), source=b"other source") != base
    # Spans clipped by the source bounds give the same inference input, so they still match.
    clipped = _planned(tmp_path, monkeypatch, "w6", (0.5, 4), duration=5.5)
    assert _planned(tmp_path, monkeypatch, "w8", (0.5, 4.3), duration=5.5) != clipped    # different end padding
    assert _planned(tmp_path, monkeypatch, "w9", (0.9, 5.0), duration=5.5) == _planned(
        tmp_path, monkeypatch, "w10", (0.5, 5.2), duration=5.5)                           # both clip to 0..5.5


def test_connected_exact_cuts_are_unpadded_and_share_the_preparation_resolver(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(bake, "read_basic_video_metadata", lambda path: SimpleNamespace(duration_seconds=13.73))
    parent = tmp_path / "parent.mp4"
    parent.write_bytes(b"p")
    selection = {"selectedSpan": {"startSeconds": 5.5, "endSeconds": 11.0}, "detectionSourceVideoPath": str(parent)}
    padded = bake.resolve_reconstruction_inference_interval(selection, bake.reconstruction_inference_padding_seconds(selection))
    assert (padded.start, padded.end) == (4.25, 12.25)
    exact = {**selection, "connectedExactCutReview": {"k": 1}}
    assert bake.reconstruction_inference_padding_seconds(exact) == 0.0
    assert bake.resolve_reconstruction_inference_interval(exact, 0.0) is None
    plan, source = bake.reconstruction_input_plan(exact)
    assert plan["mode"] == "selected_cut_only" and plan["paddingSeconds"] == 0.0 and source is None


def test_crashed_or_unavailable_validation_is_never_stored_or_reused(tmp_path):
    current = _alias(tmp_path, "w1", (0, 10))
    identity = _effective(tmp_path, current)
    for gate in ({"passed": False, "rejectionReasons": ["source_cut_exact_pose_validation_failed"],
                  "failureClass": "validation_execution_failed",
                  "error": "UnboundLocalError: cannot access local variable 'review'"},
                 {"passed": False, "rejectionReasons": []},
                 {"passed": False, "rejectionReasons": ["gpu_unavailable"]}):
        bake.store_effective_input_rejection(current[1], identity, gate)
        assert bake.load_effective_input_rejection(current[1], identity) is None
    # A receipt written before this rule must not be honored either.
    path = bake._effective_input_rejection_path(current[1], identity)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"effectiveInputIdentity": identity, "gate": {
        "passed": False, "rejectionReasons": ["x"], "error": "UnboundLocalError"}}), encoding="utf-8")
    assert bake.load_effective_input_rejection(current[1], identity) is None


def test_a_rejection_containing_a_crashed_validation_is_not_replayable():
    crashed = {"deterministicConfirmationAttempts": [
        {"passed": False, "failureClass": "exact_phase_failed"},
        {"passed": False, "failureClass": "validation_execution_failed",
         "error": "UnboundLocalError: cannot access local variable 'review'"}]}
    genuine = {"deterministicConfirmationAttempts": [{"passed": False, "failureClass": "exact_phase_failed"}]}
    assert bake.source_rejection_contains_execution_failure(crashed)
    assert not bake.source_rejection_contains_execution_failure(genuine)
    assert not bake.source_rejection_contains_execution_failure({})
