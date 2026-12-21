"""Keep package dependencies acyclic, including function-local and conditional imports."""
import ast
from graphlib import TopologicalSorter
from pathlib import Path


def test_motion_package_imports_have_a_topological_order():
    package = Path(__file__).resolve().parents[1] / "exercise_motion_pkg"
    modules = {path.stem: path for path in package.glob("*.py")}
    graph = TopologicalSorter()
    for module, path in modules.items():
        dependencies = set()
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, ast.Import):
                dependencies.update(
                    alias.name.split(".")[1] for alias in node.names
                    if alias.name.startswith(package.name + ".")
                )
            elif isinstance(node, ast.ImportFrom):
                source = node.module or ""
                if node.level == 1 and source:
                    dependencies.add(source.split(".")[0])
                elif source == package.name or (node.level == 1 and not source):
                    dependencies.update(alias.name for alias in node.names)
                elif source.startswith(package.name + "."):
                    dependencies.add(source.split(".")[1])
        graph.add(module, *(dependencies.intersection(modules) - {module}))

    # CycleError reports a concrete path even for a cycle spanning multiple modules.
    assert len(tuple(graph.static_order())) == len(modules)
