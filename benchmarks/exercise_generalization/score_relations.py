"""Measure explicit signature vetoes, with no names, equipment or inferred traces."""
import json
from pathlib import Path
import sys

from exercise_library_generator_pkg.movement_signature import signature


def compare(cases):
    results = {}
    for case in cases:
        key = case['id']
        if key in results:
            raise ValueError(f'Duplicate case {key}')
        original, equivalent, foil = (
            signature(dict(exerciseType='BODY_WEIGHT', planningProfile=dict(inferred=case[k])), {}, {})
            for k in ('original', 'equivalent', 'foil'))
        results[key] = dict(falseVeto=original.incompatible(equivalent),
                            detected=original.incompatible(foil),
                            transferred=equivalent.incompatible(foil))
    return results


if __name__ == '__main__':
    print(json.dumps(compare(json.loads(Path(sys.argv[1]).read_text())), indent=2))
