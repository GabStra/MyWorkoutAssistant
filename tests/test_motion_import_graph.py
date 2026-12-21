"""Keep package dependencies acyclic, including function-local and conditional imports."""
from graphlib import CycleError, TopologicalSorter

import pytest

from scripts.architecture.check_motion_boundaries import ROOT, imports
from scripts.motion_navigation.measure import main as measure


def test_motion_package_imports_have_a_topological_order():
    graph = imports(ROOT / "exercise_motion_pkg")
    # CycleError reports a concrete path even for a cycle spanning multiple modules.
    assert len(tuple(TopologicalSorter(graph).static_order())) == len(graph)


def test_nested_cycle_with_duplicate_basenames(tmp_path, capsys):
    package = tmp_path / "motion"
    nested = package / "core"
    nested.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (nested / "__init__.py").write_text("")
    (package / "leaf.py").write_text("from .core import leaf as implementation")
    (nested / "leaf.py").write_text("def f():\n    if False:\n        from .. import leaf")
    with pytest.raises(CycleError):
        tuple(TopologicalSorter(imports(package)).static_order())
    measure(package)
    report = capsys.readouterr().out.splitlines()
    assert report[0].endswith(" 4 4 1 0")
    assert report[1].endswith(" 2 1 [2]")
    assert "core.leaf <-> leaf" in report
