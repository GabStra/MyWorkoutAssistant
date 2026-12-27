"""Replay the existing generator fixture and compare complete output with review enabled."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from exercise_library_generator_pkg import relation_review

spec = importlib.util.spec_from_file_location('fixture', 'tests/test_exercise_library_generator_e2e.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
generate = fixture.generate_exercise_library
results = []
reports = []
def capture(**kwargs):
    coverage = {}
    if len(results) >= 2:
        kwargs['relation_call'] = lambda *a, **k: '{"facts":[]}'
    library = generate(**kwargs, coverage_report=coverage)
    results.append(library)
    reports.append(coverage)
    return library
fixture.generate_exercise_library = capture
for _ in range(2):
    with TemporaryDirectory() as tmp:
        fixture.test_generator_emits_definitions_only_with_exact_equipment_and_deterministic_ids(Path(tmp))
assert len(results)==4 and results[:2] == results[2:]
assert 'relationReview' not in reports[0]
assert [r['id'] for r in reports[2]['relationReview']] == [r['id'] for r in results[2]['exerciseDefinitions']]
print(len(reports[2]['relationReview']), 'reviewed, unchanged library')
