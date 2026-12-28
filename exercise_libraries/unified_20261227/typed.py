from pathlib import Path
p=Path('exercise_library_generator_pkg/plan_metadata.py')
s=p.read_text().replace("    if set(intent) != fields.keys() | {'actions'}:", """    if set(intent) != fields.keys() | {'actions'}:""")
s=s.replace("    for k, allowed in fields.items():", """    # A specific resisted action need not have its own broad pattern in the app.
    if intent.get('pattern') in ('anti_extension', 'anti_flexion') and isinstance(intent['actions'], list):
        if ['trunk', intent['pattern']] in intent['actions']:
            intent = dict(intent, pattern='other')
    for k, allowed in fields.items():""")
s=s.replace("    validate_inference(values)\n    return values\n\n\ndef supported_demands", """    if 'effort' in intent:
        # Keep technique in setup and render the effort prescription exactly once.
        terms = [f"{intent[k]} {k}" for k in ('effort', 'cadence', 'resistance') if intent[k] != 'unspecified']
        work = 'Pedal' + (' with ' + ', '.join(terms) if terms else ' smoothly')
        if intent['prescription'] == 'intervals':
            work += ' during work intervals, alternating with easy recovery'
        elif intent['prescription'] == 'progressive':
            work += ' initially, then build effort gradually'
        values['executionCue'] = work + '.'
    validate_inference(values)
    return values


def supported_demands""")
p.write_text(s)
p=Path('exercise_library_generator_pkg/planning_profiles.py')
s=p.read_text()
s=s.replace("    if not missing:\n        return dict.fromkeys(INSTRUCTIONS, 'ok')", """    if not missing:
        return dict.fromkeys(INSTRUCTIONS, 'ok')
    if 'executionCue' in missing and 'effort' in profile.get('movementPlan', {}):
        return {'executionCue': 'Compiled timing instructions were not endorsed'}""")
s=s.replace("                if any(projected.get(k) != v for k, v in prior['inferred'].items() if k in OWNED):","""                if any(projected.get(k) != v for k, v in prior['inferred'].items() if k in OWNED or k in projected):""")
p.write_bytes(s.replace('\n','\r\n').encode())
