"""Review and run workout-plan motion jobs without tying GPU work to an MCP connection."""
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zlib
from uuid import UUID, uuid4

from filelock import FileLock, Timeout

ROOT = Path(__file__).resolve().parent
JOBS = (ROOT / 'build' / 'exercise_motion' / 'mcp').resolve()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def folder_for(job_id):
    folder = JOBS / str(UUID(job_id))
    if not (folder / 'job.json').is_file():
        raise ValueError('Unknown movement job')
    return folder


def request(operation, *args):
    # Native motion dependencies can block on Windows while MCP is reading stdin.
    result = subprocess.run([sys.executable, __file__, '--request', operation], cwd=ROOT,
                            input=json.dumps(args), capture_output=True, encoding='utf-8',
                            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    if result.returncode:
        raise ValueError(result.stderr.strip().splitlines()[-1] if result.stderr else 'Motion request failed')
    return json.loads(result.stdout)


def prepare(path, only_exercise_id=None):
    path = Path(path)
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness
    job_id = str(uuid4())
    folder = JOBS / job_id
    folder.mkdir(parents=True)
    source = folder / 'original.json'
    source.write_bytes(path.read_bytes())
    plan, entries, report = prepare_workout_plan_definition_readiness(plan_path=source)
    if not isinstance(plan, dict) or not plan.get('workouts'):
        raise ValueError('Expected a workout plan package')
    targets = [{'key': f'e{i}', 'name': entry.name, 'id': entry.exercise_id,
                'status': report['readinessByExerciseId'][entry.exercise_id]['status']}
               for i, entry in enumerate(entries, 1)
               if only_exercise_id is None or entry.exercise_id == only_exercise_id]
    if not targets or len({t['id'] for t in targets}) != len(targets):
        raise ValueError('Expected matching exercises with unique definition IDs')
    if only_exercise_id is not None:
        UUID(only_exercise_id)
    job = dict(job_id=job_id, source=path.name, exercises=targets, only_exercise_id=only_exercise_id)
    write(folder / 'job.json', job)
    pending = any(t['status'] != 'ready' for t in targets)
    write(folder / 'status.json', dict(status='needs_definition_review' if pending else 'ready'))
    return status(job_id)


def draft(job_id, definitions):
    from exercise_motion_pkg.definition_review import export_definition_review, validate_review_definition
    folder = folder_for(job_id)
    with FileLock(folder / 'edit.lock', timeout=0):
        job = read(folder / 'job.json')
        if read(folder / 'status.json')['status'] not in ('needs_definition_review', 'awaiting_approval'):
            raise ValueError('This job is not awaiting definitions')
        pending = [t for t in job['exercises'] if t['status'] != 'ready']
        if set(definitions) != {t['key'] for t in pending}:
            raise ValueError('Supply exactly the unresolved exercise keys')
        review_id = str(uuid4())
        directory = folder / review_id
        directory.mkdir()
        preview = []
        for target in pending:
            key = target['key']
            path = directory / f'{key}.json'
            review = export_definition_review(plan_path=folder / 'original.json',
                                              exercise_id=target['id'], review_path=path)
            review['definition'].update(definitions[key])
            if not review['definition'].get('bilateralExecution'):
                raise ValueError(f'{key}: specify bilateralExecution for this movement')
            review['definition'] = validate_review_definition(review['definition'])
            write(path, review)
            preview.append(dict(key=key, name=target['name'], definition=review['definition']))
        write(folder / 'status.json', dict(status='awaiting_approval', review_id=review_id, preview=preview))
        return status(job_id)


def approve(folder, job, review_id):
    from exercise_motion_pkg.definition_review import approve_definition_review
    from exercise_motion_pkg.definition_ingestion import prepare_workout_plan_definition_readiness
    source = folder / 'original.json'
    preview = {item['key']: item['definition'] for item in read(folder / 'status.json')['preview']}
    directory = folder / review_id
    for target in job['exercises']:
        if target['status'] == 'ready':
            continue
        review_path = directory / (target['key'] + '.json')
        if read(review_path)['definition'] != preview[target['key']]:
            raise ValueError('Draft changed since preview; review again')
        output = directory / f'{uuid4()}.json'
        approve_definition_review(plan_path=source, exercise_id=target['id'],
                                  review_path=review_path, output_path=output)
        source = output
    _, _, report = prepare_workout_plan_definition_readiness(
        plan_path=source, exercise_ids={t['id'] for t in job['exercises']})
    if report['unresolvedCount']:
        raise ValueError('Reviewed definitions did not pass motion preflight')
    return source


def start(job_id, approved_review_id=None, retained_only=False):
    folder = folder_for(job_id)
    with FileLock(folder / 'edit.lock', timeout=0):
        job = read(folder / 'job.json')
        state = status(job_id)
        if state['status'] == 'awaiting_approval':
            if approved_review_id != state['review_id']:
                raise ValueError('Explicit approval of the current review is required')
            source = approve(folder, job, approved_review_id)
            source.replace(folder / 'approved.json')
        elif state['status'] not in ('ready', 'failed', 'interrupted', 'incomplete'):
            return state
        attempt = str(uuid4())
        write(folder / 'status.json', dict(status='starting', attempt=attempt, retained_only=retained_only))
        try:
            launch_worker(job_id)
        except (OSError, subprocess.CalledProcessError) as exc:
            write(folder / 'status.json', dict(status='failed', attempt=attempt, stage='startup', error=str(exc)))
        return status(job_id)


def launch_worker(job_id):
    launch_detached([sys.executable, __file__, str(UUID(job_id))])


def launch_detached(command):
    if os.name == 'nt':
        # The Windows MCP SDK closes its kill-on-close Job Object on disconnect.
        # Start a separate local process with no inherited MCP pipes or console.
        script = """
        $ErrorActionPreference = 'Stop'
        $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
        $result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine=$env:MWA_WORKER_COMMAND; CurrentDirectory=$PWD.Path; ProcessStartupInformation=$startup
        }
        if ($result.ReturnValue -ne 0) { throw "Worker launch failed: $($result.ReturnValue)" }
        """
        subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', script], cwd=ROOT,
                       env={**os.environ, 'MWA_WORKER_COMMAND': subprocess.list2cmdline(command)},
                       check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def schedule_search_lookahead(workspace, job, attempt):
    workspace.mkdir(exist_ok=True)
    write(workspace / 'search_lookahead.json', dict(
        runId=attempt, exerciseIds=[target['id'] for target in job['exercises']]))


def runtime_failure(folder, attempt):
    diagnostic = folder / f'{attempt}-preflight-error.txt'
    runtime = folder / f'{attempt}-runtime-error.json'
    if runtime.is_file():
        return read(runtime)
    if diagnostic.is_file():
        return dict(stage='runtime_preflight', error=diagnostic.read_text(encoding='utf-8'))
    return {}


def failure_tail(folder, offset):
    with (folder / 'run.log').open('rb') as stream:
        stream.seek(max(offset, stream.seek(0, 2) - 1600))
        return stream.read().decode('utf-8', errors='replace').strip()


def run(job_id):
    folder = folder_for(job_id)
    job = read(folder / 'job.json')
    state = read(folder / 'status.json')
    attempt = state['attempt']
    plan = folder / 'approved.json'
    package = folder / f'{attempt}.json'
    workspace = folder / 'run'
    args = ['pwsh', '-NoProfile', '-NonInteractive', '-File', str(ROOT / 'scripts/run_exercise_motion_workout_plan.ps1'),
            '-WorkoutPlanJson', str(plan if plan.exists() else folder / 'original.json'),
            '-InvocationRunId', attempt, '-WorkspaceRoot', str(workspace), '-MobilePackageOutputJson', str(package),
            '-IncrementalMobilePackageOutputJson', str(folder / f'{attempt}-partial.json'),
            '-ReuseExistingSelected', '-AllowDirtyWorktree']
    if state.get('retained_only'):
        args.extend(['-RetainedSelectionsOnly', '-RequireReconstructionCache'])
    if job['only_exercise_id']:
        args.extend(['-OnlyExerciseId', job['only_exercise_id']])
    try:
        with FileLock(JOBS / 'gpu.lock', timeout=0), FileLock(folder / 'running.lock', timeout=0):
            log_path = folder / 'run.log'
            offset = log_path.stat().st_size if log_path.exists() else 0
            write(folder / 'status.json', dict(status='running', attempt=attempt, log_offset=offset))
            schedule_search_lookahead(workspace, job, attempt)
            diagnostic = folder / f'{attempt}-preflight-error.txt'
            with (folder / 'run.log').open('ab') as log:
                result = subprocess.run(args, cwd=ROOT, check=False, stdin=subprocess.DEVNULL,
                                        env={**os.environ, 'EXERCISE_MOTION_PREFLIGHT_ERROR': str(diagnostic),
                                             'EXERCISE_MOTION_RUNTIME_ERROR': str(folder / f'{attempt}-runtime-error.json')},
                                        stdout=log, stderr=subprocess.STDOUT)
            failure = runtime_failure(folder, attempt)
            if failure:
                write(folder / 'status.json', dict(status='failed', attempt=attempt,
                      exit_code=result.returncode, **failure))
                return
            summary = workspace / 'workout_motion_generation_summary.json'
            report = read(summary) if summary.exists() else {}
            if report.get('runId') != attempt:
                report = {}
            if result.returncode == 0 and report and package.exists():
                if (report['outcome'] == 'completed'
                        and report['successfulExerciseCount'] == len(job['exercises'])
                        and read(package).get('exerciseMovements')):
                    write(folder / 'status.json', dict(status='completed', attempt=attempt, filepath=str(package)))
                    return
            outcome = 'incomplete' if report.get('terminalExerciseCount') else 'failed'
            if result.returncode == 130 or report.get('outcome') == 'stopped':
                outcome, reason = 'interrupted', 'Generation stopped. Resume the same job to reuse saved work.'
            elif result.returncode:
                reason = f"Movement generator exited with code {result.returncode}. Check run.log before resuming."
                tail = failure_tail(folder, offset)
                if tail:
                    reason += '\n' + tail
            else:
                reason = 'Generation ended without a complete verified package. Check exercise results and run.log.'
            write(folder / 'status.json', dict(status=outcome, attempt=attempt, exit_code=result.returncode,
                                               stop_requested=report.get('outcome') == 'stopped',
                                               stage='generation', error=reason))
    except Timeout:
        write(folder / 'status.json', dict(status='failed', attempt=attempt, stage='startup', error='Another movement job is running'))
    except Exception as exc:
        write(folder / 'status.json', dict(status='failed', attempt=attempt, stage='worker', error=f'{type(exc).__name__}: {exc}'))


def status(job_id):
    folder = folder_for(job_id)
    state = read(folder / 'status.json')
    if state['status'] == 'starting' and time.time() - (folder / 'status.json').stat().st_mtime > 120:
        state.update(status='interrupted', stage='startup', error='Worker did not start within 120s. Check launch logs and resume.')
    if state['status'] == 'running':
        try:
            with FileLock(folder / 'running.lock', timeout=0):
                state = read(folder / 'status.json')
                if state['status'] == 'running':
                    state.update(status='interrupted', stage='worker',
                                 error='Worker exited without a final report. Check run.log and disk space before resuming.')
        except Timeout:
            pass
        if state['status'] in ('running', 'interrupted'):
            state.update(runtime_failure(folder, state['attempt']))
            if not state.get('error') and shutil.disk_usage(folder).free == 0:
                state.update(stage='storage', error=f'No free space on {folder.anchor}. Free space and check Docker before resuming.')
            if state['status'] == 'interrupted' and state.get('stage') == 'worker' and 'log_offset' in state:
                if (folder / 'run.log').exists():
                    tail = failure_tail(folder, state['log_offset'])
                    if tail:
                        state['error'] += '\n' + tail
    state.pop('log_offset', None)
    if (folder / 'run.log').exists():
        state['log'] = str(folder / 'run.log')
        suffixes = ('checkpoint',) if state['status'] in ('starting', 'running') else ('summary', 'checkpoint')
        for suffix in suffixes:
            path = folder / 'run' / f'workout_motion_generation_{suffix}.json'
            if not path.exists():
                continue
            try:
                report = read(path)
            except (OSError, json.JSONDecodeError) as exc:
                state['report_warning'] = f'Cannot read {path}: {exc}'
                continue
            if report.get('runId') != state.get('attempt'):
                continue
            state['progress'] = {k: v for k, v in report.items() if k.endswith('ExerciseCount')}
            state['results'] = [{k: row.get(k) for k in ('exerciseId', 'exerciseName', 'status', 'stage', 'error',
                                                        'exitCode', 'logPath', 'reusedExistingSelected',
                                                        'selectionManifestPath')}
                                for row in report.get('exercises', []) if row]
            state['report'] = str(path)
            partial = folder / (state['attempt'] + '-partial.json')
            if report.get('successfulExerciseCount') and partial.exists() and state['status'] != 'completed':
                state['partial_filepath'] = str(partial)
            break
    return {**read(folder / 'job.json'), **state}


def requested_stop(state):
    # Startup timeouts and lost workers are also "interrupted", but actionable.
    return (state.get('status') == 'interrupted' and state.get('stage') == 'generation'
            and (state.get('exit_code') == 130 or state.get('stop_requested') is True))


def poll_updates(job_id, expected_attempt=None, consume=True, *, publish=None):
    """Return one digest per meaningful change. Status reads never consume alerts."""
    folder = folder_for(job_id)
    with FileLock(folder / 'notifications.lock', timeout=5):
        state = status(job_id)
        attempt = state.get('attempt')
        if expected_attempt and attempt != expected_attempt:
            raise ValueError('Movement attempt changed; check status before monitoring the new run')
        current = state['status']
        result = dict(job_id=job_id, attempt=attempt, status=current, events=[])
        if not attempt or requested_stop(state):
            return result
        path = folder / f'{attempt}-notifications.json'
        seen = read(path) if path.exists() else {}
        terminal = current in ('completed', 'failed', 'interrupted', 'incomplete')
        if seen.get('terminal') == current:
            return result
        events = result['events']
        rows = state.get('results', [])
        package = state.get('filepath') or state.get('partial_filepath')
        refs = {}
        if package:
            try:
                for movement in read(Path(package))['exerciseMovements']:
                    ref = movement['movementRef']
                    raw = gzip.decompress(base64.b64decode(movement['compressedJsonBase64'], validate=True))
                    if hashlib.sha256(raw).hexdigest() != ref['contentHash']:
                        raise ValueError('Movement bytes do not match the reviewed content hash')
                    refs[ref['movementId']] = ref['contentHash']
            except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error) as exc:
                refs.clear()
                state['report_warning'] = f'Cannot verify movement package: {exc}'
        ready, added, issues = {}, [], []
        for row in rows:
            key, name = row['exerciseId'], row['exerciseName']
            outcome = row['status']
            if outcome == 'completed':
                digest = refs.get(f'exercise-motion:{key}')
                if digest:
                    ready[key] = name
                    if seen.get(key) != digest and not row['reusedExistingSelected']:
                        added.append(name)
                    seen[key] = digest
            elif outcome in ('no_selection', 'failed', 'needs_manual_review', 'needs_motion_processing',
                             'needs_source_review', 'needs_definition_review', 'blocked'):
                issue = {k: row.get(k) for k in ('exerciseName', 'status', 'stage', 'error')}
                if outcome == 'failed' and row.get('logPath'):
                    try:
                        with Path(row['logPath']).open(encoding='utf-8-sig', errors='replace') as log:
                            if log.readline().strip().endswith(f'run id {attempt}'):
                                for line in log:
                                    if line.startswith('exercise_motion_pkg.youtube.YouTubeSearchError:'):
                                        issue['error'] = line.strip()[:400]
                    except OSError:
                        pass  # The checkpoint error remains authoritative if logs rotated.
                if seen.get(key) != issue:
                    issues.append(issue)
                    seen[key] = issue
        result.update(packaged=len(ready), total=len(state['exercises']))
        if terminal:
            missing = [e['name'] for e in state['exercises'] if e['id'] not in ready]
            events.append(dict(kind='finished', status=current, packaged=list(ready.values()), missing=missing,
                               issues=issues,
                               package=package if ready else None, error=state.get('error'),
                               warning=state.get('report_warning'), stage=state.get('stage')))
            seen['terminal'] = current
        else:
            if added:
                events.append(dict(kind='packaged', exercises=added, package=package))
            if issues:
                events.append(dict(kind='attention', exercises=issues))
            for key in ('error', 'report_warning'):
                detail = state.get(key)
                if detail and detail != seen.get(key):
                    events.append(dict(kind=key, stage=state.get('stage'), detail=detail))
                seen[key] = detail
        # Persist an outbound event before advancing the shared cursor. A crash
        # between writes replays the same event id instead of losing the update.
        if events and publish:
            publish(result)
        if consume and (not path.exists() or read(path) != seen):
            write(path, seen)
        return result


if __name__ == '__main__':
    if sys.argv[1] == '--request':
        from contextlib import redirect_stdout
        operation = {'prepare': prepare, 'draft': draft, 'start': start, 'updates': poll_updates}[sys.argv[2]]
        with redirect_stdout(sys.stderr):
            response = operation(*json.load(sys.stdin))
        print(json.dumps(response))
    else:
        run(sys.argv[1])
