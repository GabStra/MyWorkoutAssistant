from pathlib import Path
p=Path('exercise_library_generator_pkg/generator.py')
s=p.read_text()
def sub(a,b):
 global s
 assert a in s,a
 s=s.replace(a,b)
sub('    "ADJUSTABLE_PULLEY": {"HIGH_PULLEY", "LOW_PULLEY"},\n','')
sub('CAPABILITY_SEMANTICS = {','CAPABILITY_SEMANTICS = {\n    "ADJUSTABLE_PULLEY": "Variable height. High and low endpoints require separate evidence.",')
sub('A cable-machine handle attachment,','A one-hand cable attachment,')
sub('    use_catalogue: bool = True,','    use_catalogue: bool = True,\n    movement_inventory: dict | None = None,')
sub('    report.update(catalogueEnabled=enabled,','''    origins = {}
    if movement_inventory is not None:
        if not enabled or planning_calls is None:
            raise ValueError("Movement inventory requires full catalogue discovery and planning")
        from .incremental import reviewed_seeds
        seeds, origins = reviewed_seeds(movement_inventory, equipment, seeds, report)
    report.update(catalogueEnabled=enabled,''')
sub('            if inventory_cache is not None:\n                path = inventory_cache.review_path("confirmed-instructions-v1", row, equipment)', '''            origin = origins.get(_candidate_key(row))
            cache_row = dict(row, origin=origin) if origin else row
            if inventory_cache is not None:
                path = inventory_cache.review_path("confirmed-instructions-v2", cache_row, equipment)''')
sub('complete_instructions(row, items, client, planning_calls)','complete_instructions(row, items, client, planning_calls, **({"origin": origin} if origin else {}))')
sub('inventory_cache.review_path("confirmed-instructions-v1", row, equipment)','inventory_cache.review_path("confirmed-instructions-v2", dict(row, origin=origin) if origin else row, equipment)')
sub('missing_evidence(row, physical_plans[row["id"]])','missing_evidence(row, physical_plans[row["id"]], equipment)')
sub('    parser.add_argument("--no-catalogue"', '''    parser.add_argument("--movement-inventory", help="Reviewed schema-v2 subset to regenerate from approved movement intent")
    parser.add_argument("--no-catalogue"''')
sub('                use_catalogue=not args.no_catalogue,','                use_catalogue=not args.no_catalogue,\n                movement_inventory=load_optional(args.movement_inventory),')
p.write_bytes(s.replace('\n','\r\n').encode())
