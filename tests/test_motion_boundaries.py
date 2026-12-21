"""Static checks only. The temporary packages are never executed."""
from graphlib import CycleError

import pytest

from scripts.architecture.check_motion_boundaries import (
    MAP, ROOT, check, imports, read_map,
)


def test_current_motion_map():
    owners, callers, debt = read_map(MAP)
    assert not debt, "Phase 5 retired every import outside the domain policy"
    check(imports(ROOT / "exercise_motion_pkg"), owners, callers, debt)


def fixture_graph(tmp_path, sources):
    package = tmp_path / "motion"
    for name, source in sources.items():
        path = package / (name + ".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    return imports(package)


def test_nested_reexport_and_deferred_forbidden_edge(tmp_path):
    graph = fixture_graph(tmp_path, {
        "__init__": "",
        "core/__init__": "from .leaf import value as exposed",
        "core/leaf": "def f():\n    if False:\n        from ..jobs import run as start",
        "jobs/__init__": "from .run import main",
        "jobs/run": "",
        "consumer": "from motion.core import exposed\nimport motion.jobs.run as job",
    })
    assert graph == {
        "__init__": set(),
        "core.__init__": {"core.leaf"},
        "core.leaf": {"jobs.run"},
        "jobs.__init__": {"jobs.run"},
        "jobs.run": set(),
        "consumer": {"core.__init__", "jobs.run"},
    }
    owners = {key: "contracts" if key.startswith("core.") else "orchestration"
              for key in graph}
    with pytest.raises(ValueError, match="new forbidden.*core.leaf.*jobs.run"):
        check(graph, owners, {}, set())


def test_indirect_cycle_even_with_allowed_domains(tmp_path):
    graph = fixture_graph(tmp_path, {
        "__init__": "",
        "a": "from . import b",
        "b": "def f():\n    import motion.c",
        "c": "from motion.a import thing",
    })
    with pytest.raises(CycleError) as error:
        check(graph, dict.fromkeys(graph, "contracts"), {}, set())
    assert set(error.value.args[1]) == {"a", "b", "c"}


def test_inventory_drift(tmp_path):
    path = tmp_path / "map.md"
    row = "| leaf | contracts | Keep together | - | - |\n"
    path.write_text(row * 2)
    with pytest.raises(ValueError, match="duplicate"):
        read_map(path)
    path.write_text(row)
    with pytest.raises(ValueError, match="inventory mismatch"):
        check({"other": set()}, *read_map(path))


def test_replacing_one_forbidden_edge_with_another_fails():
    graph = {"leaf": {"new"}, "old": set(), "new": set()}
    owners = {"leaf": "contracts", "old": "orchestration", "new": "orchestration"}
    with pytest.raises(ValueError, match="new forbidden.*leaf.*new.*retired.*old"):
        check(graph, owners, {}, {("leaf", "old")})
