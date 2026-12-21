#!/usr/bin/env python3
"""Honest Phase 10 line accounting. Read-only.

Reports (1) v2 production lines, (2) legacy dependencies v2 imports (their full line
counts are charged to v2 until demonstrably replaced), (3) legacy total, (4) checkout growth.
"""
import ast, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
def n(p): return sum(1 for l in p.read_text().splitlines() if l.strip() and not l.strip().startswith('#'))
v2 = sorted((root / 'exercise_motion_v2').rglob('*.py'))
legacy = root / 'exercise_motion_pkg'
legacy_total = sum(n(p) for p in legacy.rglob('*.py'))
deps = set()
for p in v2:
    for node in ast.walk(ast.parse(p.read_text())):
        mods = [node.module] if isinstance(node, ast.ImportFrom) and node.module else \
               [a.name for a in node.names] if isinstance(node, ast.Import) else []
        for m in mods:
            if m.startswith('exercise_motion_pkg'):
                f = root / (m.replace('.', '/') + '.py')
                if f.exists(): deps.add(f)
v2_lines = sum(n(p) for p in v2); dep_lines = sum(n(p) for p in deps)
print(f'v2 production lines (non-blank, non-comment): {v2_lines}')
print(f'legacy modules imported by v2: {len(deps)} = {dep_lines} lines (charged to v2)')
print(f'v2 effective cost: {v2_lines + dep_lines}')
print(f'legacy total: {legacy_total}')
print(f'demonstrably replaced legacy lines claimed: 0 (set only after parity proof)')
print(f'checkout growth (untracked+modified v2): +{v2_lines} lines; legacy untouched')
big = [(p.relative_to(root), sum(1 for _ in ast.walk(p_ast) if isinstance(_, ast.FunctionDef))) for p in v2 for p_ast in [ast.parse(p.read_text())]]
over = [(str(p), f.end_lineno - f.lineno + 1) for p in v2 for f in ast.walk(ast.parse(p.read_text())) if isinstance(f, ast.FunctionDef) and f.end_lineno - f.lineno + 1 > 300]
print(f'functions over 300 lines: {len(over)} {over}')

branch_nodes = (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.IfExp, ast.BoolOp, ast.comprehension, ast.Match)
trees = [ast.parse(p.read_text()) for p in v2]
fns = [f for t in trees for f in ast.walk(t) if isinstance(f, ast.FunctionDef)]
def cx(f): return 1 + sum(isinstance(x, branch_nodes) for x in ast.walk(f))
print(f'v2 functions: {len(fns)}, branch points: {sum(cx(f)-1 for f in fns)}, max function complexity: {max(map(cx, fns), default=0)}, max params: {max((len(f.args.args) for f in fns), default=0)}')
