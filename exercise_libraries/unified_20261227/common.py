from pathlib import Path
def edit(path,*pairs):
 p=Path(path)
 s=p.read_text()
 for a,b in pairs:
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
 if b'\r\n' in p.read_bytes():s=s.replace('\n','\r\n')
 p.write_bytes(s.encode())
edit('exercise_library_generator_pkg/generator.py',('stage = "planning-intent-v1" if identity_call else "planning"', 'stage = "planning-intent-v1"'),('plan_first=bool(identity_call), ',''))
edit('exercise_library_generator_pkg/planning_profiles.py',('isolated_reviews=False, plan_first=False):','isolated_reviews=False):'),('if plan_first and not plan else None','if generated and not plan else None'))
edit('tests/test_catalogue_discovery.py',('def test_requirements_bind_to_distinct_supports_and_one_cable():',"""def proposal_plan(contact):
    return dict(position='standing', bearing='none', pattern='isolation', laterality='bilateral',
                target='chest', contact=contact, actions=[['elbow', 'flexion']], prescription='repetitions')


def test_requirements_bind_to_distinct_supports_and_one_cable():"""),
("'M0': {'setupCue': 'Hold one dumbbell.'","'M0': {'movementPlan': proposal_plan('grip'), 'setupCue': 'Hold one dumbbell.'"),
("'M1': {'setupCue': 'Hold dumbbells at both shoulders.'","'M1': {'movementPlan': proposal_plan('grip'), 'setupCue': 'Hold dumbbells at both shoulders.'"),
("dict(setupCue=setups[row['name']], executionCue='Pull under control.')","dict(movementPlan=proposal_plan('handle'), setupCue=setups[row['name']], executionCue='Pull under control.')"))
edit('tests/test_instruction_completion.py',('import gear, generate','import gear, generate, proposal_plan'),("dict(setupCue='Secure the vest.', executionCue='Unconfirmed.')","dict(movementPlan=proposal_plan('torso'), setupCue='Secure the vest.', executionCue='Unconfirmed.')"))
