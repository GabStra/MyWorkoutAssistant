from __future__ import annotations

import json
from pathlib import Path

from exercise_motion_pkg import source_work_receipts as swr
from exercise_motion_pkg.bake_and_rank import (
    ARTIFACT_RETENTION_DEBUG,
    ArtifactRetentionProtection,
    apply_artifact_retention_policy,
    path_is_artifact_retention_protected,
    path_is_relative_to,
)


def _bundle(workspace: Path, cache: str, key: str) -> Path:
    source = workspace / "src" / f"{key}.jpg"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(key.encode())
    root = workspace / cache / "selection-bundles"
    published = swr.publish_bundle(root, key, {"frame_01.jpg": source, "frame_02.png": source}, {"k": key})
    assert published is not None
    return root


def test_retention_never_strips_shared_cache_bundles_but_prunes_candidate_debug(tmp_path):
    ws = tmp_path / "exercise"
    review_root = _bundle(ws, "source-review-cache", "bundle-a")
    question_root = _bundle(ws, "source-question-cache", "bundle-b")
    debug = ws / "candidate" / "source" / "frame_01.jpg"
    debug.parent.mkdir(parents=True)
    debug.write_bytes(b"debug")
    loose = ws / "candidate" / "frame_77.png"
    loose.write_bytes(b"debug")

    summary = apply_artifact_retention_policy(ws, {"selected": {}}, mode=ARTIFACT_RETENTION_DEBUG)

    assert not debug.exists() and not loose.exists()
    assert swr.load_bundle(review_root, "bundle-a") is not None
    assert swr.load_bundle(question_root, "bundle-b") is not None
    assert summary["sharedCacheExcludedCount"] >= 4
    assert {"protectionSeconds", "fileDeletionSeconds"} <= set(summary["timings"])


def test_indexed_protection_matches_the_linear_predicates(tmp_path):
    base = tmp_path.resolve()
    protected = {base / "a" / "keep.json", base / "b", base / "ab" / "x" / "y.pkl"}
    index = ArtifactRetentionProtection(protected)
    probes = [base / "a" / "keep.json", base / "a" / "other.json", base / "a", base / "b" / "deep" / "f.pkl",
              base / "b", base / "bb" / "f.pkl", base / "ab" / "x", base / "ab", base / "ab" / "x" / "y.pkl",
              base / "c" / "z", base]
    for probe in probes:
        assert index.covers(probe) == path_is_artifact_retention_protected(probe, protected), probe
        linear_dir = path_is_artifact_retention_protected(probe, protected) or any(
            path_is_relative_to(item, probe) for item in protected)
        assert index.keeps_directory(probe) == linear_dir, probe
