from pathlib import Path
base=Path('exercise_library_generator_pkg')
def write(p,s):
    if b'\r\n' in p.read_bytes():s=s.replace('\n','\r\n')
    p.write_bytes(s.encode())
p=base/'planning_profiles.py'
s=p.read_text().replace('from .physical_frame import review_facts','from .physical_frame import review_facts\nfrom .plan_metadata import INTENT, OWNED, choices, compile_intent, project_plan')
s=s.replace("                elif not isinstance(fields, dict):\n                    raise ValueError('Planning proposal must be an object per movement')","""                elif not isinstance(fields, dict):
                    raise ValueError('Planning proposal must be an object per movement')
                elif 'planChoices' in slots[key] and 'vocabulary' in data:
                    try:
                        compile_intent(fields.get('movementPlan'), slots[key]['planChoices'])
                    except ValueError as exc:
                        if attempt < 2:
                            raise ValueError(f'{key}: {exc}') from exc
                        fields.clear()
                        slots[key]['planError'] = str(exc)""")
s=s.replace('    proposals = _response(calls[0], client, _PROPOSE, payload, slots)',"""    typed = any('planChoices' in slot for slot in slots.values())
    proposals = _response(calls[0], client, _PROPOSE + (INTENT if typed else ''), payload, slots)
    for key, slot in slots.items():
        proposal = proposals[key]
        if 'physicalPlan' in slot or 'planChoices' in slot:
            for field in OWNED:
                proposal.pop(field, None)
        if 'planChoices' in slot and 'planError' not in slot:
            intent = proposal.pop('movementPlan')
            proposal.update(compile_intent(intent, slot['planChoices']))
            slot['movementPlan'] = intent""")
s=s.replace("            proposals[key].update(cues)","""            proposals[key].update(project_plan(supplied['physicalPlan']))""")
s=s.replace("    review_prompt = _REVIEW","""    review_prompt = _REVIEW
    if typed:
        review_prompt += ('\\nCheck both instructions against movementPlan, including contact, support, and '
                          'prescription. Withhold executionCue if a defining stage or change of effort is missing.')""")
s=s.replace('adjudications=None, isolated_reviews=False):','adjudications=None, isolated_reviews=False, plan_first=False):')
s=s.replace("        resumed_profile = resumed.get(raw['id'])","""        options = choices(raw, inventory, facts['muscles']['primary']) if plan_first and not plan else None
        resumed_profile = resumed.get(raw['id'])""")
s=s.replace("            if prior['review'] == 'independent_pass':","""            if options:
                try:
                    projected = compile_intent(prior.get('movementPlan'), options)
                except ValueError:
                    continue
                if any(projected.get(k) != v for k, v in prior['inferred'].items() if k in OWNED):
                    continue
                profile['movementPlan'] = deepcopy(prior['movementPlan'])
            if prior['review'] == 'independent_pass':""")
s=s.replace("            pending.append((profile, inputs, raw['id']))","""            if options:
                inputs['planChoices'] = options
            pending.append((profile, inputs, raw['id']))""")
s=s.replace('for i, (profile, _, identifier) in enumerate(batch):',"""for i, (profile, inputs, identifier) in enumerate(batch):
            for field in ('movementPlan', 'planError'):
                if field in inputs:
                    profile[field] = inputs[field]""")
s=s.replace("    slots = {'M0': dict(facts, equipment=gear, cues=cues)}","""    if 'movementPlan' in profile:
        facts['movementPlan'] = profile['movementPlan']
    slots = {'M0': dict(facts, equipment=gear, cues=cues)}""")
s=s.replace("    if not isinstance(prior, dict) or not isinstance(decisions, dict) or set(decisions) != set(CUE_FIELDS):","    if not isinstance(prior, dict) or not isinstance(decisions, dict) or set(decisions) != set(CUE_FIELDS):")
s=s.replace("    return all(isinstance(value, str) and value.strip()", """    if 'plan' in plan:
        projected = project_plan(plan)
        if any(projected.get(k) != v for k, v in values.items() if k in OWNED - {'jointAction'}):
            return False
    return all(isinstance(value, str) and value.strip()""")
write(p,s)
p=base/'structured_discovery.py'
s=p.read_text()
i=s.index('                stages = [plan]')
j=s.index('                validate_inference(cues)',i)
s=s[:i]+"""                cues = {k: v for k, v in text.items() if k != 'name'}
"""+s[j:]
write(p,s)
p=base/'generator.py'
s=p.read_text().replace('                stage = "planning"','                stage = "planning-intent-v1" if identity_call else "planning"').replace('stage = "planning-cues-v2" if evidence_review else "planning-cues-v1"','stage = "planning-projection-v2" if evidence_review else "planning-projection-v1"')
s=s.replace('            review_receipts=cue_reviews, evidence_review=evidence_review,','            review_receipts=cue_reviews, plan_first=bool(identity_call), evidence_review=evidence_review,')
s=s.replace('        def review_instructions(row):','''        def review_instructions(row):
            if problem := row["planningProfile"].get("planError"):
                return row["id"], {"movementPlan": problem}''')
s=s.replace('        library["exerciseDefinitions"] = supported','''        from .plan_metadata import record_plans
        record_plans(supported, physical_plans, report)
        library["exerciseDefinitions"] = supported''')
write(p,s)
