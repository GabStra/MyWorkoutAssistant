from blind import *
import sys,runpy
from unittest.mock import patch
def snapshot(rows,*a,**kw):
    lib=dict(read('equipment.json'),exerciseDefinitions=rows)
    save('blind.json',list(project(lib)))
    save('reference.json',list(project(read('../coverage_20261227_aeUkdU/broader/library.json'))))
    print('Snapshot',len(rows))
    raise SystemExit(0)
sys.argv.append('--offline')
with patch('exercise_library_generator_pkg.mechanics.screen',snapshot):
    runpy.run_path(str(root/'run.py'))
