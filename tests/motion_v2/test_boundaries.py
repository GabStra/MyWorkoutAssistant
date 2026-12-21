"""Clean-architecture guard: dependencies point inward to contracts; stage packages never import each other."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "exercise_motion_v2"
STAGES = {"source", "fit", "physics", "render", "validate", "discovery", "reconstruct", "publish"}


def _imports(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            yield node.level, node.module or "", [a.name for a in node.names]
        elif isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name, []


def _targets(path, pkg):
    """Yield the top-level v2 package each import reaches (None for non-v2)."""
    depth = len(path.relative_to(ROOT).parts) - 1  # directories below the v2 root
    for level, mod, names in _imports(path):
        if level == 0 and mod.split(".")[0] == "exercise_motion_v2":
            parts = mod.split(".")[1:] or names[:1]
            yield parts[0] if parts else None
        elif level and level > depth:  # relative import reaching the v2 root
            parts = mod.split(".") if mod else names[:1]
            yield parts[0]


def test_stage_packages_do_not_import_each_other_or_orchestration():
    bad = []
    for pkg in STAGES:
        for f in (ROOT / pkg).rglob("*.py"):
            for t in _targets(f, pkg):
                if t in (STAGES - {pkg}) | {"orchestrate"}:
                    bad.append(f"{f.relative_to(ROOT)} -> {t}")
    assert not bad, bad


def test_core_modules_depend_on_nothing_above_them():
    for name in ("contracts.py", "stages.py"):
        up = [t for t in _targets(ROOT / name, None) if t in STAGES | {"orchestrate"}]
        assert not up, (name, up)


def test_no_legacy_imports_outside_the_fallback_hook():
    for f in ROOT.rglob("*.py"):
        if f.name == "legacy.py":
            continue
        assert not any(m.startswith("exercise_motion_pkg") for _, m, _ in _imports(f)), f
