"""Run one real generator turn in isolation; stdout is reserved for the reply."""
import io
import json
from pathlib import Path
import sys


def _prescribed_load_preview(package):
    """Report the actual exported work sets, including superset members."""
    from workout_generator_pkg.domain_ops import _iter_exercise_components
    from workout_generator_pkg.exercise_contracts import is_alternating

    pairs = {item['id'] for item in package.get('equipments', []) if item['type'] == 'DUMBBELLS'}
    lines = []
    for workout in package['workouts']:
        rows = []
        for exercise in _iter_exercise_components({'workouts': [workout]}):
            if exercise.get('progressionMode', 'OFF') != 'OFF' or exercise.get('durationProgression'):
                raise ValueError(f"Unexpected automatic progression in prescription: {exercise['name']}")
            weights = [s.get('weight', s.get('additionalWeight', 0)) for s in exercise['sets']
                       if s.get('subCategory') == 'WorkSet' and s['type'] != 'RestSet']
            if exercise.get('timedPerSide'):
                durations = [f"{s['timeInMillis'] / 1000:g} s" for s in exercise['sets']
                             if s['type'] in ('TimedDurationSet', 'EnduranceSet')]
                dose = (f'{len(durations)} × {durations[0]}' if len(set(durations)) == 1
                        else ', '.join(durations))
                name = exercise.get('nameOverride') or exercise['name']
                starts = {s['autoStart'] for s in exercise['sets'] if s['type'] in ('TimedDurationSet', 'EnduranceSet')}
                start = 'manual start' if starts == {False} else 'auto-start' if starts == {True} else 'mixed start'
                rows.append(f'| {name} ({dose} per side, {start}) | — |')
                continue
            if exercise.get('requiresLoadCalibration'):
                load = 'Calibrate'
            elif any(weights):
                if len(set(weights)) == 1:
                    weights = weights[:1]
                pair = exercise.get('equipmentId') in pairs
                load = ', '.join(f'2 × {kg / 2:g} kg ({kg:g} kg total)' if pair else f'{kg:g} kg'
                                 for kg in weights)
                if exercise.get('loadHistoryPolicy') == 'LAST_WORKING_LOAD':
                    load = 'Last working load, otherwise ' + load
            elif exercise.get('repCountingMode') == 'PER_SIDE':
                load = '—'
            else:
                continue
            name = exercise.get('nameOverride') or exercise['name']
            per_side = exercise.get('repCountingMode') == 'PER_SIDE'
            if (per_side or is_alternating(exercise)) and exercise.get('minReps'):
                low, high = exercise['minReps'], exercise.get('maxReps')
                reps = f'{low}–{high}' if high and high != low else str(low)
                unit = '/side' if per_side else ' total reps'
                sequence = ', alternating' if exercise.get('intraSetRestInSeconds') is None else ''
                name += f' ({reps}{unit}{sequence})'
            rows.append(f'| {name} | {load} |')
        if rows:
            lines.extend([workout['name'], '', '| Exercise | Load |', '|---|---|', *rows, ''])
    return 'Built-in progression: OFF\n\n' + '\n'.join(lines)


def _equipment_preview(issue):
    lines = [issue['source'] + ': ' + issue['reason']]
    for row in issue.get('affected', []):
        doses = []
        for dose in row['doses']:
            reps = str(dose['low'])
            if dose['high'] != dose['low']:
                reps += '–' + str(dose['high'])
            if dose['timed']:
                reps += 's'
            if dose['side']:
                reps += '/side'
            effort = ' RPE ' + str(dose['rpe']) if dose['rpe'] else ''
            doses.append(f"{dose['sets']} × {reps}{effort}")
        lines.append(f"\nSession {row['session']} · {row['restSeconds']}s rest · " + ' → '.join(doses))
    if issue['candidates']:
        lines.extend(['', '| # | Alternative | Equipment | Match | Load headroom |',
                      '|---|---|---|---|---|'])
        for i, row in enumerate(issue['candidates'], 1):
            gear = ', '.join(row.get('equipment', [])) or 'None listed'
            match = row['match']
            if row.get('secondary_loss'):
                match += '; less emphasis: ' + ', '.join(row['secondary_loss'])
            lines.append(f"| {i} | {row['name']} | {gear} | {match} | {row.get('load_headroom', 'unknown')} |")
    else:
        lines.append('No compatible alternative verified in this library.')
    return '\n'.join(lines)


def run_turn(folder, request):
    from workout_generator_pkg.block_policy import current
    token = current.set(request.get('block') or request.get('preferences'))
    try:
        return _run_turn(folder, request)
    finally:
        current.reset(token)


def _run_turn(folder, request):
    from workout_generator_pkg.interactive_shell import main
    from workout_generator_pkg.session_library import SessionLibrary
    library = SessionLibrary(folder)

    output = io.StringIO()
    sys.stdout = sys.stderr = output
    sys.argv = ['workout_generator.py', *request['args']]
    reply = {}

    def read_turn(conversation_id, messages, question, result):
        if not reply:
            reply['conversation_id'] = conversation_id
            (folder / 'conversation.txt').write_text(conversation_id, encoding='ascii')
            output.seek(0)
            output.truncate()
            return request['message']

        reply['message'] = output.getvalue().strip()[-12000:]
        if result and result.get('success') and result.get('filepath'):
            reply.update(status='completed', filepath=result['filepath'])
            if result.get('weekly_labels'):
                reply['week_count'] = len(result['weekly_labels'])
        elif question:
            kind = question['kind']
            reply.update(status='needs_clarification' if kind == 'clarification' else 'awaiting_confirmation',
                         question={k: question[k] for k in ('kind', 'question', 'options', 'recommendation')
                                   if k in question})
            if request.get('block') and kind in ('requirements', 'generation'):
                from workout_generator_pkg.periodization import preview_comparison
                reply['block_review'] = preview_comparison(request['block'], messages, kind)
                if reply['block_review']['differences']:
                    reply['question']['question'] += (
                        '\nRolling plan differences (review before accepting): '
                        + json.dumps(reply['block_review']['differences']))
            if kind == 'clarification':
                from workout_generator_pkg.block_policy import comparison_table
                payload = json.loads(messages[question['messageIndex']]['content'])
                issue = payload.get('equipmentReview')
                if issue:
                    reply['equipment_review'] = issue
                table = _equipment_preview(issue) if issue else comparison_table(messages, question)
                if table:
                    reply['preview'] = table
            if kind != 'clarification':
                reply['preview'] = messages[question['messageIndex']]['content']
        elif result and result.get('error'):
            reply.update(status='failed', error=result['error'])
        else:
            reply['status'] = 'awaiting_input'
        if reply['status'] in ('failed', 'awaiting_input'):
            from workout_generator_pkg.session_drafting import _retained_tool_results
            audits = _retained_tool_results(messages, 'audit_workout_plan')
            if audits and audits[-1][1].get('errors'):
                last = audits[-1][1]
                reply['diagnostics'] = dict(draft=last.get('currentDraftId'), findings=[
                    {k: item[k] for k in ('code', 'path', 'message', 'repair') if k in item}
                    for item in last['errors'][:6]])
        raise EOFError

    try:
        if 'prescribed' in request:
            sys.argv.extend(['--prescribed-plan-file', str(folder / 'source.pdf'),
                             '--prescribed-state-dir', str(folder / 'prescribed'),
                             '--output-file', str(folder / 'workout.json')])
            result = main(session_root=str(folder), prescribed_options=request['prescribed'], session_library=library)
            if library.pending:
                issue = library.pending
                return dict(status='needs_clarification', equipment_review=issue, preview=_equipment_preview(issue),
                            question=dict(kind='equipment', question=issue['question'], options=issue['options']),
                            **library.receipt())
            if not result.get('success'):
                return {'status': 'failed', 'error': result.get('error'), **library.receipt(),
                        'unresolved': result.get('unresolved', []),
                        'diagnostics_file': result.get('diagnostics_file')}
            package = json.loads(Path(result['filepath']).read_bytes())
            return {'status': 'completed', 'filepath': result['filepath'], 'plan_file': result['plan_file'],
                    'preview': _prescribed_load_preview(package),
                    'equipment_changes': {k: request['prescribed']['mappings'][k]
                                          for k in request['prescribed'].get('approved', {})},
                    **library.receipt()}
        main(turn_reader=read_turn, resume_id=request.get('conversation_id'), session_root=str(folder),
             confirmed_capabilities=request.get('confirmed_capabilities'), session_library=library,
             block_template=request.get('block_template'))
    except ValueError as error:
        return {'status': 'failed', 'error': str(error), **library.receipt()}
    except SystemExit:
        return {'status': 'failed', 'error': output.getvalue().strip()[-1500:]}
    return {**reply, **library.receipt()}


if __name__ == '__main__':
    stream = sys.stdout
    response = run_turn(Path(sys.argv[1]), json.load(sys.stdin))
    print(json.dumps(response), file=stream, flush=True)
