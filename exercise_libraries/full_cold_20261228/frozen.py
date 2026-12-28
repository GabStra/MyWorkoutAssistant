"""Reproduce the exact original selection on recovery, including both discovery passes."""
from prepare import *
from exercise_library_generator_pkg import structured_discovery as sd
saved=read(root/'recovery/checkpoint.coverage.json')
def frozen(equipment,allowed,request,scope,baseline,invoke,receipt,**kwargs):
    match=next(d for d in saved['inventoryScopes'] if scope.startswith(d['scope']))
    receipt.update(match)
    return [p['candidate'] for p in match['renderedPlans']]
sd.discover_scope=frozen
import resume
