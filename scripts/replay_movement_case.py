"""Replay an actual retained candidate, never the fit's passthrough result.

See docs/movement_case_replay.md. No source review, reconstruction or optimizer.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.coupled_solver_execution import python_source_inventory
from exercise_motion_pkg.fit_context import validate_fit_context
from exercise_motion_pkg.sequence_stabilization import pose_digest
from scripts.replay_exercise_motion_fit import canonical_digest, file_sha256


def coupled_vector(report, *, cyclic):
    names = motion.CANDIDATE_REPAIR_REQUIRED_CHECKS + (('loopSeam',) if cyclic else ())
    measured = report.get('checks') or {}
    return {name: measured.get(name) if type(measured.get(name)) is bool else None
            for name in names}


def source_identity():
    paths = [path for _, path in python_source_inventory(ROOT / 'exercise_motion_pkg')]
    paths.extend([Path(__file__).resolve(), ROOT / 'scripts/replay_exercise_motion_fit.py'])
    return {path.relative_to(ROOT).as_posix(): file_sha256(path) for path in paths}


def replay(capture_path, output_dir, *, solver_input_path=None, timeout_seconds=60.):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    before = source_identity()
    result = {'capturePath': str(Path(capture_path).resolve()),
              'codeHashesBefore': before, 'optimizerCalled': False,
              'validationCompleted': False}
    candidate = None
    report = {}
    try:
        result['captureSha256'] = file_sha256(Path(capture_path))
        record = json.loads(Path(capture_path).read_text(encoding='utf-8'))
        candidate = record.get('candidatePayload')
        if not isinstance(candidate, dict) or not candidate.get('fixedRig'):
            raise ValueError('capture requires actual candidatePayload with fixedRig; passthrough refused')
        generation = record.get('report') or record.get('fitReport')
        if not isinstance(generation, dict):
            # An accepted payload may carry its own generation report.
            generation = candidate.get('controlledMotionFit')
        if not isinstance(generation, dict):
            raise ValueError('generation report is unavailable')
        solver = record.get('solverInput')
        if solver_input_path is not None:
            solver = json.loads(Path(solver_input_path).read_text(encoding='utf-8'))
            result['solverInputPath'] = str(Path(solver_input_path).resolve())
            result['solverInputSha256'] = file_sha256(Path(solver_input_path))
        if not isinstance(solver, dict):
            raise ValueError('exact solverInput missing; supply --solver-input, not a reconstructed substitute')
        result.update(
            candidatePoseDigest=pose_digest(candidate),
            candidatePayloadDigest=canonical_digest(candidate),
            solverInputDigest=motion.canonical_solver_input_digest(solver),
            fitContextValidation=validate_fit_context(candidate, generation.get('fitContext')),
            generationChecks=coupled_vector(
                generation, cyclic=bool((candidate.get('loop') or {}).get('enabled'))))
        validated, report = motion.validate_retained_rejected_candidate(
            {'candidatePayload': candidate, 'report': generation}, solver,
            timeout_seconds=timeout_seconds)
        result['validationCompleted'] = True
        result['returnedPoseDigest'] = pose_digest(validated)
        # A rejected candidate is retained by reference, not copied or promoted.
        result['candidateUnchanged'] = canonical_digest(candidate) == result['candidatePayloadDigest']
        result['returnedPoseUnchanged'] = result['returnedPoseDigest'] == result['candidatePoseDigest']
    except Exception:
        result['exception'] = traceback.format_exc()
    finally:
        result['elapsedSeconds'] = time.monotonic() - started
        result['codeHashesAfter'] = source_identity()
        result['codeStable'] = before == result['codeHashesAfter']
        cyclic = bool(((candidate or {}).get('loop') or {}).get('enabled', True))
        result['checks'] = coupled_vector(report, cyclic=cyclic)
        result['unavailableChecks'] = [name for name, value in result['checks'].items()
                                      if value is None]
        result['passed'] = bool(
            result['validationCompleted'] and result['codeStable']
            and result.get('returnedPoseUnchanged')
            and result.get('fitContextValidation', {}).get('passed') is True
            and report.get('applied') is True and report.get('validationOnly') is True
            and all(value is True for value in result['checks'].values()))
        result['report'] = report
        (output_dir / 'result.json').write_text(
            json.dumps(result, indent=2, default=str), encoding='utf-8')
    return result


def replay_yaw(state_path, output_dir):
    """Cheap deterministic replay of captured initializer arguments, not a fit."""
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    before = source_identity()
    result = {'stage': 'native_fullsole_camera_yaw', 'stageCompleted': False,
              'passed': False, 'checks': coupled_vector({}, cyclic=True),
              'inputPath': str(Path(state_path).resolve()), 'codeHashesBefore': before}
    try:
        result['inputSha256'] = file_sha256(Path(state_path))
        state = json.loads(Path(state_path).read_text(encoding='utf-8'))
        if state.get('stage') != result['stage']:
            raise ValueError('not a captured native_fullsole_camera_yaw state')
        args, kwargs = state['args'], state['kwargs']
        args[0] = np.asarray(args[0], dtype=float)
        args[3]['projection'] = np.asarray(args[3]['projection'], dtype=float)
        result['original'] = state.get('result')
        result['result'] = motion._native_fullsole_camera_yaw_by_side(*args, **kwargs)
        result['stageCompleted'] = True
    except Exception:
        result['exception'] = traceback.format_exc()
    finally:
        result['elapsedSeconds'] = time.monotonic() - started
        result['codeHashesAfter'] = source_identity()
        result['codeStable'] = before == result['codeHashesAfter']
        result['unavailableChecks'] = list(result['checks'])
        (output / 'result.json').write_text(
            json.dumps(result, indent=2, default=lambda item: item.tolist()), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--capture')
    mode.add_argument('--yaw-state', help='captured JSON arguments for the camera-yaw stage')
    parser.add_argument('--solver-input')
    parser.add_argument('--output-dir', required=True, help='new directory; existing evidence is never overwritten')
    parser.add_argument('--timeout-seconds', type=float, default=60.)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error('--timeout-seconds must be positive')
    if args.yaw_state:
        result = replay_yaw(args.yaw_state, args.output_dir)
        print(json.dumps({key: result[key] for key in
                          ('stage', 'stageCompleted', 'passed', 'elapsedSeconds')}, indent=2))
        return 0 if result['stageCompleted'] and result['codeStable'] else 2
    result = replay(args.capture, args.output_dir, solver_input_path=args.solver_input,
                    timeout_seconds=args.timeout_seconds)
    print(json.dumps({key: result[key] for key in (
        'passed', 'validationCompleted', 'checks', 'unavailableChecks', 'elapsedSeconds')},
        indent=2))
    return 0 if result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
