from pathlib import Path
def edit(path,*pairs):
 p=Path(path)
 s=p.read_text()
 for a,b in pairs:
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
 if b'\r\n' in p.read_bytes():s=s.replace('\n','\r\n')
 p.write_bytes(s.encode())
p='exercise_library_generator_pkg/'
edit(p+'plan_metadata.py',("    return dict(position=FIELDS", """    protocol = {}
    if timed and coupling == 'constrained':
        protocol = dict(effort=['easy', 'moderate', 'hard', 'sprint', 'unspecified'],
                        cadence=['slow', 'steady', 'fast', 'unspecified'],
                        resistance=['light', 'heavy', 'unspecified'])
    return dict(**protocol, position=FIELDS"""),
("    if set(intent) != fields.keys() | {'actions'}:", """    if set(intent) != fields.keys() | {'actions'}:"""),
("    if intent['pattern'] == 'row'", """    if 'effort' in intent and intent['prescription'] == 'hold':
        raise ValueError('Continuous cyclic motion cannot be a static hold')
    if intent['pattern'] == 'row'"""),
("        prescription = dict(tracking=row['exerciseType'], intent=movement.pop('prescription', None))","""        prescription = dict(tracking=row['exerciseType'], intent=movement.pop('prescription', movement.get('mode')))
        for field in ('effort', 'cadence', 'resistance'):
            if field in movement:
                prescription[field] = movement.pop(field)"""),
("    for row in rows:\n        key = row['id']", """    for row in rows:
        key = row['id']"""))
edit(p+'planning_profiles.py',("    proposals = _response(calls[0], client, _PROPOSE + (INTENT if typed else ''), payload, slots)", """    prompt = _PROPOSE + (INTENT if typed else '')
    if any('effort' in slot.get('planChoices', {}) for slot in slots.values()):
        prompt += ('\\nWhen planChoices includes effort, also put effort, cadence and resistance in movementPlan. '
                   'Select unspecified for unstated details. Use continuous for steady work, progressive for a ramp, '
                   'intervals only for alternating work and recovery. Express the selected distinctions in executionCue.')
    proposals = _response(calls[0], client, prompt, payload, slots)"""),
("                    try:\n                        compile_intent(fields.get('movementPlan'), slots[key]['planChoices'])", """                    intent = fields.get('movementPlan')
                    if isinstance(intent, dict):
                        for field, value in intent.items():
                            if field != 'actions' and isinstance(value, list) and len(value) == 1:
                                intent[field] = value[0]
                    try:
                        compile_intent(intent, slots[key]['planChoices'])"""),
("    decisions = _response(calls[1], client, _VERIFY_PAIR,", """    verify = _VERIFY_PAIR
    if profile.get('movementPlan', {}).get('effort'):
        verify += ' Verify the prescribed effort, cadence, resistance and any change of effort in executionCue.'
    decisions = _response(calls[1], client, verify,"""))
edit(p+'movement_contract.py',("straight bar|(?:grip|grasp|attach|hold|curl|press)","straight bar|(?:grip|grasp|attach|hold|curl|press|pull|draw)"),
("    # Two handles can share a line.", """    if (gear['coupling'] in ('none', 'torso_mount')
            and re.search(r'\\b(?:unrack\\w*|racked bar(?:bell)?)\\b', cues)
            and not any(items.get(k, {}).get('type') == 'BARBELL' for k in row.get('requiredAccessoryEquipmentIds', []))):
        reasons.append('Unracking a free load requires a linked implement, not only a support.')
    # Two handles can share a line."""))
