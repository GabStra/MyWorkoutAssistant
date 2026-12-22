#!/usr/bin/env python3
"""Honest Phase 10 line accounting. Read-only.

Charge the entire legacy package for the renderer and CLI fallback, including
transitive imports. Checkout growth is physical text churn across all paths.
"""
import ast
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent.parent
def n(p): return sum(1 for l in p.read_text().splitlines() if l.strip() and not l.strip().startswith('#'))
v2 = sorted((root / 'exercise_motion_v2').rglob('*.py'))
legacy = root / 'exercise_motion_pkg'
legacy_total = sum(n(p) for p in legacy.rglob('*.py'))
v2_lines = sum(n(p) for p in v2)
js_lines = sum(len(p.read_text().splitlines()) for p in (root / "exercise_motion_v2").rglob("*.js"))
legacy_js = sum(len(p.read_text().splitlines()) for p in legacy.rglob("*.js"))
print(f'v2 production Python (non-blank, non-comment): {v2_lines}')
print(f'v2 JavaScript (physical lines): {js_lines}')
print(f'Legacy scene and CLI fallback (whole package charged once): {legacy_total} Python + {legacy_js} JS')
print(f'Effective cost: {v2_lines + legacy_total} Python + {js_lines + legacy_js} physical JS lines')
print('Demonstrably replaced legacy lines claimed: 0')

# Phase 10 also landed pending Phase 9 changes. Include them in checkout growth only.
base = "8196c5770^"
diff = subprocess.run(["git", "diff", "--shortstat", base, "--"], cwd=root, text=True, capture_output=True)
if diff.returncode == 0:
    print(f'Tracked checkout change vs {base} (all paths, including Phase 9): {diff.stdout.strip()}')
    untracked = subprocess.check_output(["git", "ls-files", "-o", "--exclude-standard", "-z"], cwd=root)
    files = [root / name.decode() for name in untracked.split(b"\0") if name]
    added = sum(len(p.read_bytes().splitlines()) for p in files if p.is_file())
    print(f'Additional untracked files: {len(files)} ({added} physical lines)')
else:
    print(f'Checkout change unavailable: {diff.stderr.strip()}')
over = [(str(p), f.end_lineno - f.lineno + 1) for p in v2 for f in ast.walk(ast.parse(p.read_text())) if isinstance(f, ast.FunctionDef) and f.end_lineno - f.lineno + 1 > 300]
print(f'functions over 300 lines: {len(over)} {over}')

branch_nodes = (ast.If, ast.For, ast.While, ast.ExceptHandler, ast.IfExp, ast.BoolOp, ast.comprehension, ast.Match)
trees = [ast.parse(p.read_text()) for p in v2]
fns = [f for t in trees for f in ast.walk(t) if isinstance(f, ast.FunctionDef)]
def cx(f): return 1 + sum(isinstance(x, branch_nodes) for x in ast.walk(f))
print(f'v2 functions: {len(fns)}, branch points: {sum(cx(f)-1 for f in fns)}, max function complexity: {max(map(cx, fns), default=0)}, max params: {max((len(f.args.args) for f in fns), default=0)}')
