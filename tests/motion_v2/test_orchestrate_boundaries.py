"""Orchestration may depend on contracts, stages and stage packages; emit/policy/resources stay pure."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "exercise_motion_v2" / "orchestrate"
STAGE_PKGS = {"source", "fit", "physics", "validate", "render", "reconstruct", "publish"}
# Only these modules may know stage packages (adapters/edges); everything else sees contracts only.
ADAPTERS = {"stagefactory.py", "clips.py", "package.py", "generate.py", "utilities.py", "windows.py", "__main__.py"}


def _v2_targets(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level == 2 and node.module:
            yield node.module.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 2:
            yield from (a.name for a in node.names)


def test_only_adapters_import_stage_packages():
    bad = [f"{f.name}->{t}" for f in ROOT.glob("*.py") if f.name not in ADAPTERS
           for t in _v2_targets(f) if t in STAGE_PKGS]
    assert not bad, bad


def test_driver_core_does_not_import_the_adapter_layer():
    for name in ("pipeline.py", "policy.py", "resources.py", "emit.py"):
        targets = set(_v2_targets(ROOT / name))
        assert not targets & STAGE_PKGS, name


def test_legacy_names_live_only_in_legacy_module():
    for f in ROOT.glob("*.py"):
        if f.name != "legacy.py":
            assert "exercise_motion_pkg" not in f.read_text() or f.name == "__main__.py", f
