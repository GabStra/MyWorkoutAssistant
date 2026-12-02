from scripts.replay_controlled_motion_fit import _prepare_payload
from scripts import replay_controlled_motion_fit
from exercise_motion_pkg import controlled_motion
import json
import sys


def test_repeat_captured_cycle_restores_source_preflight_for_fit_budgeting():
    selection = {'startFrame': 1, 'stopFrameExclusive': 8, 'score': 1.}
    source_preflight = [{'passed': True, 'selection': selection}]
    payload = {
        'frames': [{'timeSec': index / 30.} for index in range(8)],
        'fps': 30.,
        'controlledMotionFit': {
            'cycleSelectionAttempts': [{'selection': selection}],
            'sourceCyclePreflight': source_preflight,
        },
    }

    replay_payload, captured = _prepare_payload(payload, captured_cycle=True)

    assert captured == selection
    assert replay_payload['sourceCyclePreflight'] == source_preflight


def test_replay_cli_requests_cyclic_only_and_reports_rejection_scope(
    tmp_path, monkeypatch, capsys
):
    selection = {'startFrame': 0, 'stopFrameExclusive': 8}
    payload_path = tmp_path / 'input.json'
    payload_path.write_text(json.dumps({
        'frames': [{'timeSec': index / 30.} for index in range(8)],
        'fps': 30.,
        'controlledMotionFit': {'cycleSelectionAttempts': [{'selection': selection}]},
    }), encoding='utf-8')
    received = {}

    def rejected(payload, **kwargs):
        received.update(kwargs)
        return payload, {
            'applied': False,
            'reason': 'source_cycle_preflight_rejected',
            'cycleSelectionAttempts': [],
        }

    monkeypatch.setattr(controlled_motion, 'fit_controlled_motion', rejected)
    monkeypatch.setattr(sys, 'argv', [
        'replay_controlled_motion_fit.py', str(payload_path),
        '--repeat-captured-cycle', '--attempt-scope', 'cyclic',
    ])

    assert replay_controlled_motion_fit.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert received['cycle_only'] is True
    assert result['attemptScope'] == 'cyclic'
    assert result['checksScope'] == 'cyclic_attempts_only'
    assert result['reason'] == 'source_cycle_preflight_rejected'


def test_candidate_fit_keeps_production_fallback_by_default(monkeypatch):
    received = {}

    def observed_cycles(payload, **kwargs):
        received.update(kwargs)
        return payload, {'applied': False}

    monkeypatch.setattr(controlled_motion, '_fit_observed_cycles', observed_cycles)
    controlled_motion._fit_candidate_motion(
        {'frames': []}, timeout_seconds=1.
    )

    assert received['cycle_only'] is False


def test_replay_cli_defaults_capture_and_passes_warm_start(
    tmp_path, monkeypatch, capsys
):
    payload_path = tmp_path / 'input.json'
    payload_path.write_text(json.dumps({
        'frames': [{'timeSec': index / 30.} for index in range(8)],
        'fps': 30.,
    }), encoding='utf-8')
    seed_path = tmp_path / 'seed.json'
    seed = {'frames': [{'timeSec': 0.}], 'fps': 30.}
    seed_path.write_text(json.dumps(seed), encoding='utf-8')
    received = {}

    def fake_fit(payload, **kwargs):
        received['kwargs'] = kwargs
        received['captureActive'] = (
            controlled_motion.rejected_fit_candidate_capture_active())
        return payload, {'applied': False, 'reason': 'fit_validation_failed'}

    monkeypatch.setattr(controlled_motion, 'fit_controlled_motion', fake_fit)
    monkeypatch.setattr(sys, 'argv', [
        'replay_controlled_motion_fit.py', str(payload_path),
        '--output-report', str(tmp_path / 'report.json'),
        '--warm-start-candidate', str(seed_path),
        '--root-travel-target-meters', '0.2',
    ])

    assert replay_controlled_motion_fit.main() == 0
    assert received['captureActive'] is True
    assert received['kwargs']['warm_start_candidate'] == seed
    assert received['kwargs']['_root_travel_target_meters'] == 0.2
    result = json.loads(capsys.readouterr().out)
    assert result['captureActive'] is True
    assert result['captureRejectedDir'].endswith('rejected-candidates')


def test_replay_cli_can_explicitly_disable_capture(tmp_path, monkeypatch, capsys):
    payload_path = tmp_path / 'input.json'
    payload_path.write_text(json.dumps({
        'frames': [{'timeSec': index / 30.} for index in range(8)],
        'fps': 30.,
    }), encoding='utf-8')
    received = {}

    def fake_fit(payload, **kwargs):
        received['captureActive'] = (
            controlled_motion.rejected_fit_candidate_capture_active())
        return payload, {'applied': False}

    monkeypatch.setattr(controlled_motion, 'fit_controlled_motion', fake_fit)
    monkeypatch.setattr(sys, 'argv', [
        'replay_controlled_motion_fit.py', str(payload_path),
        '--no-capture-rejected',
    ])

    assert replay_controlled_motion_fit.main() == 0
    assert received['captureActive'] is False
    result = json.loads(capsys.readouterr().out)
    assert result['captureActive'] is False
