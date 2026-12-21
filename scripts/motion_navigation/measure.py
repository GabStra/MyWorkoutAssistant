"""Measure static package dependencies, including deferred and conditional imports."""
import ast
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.architecture.check_motion_boundaries import ROOT, imports


def reachable(start, graph):
    seen = set()
    todo = [start]
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo.extend(graph[current] - seen)
    return seen


def main(package=ROOT / "exercise_motion_pkg"):
    edges = imports(package)
    sizes = {}
    functions = []
    for module in sorted(edges):
        path = package.joinpath(*module.split(".")).with_suffix(".py")
        source = path.read_text()
        sizes[module] = len(source.splitlines())
        for node in ast.walk(ast.parse(source, filename=str(path))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append((node.end_lineno - node.lineno + 1, module, node.lineno, node.name))

    reverse = {m: {k for k in edges if m in edges[k]} for m in edges}
    pairs = [(m, n) for m in edges for n in sorted(edges[m] & reverse[m]) if m < n]
    remaining = set(edges)
    groups = []
    while remaining:
        start = min(remaining)
        group = reachable(start, edges) & reachable(start, reverse)
        remaining -= group
        if len(group) > 1:
            groups.append(len(group))
    print("modules, lines, functions, spans >500:", len(edges), sum(sizes.values()),
          len(functions), sum(f[0] > 500 for f in functions))
    print("edges, reciprocal pairs, SCC sizes >1:", sum(map(len, edges.values())),
          len(pairs), sorted(groups, reverse=True))
    print("module lines out in reciprocal")
    for m in sorted(sizes, key=sizes.get, reverse=True):
        print(m, sizes[m], len(edges[m]), len(reverse[m]), len(edges[m] & reverse[m]))
    for row in sorted(functions, reverse=True)[:10]:
        print(*row)
    for a, b in pairs:
        print(a, "<->", b)


if __name__ == "__main__":
    main()
