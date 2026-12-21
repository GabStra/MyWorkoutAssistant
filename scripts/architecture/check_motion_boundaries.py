"""Audit the Phase 3 map without loading generator code or starting workers."""
import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "docs/motion_map/modules.md"

# Direct dependencies only. A domain can always import its own modules.
BASE = {"contracts", "infrastructure", "caching"}
ANATOMY = BASE | {"fitting.anatomy"}
CONTACTS = ANATOMY | {"fitting.contacts"}
OPT = CONTACTS | {"fitting.optimization"}
ALLOWED = {
    "root": {"contracts"},
    "contracts": set(),
    "infrastructure": {"contracts"},
    "caching": {"contracts", "infrastructure"},
    "fitting.anatomy": BASE,
    "fitting.contacts": ANATOMY,
    "fitting.optimization": CONTACTS,
    "fitting.recovery": OPT,
    "reconstruction": CONTACTS,
    "source_validation": CONTACTS | {"reconstruction"},
    "discovery": BASE | {"source_validation"},
    "rendering": CONTACTS | {"reconstruction"},
    "review": BASE | {"rendering", "source_validation"},
    "validation": CONTACTS | {"source_validation", "review", "reconstruction"},
    "publication": BASE | {"validation", "rendering"},
}
ALLOWED["orchestration"] = set(ALLOWED) - {"root"}


def imports(package):
    """Use relative dotted file names, including explicit package initializers."""
    files = {'.'.join(p.relative_to(package).with_suffix('').parts): p
             for p in package.rglob("*.py")}
    names = {package.name + "." + key: key for key in files}
    for key in files:
        if key.split(".")[-1] == "__init__":
            names[(package.name + "." + key).removesuffix(".__init__")] = key
    graph = {key: set() for key in files}
    for key, path in files.items():
        parent = (package.name + "." + key).rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), parent)
                for alias in node.names:
                    child = base + "." + alias.name
                    targets.append(child if child in names else base)
            for target in targets:
                if target == package.name or target.startswith(package.name + "."):
                    if target not in names:
                        raise ValueError(f"{path}:{node.lineno}: unknown module {target}")
                    if names[target] != key:
                        graph[key].add(names[target])
    return graph


def read_map(path):
    owners, callers, debt = {}, {}, set()
    for line in path.read_text().splitlines():
        if not line.startswith("| ") or line.startswith("| Module "):
            continue
        name, domain, plan, incoming, exceptions = map(str.strip, line.strip("|").split("|"))
        if name in owners or domain not in ALLOWED or not plan:
            raise ValueError(f"duplicate module or invalid row: {line}")
        owners[name] = domain
        callers[name] = set(incoming.split()) - {"-"}
        debt.update((name, target) for target in exceptions.split() if target != "-")
    return owners, callers, debt


def forbidden(graph, owners):
    return {(a, b) for a, targets in graph.items() for b in targets
            if owners[b] != owners[a] and owners[b] not in ALLOWED[owners[a]]}


def check(graph, owners, callers, debt):
    tuple(TopologicalSorter(ALLOWED).static_order())
    if graph.keys() != owners.keys():
        raise ValueError(f"inventory mismatch: {sorted(graph.keys() ^ owners.keys())}")
    tuple(TopologicalSorter(graph).static_order())
    actual = forbidden(graph, owners)
    if actual != debt:
        raise ValueError(f"new forbidden: {sorted(actual - debt)}, retired: {sorted(debt - actual)}")
    for target, expected in callers.items():
        incoming = {src for src in graph if target in graph[src]}
        if incoming != expected:
            raise ValueError(f"{target}: changed callers {sorted(incoming ^ expected)}")


if __name__ == "__main__":
    graph = imports(ROOT / "exercise_motion_pkg")
    owners, callers, debt = read_map(MAP)
    check(graph, owners, callers, debt)
    print(f"{len(graph)} modules, {sum(map(len, graph.values()))} imports, "
          f"acyclic, {len(debt)} recorded boundary violations")
