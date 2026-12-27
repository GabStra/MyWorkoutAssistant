"""Replay the two original decision owners against the same captured observations."""
from importlib.util import module_from_spec,spec_from_file_location
from pathlib import Path
import sys
from consistency import run,catalogue_review
from exercise_library_generator_pkg import evidence_gaps

root=Path(__file__).parent
def load(name):
    key='exercise_library_generator_pkg.before_'+name
    spec=spec_from_file_location(key,root/'pre'/(name+'.py'))
    module=module_from_spec(spec)
    sys.modules[key]=module
    spec.loader.exec_module(module)
    return module

evidence_gaps.resolve=load('physical_evidence').resolve
original=load('phase_review').observed_conflicts
catalogue_review.observed_conflicts=lambda row, decision, trace, motion: original(row, decision, trace)
catalogue_review.support_conflicts=lambda *args: ()
for variant in sys.argv[1:]:
    run(root,variant,'baseline',False,8)
