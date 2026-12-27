"""Disable only the new claim roles with identical persisted model inputs."""
from pathlib import Path
import runpy,sys
from exercise_library_generator_pkg import evidence_gaps
from blind import read,save,root
from plan_generate import generate
resolve=evidence_gaps.resolve
def retained(*args):
    return {reason:c for reason,c in resolve(*args).items()
            if c['role'] in {'paired_grip','roll','clearance','continuous_support','worn_brace'}}
evidence_gaps.resolve=retained
old=root.parent/'claims_20261227_8OiFy4'
sys.path.insert(0,str(old))
def compare(file,values):
    baseline=read('../recovery_20261227_Wzvj8s/'+file)
    assert len(baseline)==len(values)
    keys=('id','status','reasons','duplicateOf','evidenceGaps','findings')
    for a,b in zip(baseline,values,strict=True):
        assert all(a.get(k,[])==b.get(k,[]) for k in keys),a['id']
    print('Reproduced prior decisions and reasons',file,len(values))
generate.save=compare
runpy.run_path(str(old/'replay.py'))
sys.argv=['run.py','--offline']
from exercise_library_generator_pkg import catalogue_review
audit=catalogue_review.audit
def capture(*args,**kwargs):
    results=audit(*args,**kwargs)
    save('without_new_roles.json',results)
    return results
catalogue_review.audit=capture
sys.argv.append('--prior-roles')
runpy.run_path(str(root/'run.py'))
