from pathlib import Path
import ast
root=Path('exercise_library_generator_pkg')
owners={
'mechanics':dict(PROFILE='No valid movement profile after retry', MODEL='No physical model for this implement',COUNT='Number of independently loaded implements unresolved', SEAT='Verify transverse implement clearance past the seat', GRIP='Verify external load retention without a secure grip or mounting',STATIONARY='Stationary torso load may add stabilization but little direct resistance to moving segments',TORSO='Torso load displacement or stabilization unresolved',ROLLER='Foot retention on the rolling support is unconfirmed',SUPPORT='Movement or support requirements unresolved'),
'execution':dict(CONSTRAINTS='Execution constraints unresolved',QUANTITY='Selected quantity is not established by the execution constraints',HANDS='Insufficient confirmed hands to control the load',RETENTION='Verify load retention throughout the motion',DISPLACEMENT='Direct resistance from the torso load is unconfirmed',CLEARANCE='Confirm load clearance past the support',PATH='A rigid two-hand arc beside a backed seat needs a verified clearance path',SOURCE='Incomplete source profile',PROPOSAL='No compatible execution demonstrated',REVIEW='Independent execution review incomplete',PROPOSED_CLEARANCE='Proposed clearance not established',WEARABLE='Confirm resistance from the wearable through torso motion or bracing'),
'contact_constraints':dict(CONTACTS='Contact assessment incomplete.'),
'physical_model':dict(PHYSICAL='Physical phase extraction incomplete.'),
'definition_review':dict(PHASE='Missing movement phase assessment.',LEVER='Missing wearable load assessment.'),
'movement_contract':dict(REQUIREMENTS='Missing physical requirements assessment.',HARDWARE='Required hardware remains unconfirmed.',DEFINITION='Missing independent definition assessment.',CONSISTENCY='Unresolved definition consistency review.',GEOMETRY='Missing posture and load assessment.'),
'catalogue_review':dict(FIELDS='Incomplete field consistency review.'),
'movement_trace':dict(TRACE='Incomplete physical trace review.')}
code='''"""Stable review reasons shared by live checks and persisted audit replay."""
from enum import Enum


class Gap(str, Enum):
    """Missing evidence alone does not contradict a movement."""

'''
for file,constants in owners.items():
 p=root/(file+'.py')
 data=p.read_bytes()
 s=data.decode().replace('\r\n','\n')
 lines=s.splitlines(keepends=True)
 tree=ast.parse(s)
 pos=next(i.lineno for i in tree.body if not (isinstance(i,(ast.Expr,ast.Import,ast.ImportFrom))))
 lines.insert(pos-1,'from .evidence_gaps import Gap\n\n')
 s=''.join(lines)
 for key,value in constants.items():
  assert s.count(repr(value))==1,(file,key)
  s=s.replace(repr(value),'Gap.'+key+'.value')
  code+=f'    {key} = {value!r}\n'
 p.write_bytes((s.replace('\n','\r\n') if b'\r\n' in data else s).encode())
(root/'evidence_gaps.py').write_text(code)
