"""Run the two blind reconstruction passes or reproduce them offline."""
import sys
from history_replay import DEST, INCREMENTAL, read, generate, save, digest
from exercise_library_generator_pkg.legacy_estimates import estimate, geometry

FOLDER = DEST / 'blind'


def run(rows, gear, records, folder, live, method=estimate):
    generate.CACHE = folder / 'cache'
    generate.CACHE.mkdir(parents=True, exist_ok=True)
    if live:
        model = generate.resolve_llm_endpoint().model
        call = generate.make_call(generate.build_llm_client(max_retries=0), model)
    else:
        model = read(folder / 'estimates.json')['model']
        def call(messages):
            return (generate.CACHE / digest([model, messages])).read_text()
    estimates = method(rows, gear, records, call, model)
    save(folder / 'estimates.json', estimates)
    return estimates


if __name__ == '__main__':
    active = read(INCREMENTAL / 'quality-audit/active.json')
    solver = '--solver' in sys.argv
    run(active['exerciseDefinitions'], active, read(DEST / 'active-physics.json'),
        FOLDER / 'solver/patterns' if solver else FOLDER, '--live' in sys.argv, geometry if solver else estimate)
