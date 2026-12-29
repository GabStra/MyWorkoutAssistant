"""Compile reviewed or explicitly prescribed plans into the native app package."""

from __future__ import annotations

import copy
import json
import os
import sys
import time
import uuid
from datetime import datetime

from jsonschema import Draft7Validator

from .constants import JSON_SCHEMA
from .conversation_meta import hash_conversation
from .domain_ops import (
    _materialize_exercise_definition, apply_exercise_library_schema_v2,
    assemble_placeholder_workout_store, build_workout_structure,
    convert_placeholders_to_uuids, create_placeholder_schema,
    ensure_requiresLoadCalibration, finalize_and_validate_exercise_definition,
    reviewable_workout_artifact, general_warmup_audit_options, EquipmentItem,
)
from .generation_audit import (
    audit_workout_package, plan_audit_package,
    validate_audit_targets, audit_coverage_minimums, family_set_audit_options,
    audit_programming_preferences,
)
from .logging_ui import LoadingIndicator
from .plan_contract import (
    ContractValidationError, hydrate_plan_index_from_exercise_library,
    validate_plan_index_contract, validate_exercise_definitions_contract,
    validate_workout_structures_contract, validate_assembled_workout_contract,
    validate_uuid_conversion_parity,
)
from .plan_review import require_current_review
from .planning_tools import confirmed_draft, draft_coverage_assignments, active_requirement_result
from .planning_decisions import execution_decision_definitions
from .progress import load_generation_progress, save_generation_progress, delete_progress_file
from .training_history import apply_native_load_calibration_policy
from .domain_ops import save_validation_error


def execute_workout_generation(
    client, messages, custom_prompt="", resume_session_id=None,
    provided_equipment=None, logger=None, script_dir=None,
    force_use_reasoner=None, allow_educated_load_guesses=True, training_history=None,
    plan_index_override=None, audit_requirements_override=None, enforce_review=True,
    output_file=None,
):
    """Compile a reviewed plan, or an explicit PlanIndex through the same gates."""
    # These CLI-owned utilities remain public compatibility entry points.
    from .cli import (PlaceholderIdManager, _default_script_dir, save_workout_to_file,
                      display_workout_summary, display_timing_summary)

    def _gen_print(message):
        if logger is not None:
            logger.log_print(message)
            return
        try:
            print(message)
        except UnicodeEncodeError:
            encoding = getattr(sys.stdout, 'encoding', None) or 'utf-8'
            print(str(message).encode(encoding, errors='replace').decode(encoding))

    def _log_step_error(step, error, prefix="Error reason"):
        _gen_print(f"{prefix} ({step}): {error}")

    script_dir = script_dir or _default_script_dir()
    review_equipment = copy.deepcopy(provided_equipment or {})
    try:
        if enforce_review:
            canonical_snapshot = confirmed_draft(messages, review_equipment,
                allow_educated_load_guesses, require_confirmation=True)
            history_fingerprint = (training_history if training_history is not None
                                   else canonical_snapshot.get('historyFingerprint'))
            require_current_review(canonical_snapshot, messages, review_equipment, history_fingerprint)
            _, approved_requirements = active_requirement_result(messages)
            audit_requirements = approved_requirements.get('requirements', {})
        else:
            if not isinstance(plan_index_override, dict):
                raise ValueError("An explicit PlanIndex is required for direct compilation.")
            canonical_snapshot = {
                'planIndex': copy.deepcopy(plan_index_override),
                # Coverage receipts exist only when the source supplied them;
                # do not interpret the canonical PlanIndex as a submitted draft.
                'submittedDraft': None,
                'historyFingerprint': getattr(training_history, 'fingerprint', None),
                'semanticSelection': None,
            }
            history_fingerprint = getattr(training_history, 'fingerprint', None)
            audit_requirements = copy.deepcopy(audit_requirements_override or {})
        coverage_rules = audit_requirements.get('requiredCoverage', [])
    except ValueError as error:
        return {"success": False, "filepath": None, "error": str(error)}

    session_id = resume_session_id or str(uuid.uuid4())
    conversation_hash = hash_conversation(messages)
    id_manager = PlaceholderIdManager()
    timing_data = {"total_time_seconds": 0.0, "step_times": {}, "save_times": [],
                   "session_start_time": datetime.now().isoformat(), "last_step_time": None}
    if resume_session_id:
        progress = load_generation_progress(resume_session_id, script_dir)
        if not progress:
            return {"success": False, "filepath": None,
                    "error": f"Could not load progress for session {resume_session_id[:8]}"}
        id_manager.restore_state(progress.get('id_manager_state', {}))
        _gen_print("Resuming by recompiling the current confirmed plan; saved emission artifacts are not authoritative.")

    step_data = {}
    step_started = time.time()

    def checkpoint(step, **artifacts):
        nonlocal step_started
        now = time.time()
        step_data.update(artifacts)
        timing_data['step_times'][step] = now - step_started
        timing_data['last_step_time'] = datetime.now().isoformat()
        save_generation_progress(session_id, step, step_data, custom_prompt,
            conversation_hash, id_manager, script_dir, timing_data)
        step_started = time.time()

    def compile_week(snapshot, reviewed_artifact, label, week_index):
        plan_index = copy.deepcopy(snapshot['planIndex'])
        if label:
            plan_index['planName'] += ' — ' + label
        from .block_policy import current
        schedule = audit_requirements.get('concurrentSchedule')
        approved_schedule = (current.get() or {}).get('concurrentSchedule')
        from .concurrent_schedule import ConcurrentSchedule
        if approved_schedule and (not schedule or ConcurrentSchedule.model_validate(schedule)
                                  != ConcurrentSchedule.model_validate(approved_schedule)):
            raise ContractValidationError('Concurrent calendar differs from the active block.')
        if schedule:
            from .schedule_binding import calendar_receipt, verify_export_schedule
            calendar = calendar_receipt(audit_requirements, plan_index['workouts'])
        for owner in (audit_requirements, current.get() or {}):
            approved = owner.get('auditTargets') or {}
            for key in ('maximumSessionSeconds', 'trainingRotation'):
                if key in approved and (plan_index.get('auditTargets') or {}).get(key) != approved[key]:
                    raise ContractValidationError(f'Approved {key} changed before export. Re-audit the draft.')
        if not enforce_review:
            for entry in plan_index.get('exercises', []):
                placement_notes = entry.pop('placementNotes', None)
                if isinstance(placement_notes, str) and placement_notes.strip():
                    existing_notes = entry.get('notes')
                    entry['notes'] = '\n'.join(part.strip() for part in
                        (existing_notes, placement_notes) if isinstance(part, str) and part.strip())
        execution_definitions = execution_decision_definitions(messages, review_equipment)
        supplied_exercise_definitions = [copy.deepcopy(execution_definitions.get(definition['id'], definition))
            for definition in review_equipment.get('exerciseDefinitions', [])]
        supplied_exercise_movements = copy.deepcopy(review_equipment.get('exerciseMovements', []))
        selected_ids = {item['libraryDefinitionId'] for item in plan_index['exercises']}
        selected_ids.update(day['generalWarmupDefinition']['id'] for day in plan_index['workouts']
            if day.get('generalWarmupSeconds'))
        if selected_ids - {item['id'] for item in supplied_exercise_definitions}:
            raise ContractValidationError("Selected exercises are absent from the currently loaded library. Select available entries and confirm the preview again.")
        provided_equipment = copy.deepcopy(review_equipment)
        for key, accessory in (('equipments', False), ('accessoryEquipments', True)):
            provided_equipment[key] = [id_manager.convert_equipment_uuids_to_placeholders(item, is_accessory=accessory)
                                      for item in review_equipment.get(key, [])]
        provided_equipment['exerciseDefinitions'] = copy.deepcopy([
            item for item in supplied_exercise_definitions if item['id'] in selected_ids])
        for item in provided_equipment['exerciseDefinitions']:
            item['equipmentId'] = id_manager.uuid_to_placeholder.get(item.get('equipmentId'), item.get('equipmentId'))
            item['requiredAccessoryEquipmentIds'] = [id_manager.uuid_to_placeholder.get(i, i)
                for i in item.get('requiredAccessoryEquipmentIds') or []]
        plan_index['equipments'] = copy.deepcopy(provided_equipment['equipments'])
        plan_index['accessoryEquipments'] = copy.deepcopy(provided_equipment['accessoryEquipments'])
        hydrate_plan_index_from_exercise_library(plan_index, provided_equipment['exerciseDefinitions'])
        from .prescribed_recurrence import normalize_recurring_prescription_fields
        recurring_issues = normalize_recurring_prescription_fields(plan_index)
        if recurring_issues:
            details = "; ".join(issue.message for issue in recurring_issues)
            raise ContractValidationError(
                "Recurring-prescription contract validation failed: " + details)
        validate_plan_index_contract(plan_index, provided_equipment)
        validate_audit_targets(plan_index.get('auditTargets'))
        expected_plan = copy.deepcopy(plan_index)
        if enforce_review:
            apply_native_load_calibration_policy(expected_plan, messages, review_equipment,
                getattr(training_history, 'fingerprint', None) or snapshot.get('historyFingerprint'),
                allow_educated_load_guesses=allow_educated_load_guesses)
            if ([item.get('requiresLoadCalibration') for item in plan_index['exercises']]
                    != [item.get('requiresLoadCalibration') for item in expected_plan['exercises']]):
                raise ContractValidationError("The approved draft's load-calibration flags do not match its current comparable history. Re-audit the draft before generation.")
        plan_index = expected_plan
        plan_audit = audit_workout_package(plan_audit_package(plan_index, allow_educated_load_guesses),
            plan_index.get('auditTargets') or {},
            coverage_by_exercise=draft_coverage_assignments(plan_index, snapshot.get('submittedDraft')),
            **family_set_audit_options(audit_requirements or plan_index, review_equipment))
        audit_coverage_minimums(plan_audit, coverage_rules)
        audit_programming_preferences(plan_audit, plan_index, audit_requirements)
        if plan_audit['issues']:
            return {"success": False, "filepath": None, "error": "Programming audit requires a revised plan.",
                    "requires_plan_revision": True, "programming_audit": plan_audit}
        checkpoint(1, step_1_plan_index=plan_index, step_1_programming_audit=plan_audit)

        equipment_items = {item['id']: EquipmentItem(item) for item in provided_equipment['equipments']}
        accessory_items = {item['id']: item for item in provided_equipment['accessoryEquipments']}
        exercise_definitions = {}
        for entry in plan_index['exercises']:
            progressive = entry.get('progressionMode') in ('DOUBLE_PROGRESSION', 'AUTO_REGULATION')
            exercise = _materialize_exercise_definition(entry,
                should_reapply_history_to_set=None if enforce_review or progressive else False)
            exercise_definitions[entry['id']] = finalize_and_validate_exercise_definition(
                exercise, plan_entry=entry,
                equipment_subset=[equipment_items[entry['equipmentId']]] if entry.get('equipmentId') in equipment_items else [],
                accessory_subset=[accessory_items[i] for i in entry.get('requiredAccessoryEquipmentIds') or []],
                all_equipment_candidates=list(equipment_items.values()),
                allow_educated_load_guesses=allow_educated_load_guesses)
            if not enforce_review:
                # Explicit prescribed targets stay fixed: a direct plan does not
                # inherit the reviewed workflow's automatic progression/history policy.
                exercise_definitions[entry['id']]['progressionMode'] = entry.get('progressionMode', 'OFF')
                exercise_definitions[entry['id']]['requiresLoadCalibration'] = bool(
                    entry.get('requiresLoadCalibration', False))
        validate_exercise_definitions_contract(plan_index, exercise_definitions)
        checkpoint(3, step_2_equipment_items=equipment_items, step_2_accessory_items=accessory_items,
                   step_3_exercise_definitions=exercise_definitions)
        workout_structures = {day['id']: build_workout_structure(day) for day in plan_index['workouts']}
        validate_workout_structures_contract(plan_index, workout_structures, exercise_definitions)
        placeholder_store = assemble_placeholder_workout_store(equipment_items, accessory_items,
            exercise_definitions, workout_structures, plan_index,
            should_reapply_history_to_set=False if not enforce_review else None)
        validate_assembled_workout_contract(plan_index, placeholder_store)
        Draft7Validator(create_placeholder_schema()).validate(placeholder_store)
        checkpoint(6, step_4_workout_structures=workout_structures,
                   step_5_placeholder_workout_store=placeholder_store,
                   step_6_validated_placeholder_store=placeholder_store)
        data = convert_placeholders_to_uuids(placeholder_store, id_manager, validate_final=False, logger=logger)
        validate_uuid_conversion_parity(placeholder_store, data)
        Draft7Validator(JSON_SCHEMA).validate(data)
        selected_exercise_definitions = [definition for definition in supplied_exercise_definitions
            if definition.get('id') in selected_ids]
        # The placeholder schema omits library motion metadata. Restore it by
        # occurrence identity before schema-v2 linking, never by display name.
        from .domain_ops import _iter_exercise_components
        motions = {definition['id']: definition['movementRef'] for definition in selected_exercise_definitions
                   if definition.get('movementRef')}
        motion_by_id = {id_manager.placeholder_to_uuid[entry['id']]: motions[entry['libraryDefinitionId']]
                        for entry in plan_index['exercises'] if entry.get('libraryDefinitionId') in motions}
        for component in _iter_exercise_components(data):
            if component['id'] in motion_by_id:
                component['movementRef'] = copy.deepcopy(motion_by_id[component['id']])
        data = apply_exercise_library_schema_v2(data, selected_exercise_definitions, supplied_exercise_movements)
        checkpoint(7, step_7_final_workout_store=data)
        _gen_print("Step 8: Auditing actual generated volume...")
        audit_start = time.time()
        with LoadingIndicator("Auditing generated volume"):
            coverage = {id_manager.placeholder_to_uuid.get(identifier, identifier): keys for identifier, keys in
                        draft_coverage_assignments(plan_index, snapshot.get('submittedDraft')).items()}
            audit_options = family_set_audit_options(audit_requirements or plan_index, review_equipment)
            final_audit = audit_workout_package(data, plan_index.get("auditTargets") or {},
                general_warmup_by_workout=general_warmup_audit_options(plan_index, id_manager.placeholder_to_uuid),
                coverage_by_exercise=coverage,
                rep_durations={id_manager.placeholder_to_uuid[entry['id']]: entry['repDurationSeconds']
                               for entry in plan_index['exercises'] if entry.get('repDurationSeconds')},
                **audit_options,
                )
            if schedule:
                final_audit['concurrentSchedule'] = verify_export_schedule(audit_requirements, data, calendar)
                from .schedule_binding import block_window, bind_session_dates
                bind_session_dates(data['workouts'], calendar, block_window(audit_requirements), week_index, verify=True)
            if weeks and plan_index.get('auditTargets', {}).get('trainingRotation'):
                aliases = audit_options.get('exercise_definition_by_reference', {})
                final_audit['rotationDefinitions'] = {
                    ref: aliases[ref] for row in plan_index['auditTargets']['trainingRotation']
                    for ref in row['exerciseReferences'] if ref in aliases}
            audit_coverage_minimums(final_audit, coverage_rules)
            audit_programming_preferences(final_audit, snapshot['planIndex'], audit_requirements)
            from .generation_audit import audit_required_exercises
            warmups = general_warmup_audit_options(plan_index, id_manager.placeholder_to_uuid)
            audit_required_exercises(final_audit, data, audit_requirements, review_equipment, general_warmups=warmups)
            from .generation_audit import audit_semantic_selection
            audit_semantic_selection(final_audit, data, snapshot.get('semanticSelection'), review_equipment,
                                     general_warmups=warmups)
        final_audit["prescriptionChanges"] = step_data.get("step_1_programming_audit", {}).get("prescriptionChanges", [])
        # A base-week optimization receipt does not establish optimality for a modified prescription.
        priority_receipt = snapshot.get('coordinatedJointPlanning') or snapshot.get('automaticAllocation') or {}
        for field in ('priorityExecution', 'priorityTradeoffs'):
            if field in priority_receipt:
                final_audit[field] = copy.deepcopy(priority_receipt[field])
        step_data["step_8_programming_audit"] = final_audit
        timing_data["step_times"][8] = time.time() - audit_start
        for workout_audit in final_audit["workouts"]:
            _gen_print(f"  {workout_audit['name']}: {workout_audit['workingSets']} working sets")
        for muscle, volume in final_audit["weeklyVolume"].items():
            _gen_print(f"  Weekly {muscle}: {volume['direct']:g} direct + {volume['indirect']:g} indirect = {volume['effective']:g} effective sets")
        if final_audit["issues"]:
            _gen_print("Final programming audit failed: " + " | ".join(final_audit["issues"]))
            save_validation_error(ValueError(" | ".join(final_audit["issues"])), data, script_dir)
            return {"success": False, "filepath": None, "error": "Final programming audit failed: " + " | ".join(final_audit["issues"]),
                    "requires_plan_revision": True, "programming_audit": final_audit}
        _gen_print("✓ Actual volume audit passed")
        _, save_time = save_generation_progress(session_id, 8, step_data, custom_prompt, conversation_hash, id_manager, script_dir, timing_data)

        # Update final total time (including save times)
        save_times_total = sum(timing_data.get("save_times", []))
        step_times_total = sum(timing_data.get("step_times", {}).values())
        # Total time is sum of step times and save times
        timing_data["total_time_seconds"] = step_times_total + save_times_total
        
        # Final calibration policy is controlled by the user-selected mode.
        if enforce_review:
            ensure_requiresLoadCalibration(
                data,
                allow_educated_load_guesses=allow_educated_load_guesses,
            )

        if enforce_review:
            actual = reviewable_workout_artifact(snapshot['planIndex'], reviewed_artifact['programGuidance'],
                data, id_manager.placeholder_to_uuid)
            if actual != reviewed_artifact:
                raise ContractValidationError('The final export differs from the independently reviewed artifact. Re-audit and review before export.')
        if weeks:
            # Indexed prescriptions keep their exact reps even within a wider exercise range.
            exact = {id_manager.placeholder_to_uuid[item['id']] for item in plan_index['exercises']
                     if item.get('targetSetPrescriptions')}
            for component in _iter_exercise_components(data):
                if component['id'] in exact:
                    for work in component['sets']:
                        if work['type'] in ('WeightSet', 'BodyWeightSet'):
                            work['shouldReapplyHistoryToSet'] = False
        return dict(success=True, package=data, audit=final_audit)

    try:
        from .block_policy import current
        progression = audit_requirements.get('weeklyProgression') or []
        scheduled = (current.get() or {}).get('weeklyProgression')
        adaptive = audit_requirements.get('adaptiveBase')
        if (current.get() or {}).get('adaptiveBase') and adaptive != current.get()['adaptiveBase']:
            raise ContractValidationError('Adaptive starting targets differ from the active block.')
        if adaptive and not progression:
            raise ContractValidationError('Adaptive targets require a weekly sequence.')
        if progression and (current.get() or {}).get('weeklyProgressionPaused'):
            raise ContractValidationError('Weekly progression is paused in the current block.')
        if scheduled and progression != scheduled:
            raise ContractValidationError('Weekly progression differs from the active block.')
        if progression and not enforce_review:
            raise ContractValidationError('Weekly progression requires a reviewed base draft.')
        reviewed = None
        if enforce_review:
            from .plan_review import _context
            reviewed = _context(canonical_snapshot, messages, review_equipment,
                training_history if training_history is not None else canonical_snapshot.get('historyFingerprint'),
                canonical_snapshot['review']['instructionBoundary'])
        program_guidance = reviewed['finalArtifact']['programGuidance'] if reviewed else None
        weeks = canonical_snapshot.get('weeklyPlans') or []
        if bool(weeks) != bool(progression):
            raise ContractValidationError('Missing or unexpected weekly progression. Re-audit the draft.')
        packages, audits = [], []
        for index, row in enumerate(weeks or [canonical_snapshot]):
            if index:
                id_manager = PlaceholderIdManager()
                step_data = {}
                snapshot = {**canonical_snapshot, 'planIndex': row['planIndex']}
                snapshot.pop('coordinatedJointPlanning', None)
                snapshot.pop('automaticAllocation', None)
                artifact = reviewed['weeklyArtifacts'][index - 1]['artifact']
            else:
                snapshot = canonical_snapshot
                artifact = reviewed['finalArtifact'] if reviewed else None
            compiled = compile_week(snapshot, artifact, row['label'] if weeks else None, index if weeks else None)
            if not compiled['success']:
                if weeks:
                    compiled['error'] = row['label'] + ': ' + compiled['error']
                return compiled
            packages.append(compiled['package'])
            audits.append(compiled['audit'])
        data, final_audit = packages[0], audits[0]
        if weeks:
            from .native_weekly import combine_weeks
            labels = [row['label'] for row in weeks]
            data = combine_weeks(packages, labels)
            final_audit = dict(weeklyAudits=audits, weeklyProgression=progression)
            if adaptive:
                from .weekly_progression import verify_adaptive_packages
                verify_adaptive_packages(packages, adaptive, progression)
                final_audit['adaptiveBase'] = adaptive
        # Save workout to file
        if output_file:
            filepath = os.path.abspath(output_file)
            from .weekly_export import check_weekly_outputs
            check_weekly_outputs(filepath, 1)
            os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
            temporary = filepath + '.tmp'
            with open(temporary, 'w', encoding='utf-8') as output:
                json.dump(data, output, indent=2, ensure_ascii=False)
            os.replace(temporary, filepath)
        else:
            filepath = save_workout_to_file(data, script_dir)
        guidance_filepath = None
        if isinstance(program_guidance, str) and program_guidance.strip():
            if not filepath:
                return {"success": False, "filepath": None, "error": "Could not save the workout required for its program guidance sidecar."}
            guidance_filepath = os.path.splitext(filepath)[0] + ".guidance.md"
            with open(guidance_filepath, "w", encoding="utf-8") as guidance_file:
                guidance_file.write("# Program guidance\n\nManual reference for the generated program; this file is not included in the phone or watch workout data.\n\n")
                guidance_file.write(program_guidance.strip())
                guidance_file.write("\n")
            _gen_print(f"Program guidance and audit disclosures saved to: {guidance_filepath}")
        if filepath:
            audit_filepath = os.path.splitext(filepath)[0] + ".audit.json"
            with open(audit_filepath, "w", encoding="utf-8") as audit_file:
                json.dump(final_audit, audit_file, indent=2, ensure_ascii=False)
            _gen_print(f"Programming audit saved to: {audit_filepath}")
        if filepath is None:
            return {"success": False, "filepath": None, "error": "Could not save the compiled workout package."}
        if weeks:
            from .weekly_export import write_native_manifest
            write_native_manifest(filepath, labels)
            _gen_print(f"Import once for {len(labels)} weekly prescriptions: {filepath}")
        display_workout_summary(data, filepath, logger=logger)

        # Display timing summary
        display_timing_summary(timing_data, is_resume=(resume_session_id is not None), logger=logger)
        
        # Delete progress file on successful completion
        if delete_progress_file(session_id, script_dir):
            _gen_print("✓ Progress file cleaned up")
        
        return {
            "success": True,
            "filepath": filepath,
            "guidance_filepath": guidance_filepath,
            **({'weekly_labels': labels} if weeks else {}),
            "error": None,
            "emitter_conversations": [],
        }
            
    except KeyboardInterrupt:
        return {"success": False, "filepath": None, "error": "Cancelled by user"}
    except ValueError as e:
        _log_step_error("Pipeline", e)
        return {"success": False, "filepath": None, "error": f"Generation error: {e}"}
    except Exception as e:
        import traceback
        traceback.print_exc()
        _log_step_error("Pipeline", e)
        return {"success": False, "filepath": None, "error": f"Error: {e}"}


def compile_plan_index(
    plan_index, provided_equipment, *, training_history=None,
    allow_educated_load_guesses=True, output_dir=None, output_file=None,
    logger=None, audit_requirements=None,
):
    """Compile an explicit PlanIndex without conversation or review artifacts.

    This shares the schema, materialization, package, and programming audit gates
    with the reviewed workflow. It deliberately does not manufacture review
    receipts; the caller supplies the concrete plan and its source-derived audit
    requirements.
    """
    return execute_workout_generation(
        None, [], provided_equipment=provided_equipment, logger=logger,
        script_dir=output_dir, allow_educated_load_guesses=allow_educated_load_guesses,
        training_history=training_history, plan_index_override=plan_index,
        audit_requirements_override=audit_requirements, enforce_review=False,
        output_file=output_file,
    )

