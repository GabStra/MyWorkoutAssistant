"""Resume skip must recognize the bake/selection_manifest.json path the launcher writes."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _launcher():
    path = REPO_ROOT / "scripts" / "run_motion_wave_linux.py"
    spec = importlib.util.spec_from_file_location("run_motion_wave_linux_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_already_selected_reads_bake_and_selected_manifests(tmp_path):
    module = _launcher()
    exercise = tmp_path / "squat"
    assert module._already_selected(exercise) is False
    _write(exercise / "bake" / "selection_manifest.json", {"selectedResults": []})
    assert module._already_selected(exercise) is False
    _write(exercise / "bake" / "selection_manifest.json", {"selectedResults": [{"exerciseName": "Squat"}]})
    assert module._already_selected(exercise) is True
    legacy = tmp_path / "raise"
    _write(legacy / "selected" / "selection_manifest.json", {"selectedResults": [{"exerciseName": "Raise"}]})
    assert module._already_selected(legacy) is True
