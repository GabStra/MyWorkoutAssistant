from pathlib import Path
def write(p,s):
    if b'\r\n' in p.read_bytes():s=s.replace('\n','\r\n')
    p.write_bytes(s.encode())
p=Path('exercise_library_generator_pkg/plan_metadata.py')
s=p.read_text().replace('import validate_inference','import CHOICES, validate_inference').replace('    from workout_generator_pkg.library_profiles import CHOICES\n','')
s=s.replace('    source, coupling, _ =','    _, coupling, _ =').replace("    bearing = ['none', 'floor'] +", "    bearing = ['none', 'floor'] +")
s=s.replace('    return dict(position=FIELDS',"""    if coupling == 'constrained':
        bearing = ['none']
    primary = [target for target in primary if target in CHOICES['focus'].split()]
    return dict(position=FIELDS""")
s=s.replace("    if set(intent) != fields.keys() | {'actions'} or any(intent[k] not in allowed for k, allowed in fields.items()):\n        raise ValueError('Choose exactly the permitted movementPlan fields and tokens')","""    if set(intent) != fields.keys() | {'actions'}:
        raise ValueError('Use exactly the specified movementPlan fields')
    for k, allowed in fields.items():
        if intent[k] not in allowed:
            raise ValueError(f'Choose movementPlan.{k} from {allowed}')""")
s=s.replace("    if intent['pattern'] == 'isolation'", """    if intent['pattern'] == 'row' and ['shoulder', 'horizontal_adduction'] in pairs:
        raise ValueError('A pulling effort cannot use shoulder horizontal adduction as the driving motion')
    if intent['pattern'] == 'hinge' and 'hip' not in moving:
        raise ValueError('A hinge requires hip motion')
    if intent['pattern'] == 'isolation'""")
s=s.replace("    if intent['prescription'] == 'hold' and moving:", "    if intent['prescription'] == 'hold' and moving and not any(PLANES[a] == 'static' for _, a in pairs):")
s=s.replace("    values['jointAction'] = ", """    values['jointAction'] = """)
s=s.replace("    validate_inference(values)\n    return values\n\n\ndef record_plans", """    validate_inference(values)
    return values


def supported_demands(proposal, plan):
    # A supported back may still brace against rotation. Bracing does not remove contact.
    role = plan.get('bearing')
    position = plan['position']
    incompatible = set()
    if position == 'supine' and role and (role == 'floor' or role.startswith('bench_')):
        if not any(j in ('hip', 'trunk') and PLANES[a] != 'static' for j, a in plan['actions']):
            incompatible.add('unsupported_trunk')
        incompatible.add('axial_loading')
    if position == 'hinged' and role == 'none':
        incompatible.add('overhead_stability')
    if 'demands' in proposal:
        allowed = [x for x in proposal['demands'] if x not in incompatible]
        if allowed:
            proposal['demands'] = allowed
        else:
            del proposal['demands']


def record_plans""")
s=s.replace("    if position == 'hinged' and role == 'none':\n        incompatible.add('overhead_stability')\n",'')
s=s.replace('Use joint stabilization for holds.', '''For a hold use stabilization or the resisting action. For cycling use locomotion,
alternating legs, and no separate bearing. Include work and recovery only when prescribed.
For steady, tempo or recovery work state the intended effort. A hinge requires hip motion.
Use only listed patterns. An action token is not automatically a pattern.''')
p.write_text(s)
p=Path('exercise_library_generator_pkg/planning_profiles.py')
s=p.read_text().replace('compile_intent, project_plan','compile_intent, project_plan, supported_demands')
s=s.replace("                        if attempt < 2:", """                        if len(slots) > 1:
                            single = {key: slots[key]}
                            retry = dict(data, movements=single)
                            result[key] = _response(call, client, system + f'\\nCorrect this error: {exc}',
                                                    retry, single)[key]
                            continue
                        if attempt < 2:""")
s=s.replace("    reviews = _cue_reviews(client, calls[1], slots, adjudications)", """        if 'movementPlan' in supplied:
            supported_demands(proposals[key], supplied['movementPlan'])
    reviews = _cue_reviews(client, calls[1], slots, adjudications)""")
s=s.replace("                if any(projected.get(k) != v", """                checked = deepcopy(prior['inferred'])
                supported_demands(checked, prior['movementPlan'])
                if checked != prior['inferred']:
                    continue
                if any(projected.get(k) != v""")
write(p,s)
p=Path('tests/test_catalogue_discovery.py')
s=p.read_text().replace("            return json.dumps({key: list(cues) if 'proposals' in data else cues for key in data['movements']})","""            if 'proposals' in data:
                return json.dumps({key: list(cues) for key in data['movements']})
            return json.dumps({key: dict(cues, movementPlan=dict(
                position='hanging', bearing='hang', contact='body', pattern='vertical_pull',
                laterality='bilateral', target='chest', actions=[['elbow', 'flexion']],
                prescription=slot['planChoices']['prescription'][-1])) for key, slot in data['movements'].items()})""")
write(p,s)
