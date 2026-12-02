"""Receipt-driven preflight, certificate-only, and execution for the scaled Phase-I program.

One stable entry point for the existing ``ReducedCoupledScaledFeasibilityProgram``
/ ``solve_reduced_coupled_feasible_phase1`` phase.  Per-run identity comes only
from a producer receipt (candidate, solver input, persisted model/operator/J
hashes) and the new output directory.  Nothing historical is pasted into code.

Modes are explicit and never default to an optimizer:

    preflight        verify identities, build the program from persisted
                     artifacts, exercise the real SciPy constraint preparation,
                     weighted Hessian callback and iteration callback convention
                     through a probe that never calls ``minimize``.
    certificate-only load the same persisted matrices, obtain an explicit or
                     deterministic nonzero z/t/h witness and independently
                     reconstruct every row from the stored z-space algebra.
                     No capture, model build or optimizer.
    run              requires ``--deadline-seconds``; one counted Phase-I
                     solve.  ``--phase phase1-continuation`` stops at the
                     explicit continuation boundary (15+h, h decrease, left
                     non-growth).  ``--phase final-acceptance`` adds the
                     unchanged final 15 gate and actual trial.

The nonzero certificate compares the program rows with an independent
reconstruction from the stored matrices at ``z = radius * y``.  Algebra API
readiness, normalized agreement and physical-unit agreement are reported
separately; a scale mismatch blocks execution instead of being hidden by the
zero-point certificate or the self-consistent derivative check.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import inspect
import json
import math
import sys
import time
import traceback
from pathlib import Path

import numpy as np
from scipy.optimize import LinearConstraint, NonlinearConstraint
from scipy.optimize._constraints import PreparedConstraint
from scipy.optimize._trustregion_constr.canonical_constraint import (
    CanonicalConstraint,
)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from exercise_motion_pkg import controlled_motion as cm
from exercise_motion_pkg.sequence_stabilization import pose_digest
from scripts.replay_exercise_motion_fit import (
    ReplayError,
    _require_sha256,
    _resolve,
    _write_new_json,
    file_sha256,
)

SCHEMA_VERSION = 1
KIND = 'scaled_feasible_phase_receipt_driven_execution'
PHASE1_CONTINUATION = 'phase1-continuation'
FINAL_ACCEPTANCE = 'final-acceptance'
PHASE_EVENT_RESTORATION = 'event-restoration'
PHASE_JOINT_CLOSURE = 'joint-closure'
MODES = ('preflight', 'certificate-only', 'run', 'evaluate-saved',
         'event-restoration-certificate', 'joint-closure-certificate',
         'target-separation-certificate', 'direct-target-feasibility',
         'refresh-event-local-model', 'audit-exact-trials',
         'sequential-local-model', 'contract-sequential-domain',
         'continue-sequential-local', 'direct-policy-comparison')
EVENT_RESTORATION_CERTIFICATE = 'event-restoration-certificate'
JOINT_CLOSURE_CERTIFICATE = 'joint-closure-certificate'
# The joint-closure optimizer is bounded principally by the wall deadline in
# its callbacks; this finite iteration cap only guards a pathological
# free-running loop and is intentionally not the old pessimistic iteration
# estimate.
JOINT_CLOSURE_MAX_ITERATION_SAFETY_CAP = 20000
MINIMUM_SOLVE_WINDOW_SECONDS = 10.0
DEFAULT_CAPTURE_TIMEOUT_SECONDS = 360.0
RECONSTRUCTION_RELATIVE_TOLERANCE = 1e-9


def sha256_array(array) -> str:
    import hashlib
    return hashlib.sha256(
        np.ascontiguousarray(np.asarray(array)).tobytes()).hexdigest()


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _artifact_path(artifacts_dir: Path, name: str) -> Path:
    return (artifacts_dir / name).resolve()


def _resolve_dir(value) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def _load_json(path: Path, role: str):
    if not path.is_file():
        raise ReplayError('%s does not exist: %s' % (role, path))
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise ReplayError('cannot read %s %s: %s' % (role, path, error)) from error


def _require_path_hash(identity: dict, role: str, path_key: str,
                       hash_key: str) -> tuple[Path, str]:
    path_value = identity.get(path_key)
    expected = identity.get(hash_key)
    if not path_value:
        raise ReplayError('producer receipt identity is missing %s' % path_key)
    if not expected:
        raise ReplayError('producer receipt identity is missing %s' % hash_key)
    expected = _require_sha256(expected, '%s %s' % (role, hash_key))
    path = _resolve(path_value)
    if not path.is_file():
        raise ReplayError('%s does not exist: %s' % (role, path))
    return path, expected


def _resolve_hash(value, role: str) -> str:
    return _require_sha256(value, role)

def load_producer_inputs(receipt_path: Path, *, artifacts_dir_override=None,
                         fix_receipt_path=None) -> dict:
    """Normalize one producer receipt into the exact execution inputs.

    Raises ``ReplayError`` for a missing receipt, missing identity field,
    missing artifact or stale hash *before* any program/optimizer work.
    """
    receipt_path = receipt_path.resolve()
    receipt = _load_json(receipt_path, 'producer receipt')
    identity = receipt.get('identity')
    if not isinstance(identity, dict):
        raise ReplayError('producer receipt has no structured identity block')
    radius = receipt.get('radius')
    if radius is None:
        raise ReplayError('producer receipt is missing radius')
    radius = float(radius)
    if not math.isfinite(radius) or radius <= 0.:
        raise ReplayError('producer receipt radius must be positive and finite')
    operators = receipt.get('operators')
    if not isinstance(operators, dict):
        raise ReplayError('producer receipt is missing operators')
    for key in ('basisSha256', 'residualJacobianSha256',
                'residualJacobianShape'):
        if operators.get(key) is None:
            raise ReplayError('producer receipt operators is missing %s' % key)

    persisted = identity.get('persistedArtifacts') or {}
    artifacts_dir = (_resolve_dir(artifacts_dir_override)
                     if artifacts_dir_override
                     else _resolve_dir(receipt.get('artifactsDir')
                                       or receipt_path.parent))

    candidate_path, candidate_expected = _require_path_hash(
        identity, 'candidate', 'candidate', 'candidateSha256')
    solver_path, solver_expected = _require_path_hash(
        identity, 'solverInput', 'solverInput', 'solverInputSha256')
    code_value = identity.get('code')
    if not code_value:
        raise ReplayError('producer receipt identity is missing code')
    code_path = _resolve(code_value)
    if not code_path.is_file():
        raise ReplayError('code does not exist: %s' % code_path)

    model_expected = persisted.get('model-complete.json') or receipt.get(
        'modelCompleteSha256')
    if not model_expected:
        raise ReplayError(
            'producer receipt is missing the model-complete.json hash')
    certificate_expected = persisted.get(
        'zero-point-certificate.json') or receipt.get('certificateSha256')

    model_path = _artifact_path(artifacts_dir, 'model-complete.json')
    operators_path = _artifact_path(artifacts_dir, 'operators.npz')
    jacobian_path = _artifact_path(artifacts_dir, 'residual-jacobian.npy')
    certificate_path = _artifact_path(artifacts_dir, 'zero-point-certificate.json')
    for role, path in (('model-complete.json', model_path),
                       ('operators.npz', operators_path),
                       ('residual-jacobian.npy', jacobian_path)):
        if not path.is_file():
            raise ReplayError('%s does not exist: %s' % (role, path))

    candidate_sha = file_sha256(candidate_path)
    if candidate_sha != candidate_expected:
        raise ReplayError(
            'candidate is stale: expected %s, found %s'
            % (candidate_expected, candidate_sha))
    solver_sha = file_sha256(solver_path)
    if solver_sha != solver_expected:
        raise ReplayError(
            'solver input is stale: expected %s, found %s'
            % (solver_expected, solver_sha))

    model_sha = file_sha256(model_path)
    if model_sha != _resolve_hash(model_expected, 'model hash'):
        raise ReplayError(
            'model-complete.json is stale: expected %s, found %s'
            % (model_expected, model_sha))
    certificate_sha = None
    if certificate_expected:
        certificate_sha = file_sha256(certificate_path)
        if certificate_sha != _resolve_hash(certificate_expected,
                                            'certificate hash'):
            raise ReplayError(
                'zero-point-certificate.json is stale: expected %s, found %s'
                % (certificate_expected, certificate_sha))

    operators_file_sha = None
    if persisted.get('operators.npz'):
        operators_file_sha = file_sha256(operators_path)
        if operators_file_sha != _resolve_hash(
                persisted['operators.npz'], 'operators.npz hash'):
            raise ReplayError('operators.npz is stale')
    jacobian_file_sha = None
    if persisted.get('residual-jacobian.npy'):
        jacobian_file_sha = file_sha256(jacobian_path)
        if jacobian_file_sha != _resolve_hash(
                persisted['residual-jacobian.npy'],
                'residual-jacobian.npy hash'):
            raise ReplayError('residual-jacobian.npy is stale')

    with np.load(operators_path) as operator_archive:
        basis = np.asarray(operator_archive['basis'], dtype=float)
    basis_sha = sha256_array(basis)
    if basis_sha != _resolve_hash(operators['basisSha256'], 'basis hash'):
        raise ReplayError(
            'operators.npz basis content is stale: expected %s, found %s'
            % (operators['basisSha256'], basis_sha))

    jacobian = np.load(jacobian_path)
    jacobian_sha = sha256_array(jacobian)
    if jacobian_sha != _resolve_hash(
            operators['residualJacobianSha256'], 'residual Jacobian hash'):
        raise ReplayError(
            'residual-jacobian.npy content is stale: expected %s, found %s'
            % (operators['residualJacobianSha256'], jacobian_sha))
    expected_shape = tuple(int(v) for v in operators['residualJacobianShape'])
    if tuple(jacobian.shape) != expected_shape:
        raise ReplayError(
            'residual Jacobian shape mismatch: expected %s, found %s'
            % (expected_shape, tuple(jacobian.shape)))

    baseline_residual = (receipt.get('jacobian') or {}).get('baselineResidual')
    if baseline_residual is None:
        raise ReplayError(
            'producer receipt is missing jacobian.baselineResidual; the exact '
            'cost row cannot be assembled from a receipt that does not carry it')
    baseline_residual = np.asarray(baseline_residual, dtype=float).reshape(-1)
    if baseline_residual.size != jacobian.shape[0]:
        raise ReplayError(
            'baselineResidual row count %d does not match Jacobian rows %d'
            % (baseline_residual.size, jacobian.shape[0]))

    fix_receipt_value = (fix_receipt_path
                         or (identity.get('intentionalSourceChange') or {}).get(
                             'receipt'))
    fix_report = None
    if fix_receipt_value:
        fix_report = _load_json(_resolve_dir(fix_receipt_value), 'fix receipt')
    current_code_sha = file_sha256(code_path)
    producer_code_sha = identity.get('codeSha256')
    if fix_report is not None:
        expected_code_sha = _resolve_hash(
            fix_report.get('afterSha256'), 'fix receipt afterSha256')
        changed_file = fix_report.get('changedFile')
        if changed_file and _resolve(changed_file) != code_path:
            raise ReplayError(
                'fix receipt changedFile %s does not match identity code %s'
                % (changed_file, code_path))
        if current_code_sha != expected_code_sha:
            raise ReplayError(
                'current code is stale against the fix receipt: expected %s, '
                'found %s' % (expected_code_sha, current_code_sha))
        source_authority = {
            'kind': 'fix-receipt',
            'path': str(_resolve_dir(fix_receipt_value)),
            'afterSha256': expected_code_sha,
            'executedCodeSha256': fix_report.get('executedCodeSha256'),
        }
    else:
        if not producer_code_sha:
            raise ReplayError(
                'producer receipt has no codeSha256 and no fix receipt was given')
        expected_code_sha = _resolve_hash(
            producer_code_sha, 'producer codeSha256')
        if current_code_sha != expected_code_sha:
            raise ReplayError(
                'current code is stale against the producer receipt: expected '
                '%s, found %s' % (expected_code_sha, current_code_sha))
        source_authority = {'kind': 'producer-receipt',
                            'afterSha256': expected_code_sha}

    model = _load_json(model_path, 'model-complete.json')
    return {
        'receipt': receipt,
        'receiptPath': str(receipt_path),
        'receiptSha256': file_sha256(receipt_path),
        'identity': identity,
        'radius': radius,
        'artifactsDir': str(artifacts_dir),
        'candidatePath': str(candidate_path),
        'candidateSha256': candidate_sha,
        'candidate': _load_json(candidate_path, 'candidate'),
        'solverInputPath': str(solver_path),
        'solverInputSha256': solver_sha,
        'solverInput': _load_json(solver_path, 'solver input'),
        'modelPath': str(model_path),
        'modelSha256': model_sha,
        'model': model,
        'operatorsPath': str(operators_path),
        'operatorsFileSha256': operators_file_sha,
        'basis': basis,
        'basisSha256': basis_sha,
        'jacobianPath': str(jacobian_path),
        'jacobianFileSha256': jacobian_file_sha,
        'jacobian': jacobian,
        'jacobianSha256': jacobian_sha,
        'certificatePath': (str(certificate_path)
                            if certificate_path.is_file() else None),
        'certificateSha256': certificate_sha,
        'baselineResidual': baseline_residual,
        'codePath': str(code_path),
        'codeSha256': current_code_sha,
        'sourceAuthority': source_authority,
        'producerCodeSha256': producer_code_sha,
    }

def _active_ceiling_indices(model) -> list[int]:
    """Tightest finite-vector ceiling branch per identity, from stored slack."""
    best = {}
    for index, item in enumerate(model.get('eventCeilingConstraints') or []):
        if item.get('normKind') != 'finite_vector_norm':
            continue
        identity = item.get('identity') or {}
        key = (identity.get('joint'), identity.get('metricSampleIndex'))
        slack = float(item['radiusMeters']) - float(
            np.linalg.norm(np.asarray(item['vector'], dtype=float)))
        if key not in best or slack < best[key][0]:
            best[key] = (slack, index)
    return sorted(index for _, index in best.values())


def deterministic_stored_witness(program, model, baseline_residual, jacobian):
    """Astra's stored-matrix descent direction, recomputed from arrays only."""
    column_count = int(program.column_count)
    radius = float(program.radius)
    active = _active_ceiling_indices(model)
    gradient_rows = []
    for index in active:
        item = model['eventCeilingConstraints'][index]
        vector = np.asarray(item['vector'], dtype=float)
        gradient_rows.append((vector / float(np.linalg.norm(vector)))
                             @ np.asarray(item['A'], dtype=float))
    roles = cm._reduced_phase1_scalar_roles(model)
    left_gradient = np.asarray(roles['left']['G'], dtype=float)
    right_gradient = np.asarray(roles['right']['G'], dtype=float)
    residual = np.asarray(baseline_residual, dtype=float).reshape(-1)
    jacobian = np.asarray(jacobian, dtype=float)
    gradient_rows.extend([left_gradient, right_gradient,
                          jacobian.T @ residual])
    gradient = np.vstack(gradient_rows)
    normalized = gradient / np.linalg.norm(gradient, axis=1, keepdims=True)
    direction, _, rank, singular = np.linalg.lstsq(
        normalized, -np.ones(normalized.shape[0]), rcond=None)
    norm = float(np.linalg.norm(direction))
    if norm <= 0.:
        raise ValueError('stored-matrix witness direction is zero')
    direction = direction / norm
    z = 1e-4 * direction
    h = float(program.h0) + float(right_gradient @ z) / 2.
    return {
        'source': 'deterministic-stored-matrix-algebra',
        'activeCeilingIndices': active,
        'activeGradientShape': list(gradient.shape),
        'activeGradientRank': int(rank),
        'normalizedOutwardRates': (normalized @ direction).tolist(),
        'singularValues': np.linalg.svd(normalized, compute_uv=False).tolist(),
        'z': z.tolist(),
        't': float(program.t0),
        'h': h,
        'coefficientNorm': float(np.linalg.norm(z)),
        'maximumAbsoluteY': float(np.max(np.abs(z / radius), initial=0.)),
        'rightHeadingColumnZeroBased': 44,
        'rightHeadingOriginalGradient44': float(right_gradient[44]),
        'correctNormalizedRightHeadingDerivative44': float(
            radius * right_gradient[44] * (1. / 15.)),
        'rightHeadingRate': float(right_gradient @ z),
    }


class _BoundaryProbeComplete(Exception):
    """Sentinel: the API boundary was exercised; no optimizer was invoked."""


class _TrustConstrState:
    """Minimal real trust-constr state shape for the callback arity call."""

    def __init__(self, x, nit=1):
        self.x = np.asarray(x, dtype=float).copy()
        self.nit = int(nit)
        self.tr_radius = 1.0
        self.barrier_parameter = 1e-3
        self.optimality = 0.1
        self.constr_violation = 0.0


class SciPyBoundaryProbe:
    """Exercise the exact API boundary the authorized solve will cross."""

    def __init__(self):
        self.constraints = None
        self.callback = None
        self.x0 = None
        self.data = {
            'objective': {'passed': False, 'error': None},
            'constraintPreparation': {'passed': False, 'error': None,
                                      'preparedCount': 0, 'linearCount': 0,
                                      'nonlinearCount': 0,
                                      'canonicalFunFinite': False,
                                      'keepFeasibleRows': 0},
            'weightedHessian': {'passed': False, 'error': None,
                                'checkedRows': 0,
                                'oneArgumentRejected': False},
            'iterationCallback': {'passed': False, 'error': None,
                                  'twoArgumentCallAccepted': False,
                                  'signatureBindable': False,
                                  'traceEntriesRecorded': 0},
        }

    def __call__(self, fun, x0, jac=None, hess=None, bounds=None,
                 constraints=None, options=None, callback=None):
        self.x0 = np.asarray(x0, dtype=float).copy()
        try:
            self.data['objective'] = {
                'passed': True,
                'value': float(fun(self.x0)),
                'gradientShape': list(np.shape(jac(self.x0))),
                'hessianShape': list(np.shape(hess(self.x0))),
                'error': None,
            }
        except Exception as error:
            self.data['objective']['error'] = '%s: %s' % (
                type(error).__name__, error)
        self.constraints = list(constraints or [])
        self.callback = callback
        try:
            self._prepare_constraints(self.constraints, self.x0)
        except Exception as error:
            self.data['constraintPreparation']['error'] = '%s: %s' % (
                type(error).__name__, error)
        try:
            self._check_weighted_hessian(self.constraints, self.x0)
        except Exception as error:
            self.data['weightedHessian']['error'] = '%s: %s' % (
                type(error).__name__, error)
        try:
            self._check_iteration_callback(callback, self.x0)
        except Exception as error:
            self.data['iterationCallback']['error'] = '%s: %s' % (
                type(error).__name__, error)
        raise _BoundaryProbeComplete(
            'SciPy boundary probe complete; scipy.optimize.minimize was not called')

    def _prepare_constraints(self, constraints, x0):
        block = self.data['constraintPreparation']
        keep_feasible_rows = 0
        for constraint in constraints:
            prepared = PreparedConstraint(constraint, x0,
                                          sparse_jacobian=False)
            canonical = CanonicalConstraint.from_PreparedConstraint(prepared)
            equality, inequality = canonical.fun(x0)
            if not (np.all(np.isfinite(equality))
                    and np.all(np.isfinite(inequality))):
                raise ValueError('prepared constraint returned non-finite values')
            keep_feasible_rows += int(np.count_nonzero(canonical.keep_feasible))
            if isinstance(constraint, LinearConstraint):
                block['linearCount'] += 1
            elif isinstance(constraint, NonlinearConstraint):
                block['nonlinearCount'] += 1
            block['preparedCount'] += 1
        block['canonicalFunFinite'] = True
        block['keepFeasibleRows'] = keep_feasible_rows
        block['passed'] = bool(block['preparedCount'] > 0
                               and block['nonlinearCount'] > 0)

    def _check_weighted_hessian(self, constraints, x0):
        block = self.data['weightedHessian']
        nonlinear = [item for item in constraints
                     if isinstance(item, NonlinearConstraint)]
        if not nonlinear:
            raise ValueError('no NonlinearConstraint rows were prepared')
        for constraint in nonlinear:
            base = np.asarray(constraint.hess(x0, np.asarray([1.0])),
                              dtype=float)
            zero = np.asarray(constraint.hess(x0, np.asarray([0.0])),
                              dtype=float)
            weighted = np.asarray(constraint.hess(x0, np.asarray([-1.75])),
                                  dtype=float)
            if base.shape != (x0.size, x0.size) or not np.all(np.isfinite(base)):
                raise ValueError(
                    'weighted Hessian has wrong shape or non-finite values')
            if not np.allclose(zero, 0., rtol=0., atol=1e-12):
                raise ValueError('zero multiplier did not zero the Hessian')
            if not np.allclose(weighted, -1.75 * base,
                               rtol=1e-12, atol=1e-12):
                raise ValueError('weighted Hessian is not linear in the multiplier')
            block['checkedRows'] += 1
        try:
            nonlinear[0].hess(x0)
        except TypeError:
            block['oneArgumentRejected'] = True
        block['passed'] = bool(block['checkedRows'] == len(nonlinear)
                               and block['oneArgumentRejected'])

    def _check_iteration_callback(self, callback, x0):
        block = self.data['iterationCallback']
        if callback is None:
            raise ValueError('solver passed no iteration callback')
        state = _TrustConstrState(x0)
        try:
            inspect.signature(callback).bind(x0, state)
            block['signatureBindable'] = True
        except TypeError as error:
            raise TypeError(
                'iteration callback cannot bind the SciPy (x, state) contract: %s'
                % error) from error
        block['returnValue'] = callback(x0, state)
        block['twoArgumentCallAccepted'] = True
        block['passed'] = True


def _independent_row_values(model, z, t, h, radius, jacobian, residual,
                           *, phase='phase1_heading', anchor_z=None,
                           h_seed=None):
    """Reconstruct every row directly from the stored z-space arrays."""
    z = np.asarray(z, dtype=float).reshape(-1)
    restoration = phase in ('event_restoration', 'joint_closure')
    joint_phase = phase == 'joint_closure'
    acceptance = model.get('sequentialAcceptance') or {}
    anchor = (None if anchor_z is None
              else np.asarray(anchor_z, dtype=float).reshape(-1))
    joint_deficits = (cm.reduced_coupled_joint_closure_deficits(model, anchor)
                      if joint_phase else None)
    event_caps = ({} if anchor is None else
                  cm.reduced_coupled_event_no_growth_caps_at_state(model, anchor))
    rows = []
    for index, item in enumerate(model.get('contactConstraints') or []):
        effective = float(item['effectiveLimit'])
        vector = (np.asarray(item['c0'], dtype=float)
                  + np.asarray(item['A'], dtype=float) @ z)
        rows.append({
            'id': 'contact:%d' % index,
            'family': 'contact',
            'normalized': 1. - float(vector @ vector) / (effective * effective),
            'normalizedUnits': 'dimensionless_squared_normalized',
            'physical': effective - float(np.linalg.norm(vector)),
            'physicalUnits': 'meters',
            'physicalLimit': effective,
            'normalizedConversionFactor': 2. / effective,
        })
    for index, item in enumerate(model.get('temporalConstraints') or []):
        effective = float(item['effectiveLimit'])
        sample_count = int(item.get('sampleCount') or 1)
        vector = (np.asarray(item['v0'], dtype=float)
                  + np.asarray(item['V'], dtype=float) @ z)
        rows.append({
            'id': 'temporal:%d' % index,
            'family': 'temporal',
            'normalized': 1. - float(vector @ vector) / (
                float(sample_count) * effective * effective),
            'normalizedUnits': 'dimensionless_squared_normalized',
            'physical': effective - float(
                np.sqrt(float(vector @ vector) / sample_count)),
            'physicalUnits': 'meters_per_second_rms',
            'physicalLimit': effective,
            'normalizedConversionFactor': 2. / effective,
        })
    roles = cm._reduced_phase1_scalar_roles(model)
    heading_state = cm._reduced_phase1_heading_state(model)
    if roles.get('left') is not None:
        item = roles['left']
        predicted = float(item['g0']) + float(
            np.asarray(item['G'], dtype=float) @ z)
        limit = float(item['limit'])
        if restoration:
            limit = float(item['g0']) + float(
                np.asarray(item['G'], dtype=float) @ anchor)
            if acceptance:
                limit = float(acceptance['leftHeadingDegrees'])
        rows.append({
            'id': 'heading:left', 'family': 'heading_left',
            'normalized': (limit - predicted) / 15.,
            'normalizedUnits': 'dimensionless_normalized_degrees',
            'physical': limit - predicted, 'physicalUnits': 'degrees',
            'physicalLimit': limit,
            'normalizedConversionFactor': 1. / 15.,
            'anchorMode': ('model_value_at_recovered_point'
                           if restoration else 'hard_limit'),
        })
    if roles.get('right') is not None:
        item = roles['right']
        predicted = float(item['g0']) + float(
            np.asarray(item['G'], dtype=float) @ z)
        if restoration:
            limit = float(item['g0']) + float(
                np.asarray(item['G'], dtype=float) @ anchor)
            if acceptance:
                limit = float(acceptance['rightHeadingDegrees'])
        else:
            limit = float(heading_state['phaseIStrictRightLimitDegrees']) + float(h)
        rows.append({
            'id': 'heading:right:elastic', 'family': 'heading_right_elastic',
            'normalized': (limit - predicted) / 15.,
            'normalizedUnits': 'dimensionless_normalized_degrees',
            'physical': limit - predicted, 'physicalUnits': 'degrees',
            'physicalLimit': limit,
            'normalizedConversionFactor': 1. / 15.,
            'anchorMode': ('model_value_at_recovered_point'
                           if restoration else 'phase1_elastic'),
            'fixedElasticAllowanceDegrees': (float(h_seed)
                                             if restoration else None),
        })
        if joint_phase:
            d_heading = float(joint_deficits['headingDeficitDegrees'])
            strict_limit = float(joint_deficits['strictRightLimitDegrees'])
            closure_slack = d_heading * float(t) - (predicted - strict_limit)
            rows.append({
                'id': 'heading:right:closure',
                'family': 'heading_right_closure',
                'normalized': closure_slack / 15.,
                'normalizedUnits': 'dimensionless_normalized_degrees',
                'physical': None,
                'physicalUnits': 'degrees',
                'physicalLimit': float(
                    joint_deficits['anchorRightHeadingDegrees']),
                'normalizedConversionFactor': 1. / 15.,
                'headingDeficitDegrees': d_heading,
                'strictRightLimitDegrees': strict_limit,
                'rho': float(t),
            })
    if roles.get('height') is not None:
        item = roles['height']
        predicted = float(item['g0']) + float(
            np.asarray(item['G'], dtype=float) @ z)
        limit = float(item['limit'])
        rows.append({
            'id': 'height', 'family': 'height',
            'normalized': (limit - predicted) / 0.002,
            'normalizedUnits': 'dimensionless_normalized_meters',
            'physical': limit - predicted, 'physicalUnits': 'meters',
            'physicalLimit': limit,
            'normalizedConversionFactor': 1. / 0.002,
        })
    for index, item in enumerate(model.get('eventCeilingConstraints') or []):
        if item.get('normKind') != 'finite_vector_norm':
            continue
        identity = item.get('identity') or {}
        effective = float(item['radiusMeters'])
        cap_info = {}
        if restoration:
            cap_info = event_caps.get(
                (identity.get('joint'),
                 int(identity.get('metricSampleIndex')),
                 str(item.get('branch'))), {})
            effective = float(cap_info.get('capMeters', effective))
        vector = (np.asarray(item['vector'], dtype=float)
                  + np.asarray(item['A'], dtype=float) @ z)
        rows.append({
            'id': 'event_ceiling:%s:%s:%s' % (
                identity.get('joint'), identity.get('metricSampleIndex'),
                item.get('branch')),
            'family': 'event_ceiling',
            'normalized': 1. - float(vector @ vector) / (effective * effective),
            'normalizedUnits': 'dimensionless_squared_normalized',
            'physical': effective - float(np.linalg.norm(vector)),
            'physicalUnits': 'meters',
            'physicalLimit': effective,
            'normalizedConversionFactor': 2. / effective,
            'capDomain': ('model_no_growth_at_recovered_point'
                          if restoration else 'original_baseline_cap'),
            'oldCapMeters': (float(cap_info.get('oldCapMeters'))
                             if restoration else None),
        })
    for index, item in enumerate(model.get('epigraphConstraints') or []):
        identity = dict(item.get('identity') or {})
        branches = cm._reduced_phase1_norm_branches(item)
        if branches:
            if joint_phase:
                d_event = float(joint_deficits['eventDeficit'])
                for name, spec in branches:
                    A = np.asarray(spec['A'], dtype=float)
                    rhs = float(spec['physicalRightHandSideMeters'])
                    floor = float(spec['floorMeters'])
                    anchor_vector = (np.asarray(spec['vector'], dtype=float)
                                     + A @ anchor)
                    anchor_value = ((float(np.linalg.norm(anchor_vector))
                                     - rhs) / floor)
                    vector = np.asarray(spec['vector'], dtype=float) + A @ z
                    norm = float(np.linalg.norm(vector))
                    physical = rhs + floor * d_event * float(t) - norm
                    rows.append({
                        'id': 'epigraph:%s:%s:%s' % (
                            identity.get('joint'),
                            identity.get('metricSampleIndex'), name),
                        'family': 'epigraph_branch',
                        'normalized': d_event * float(t) - (norm - rhs) / floor,
                        'normalizedUnits': 'normalized_branch_threshold',
                        'physical': physical,
                        'physicalUnits': 'meters',
                        'physicalLimit': rhs + floor * d_event * float(t),
                        'normalizedConversionFactor': 1. / floor,
                        'rhoClosure': True,
                        'anchorBranchValue': anchor_value,
                    })
                continue
            for name, spec in branches:
                vector = (np.asarray(spec['vector'], dtype=float)
                          + np.asarray(spec['A'], dtype=float) @ z)
                norm = float(np.linalg.norm(vector))
                rhs = float(spec['physicalRightHandSideMeters'])
                floor = float(spec['floorMeters'])
                physical = rhs + floor * float(t) - norm
                rows.append({
                    'id': 'epigraph:%s:%s:%s' % (
                        identity.get('joint'),
                        identity.get('metricSampleIndex'), name),
                    'family': 'epigraph_branch',
                    'normalized': float(t) - (norm - rhs) / floor,
                    'normalizedUnits': 'normalized_branch_threshold',
                    'physical': physical,
                    'physicalUnits': 'meters',
                    'physicalLimit': rhs + floor * float(t),
                    'normalizedConversionFactor': 1. / floor,
                })
        elif not restoration:
            value = (float(item.get('value0') or 0.)
                     + float(np.asarray(item['gradient'], dtype=float) @ z))
            rows.append({
                'id': 'epigraph:%s:%s:linear' % (
                    identity.get('joint'), identity.get('metricSampleIndex')),
                'family': 'epigraph_linear',
                'normalized': float(t) - value,
                'normalizedUnits': 'normalized_branch_threshold',
                'physical': None,
                'physicalUnits': None,
                'physicalLimit': None,
                'normalizedConversionFactor': None,
            })
        else:
            derivative = item.get('candidateDerivative')
            candidate0 = item.get('signedCandidateResidualMeters')
            if derivative is None or candidate0 is None:
                continue
            A = np.asarray(derivative, dtype=float)
            c0 = np.asarray(candidate0, dtype=float).reshape(-1)
            if A.ndim != 2 or A.shape[0] != 3 or A.shape[1] != z.size:
                continue
            body_scale = float(model.get('eventBodyScaleMeters') or 0.)
            fps = float(model.get('eventEvaluationFps') or 30.)
            rate = max(30., fps) / 30.
            anchor_candidate = (np.asarray(item['sequentialAnchorCandidate'])
                                if acceptance else c0 + A @ anchor)
            changes = (float(np.linalg.norm(anchor_candidate))
                       / max(body_scale, 1e-8) * rate ** 3)
            joint = identity.get('joint')
            sample = identity.get('metricSampleIndex')
            if not bool(changes > cm.REDUCED_COUPLED_EVENT_GATE_RATIO):
                threshold = (body_scale * cm.REDUCED_COUPLED_EVENT_GATE_RATIO
                             / rate ** 3)
                norm = float(np.linalg.norm(c0 + A @ z))
                rows.append({
                    'id': 'event_neighbour:%s:%s:gate_closed_norm' % (
                        joint, sample),
                    'family': 'event_neighbour_gate',
                    'normalized': 1. - norm * norm / (threshold * threshold),
                    'normalizedUnits': 'dimensionless_squared_normalized',
                    'physical': threshold - norm,
                    'physicalUnits': 'meters',
                    'physicalLimit': threshold,
                    'normalizedConversionFactor': 2. / threshold,
                    'capDomain': 'detector_gate_closed_actual_norm_guard',
                })
            else:
                reference = np.asarray(item['signedReferenceResidualMeters'],
                                       dtype=float).reshape(-1)
                added0 = np.asarray(item['signedAddedResidualMeters'],
                                    dtype=float).reshape(-1)
                magnitude_floor = float(item['magnitudeBranchFloorMeters'])
                vector_floor = float(item['vectorBranchFloorMeters'])
                magnitude_cap = float(np.linalg.norm(reference)) + magnitude_floor
                magnitude_norm = float(np.linalg.norm(c0 + A @ z))
                vector_norm = float(np.linalg.norm(added0 + A @ z))
                rows.append({
                    'id': 'event_neighbour:%s:%s:magnitude_zero_cap' % (
                        joint, sample),
                    'family': 'event_neighbour_branch',
                    'normalized': 1. - magnitude_norm ** 2 / (
                        magnitude_cap * magnitude_cap),
                    'normalizedUnits': 'dimensionless_squared_normalized',
                    'physical': magnitude_cap - magnitude_norm,
                    'physicalUnits': 'meters',
                    'physicalLimit': magnitude_cap,
                    'normalizedConversionFactor': 2. / magnitude_cap,
                    'capDomain': 'open_gate_zero_violation_cap',
                })
                rows.append({
                    'id': 'event_neighbour:%s:%s:vector_zero_cap' % (
                        joint, sample),
                    'family': 'event_neighbour_branch',
                    'normalized': 1. - vector_norm ** 2 / (
                        vector_floor * vector_floor),
                    'normalizedUnits': 'dimensionless_squared_normalized',
                    'physical': vector_floor - vector_norm,
                    'physicalUnits': 'meters',
                    'physicalLimit': vector_floor,
                    'normalizedConversionFactor': 2. / vector_floor,
                    'capDomain': 'open_gate_zero_violation_cap',
                })
    if jacobian is not None and residual is not None:
        residual = np.asarray(residual, dtype=float).reshape(-1)
        J = np.asarray(jacobian, dtype=float)
        jtr = J.T @ residual
        core = 0.5 * float(residual @ residual)
        cost_anchor = (np.zeros(z.size, dtype=float)
                       if anchor is None else anchor)
        anchor_residual = residual + J @ cost_anchor
        anchor_cost = 0.5 * float(anchor_residual @ anchor_residual)
        if acceptance:
            anchor_cost = float(acceptance['fullCost'])
        candidate_residual = residual + J @ z
        candidate_cost = 0.5 * float(candidate_residual @ candidate_residual)
        if anchor_cost <= 0.:
            rows.append({
                'id': 'full_cost:nonincrease',
                'family': 'cost_finite_quadratic',
                'normalized': 1.,
                'normalizedUnits': 'dimensionless_normalized_cost',
                'physical': None,
                'physicalUnits': 'half_squared_residual',
                'physicalLimit': None,
                'normalizedConversionFactor': None,
                'fullCost': 0.,
                'anchorCost': 0.,
                'linearJtrChange': float(jtr @ (z - cost_anchor)),
                'core': core,
                'semantics': 'degenerate_zero_cost_trivially_satisfied',
            })
        else:
            physical = float(anchor_cost - candidate_cost)
            rows.append({
                'id': 'full_cost:nonincrease', 'family': 'cost_finite_quadratic',
                'normalized': physical / anchor_cost,
                'normalizedUnits': 'dimensionless_normalized_cost',
                'physical': physical,
                'physicalUnits': 'half_squared_residual',
                'physicalLimit': float(anchor_cost),
                'normalizedConversionFactor': 1. / anchor_cost,
                'fullCost': float(candidate_cost),
                'anchorCost': float(anchor_cost),
                'linearJtrChange': float(jtr @ (z - cost_anchor)),
                'core': core,
                'semantics': 'finite_quadratic_half_squared_residual_vs_anchor',
            })
    rows.append({
        'id': 'radius:euclidean', 'family': 'radius',
        'normalized': 1. - float(z @ z) / (radius * radius),
        'normalizedUnits': 'dimensionless_squared_normalized',
        'physical': radius - float(np.linalg.norm(z)),
        'physicalUnits': 'meters_coefficient_norm',
        'physicalLimit': radius,
        'normalizedConversionFactor': 2. / radius,
    })
    if model.get('eventDomainCoverage', {}).get('complete'):
        for row in rows:
            if row['family'] not in ('event_neighbour_gate', 'event_neighbour_branch'):
                continue
            threshold = row['physicalLimit']
            contract = cm.strict_detector_inner_cap(threshold)
            norm = threshold - row['physical']
            cap = contract['innerCapMeters']
            row.update(
                physical=cap - norm,
                normalized=1. - norm * norm / cap ** 2,
                strictDetectorContract=contract,
                exactNormalizedTolerance=contract['normalizedTolerance'],
                exactPhysicalToleranceMeters=contract['physicalToleranceMeters'])
    return rows


def _program_row_values(program, z, t, h):
    tail = float(t) if getattr(program, 'event_restoration', False) else float(h)
    x = np.concatenate([np.asarray(z, dtype=float) / float(program.radius),
                        [tail]])
    by_id = {}
    for row in program.rows:
        normalized = float(row.value(x))
        physical = None
        physical_units = row.physical_units
        physical_source = None
        reported = row.physical(x, program.dimension) or {}
        if (row.row_id.startswith('contact:')
                or row.row_id.startswith('event_ceiling:')
                or row.row_id.startswith('event_neighbour:')):
            physical = reported.get('rowSlackMeters')
            physical_units = 'meters'
            physical_source = 'row.physical.rowSlackMeters'
        elif row.row_id.startswith('temporal:'):
            effective = float(row.extra.get('effectiveLimit'))
            # normalized = 1 - ||v||^2 / (n * eff^2), so RMS = eff*sqrt(1-n).
            rms = effective * math.sqrt(max(0., 1. - normalized))
            physical = effective - rms
            physical_units = 'meters_per_second_rms'
            physical_source = ('derived_from_normalized_rms; row.physical '
                               'reports the raw norm, not the RMS')
        elif row.row_id.startswith('epigraph:') and row.row_id.endswith(':linear'):
            physical = None
            physical_units = None
            physical_source = 'affine linear epigraph exposes normalized value only'
        elif row.row_id.startswith('epigraph:'):
            physical = reported.get('unsquaredSlackMeters')
            physical_units = 'meters'
            physical_source = 'row.physical.unsquaredSlackMeters'
        elif row.row_id == 'full_cost:nonincrease':
            physical = reported.get('modelCostSlack')
            physical_units = 'half_squared_residual'
            physical_source = 'row.physical.modelCostSlack'
        elif row.row_id == 'radius:euclidean':
            physical = reported.get('slackMeters')
            physical_units = 'meters_coefficient_norm'
            physical_source = 'row.physical.slackMeters'
        else:
            physical = reported.get('slack')
            physical_units = row.physical_units
            physical_source = 'row.physical.slack'
        by_id[row.row_id] = {
            'normalized': normalized,
            'physical': (None if physical is None else float(physical)),
            'physicalUnits': physical_units,
            'physicalSource': physical_source,
        }
    return by_id


def _compare_independent_certificate(program, independent, program_rows):
    compared = []
    for item in independent:
        row_id = item['id']
        program_row = program_rows.get(row_id)
        if program_row is None:
            compared.append({
                'id': row_id, 'family': item['family'],
                'agreementPassed': False,
                'reason': 'program row is missing',
            })
            continue
        normalized_diff = abs(
            float(program_row['normalized']) - float(item['normalized']))
        normalized_tolerance = RECONSTRUCTION_RELATIVE_TOLERANCE * max(
            1., abs(float(item['normalized'])))
        physical_diff = None
        physical_tolerance = None
        if item['physical'] is not None and program_row['physical'] is not None:
            physical_diff = abs(
                float(program_row['physical']) - float(item['physical']))
            physical_tolerance = RECONSTRUCTION_RELATIVE_TOLERANCE * max(
                1., abs(float(item['physical'])))
        agreement = bool(normalized_diff <= normalized_tolerance
                         and (physical_diff is None
                              or physical_diff <= physical_tolerance))
        if item['physicalLimit'] is not None:
            acceptance_physical_tolerance = cm.reduced_primal_row_tolerance(
                item['physicalLimit'])
            acceptance_normalized_tolerance = (
                acceptance_physical_tolerance
                * float(item['normalizedConversionFactor']))
        else:
            acceptance_physical_tolerance = None
            acceptance_normalized_tolerance = cm.reduced_primal_row_tolerance(
                1., dimensionless=True)
        if item.get('exactActualAnchor') or item.get('strictDetectorContract'):
            acceptance_physical_tolerance = item['exactPhysicalToleranceMeters']
            acceptance_normalized_tolerance = item['exactNormalizedTolerance']
        normalized_feasible = bool(
            float(item['normalized']) >= -acceptance_normalized_tolerance)
        physical_feasible = bool(
            item['physical'] is None
            or float(item['physical']) >= -acceptance_physical_tolerance)
        compared.append({
            'id': row_id,
            'family': item['family'],
            'normalized': float(item['normalized']),
            'normalizedUnits': item['normalizedUnits'],
            'programNormalized': float(program_row['normalized']),
            'normalizedDiff': normalized_diff,
            'normalizedAgreementTolerance': normalized_tolerance,
            'physical': item['physical'],
            'physicalUnits': item['physicalUnits'],
            'programPhysical': program_row['physical'],
            'programPhysicalSource': program_row['physicalSource'],
            'physicalDiff': physical_diff,
            'physicalAgreementTolerance': physical_tolerance,
            'agreementPassed': agreement,
            'normalizedFeasibilityTolerance': acceptance_normalized_tolerance,
            'physicalFeasibilityTolerance': acceptance_physical_tolerance,
            'normalizedFeasible': normalized_feasible,
            'physicalFeasible': physical_feasible,
            'feasible': bool(normalized_feasible and physical_feasible),
            'physicalToleranceUnits': item['physicalUnits'],
        })
    return compared


def _program_summary(program) -> dict:
    return {
        'dimension': int(program.dimension),
        'columnCount': int(program.column_count),
        'rowCount': len(program.rows),
        'affineRowCount': sum(1 for row in program.rows if row.is_affine),
        'radius': float(program.radius),
        't0': float(program.t0),
        'h0Degrees': float(program.h0),
    }


def _identity_report(inputs: dict) -> dict:
    return {
        'candidate': {
            'path': inputs['candidatePath'],
            'sha256': inputs['candidateSha256'],
            'expectedSha256': inputs['identity']['candidateSha256'],
            'matches': True,
        },
        'solverInput': {
            'path': inputs['solverInputPath'],
            'sha256': inputs['solverInputSha256'],
            'expectedSha256': inputs['identity']['solverInputSha256'],
            'matches': True,
        },
        'code': {
            'path': inputs['codePath'],
            'sha256': inputs['codeSha256'],
            'producerCodeSha256': inputs['producerCodeSha256'],
            'sourceAuthority': inputs['sourceAuthority'],
        },
        'artifacts': {
            'directory': inputs['artifactsDir'],
            'model': {'path': inputs['modelPath'],
                      'sha256': inputs['modelSha256']},
            'operators': {
                'path': inputs['operatorsPath'],
                'fileSha256': inputs['operatorsFileSha256'],
                'basisSha256': inputs['basisSha256'],
                'basisShape': list(inputs['basis'].shape),
            },
            'jacobian': {
                'path': inputs['jacobianPath'],
                'fileSha256': inputs['jacobianFileSha256'],
                'arraySha256': inputs['jacobianSha256'],
                'shape': list(inputs['jacobian'].shape),
            },
            'certificate': {
                'path': inputs['certificatePath'],
                'sha256': inputs['certificateSha256'],
            },
        },
        'baselineResidualRows': int(inputs['baselineResidual'].size),
        'radius': inputs['radius'],
    }


def _run_preflight(inputs: dict) -> dict:
    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    baseline = inputs['baselineResidual']
    seed = inputs.get('seed')
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=baseline, jacobian=jacobian,
        initial_point=None if seed is None else seed['x'])
    x0 = program.start_x()
    probe = SciPyBoundaryProbe()
    probe_counter = {'optimizerCalls': 0}
    try:
        step = cm.solve_reduced_coupled_feasible_phase1(
            residual=baseline,
            jacobian=jacobian,
            model=model,
            radius=radius,
            optimizer_call_counter=probe_counter,
            feasibility_preserving=True,
            minimize_function=probe,
            initial_point=None if seed is None else seed['x'],
        )
    except Exception as error:
        step = {
            'status': 'boundary_probe_exception',
            'error': '%s: %s' % (type(error).__name__, error),
            'traceback': traceback.format_exc(),
        }
    initialization = step.get('initialization') or {}
    initialization_feasible = bool(initialization.get('feasible'))
    probe_status = step.get('status')
    if str(step.get('error') or '').startswith('_BoundaryProbeComplete'):
        # The injected probe raises before scipy.optimize.minimize; that is
        # the intended stop, not a solver error.
        probe_status = 'boundary_probe_complete'
    constraints = probe.constraints or []
    algebra_checks = {
        'programAssembly': {
            'passed': True, **_program_summary(program),
            'startHDegrees': float(x0[program.column_count]),
            'seedUsed': bool(seed is not None),
        },
        'solverInitialization': {
            'passed': initialization_feasible,
            'status': probe_status,
            'seedRetained': bool(step.get('retainedBestPrimal')),
            'error': step.get('error'),
            'feasible': initialization.get('feasible'),
            'excludedRows': initialization.get('excludedRows'),
            'rowCount': initialization.get('rowCount'),
            'programDimension': step.get('programDimension'),
        },
        **probe.data,
    }
    if seed is not None:
        seed_mask, seed_boundary, _ = (
            cm.reduced_coupled_phase1_keep_feasible_mask(program, x0))
        algebra_checks['seedCheck'] = {
            'passed': bool(seed_mask and not seed_boundary),
            'hDegrees': seed['h'],
            'h0Degrees': float(program.h0),
            'coefficientNorm': seed['coefficientNorm'],
            'rowCount': seed['rowCount'],
            'minNormalizedSlack': seed['minNormalizedSlack'],
            'minSlackRow': seed['minSlackRow'],
            'keepFeasibleRows': int(sum(1 for flag in seed_mask.values()
                                        if flag)),
            'excludedRows': list(seed_boundary),
            'receiptSha256': seed['sha256'],
            'producerReceiptSha256': seed['producerReceiptSha256'],
            'note': ('strictly interior start: every row is keep_feasible, '
                     'so SciPy initialises each barrier slack from the true '
                     'row slack instead of the unit slack max(-1.5*c0, 1)'),
        }
    algebra_ready = bool(
        algebra_checks['programAssembly']['passed']
        and algebra_checks['objective']['passed']
        and algebra_checks['constraintPreparation']['passed']
        and algebra_checks['weightedHessian']['passed']
        and algebra_checks['iterationCallback']['passed']
        and initialization_feasible)
    if algebra_ready and probe.callback is not None:
        step_trace = step.get('trace') or []
        algebra_checks['iterationCallback']['traceEntriesRecorded'] = len(step_trace)
        algebra_checks['iterationCallback']['traceSample'] = (
            step_trace[0] if step_trace else None)
    return {
        'program': _program_summary(program),
        'solverProbe': {
            'solverProbeEntries': int(probe_counter.get('optimizerCalls', 0)),
            'realScipyMinimizeCalls': 0,
            'optimizerAttemptsCharged': 0,
            'probeSentinel': step.get('error'),
            'note': ('the solver was entered only through an injected probe '
                     'that raises before scipy.optimize.minimize; the isolated '
                     'probe counter is not a phase attempt'),
        },
        'algebraApiReady': algebra_ready,
        'algebraChecks': algebra_checks,
        'note': ('algebra API readiness only; certificate-only owns the '
                 'independent nonzero 118-row physical agreement'),
    }

def _write_report(output_dir: Path, report: dict) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / 'run-report.json'
    _write_new_json(path, report)
    return path


def _base_report(args, inputs=None) -> dict:
    return {
        'schemaVersion': SCHEMA_VERSION,
        'kind': KIND,
        'createdAtUtc': _now_iso(),
        'mode': args.mode,
        'phase': args.phase,
        'producerReceipt': {
            'path': str(Path(args.producer_receipt).resolve()),
            'sha256': (file_sha256(Path(args.producer_receipt).resolve())
                       if Path(args.producer_receipt).is_file() else None),
        },
        'outputDir': str(Path(args.output_dir).resolve()),
        'seedReceipt': {
            'path': (str(Path(args.seed_receipt).resolve())
                     if getattr(args, 'seed_receipt', None) else None),
            'sha256': (file_sha256(Path(args.seed_receipt).resolve())
                       if getattr(args, 'seed_receipt', None)
                       and Path(args.seed_receipt).is_file() else None),
        },
        'counters': {
            'captures': 0, 'modelBuilds': 0, 'jacobianAcquisitions': 0,
            'optimizerCalls': 0, 'trials': 0, 'full25Validations': 0,
            'reconstructions': 0, 'renders': 0, 'fullFits': 0,
            'sourceEdits': 0,
        },
        'status': 'not_started',
        'failures': [],
    }


def _preflight_status(boundary: dict) -> str:
    if not boundary['algebraApiReady']:
        return 'preflight_blocked_execution_boundary'
    return 'preflight_ready'


def _witness_from_args(args, program, inputs):
    if args.z is not None:
        if args.t is None or args.h is None:
            raise ReplayError('explicit --z requires explicit --t and --h')
        z = np.asarray(json.loads(args.z), dtype=float).reshape(-1)
        if z.size != program.column_count:
            raise ReplayError(
                'explicit --z has %d entries; program needs %d'
                % (z.size, program.column_count))
        return {
            'source': 'explicit-z-t-h',
            'z': z.tolist(),
            't': float(args.t),
            'h': float(args.h),
            'coefficientNorm': float(np.linalg.norm(z)),
            'maximumAbsoluteY': float(
                np.max(np.abs(z / float(program.radius)), initial=0.)),
        }
    return deterministic_stored_witness(
        program, inputs['model'], inputs['baselineResidual'],
        inputs['jacobian'])


def load_seed_point(seed_path, inputs, program) -> dict:
    """Load a receipt-bound strictly feasible start for Phase I or events.

    Phase-I seeds use the existing certificate-only witness (``y, h``).  An
    event-restoration seed is the fixed-anchor ``interiorSeed`` block of an
    event-restoration certificate (``z, t``); caps and source identity must be
    the same stored model, and the live program must re-certify every row as
    strictly interior.  The seed remains a continuation point, not a result.
    """
    path = Path(seed_path).resolve()
    seed = _load_json(path, 'seed receipt')
    event_seed = ((seed.get('eventRestoration') or {}).get('interiorSeed')
                  or {})
    if event_seed:
        if not program.event_restoration:
            raise ReplayError(
                'event-restoration seed receipt requires an event program')
        if seed.get('status') != 'event_restoration_certificate_ready':
            raise ReplayError(
                'event seed receipt status %r is not '
                'event_restoration_certificate_ready' % (seed.get('status'),))
    else:
        if seed.get('mode') != 'certificate-only':
            raise ReplayError('seed receipt must be a certificate-only run-report')
        if seed.get('status') != 'certificate_ready':
            raise ReplayError('seed receipt status %r is not certificate_ready'
                              % (seed.get('status'),))
    bound = (seed.get('producerReceipt') or {}).get('sha256')
    if not bound:
        raise ReplayError('seed receipt has no producerReceipt.sha256 binding')
    if bound != inputs['receiptSha256']:
        raise ReplayError(
            'seed receipt is bound to producer receipt %s, not the loaded %s'
            % (bound, inputs['receiptSha256']))

    if event_seed:
        identity = seed.get('identity') or {}
        artifacts = identity.get('artifacts') or {}
        model_sha = (artifacts.get('model') or {}).get('sha256')
        if model_sha and model_sha != inputs['modelSha256']:
            raise ReplayError(
                'event seed model %s is not the loaded model %s'
                % (model_sha, inputs['modelSha256']))
        jacobian_sha = (artifacts.get('jacobian') or {}).get('arraySha256')
        if jacobian_sha and jacobian_sha != inputs['jacobianSha256']:
            raise ReplayError(
                'event seed Jacobian %s is not the loaded Jacobian %s'
                % (jacobian_sha, inputs['jacobianSha256']))
        code_sha = (identity.get('code') or {}).get('sha256')
        if code_sha and code_sha != inputs['codeSha256']:
            raise ReplayError(
                'event seed source %s is not the loaded source %s'
                % (code_sha, inputs['codeSha256']))
        if event_seed.get('certified') is not True:
            raise ReplayError('event seed receipt is not certified')
        if event_seed.get('strictlyInterior') is not True:
            raise ReplayError('event seed receipt does not certify strict interiority')
        if event_seed.get('capsUnchanged') is not True:
            raise ReplayError('event seed receipt does not preserve the anchored caps')
        z = np.asarray(event_seed.get('z'), dtype=float).reshape(-1)
        if z.size != program.column_count:
            raise ReplayError('event seed z has %d entries; program needs %d'
                              % (z.size, program.column_count))
        if not np.all(np.isfinite(z)):
            raise ReplayError('event seed z has non-finite entries')
        t = float(event_seed.get('t'))
        if not math.isfinite(t) or t < 0.:
            raise ReplayError('event seed minimax t %.17g is invalid' % t)
        h = float(program.restoration_h_seed)
        if int(event_seed.get('rowCount') or 0) != len(program.rows):
            raise ReplayError(
                'event seed covers %s rows; program has %d'
                % (event_seed.get('rowCount'), len(program.rows)))
        norm = float(np.linalg.norm(z))
        if norm > program.radius * (1. + 1e-12):
            raise ReplayError(
                'event seed coefficient norm %.17g exceeds radius %.17g'
                % (norm, program.radius))
        x = np.concatenate([z / program.radius, [t]])
        if float(np.max(np.abs(x[:program.column_count]), initial=0.)) >= 1.:
            raise ReplayError('event seed leaves the component bounds')
        live = program.certificate(x)
        rows = live['rows']
        failing = [row['id'] for row in rows
                   if not (float(row['normalizedSlack'])
                           > float(row['tolerance']))]
        if failing:
            raise ReplayError(
                'event seed is not strictly interior beyond every row '
                'tolerance: %s' % (failing[:8],))
        if not live.get('feasible'):
            raise ReplayError('event seed violates an assembled row')
        model_max = float(cm.reduced_coupled_event_branch_values_at_state(
            program.model, z)['t'])
        anchor_max = float(event_seed.get('modelBranchMaxAtAnchor'))
        if model_max >= anchor_max - 1e-15:
            raise ReplayError(
                'event seed model maximum %.17g does not improve the recovered '
                'anchor maximum %.17g' % (model_max, anchor_max))
        if not (model_max + 1e-15 < t < anchor_max - 1e-15):
            raise ReplayError(
                'event epigraph t %.17g is not strictly between the seed '
                'maximum %.17g and the anchor maximum %.17g'
                % (t, model_max, anchor_max))
        if t > float(program.bounds()[-1][1]) + 1e-12:
            raise ReplayError('event seed t %.17g leaves the original t bound'
                              % t)
        cap_values = {str(key): float(value.get('capMeters'))
                      for key, value in sorted(program.event_caps.items())}
        cap_digest = hashlib.sha256(json.dumps(
            cap_values, sort_keys=True, separators=(',', ':')).encode(
                'utf-8')).hexdigest()
        expected_digest = event_seed.get('capsDigest')
        if expected_digest and cap_digest != expected_digest:
            raise ReplayError(
                'event seed caps digest %s does not match the live anchored '
                'caps %s' % (expected_digest, cap_digest))
        worst = min(rows, key=lambda row: float(row['normalizedSlack']))
        return {
            'path': str(path),
            'sha256': file_sha256(path),
            'phase': 'event_restoration',
            'x': x,
            'z': z,
            'h': h,
            't': t,
            'coefficientNorm': norm,
            'rowCount': len(rows),
            'minNormalizedSlack': float(worst['normalizedSlack']),
            'minSlackRow': worst['id'],
            'producerReceiptSha256': bound,
            'strictlyInterior': True,
            'modelBranchMaxAtAnchor': anchor_max,
            'modelBranchMax': model_max,
            'modelBranchMaxDecrease': float(anchor_max - model_max),
            'tStartAtAnchor': float(event_seed.get('tStartAtAnchor')),
            'capsDigest': cap_digest,
        }

    certificate = seed.get('certificateOnly') or {}
    if certificate.get('allRowsFeasibleAtWitness') is not True:
        raise ReplayError('seed receipt does not certify a feasible witness')
    if certificate.get('allRowsAgreeWithIndependentZSpace') is not True:
        raise ReplayError('seed receipt witness disagrees with independent rows')
    if int(certificate.get('rowCount') or 0) != len(program.rows):
        raise ReplayError(
            'seed receipt covers %s rows; program has %d'
            % (certificate.get('rowCount'), len(program.rows)))
    witness = certificate.get('witness') or {}
    z = np.asarray(witness.get('z'), dtype=float).reshape(-1)
    if z.size != program.column_count:
        raise ReplayError('seed witness z has %d entries; program needs %d'
                          % (z.size, program.column_count))
    if not np.all(np.isfinite(z)):
        raise ReplayError('seed witness z has non-finite entries')
    t = float(witness.get('t'))
    if program.event_restoration:
        h = float(program.restoration_h_seed)
        if t < 0.:
            raise ReplayError('seed minimax t %.17g is negative' % t)
    else:
        h = float(witness.get('h'))
        if not (0. < h < program.h0):
            raise ReplayError(
                'seed h %.17g is not strictly inside the original (0, h0=%.17g)'
                % (h, program.h0))
        if abs(t - program.t0) > 1e-12:
            raise ReplayError('seed t %.17g differs from the model t0 %.17g'
                              % (t, program.t0))
    norm = float(np.linalg.norm(z))
    if norm > program.radius * (1. + 1e-12):
        raise ReplayError('seed coefficient norm %.17g exceeds radius %.17g'
                          % (norm, program.radius))
    x = (np.concatenate([z / program.radius, [t]])
         if program.event_restoration else np.concatenate(
             [z / program.radius, [h]]))
    live = program.certificate(x)
    rows = live['rows']
    interior = [row for row in rows
                if float(row['normalizedSlack']) > float(row['tolerance'])]
    if len(interior) != len(rows) and not program.event_restoration:
        failing = [row['id'] for row in rows
                   if float(row['normalizedSlack']) <= float(row['tolerance'])]
        raise ReplayError(
            'seed is not strictly interior beyond every row tolerance: %s'
            % (failing[:8],))
    if program.event_restoration and not live.get('feasible'):
        raise ReplayError('restoration seed violates an assembled row')
    worst = min(rows, key=lambda row: float(row['normalizedSlack']))
    return {
        'path': str(path),
        'sha256': file_sha256(path),
        'x': x,
        'z': z,
        'h': h,
        't': t,
        'coefficientNorm': norm,
        'rowCount': len(rows),
        'minNormalizedSlack': float(worst['normalizedSlack']),
        'minSlackRow': worst['id'],
        'producerReceiptSha256': bound,
    }


def _certificate_only(args, inputs, report, boundary) -> dict:
    model = inputs['model']
    radius = inputs['radius']
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'])
    witness = _witness_from_args(args, program, inputs)
    z = np.asarray(witness['z'], dtype=float).reshape(-1)
    t = float(witness['t'])
    h = float(witness['h'])
    independent = _independent_row_values(
        model, z, t, h, radius, inputs['jacobian'],
        inputs['baselineResidual'])
    program_rows = _program_row_values(program, z, t, h)
    compared = _compare_independent_certificate(
        program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared
                            if not row.get('feasible')]
    right_row = program_rows.get('heading:right:elastic')
    right_gradient = None
    expected_derivative = None
    derivative_matched = None
    if right_row is not None:
        x = np.concatenate([z / radius, [h]])
        right_gradient = float(
            program.rows[[row.row_id for row in program.rows].index(
                'heading:right:elastic')].gradient(x)[44])
        roles = cm._reduced_phase1_scalar_roles(model)
        expected_derivative = float(
            -radius * float(np.asarray(roles['right']['G'], dtype=float)[44])
            * (1. / 15.))
        derivative_matched = bool(abs(right_gradient - expected_derivative)
                                  <= 1e-12 * max(1., abs(expected_derivative)))
    continuous_gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=radius,
        baseline_cost=0.5 * float(inputs['baselineResidual']
                                  @ inputs['baselineResidual']),
        jacobian=inputs['jacobian'], residual=inputs['baselineResidual'],
        heading_mode='phase1_elastic', h=h, h0=program.h0)
    final_gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=radius,
        baseline_cost=0.5 * float(inputs['baselineResidual']
                                  @ inputs['baselineResidual']),
        jacobian=inputs['jacobian'], residual=inputs['baselineResidual'],
        heading_mode='final')
    ready = bool(len(compared) == 118 and not agreement_failures
                 and not feasibility_failures
                 and derivative_matched
                 and continuous_gate.get('passed'))
    report['certificateOnly'] = {
        'ready': ready,
        'rowCount': len(compared),
        'allRowsAgreeWithIndependentZSpace': bool(not agreement_failures),
        'allRowsFeasibleAtWitness': bool(not feasibility_failures),
        'agreementFailureIds': [row['id'] for row in agreement_failures],
        'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
        'witness': witness,
        'affineColumn44': {
            'programDerivative': right_gradient,
            'expectedDerivative': expected_derivative,
            'matched': derivative_matched,
        },
        'phase1ContinuationGate': continuous_gate,
        'finalStrictGate': final_gate,
        'rows': compared,
        'note': ('all rows reconstructed directly from the stored z-space '
                 'matrices; no capture, model build or optimizer'),
    }
    report['status'] = ('certificate_ready' if ready
                        else 'certificate_blocked_independent_disagreement')
    if not ready:
        report['failures'].append(
            'independent z-space certificate failed; program/physical '
            'disagreement or infeasible witness')
    return report


def _event_restoration_certificate(args, inputs, report, boundary) -> dict:
    """No-optimizer certificate of the event-restoration start and rows.

    The start is the recovered run-03 ``z*`` with ``x=(y,t)``.  ``t`` starts at
    the maximum finite branch ratio at ``z*`` plus an explicit numerical lift
    that is never progress.  The original model origin/source authority and
    every tightened model row are reconstructed independently; the actual
    physical no-growth guard is a separate downstream contract.
    """
    model = inputs['model']
    radius = inputs['radius']
    phase1_program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'])
    step_path, step = _load_saved_step(args)
    z, h_seed = _original_coefficients(step, phase1_program)
    start = cm.reduced_coupled_event_restoration_initial_point(
        model, radius=radius, anchor_z=z, h_seed=h_seed)
    x_start = start['x']
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=inputs['baselineResidual'],
        jacobian=inputs['jacobian'], initial_point=x_start,
        phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    interior_seed = cm.reduced_coupled_event_restoration_interior_seed(
        program, x_start)
    seed_independent = None
    seed_compared = None
    if interior_seed.get('certified'):
        z_seed = np.asarray(interior_seed['z'], dtype=float)
        t_seed = float(interior_seed['t'])
        seed_independent = _independent_row_values(
            model, z_seed, t_seed, h_seed, radius, inputs['jacobian'],
            inputs['baselineResidual'],
            phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
            anchor_z=z, h_seed=h_seed)
        seed_program_rows = _program_row_values(
            program, z_seed, t_seed, h_seed)
        seed_compared = _compare_independent_certificate(
            program, seed_independent, seed_program_rows)
    certificate = program.certificate(x_start)
    mask, boundary_rows, mask_certificate = (
        cm.reduced_coupled_phase1_keep_feasible_mask(program, x_start))

    independent = _independent_row_values(
        model, z, start['tStart'], h_seed, radius, inputs['jacobian'],
        inputs['baselineResidual'], phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        anchor_z=z, h_seed=h_seed)
    program_rows = _program_row_values(program, z, start['tStart'], h_seed)
    compared = _compare_independent_certificate(program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared if not row.get('feasible')]

    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, x_start, step=1e-6)

    probe = SciPyBoundaryProbe()
    probe_counter = {'optimizerCalls': 0}
    try:
        probe_step = cm.solve_reduced_coupled_feasible_phase1(
            residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
            model=model, radius=radius, optimizer_call_counter=probe_counter,
            feasibility_preserving=True, minimize_function=probe,
            initial_point=x_start, phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
            restoration_anchor_z=z, restoration_h_seed=h_seed,
            require_strict_seed=False)
    except Exception as error:  # pragma: no cover - surfaced honestly
        probe_step = {'status': 'boundary_probe_exception',
                      'error': '%s: %s' % (type(error).__name__, error),
                      'traceback': traceback.format_exc()}
    probe_status = probe_step.get('status')
    if str(probe_step.get('error') or '').startswith('_BoundaryProbeComplete'):
        probe_status = 'boundary_probe_complete'

    state = cm.reduced_coupled_event_branch_values_at_state(model, z)
    active = max(state['rows'], key=lambda row: float(row['value']))
    active_identity = active['identity']
    item = next(
        (row for row in model.get('epigraphConstraints') or []
         if (row.get('identity') or {}).get('joint') == active_identity.get('joint')
         and int((row.get('identity') or {}).get('metricSampleIndex'))
         == int(active_identity.get('metricSampleIndex'))), None)
    branch_gradient = None
    if item is not None:
        specs = cm._reduced_phase1_norm_branches(item)
        spec = next((spec for name, spec in specs
                     if name == active['branch']), None)
        if spec is not None:
            vector = (np.asarray(spec['vector'], dtype=float)
                      + np.asarray(spec['A'], dtype=float) @ z)
            norm = float(np.linalg.norm(vector))
            gradient_z = ((vector @ np.asarray(spec['A'], dtype=float))
                          / (max(norm, 1e-12) * float(spec['floorMeters'])))
            branch_gradient = {
                'branch': active['branch'],
                'valueAtAnchor': float(active['value']),
                'gradientNormZ': float(np.linalg.norm(gradient_z)),
                'gradientNormY': float(radius * np.linalg.norm(gradient_z)),
                'objectiveTDerivative': 1.,
                'objectiveYDerivativeNorm': 0.,
                'descentDirection': 'y -= radius * gradient_z / ||gradient_z||',
                'directionalTDerivative': -float(np.linalg.norm(gradient_z))
                                          if np.linalg.norm(gradient_z) > 0. else 0.,
            }

    families = {}
    for row in program.rows:
        families[row.family] = families.get(row.family, 0) + 1
    event_ceiling_identities = {}
    for row in program.rows:
        if row.family != 'event_ceiling':
            continue
        identity = row.identity or {}
        key = (identity.get('joint'), int(identity.get('metricSampleIndex')))
        event_ceiling_identities.setdefault(key, set()).add(
            row.extra.get('branch'))
    both_branch = all(len(branches) == 2
                      for branches in event_ceiling_identities.values())
    seed_agreement_failures = [
        row for row in (seed_compared or []) if not row.get('agreementPassed')]
    seed_feasibility_failures = [
        row for row in (seed_compared or []) if not row.get('feasible')]
    interior_seed_public = {
        'certified': bool(interior_seed.get('certified')),
        'kind': interior_seed.get('kind'),
        'source': interior_seed.get('source'),
        'reason': interior_seed.get('reason'),
        'anchorZ': interior_seed.get('anchorZ'),
        'z': interior_seed.get('z'),
        't': interior_seed.get('t'),
        'hFixedDegrees': interior_seed.get('hFixedDegrees'),
        'alpha': interior_seed.get('alpha'),
        'direction': interior_seed.get('direction'),
        'directionT': interior_seed.get('directionT'),
        'activeRowIds': interior_seed.get('activeRowIds'),
        'activeRowCount': interior_seed.get('activeRowCount'),
        'gradientRank': interior_seed.get('gradientRank'),
        'singularValues': interior_seed.get('singularValues'),
        'linearSystemResidual': interior_seed.get('linearSystemResidual'),
        'linearSystemMarginMin': interior_seed.get('linearSystemMarginMin'),
        'modelBranchMaxAtAnchor': interior_seed.get('modelBranchMaxAtAnchor'),
        'modelBranchMaxAtSeed': interior_seed.get('modelBranchMaxAtSeed'),
        'modelBranchMaxDecrease': interior_seed.get(
            'modelBranchMaxDecrease'),
        'tStartAtAnchor': interior_seed.get('tStartAtAnchor'),
        'tSeed': interior_seed.get('tSeed'),
        'tMarginUsed': interior_seed.get('tMarginUsed'),
        'tDecreaseVsStart': interior_seed.get('tDecreaseVsStart'),
        'tStrictlyBetweenMaxima': interior_seed.get(
            'tStrictlyBetweenMaxima'),
        'strictlyInterior': interior_seed.get('strictlyInterior'),
        'rowCount': interior_seed.get('rowCount'),
        'boundaryRows': interior_seed.get('boundaryRows'),
        'minNormalizedSlack': interior_seed.get('minNormalizedSlack'),
        'minSlackRow': interior_seed.get('minSlackRow'),
        'capsUnchanged': interior_seed.get('capsUnchanged'),
        'capsDigest': interior_seed.get('capsDigest'),
        'capsAnchorSource': interior_seed.get('capsAnchorSource'),
        'componentBoundMinSlack': interior_seed.get('componentBoundMinSlack'),
        'radiusNorm': interior_seed.get('radiusNorm'),
        'radiusSlack': interior_seed.get('radiusSlack'),
        'tBoundSlack': interior_seed.get('tBoundSlack'),
        'alphaLowerBound': interior_seed.get('alphaLowerBound'),
        'alphaUpperBound': interior_seed.get('alphaUpperBound'),
        'curvatureSelection': interior_seed.get('curvatureSelection'),
        'costInteriorInterval': interior_seed.get('costInteriorInterval'),
        'costDirectionalLinearL': interior_seed.get('costDirectionalLinearL'),
        'costDirectionalQuadraticQ': interior_seed.get('costDirectionalQuadraticQ'),
        'costAnchorValueCa': interior_seed.get('costAnchorValueCa'),
        'costRowToleranceTau': interior_seed.get('costRowToleranceTau'),
        'costOffsetTauCa': interior_seed.get('costOffsetTauCa'),
        'costStepSearch': interior_seed.get('costStepSearch'),
        'attempts': interior_seed.get('attempts'),
        'independentRowCheck': {
            'rowCount': len(seed_compared or []),
            'allRowsAgreeWithIndependentZSpace': bool(
                seed_compared is not None
                and not seed_agreement_failures),
            'allRowsFeasibleAtSeed': bool(
                seed_compared is not None
                and not seed_feasibility_failures),
            'agreementFailureIds': [row['id']
                                    for row in seed_agreement_failures],
            'feasibilityFailureIds': [row['id']
                                      for row in seed_feasibility_failures],
            'rows': seed_compared or [],
        },
    }

    ready = bool(
        len(compared) == len(independent)
        and not agreement_failures and not feasibility_failures
        and derivative.get('passed')
        and bool((probe.data.get('objective') or {}).get('passed'))
        and bool((probe.data.get('constraintPreparation') or {}).get('passed'))
        and bool((probe.data.get('weightedHessian') or {}).get('passed'))
        and bool((probe.data.get('iterationCallback') or {}).get('passed'))
        and bool(certificate.get('feasible'))
        and both_branch
        and branch_gradient is not None
        and branch_gradient['gradientNormZ'] > 0.
        and bool(interior_seed.get('certified'))
        and bool(interior_seed_public['independentRowCheck'][
            'allRowsAgreeWithIndependentZSpace'])
        and bool(interior_seed_public['independentRowCheck'][
            'allRowsFeasibleAtSeed']))
    report['eventRestoration'] = {
        'ready': ready,
        'mode': 'no_solve_event_restoration_certificate',
        'phase': program.phase,
        'variables': 'x=(y[%d], t)' % program.column_count,
        'objective': 'minimize t (model finite branch maximum)',
        'coordinateTransform': 'y = z/radius; z = radius*y',
        'modelOrigin': 'original_v1567_q0_B_J_model',
        'startSource': {
            'stepPath': str(step_path),
            'stepSha256': file_sha256(step_path),
            'z': z.tolist(),
            'zNorm': float(np.linalg.norm(z)),
            'tModelMaxAtAnchor': start['tModelMax'],
            'tLift': start['tLift'],
            'tStart': start['tStart'],
            'hSeedDegrees': h_seed,
            'tLiftIsProgress': False,
        },
        'program': _program_summary(program),
        'rowFamilies': families,
        'eventCeilingIdentityCount': len(event_ceiling_identities),
        'everyEventHasBothBranchCeilings': both_branch,
        'initialization': {
            'feasible': bool(certificate.get('feasible')),
            'rowCount': certificate.get('rowCount'),
            'excludedRows': certificate.get('excludedRows'),
            'strictlyInterior': bool(not boundary_rows),
            'boundaryRows': list(boundary_rows),
            'keepFeasibleRowCount': int(sum(1 for flag in mask.values() if flag)),
            'maskRule': ('new tightened boundaries use the existing feasible '
                         'mask; strict interiority is not claimed or required'),
            'minNormalizedSlack': min(
                (float(row['normalizedSlack'])
                 for row in certificate.get('rows') or []), default=None),
            't': float(x_start[program.t_index]),
            'tModelMaxAtAnchor': start['tModelMax'],
        },
        'activeBranch': branch_gradient,
        'interiorSeed': interior_seed_public,
        'independentRowCheck': {
            'rowCount': len(compared),
            'agreementFailureIds': [row['id'] for row in agreement_failures],
            'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
            'allRowsAgreeWithIndependentZSpace': bool(not agreement_failures),
            'allRowsFeasibleAtStart': bool(not feasibility_failures),
            'rows': compared,
        },
        'derivativeCheck': derivative,
        'solverProbe': {
            'status': probe_status,
            'solverProbeEntries': int(probe_counter.get('optimizerCalls', 0)),
            'realScipyMinimizeCalls': 0,
            'optimizerAttemptsCharged': 0,
            'error': probe_step.get('error'),
            'data': probe.data,
        },
        'actualGuard': {
            'installedInModel': False,
            'domain': 'actual production event measurement at trial',
            'baseline': 'run-03 recovered candidate actual per-event values',
            'rule': ('candidate actual violation <= baseline actual violation '
                     '+ REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * '
                     'max(1, baseline) per original identity'),
            'evaluatedHere': False,
            'reason': ('this no-capture certificate distinguishes the model '
                       'no-growth caps from the downstream actual guard; the '
                       'actual values require production measurement'),
            'note': ('installing an actual cap from a different domain into '
                     'the stored model would make the recovered start '
                     'infeasible where the two domains disagree'),
        },
        'note': ('no capture, model build, Jacobian acquisition or optimizer; '
                 'all rows reconstructed from stored z-space arrays'),
    }
    report['status'] = ('event_restoration_certificate_ready' if ready
                        else 'event_restoration_certificate_blocked')
    if not ready:
        report['failures'].append(
            'event-restoration start certificate failed; see eventRestoration')
    if not interior_seed.get('certified'):
        report['failures'].append(
            'no fixed-anchor strict interior improving event seed was '
            'certified: %s' % (interior_seed.get('reason'),))
    return report


def benchmark_retained_residual_refresh(inputs, accepted_directory, output):
    """One real cached capture; compare every residual row and basis column.

    This is a performance decision, not a closure execution or model admission.
    The retained actual candidate remains untouched.
    """
    import cProfile
    import pstats
    import tracemalloc

    accepted_directory, output = Path(accepted_directory), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    selected = _load_json(accepted_directory / 'selected-candidate.json', 'accepted point')
    guards = _load_json(accepted_directory / 'actual-candidate-guards.json', 'actual guards')
    validation = _load_json(accepted_directory / 'immutable25-report.json', 'actual validation')
    candidate = selected['candidatePayload']
    if (not guards['passed'] or not validation['immutableCandidateUnchanged']
            or pose_digest(candidate) != validation['outputPoseDigest']):
        raise ReplayError('benchmark accepted point binding failed')
    context = _capture_context(inputs, DEFAULT_CAPTURE_TIMEOUT_SECONDS)
    residual = context['sink']['residual']
    origin = np.asarray(candidate['fixedRig']['coordinates']).reshape(-1)
    expansion = np.asarray(selected['totalOriginalZ'])
    basis = inputs['basis']
    np.testing.assert_allclose(origin, context['q0'] + basis @ expansion,
                               rtol=0., atol=1e-14)
    if not np.linalg.norm(expansion) > 0 or basis.shape[1] != 102:
        raise ReplayError('benchmark requires retained nonzero full basis')
    results, seconds = {}, {}
    for label, call in [('scalar', lambda q: residual(q)), ('batch', residual)]:
        started = time.perf_counter()
        results[label] = cm.residual_directional_jacobian(
            call, origin, basis, step=cm.REDUCED_COUPLED_FEASIBILITY_MODEL_STEP,
            deadline=float('inf'))
        seconds[label] = time.perf_counter() - started
        np.savez(output / (label + '-operators.npz'), origin=origin, basis=basis,
                 residual=results[label][0], jacobian=results[label][1])
    r, J = results['scalar']
    rb, Jb = results['batch']
    np.testing.assert_array_equal(r, rb)
    np.testing.assert_allclose(J, Jb, rtol=1e-7, atol=1e-9)
    np.testing.assert_allclose(.5 * (r @ r), guards['fullCost'], rtol=1e-10)
    step = cm.REDUCED_COUPLED_FEASIBILITY_MODEL_STEP
    probes = np.stack([origin + step * basis[:, i] for i in range(8)])
    scalar_rows = np.stack([residual(q) for q in probes])
    batch_rows = residual.directional_batch(probes)
    np.testing.assert_array_equal(scalar_rows, batch_rows)
    np.savez(output / 'probe-residuals.npz', probes=probes,
             scalar=scalar_rows, batch=batch_rows)
    tracemalloc.start()
    residual.directional_batch(probes)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    profiler = cProfile.Profile()
    profiler.runcall(residual, origin)
    profiler.dump_stats(str(output / 'scalar-residual.prof'))
    with (output / 'scalar-profile.txt').open('w', encoding='utf-8') as stream:
        pstats.Stats(profiler, stream=stream).sort_stats('cumulative').print_stats(35)
    receipt = {
        'kind': 'retained_full_residual_refresh_comparison',
        'source': _identity_report(inputs), 'poseDigest': pose_digest(candidate),
        'acceptedDirectory': str(accepted_directory), 'columns': basis.shape[1],
        'rows': r.size, 'seconds': seconds, 'speedup': seconds['scalar'] / seconds['batch'],
        'maximumJacobianError': float(np.max(np.abs(J - Jb))),
        'probeRowsArrayEqual': True, 'originRowsArrayEqual': True,
        'actualFullCost': .5 * float(r @ r),
        'eightProbePythonAllocationPeakBytes': peak,
        'memoryScope': 'tracemalloc Python/NumPy allocations; not process RSS',
        'captures': 1, 'optimizerCalls': 0, 'full25Calls': 0,
        'fullResidualVectorized': False,
        'retainedScalarFamilies': ['point_rows', 'production_contract_state',
                                   'source projection/support/posture', 'material guards'],
    }
    _write_new_json(output / 'benchmark.json', receipt)
    return receipt


def _capture_context(inputs: dict, timeout_seconds: float, *, retain_validation=False,
                     numerical_deadline=None, origin_coordinates=None):
    sink = {'retainValidation': True} if retain_validation else {}
    if numerical_deadline is None:
        numerical_deadline = time.perf_counter() + float(timeout_seconds)
    sink['numericalDeadline'] = cm.reduced_probe_deadline(
        numerical_deadline, numerical_deadline)
    timeout_seconds = min(float(timeout_seconds), numerical_deadline - time.perf_counter())
    error = None
    try:
        with cm.capture_reduced_coupled_probe(sink):
            cm.validate_retained_rejected_candidate(
                {'candidatePayload': inputs['candidate']['candidatePayload'],
                 'report': (_load_original_generation_capture(inputs)['report']
                            if retain_validation else {})},
                inputs['solverInput'], timeout_seconds=timeout_seconds)
    except cm.ReducedCoupledProbeCaptured:
        error = None
    except Exception as failure:
        error = '%s: %s' % (type(failure).__name__, failure)
    if error is not None or 'rig' not in sink or (retain_validation and 'validateCandidate' not in sink):
        raise RuntimeError('cached capture did not populate the probe sink'
                           + ('' if error is None else ': ' + error))
    if sink.get('activeNumericalDeadline') != numerical_deadline:
        raise ReplayError('residual owner did not accept the absolute numerical deadline')
    rig = sink['rig']
    names = list(rig.names)
    count = int(sink['frameCount'])
    width = int(sink['coordinateWidth'])
    q0 = np.asarray(sink['baselineCoordinates'], dtype=float).reshape(-1).copy()
    execution = cm.ReducedExecutionContext(
        q0 if origin_coordinates is None else origin_coordinates,
        sink['eventContext'], source_identity=inputs['solverInputSha256'],
        configuration={'coordinateWidth': width, 'frameCount': count,
                       'basisSha256': inputs['basisSha256'], 'radius': inputs['radius'],
                       'modelSha256': inputs['modelSha256'],
                       'jacobianSha256': inputs['jacobianSha256']},
        deadline=numerical_deadline, mode='live')
    base_residual = np.asarray(sink['residual'](q0), dtype=float).reshape(-1)
    baseline_cost = 0.5 * float(base_residual @ base_residual)
    return {
        'sink': sink, 'rig': rig, 'names': names, 'count': count,
        'width': width, 'q0': q0, 'baseResidual': base_residual,
        'baselineCost': baseline_cost, 'executionContext': execution,
    }


def _context_remaining_seconds(context):
    deadline = context['sink'].get('activeNumericalDeadline')
    if deadline is None or deadline <= time.perf_counter():
        raise ReplayError('actual validation requires the active execution deadline')
    return deadline - time.perf_counter()


def _independent_phase1_rows(program, model, base_residual, jacobian,
                             radius, z, h):
    return cm._reduced_phase1_independent_row_values(
        model, z=z, t=float(program.t0), radius=radius,
        residual=base_residual, jacobian=jacobian, h=float(h))

def _decode_step_coefficients(step, program):
    """Decode one solver step with an explicit phase-aware scalar layout.

    Phase I stores ``(y, h)``; event restoration stores ``(y, t)`` with the
    fixed heading allowance carried separately.  Both are 103-dimensional, so
    the phase (never the dimension) decides whether the last scalar is h or t.
    """
    scaled = np.asarray(
        step.get('scaledCoefficients')
        or ([0.0] * program.column_count
            + [float(program.h0 if not program.event_restoration
                     else program.restoration_t_seed_model or 0.)]),
        dtype=float).reshape(-1)
    if scaled.size != program.dimension:
        raise ReplayError(
            'solver scaledCoefficients have %d entries; program needs %d'
            % (scaled.size, program.dimension))
    y = scaled[:program.column_count]
    z = np.asarray(
        step.get('coefficients') if step.get('coefficients') is not None
        else program.radius * y, dtype=float).reshape(-1)
    if z.size != program.column_count:
        raise ReplayError(
            'solver coefficients have %d entries; program needs %d'
            % (z.size, program.column_count))
    if not np.allclose(z, program.radius * y, rtol=1e-9, atol=1e-15):
        raise ReplayError(
            'solver coefficients disagree with radius * scaledCoefficients')
    if program.event_restoration:
        t = float(scaled[program.t_index])
        h = float(step.get('headingElasticDegrees')
                  if step.get('headingElasticDegrees') is not None
                  else program.restoration_h_seed)
    else:
        t = float(program.t0)
        h = float(scaled[program.column_count])
    return {'z': z, 'y': y, 'h': h, 't': t,
            'phase': program.phase,
            'scalar': ('t' if program.event_restoration else 'h')}


def _original_coefficients(step, program):
    """Return the ORIGINAL z coefficient vector and h for a Phase-I step."""
    if program.event_restoration:
        raise ReplayError(
            'event-restoration steps carry t, not h; use '
            '_decode_step_coefficients')
    decoded = _decode_step_coefficients(step, program)
    return decoded['z'], decoded['h']


EVALUATE_SAVED = 'evaluate-saved'


def _canonical_sha256(value):
    """Stable sha256 of an arbitrary JSON-compatible value (None stays None)."""
    if value is None:
        return None
    import hashlib

    def convert(item):
        if isinstance(item, dict):
            return {str(key): convert(sub) for key, sub in item.items()}
        if isinstance(item, (list, tuple)):
            return [convert(sub) for sub in item]
        if isinstance(item, np.ndarray):
            return convert(item.tolist())
        if isinstance(item, np.generic):
            return convert(item.item())
        return item

    text = json.dumps(convert(value), sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _load_saved_step(args):
    path = _resolve_dir(args.saved_step)
    step = _load_json(path, 'saved step')
    if not isinstance(step, dict):
        raise ReplayError('saved step must be a JSON object')
    if step.get('kind') != 'v1582_scaled_feasible_phase_step':
        raise ReplayError(
            'saved step kind %r is not a scaled Phase-I step'
            % (step.get('kind'),))
    return path, step


def _verify_saved_agreement(inputs, program, z, h, *, t=None,
                            anchor_z=None, h_seed=None) -> dict:
    """All 118 program/independent/original rows at the saved original z."""
    t_value = float(program.t0 if t is None else t)
    independent = _independent_row_values(
        inputs['model'], z, t_value, h, program.radius,
        inputs['jacobian'], inputs['baselineResidual'],
        phase=program.phase, anchor_z=anchor_z, h_seed=h_seed)
    if program.exact_events is not None:
        # Independent equations consume raw production vectors, not row.value
        # or the provider's branch selector. Caps/units remain independently
        # reconstructed from the immutable model and original run03 anchor.
        samples = program.exact_events.samples(z)['samples']
        anchor_capture = program.exact_events.samples(anchor_z)
        caps_by_id = {
            'event_ceiling:%s:%s:%s' % (
                r['identity']['joint'], r['identity']['metricSampleIndex'], r['branch']): r
            for r in inputs['model']['eventCeilingConstraints']}
        for item in independent:
            if item['family'] not in ('event_ceiling', 'epigraph_branch',
                                      'event_neighbour_gate', 'event_neighbour_branch'):
                continue
            if (item['family'].startswith('event_neighbour')
                    and not inputs['model'].get('sequentialAcceptance')):
                continue
            _, joint, index, branch = item['id'].split(':')
            sample = samples[(joint, int(index))]
            vector = np.asarray(sample[
                'signedCandidateResidualMeters' if branch in (
                    'magnitude', 'magnitude_zero_cap', 'gate_closed_norm')
                else 'signedAddedResidualMeters'])
            norm = float(np.linalg.norm(vector))
            limit = item['physicalLimit']
            if item.get('strictDetectorContract'):
                limit = item['strictDetectorContract']['innerCapMeters']
            if item['family'] == 'event_ceiling':
                original = caps_by_id[item['id']]
                before = anchor_capture['samples'][(joint, int(index))]
                violation = cm.reduced_event_branch_violation(
                    before, body_scale=anchor_capture['raw']['bodyScaleMeters'],
                    evaluation_fps=anchor_capture['raw']['evaluationFps'])
                floor = before[('magnitude' if branch == 'magnitude' else 'vector')
                               + 'BranchFloorMeters']
                rhs = before['referenceResidualMeters'] + floor if branch == 'magnitude' else floor
                actual_cap = rhs + floor * violation['value']
                old_cap = original['radiusMeters']
                allowance = cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * max(1., violation['value'])
                limit = min(old_cap, actual_cap)
                acceptance_cap = actual_cap + floor * allowance
                if inputs['model'].get('sequentialAcceptance'):
                    incumbent = program.exact_events.samples(np.zeros_like(z))
                    inc_sample = incumbent['samples'][(joint, int(index))]
                    inc_violation = cm.reduced_event_branch_violation(
                        inc_sample, body_scale=incumbent['raw']['bodyScaleMeters'],
                        evaluation_fps=incumbent['raw']['evaluationFps'])['value']
                    inc_cap = rhs + floor * inc_violation
                    inc_allowance = cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * max(1., inc_violation)
                    limit = min(limit, inc_cap)
                    acceptance_cap = min(acceptance_cap, inc_cap + floor * inc_allowance)
                item.update(
                    physicalLimit=limit, normalizedConversionFactor=2. / limit,
                    capDomain='actual_no_growth_at_run03',
                    exactActualAnchor=True,
                    exactPhysicalToleranceMeters=acceptance_cap - limit,
                    exactNormalizedTolerance=(acceptance_cap / limit) ** 2 - 1.)
            item['physical'] = limit - norm
            item['normalized'] = (
                1. - float(vector @ vector) / limit ** 2
                if item['family'] != 'epigraph_branch'
                else item['physical'] * item['normalizedConversionFactor'])
    program_rows = _program_row_values(program, z, t_value, h)
    compared = _compare_independent_certificate(program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared
                            if not row.get('feasible')]
    return {
        'rowCount': len(compared),
        'allRowsAgreeWithIndependentZSpace': not agreement_failures,
        'allRowsFeasibleAtSavedPoint': not feasibility_failures,
        'agreementFailureIds': [row['id'] for row in agreement_failures],
        'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
        'rows': compared,
    }


def _load_original_generation_capture(inputs) -> dict:
    """Trace the parent candidate's provenance to its original fit report.

    The new physical candidate must be judged against the source-conditioned
    generation context, never against itself. The parent proposal names the
    retained v1557 capture; its hash is verified before use.
    """
    provenance = (inputs['candidate'].get('provenance') or {})
    path_value = provenance.get('originalSourceCandidate')
    expected = provenance.get('originalSourceCandidateSha256')
    if not path_value or not expected:
        raise ReplayError(
            'parent candidate has no provenance-bound original source capture')
    solver_expected = provenance.get('solverInputSha256')
    if solver_expected and solver_expected != inputs['solverInputSha256']:
        raise ReplayError(
            'parent provenance solver input %s differs from receipt %s'
            % (solver_expected, inputs['solverInputSha256']))
    path = _resolve(path_value)
    if not path.is_file():
        raise ReplayError('original source capture does not exist: %s' % path)
    actual = file_sha256(path)
    if actual != _require_sha256(expected, 'original source capture'):
        raise ReplayError(
            'original source capture is stale: expected %s, found %s'
            % (expected, actual))
    document = _load_json(path, 'original source capture')
    if not isinstance(document.get('report'), dict):
        raise ReplayError(
            'original source capture has no generation fit report')
    return {'path': str(path), 'sha256': actual, 'report': document['report']}


def _load_bound_baseline_validation(inputs):
    """Find the existing 25-check report bound to the exact parent pose.

    The acceptance authority stays the retained parent validation; the report
    is accepted only when its ``outputPoseDigest`` equals the parent payload's
    pose digest. No candidate is ever compared with itself.
    """
    from exercise_motion_pkg.sequence_stabilization import pose_digest

    digest = pose_digest(inputs['candidate']['candidatePayload'])
    binding = (inputs['candidate'].get('provenance') or {}).get('baselineValidation')
    if binding is None:
        return None  # Legacy producers must measure, not discover authority by directory scan.
    path = _resolve(binding['path'])
    if file_sha256(path) != binding['sha256']:
        raise ReplayError('baseline validation receipt hash differs')
    document = _load_json(path, 'bound baseline validation')
    checks = document.get('checks')
    if (not isinstance(checks, dict) or len(checks) != 25
            or document.get('outputPoseDigest') != digest):
        raise ReplayError('baseline validation does not bind the exact parent pose')
    return {'path': str(path), 'sha256': binding['sha256'],
            'checks': dict(checks), 'report': document}


def _serialize_saved_candidate(inputs, context, q_new) -> tuple[dict, dict]:
    """Apply q=q0+Bz through the captured production rig and owner helpers.

    This is the same serialization boundary used by the retained completion
    path: rig.decode, transport_corrected_bone_sides, resolved_foot_side_axes,
    shoe_orientation_tracks and refresh_motion_bounds. The captured rig, frame
    clock, material frames and source references are never rebuilt.
    """
    rig = context['rig']
    names = list(rig.names)
    count = int(context['count'])
    width = int(context['width'])
    base = inputs['candidate']['candidatePayload']
    if not isinstance(base, dict) or not isinstance(base.get('fixedRig'), dict):
        raise ReplayError('parent candidate has no fixedRig payload')
    frames = base.get('frames')
    if not isinstance(frames, list) or len(frames) != count:
        raise ReplayError(
            'parent candidate frame count %s differs from captured rig %d'
            % (None if not isinstance(frames, list) else len(frames), count))
    for index, frame in enumerate(frames):
        joints = frame.get('joints') if isinstance(frame, dict) else None
        if not isinstance(joints, dict) or set(joints) != set(names):
            raise ReplayError(
                'parent frame %d joints do not match the captured rig names'
                % index)
    candidate, derived_artifact = cm.serialize_coordinates_to_candidate(base, q_new, rig)
    points = np.asarray([[frame['joints'][name] for name in names]
                         for frame in candidate['frames']], dtype=float)
    tracks = candidate['fixedRig']['contactFootTracks']
    base_material = (base['fixedRig'].get('materialFrames') or {})
    material = (candidate['fixedRig'].get('materialFrames') or {})
    evidence = {
        'derivedArtifact': derived_artifact,
        'rig': {
            'frameCount': count,
            'coordinateWidth': width,
            'jointNames': names,
            'offsetsSha256': sha256_array(rig.offsets),
            'parents': list(rig.parents),
            'activeSlots': list(rig.active),
        },
        'clock': {
            'fps': candidate.get('fps'),
            'frameCount': candidate.get('frameCount'),
            'loop': candidate.get('loop'),
            'fpsPreserved': candidate.get('fps') == base.get('fps'),
            'frameCountPreserved':
                candidate.get('frameCount') == base.get('frameCount'),
            'loopPreserved': candidate.get('loop') == base.get('loop'),
        },
        'material': {
            'referenceCoordinatesSha256': sha256_array(
                material.get('referenceCoordinates'))
                if material.get('referenceCoordinates') is not None else None,
            'referenceBoneSidesSha256':
                _canonical_sha256(material.get('referenceBoneSides')),
            'nativeFootGeometrySha256':
                _canonical_sha256(candidate.get('nativeFootGeometry')),
            'referenceCoordinatesPreserved': (
                _canonical_sha256(material.get('referenceCoordinates'))
                == _canonical_sha256(base_material.get('referenceCoordinates'))),
            'referenceBoneSidesPreserved': (
                _canonical_sha256(material.get('referenceBoneSides'))
                == _canonical_sha256(base_material.get('referenceBoneSides'))),
        },
        'sampled': {
            'pointsSha256': sha256_array(points),
            'candidateCoordinatesSha256': sha256_array(q_new),
            'frameJointNamesMatchRig': all(
                set(frame['joints']) == set(names)
                for frame in candidate['frames']),
            'shoeOrientationSource': 'shared_production_owner',
            'shoeOrientationFrameCount': sum(
                1 for frame in candidate['frames']
                if isinstance(frame.get('shoeOrientation'), dict)
                and {'left', 'right'}.issubset(frame['shoeOrientation'])),
            'shoeOrientationPreserved': all(
                    frame.get('shoeOrientation')
                    == base['frames'][index].get('shoeOrientation')
                    for index, frame in enumerate(candidate['frames'])),
            'sideAxes': {
                side: {'shape': list(np.asarray(tracks[side]['sideAxes']).shape),
                       'sha256': sha256_array(tracks[side]['sideAxes'])}
                for side in ('left', 'right')},
        },
    }
    return candidate, evidence


def _check_counts(report) -> dict:
    checks = dict((report or {}).get('checks') or {})
    return {
        'total': len(checks),
        'passed': sum(1 for value in checks.values() if value is True),
        'failed': sum(1 for value in checks.values() if value is False),
        'unavailable': sum(1 for value in checks.values() if value is None),
        'failedChecks': sorted(name for name, value in checks.items()
                               if value is False),
        'unavailableChecks': sorted(name for name, value in checks.items()
                                    if value is None),
        'checks': checks,
    }


def _actual_event_comparison(sink, q_baseline, q_candidate):
    """Actual fixed-identity event comparison against the recovered anchor.

    Uses the captured production owner's own integer-clock signed vectors and
    unchanged detector floors.  This is the actual domain; it is never
    installed as a stored-affine model row.
    """
    baseline_events = list(sink['intraEvents'](q_baseline) or [])
    positions = [
        {'joint': str(event['joint']),
         'metricSampleIndex': int(event['metricSampleIndex'])}
        for event in baseline_events
        if event.get('metricSampleIndex') is not None]
    if not positions:
        return {'applicable': False, 'baselineMaximum': 0.,
                'candidateMaximum': 0., 'rows': [],
                'noGrowthPassed': True, 'newIdentityKeys': [],
                'strictMaximumDecrease': False}
    baseline_fixed = sink['eventSignedVectors'](q_baseline, positions)
    candidate_fixed = sink['eventSignedVectors'](q_candidate, positions)
    body_scale = baseline_fixed.get('bodyScaleMeters')
    fps = baseline_fixed.get('evaluationFps')
    rows = cm.reduced_event_no_growth_violations(
        baseline_fixed.get('fixedSamples'),
        candidate_fixed.get('fixedSamples'),
        body_scale=body_scale, evaluation_fps=fps)

    def _maximum(samples):
        values = []
        for sample in samples or []:
            violation = cm.reduced_event_branch_violation(
                sample, body_scale=body_scale, evaluation_fps=fps)
            if violation is not None and violation['value'] > 0.:
                values.append(float(violation['value']))
        return max([0.] + values)

    baseline_max = _maximum(baseline_fixed.get('fixedSamples'))
    candidate_max = _maximum(candidate_fixed.get('fixedSamples'))
    baseline_keys = {
        (str(event['joint']), int(event['metricSampleIndex']))
        for event in baseline_events
        if event.get('metricSampleIndex') is not None}
    candidate_events = list(sink['intraEvents'](q_candidate) or [])
    candidate_keys = {
        (str(event['joint']), int(event['metricSampleIndex']))
        for event in candidate_events
        if event.get('metricSampleIndex') is not None}
    new_keys = sorted(candidate_keys - baseline_keys)
    tolerance = float(cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE) * max(
        1., baseline_max)
    return {
        'applicable': True,
        'baselineMaximum': baseline_max,
        'candidateMaximum': candidate_max,
        'maximumDelta': candidate_max - baseline_max,
        'strictMaximumDecreaseTolerance': tolerance,
        'strictMaximumDecrease': bool(candidate_max < baseline_max - tolerance),
        'rows': rows,
        'rowFailures': [row.get('identity') for row in rows
                        if not row.get('nonIncrease', True)
                        or row.get('missingCandidate')],
        'noGrowthPassed': bool(cm.reduced_event_no_growth_passed(rows)),
        'baselineIdentityKeys': sorted(baseline_keys),
        'candidateIdentityKeys': sorted(candidate_keys),
        'newIdentityKeys': new_keys,
        'noNewIdentities': bool(not new_keys),
        'integerClock': 'metricSampleIndex',
    }


def _joint_experiment_screen(anchor_heading, candidate_heading,
                             anchor_event, candidate_event, *, target=.9):
    """Experimental arithmetic only; never changes an original physical gate.

    Eight binary64 epsilons times the operand scale cover subtraction,
    multiplication and comparison roundoff, not model/measurement error.
    """
    def compare(anchor, candidate, closed_limit):
        before = max(float(anchor) - closed_limit, 0.)
        after = max(float(candidate) - closed_limit, 0.)
        bound = target * before
        error = 8. * np.finfo(float).eps * max(
            abs(float(anchor)), abs(float(candidate)), abs(closed_limit),
            abs(bound), np.finfo(float).tiny)
        return {'anchorDeficit': before, 'candidateDeficit': after,
                'targetDeficit': bound, 'rawExcess': after - bound,
                'arithmeticRoundoffBound': error,
                'strictPassed': bool(after <= bound),
                'passed': bool(after <= bound + error)}
    heading = compare(anchor_heading, candidate_heading, 15.)
    event = compare(anchor_event, candidate_event, 0.)
    return {'heading': heading, 'event': event, 'target': target,
            'passed': heading['passed'] and event['passed'],
            'boundaryWithRoundoff': bool(
                (heading['passed'] and not heading['strictPassed'])
                or (event['passed'] and not event['strictPassed']))}


def _evaluate_saved(args, inputs, report, boundary, *, context=None,
                    exact_events=None, baseline_report=None) -> dict:
    """Physically evaluate the EXISTING saved solver point; zero optimizer."""
    step_path, step = _load_saved_step(args)
    if step.get('exactEventConstraints') and exact_events is None:
        exact_events, fixture = _load_saved_exact_events(step_path, inputs)
        selected = _load_json(step_path.parent / 'selected-exact-vectors.json',
                              'selected exact vectors')
        if (not np.array_equal(selected['coefficients'], step['coefficients'])
                or not np.array_equal(fixture['anchorZ'], step['restorationAnchorZ'])
                or not np.array_equal(selected['anchorZ'], fixture['anchorZ'])):
            raise ReplayError('saved exact point/anchor binding mismatch')
        for key, z_value in (('candidate', step['coefficients']),
                             ('anchor', fixture['anchorZ'])):
            if _canonical_sha256(exact_events.samples(z_value)['raw']) != _canonical_sha256(selected[key]):
                raise ReplayError('saved exact vectors differ at ' + key)
        report['exactReplay'] = {
            'fixtureSha256': file_sha256(step_path.parent / 'exact-replay-fixture.json'),
            'selectedVectorsSha256': file_sha256(step_path.parent / 'selected-exact-vectors.json'),
            'sourceScriptSha256': file_sha256(Path(__file__)),
            'candidateAndAnchorVectorsExact': True,
        }
        captured = _load_json(step_path.parent / 'exact-context.json', 'exact context')
        for path_value, expected_hash in captured['savedEvidence'].items():
            evidence_path = Path(path_value)
            if file_sha256(evidence_path) != expected_hash:
                raise ReplayError('saved exact evidence hash mismatch')
            evidence = _load_json(evidence_path, 'saved exact evidence')
            if 'immutable25' not in evidence:
                continue
            source_step_path = Path(evidence['savedStep']['path'])
            source_step = _load_json(source_step_path, 'physical evidence step')
            provenance = evidence['evaluatedCandidate']['provenance']
            if (file_sha256(source_step_path) != evidence['savedStep']['sha256']
                    or not np.array_equal(source_step['restorationAnchorZ'],
                                          fixture['anchorZ'])
                    or provenance['sourceInputSha256'] != inputs['solverInputSha256']
                    or provenance['modelSha256'] != inputs['modelSha256']
                    or evidence['coordinateApplication']['basisSha256'] != inputs['basisSha256']
                    or evidence['coordinateApplication']['q0Sha256'] != captured['q0Sha256']):
                raise ReplayError('saved baseline validation binding mismatch')
            baseline_report = evidence
            break
    if step.get('vectorErrorEvidenceSha256') != (
            report.get('vectorErrorReserve') or {}).get('evidenceSha256'):
        raise ReplayError('saved point vector reserve evidence differs or is missing')
    requested_phase = getattr(args, 'phase', None)
    requested_phase = {
        PHASE1_CONTINUATION: 'phase1_heading', FINAL_ACCEPTANCE: 'phase1_heading',
        PHASE_EVENT_RESTORATION: cm.REDUCED_COUPLED_EVENT_RESTORATION,
        PHASE_JOINT_CLOSURE: cm.REDUCED_COUPLED_JOINT_CLOSURE,
    }.get(requested_phase, requested_phase)
    saved_phase = step.get('phase')
    if requested_phase is not None and saved_phase is not None and requested_phase != saved_phase:
        raise ReplayError('requested phase differs from saved point phase')
    if saved_phase is None:
        if requested_phase is None:
            raise ReplayError('saved point without phase requires explicit --phase')
        step = dict(step, phase=requested_phase)
    joint = step.get('phase') == cm.REDUCED_COUPLED_JOINT_CLOSURE
    restoration = bool(
        joint
        or step.get('phase') == cm.REDUCED_COUPLED_EVENT_RESTORATION
        or 'event_minimax' in str(step.get('objective') or ''))
    scaled = np.asarray(step.get('scaledCoefficients'), dtype=float).reshape(-1)
    if restoration:
        anchor_z = np.asarray(
            step.get('restorationAnchorZ')
            if step.get('restorationAnchorZ') is not None
            else step.get('coefficients'), dtype=float).reshape(-1)
        h_seed = float(
            step.get('restorationHSeedDegrees')
            if step.get('restorationHSeedDegrees') is not None
            else step.get('headingElasticDegrees'))
        program = cm.ReducedCoupledScaledFeasibilityProgram(
            inputs['model'], radius=inputs['radius'],
            residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
            initial_point=scaled,
            phase=(cm.REDUCED_COUPLED_JOINT_CLOSURE if joint
                   else cm.REDUCED_COUPLED_EVENT_RESTORATION),
            restoration_anchor_z=anchor_z, restoration_h_seed=h_seed,
            exact_events=exact_events)
        decoded = _decode_step_coefficients(step, program)
        z, h, t_value = decoded['z'], decoded['h'], decoded['t']
        t_anchor = None
    else:
        program = cm.ReducedCoupledScaledFeasibilityProgram(
            inputs['model'], radius=inputs['radius'],
            residual=inputs['baselineResidual'], jacobian=inputs['jacobian'])
        decoded = _decode_step_coefficients(step, program)
        z, h, t_value = decoded['z'], decoded['h'], decoded['t']
        anchor_z = None
        h_seed = None
        t_anchor = None
    if int(step.get('columnCount', -1)) != program.column_count:
        raise ReplayError(
            'saved step columnCount %s differs from program %d'
            % (step.get('columnCount'), program.column_count))
    if int(step.get('programDimension', -1)) != program.dimension:
        raise ReplayError(
            'saved step dimension %s differs from program %d'
            % (step.get('programDimension'), program.dimension))
    if abs(float(step.get('radius')) - program.radius) > 1e-15:
        raise ReplayError('saved step radius differs from the producer radius')
    if abs(float(step.get('t0')) - float(program.t0)) > 1e-12:
        raise ReplayError('saved step t0 differs from the model t0')
    if not np.all(np.isfinite(z)):
        raise ReplayError('saved coefficients contain non-finite entries')
    if not (0. < h < program.h0):
        raise ReplayError(
            'saved h %.17g is not inside the original (0, h0=%.17g)'
            % (h, program.h0))
    report['savedStep'] = {
        'path': str(step_path),
        'sha256': file_sha256(step_path),
        'kind': step.get('kind'),
        'phase': program.phase,
        'producerStatus': step.get('status'),
        'producerOptimizerCalls': step.get('optimizerCalls'),
        'producerSolverIterations': step.get('solverIterations'),
        't0': float(step.get('t0')),
        'hDegrees': h,
        'h0Degrees': float(program.h0),
        't': t_value,
        'anchorZNorm': (None if anchor_z is None
                        else float(np.linalg.norm(anchor_z))),
        'columnCount': program.column_count,
        'programDimension': program.dimension,
        'radius': program.radius,
        'coefficientNorm': float(np.linalg.norm(z)),
        'scaledCoefficientNorm': float(np.linalg.norm(scaled[:-1])),
        'zEqualsRadiusScaledCoefficients': True,
        'zSha256': sha256_array(z),
    }
    agreement = _verify_saved_agreement(
        inputs, program, z, h, t=t_value, anchor_z=anchor_z, h_seed=h_seed)
    report['modelPointAgreement'] = {
        key: value for key, value in agreement.items() if key != 'rows'}
    report['modelPointAgreement']['rows'] = agreement['rows']
    expected_row_count = len(program.rows)
    if (agreement['rowCount'] != expected_row_count
            or not agreement['allRowsAgreeWithIndependentZSpace']
            or not agreement['allRowsFeasibleAtSavedPoint']):
        report['status'] = 'evaluated_saved_blocked_agreement'
        report['failures'].append(
            'saved point does not pass all %d program/independent/original rows'
            % expected_row_count)
        return report
    model_cost_anchor = (anchor_z if restoration
                         else np.zeros(program.column_count, dtype=float))
    model_anchor_residual = (np.asarray(inputs['baselineResidual'], dtype=float)
                             + np.asarray(inputs['jacobian'], dtype=float)
                             @ model_cost_anchor)
    model_anchor_cost = 0.5 * float(
        model_anchor_residual @ model_anchor_residual)
    final_gate = cm.reduced_feasibility_model_constraint_check(
        z, inputs['model'], radius=program.radius,
        baseline_cost=model_anchor_cost,
        jacobian=inputs['jacobian'], residual=inputs['baselineResidual'],
        anchor_z=(anchor_z if restoration else None), heading_mode='final')
    report['modelPointAgreement']['finalStrictModelGate'] = {
        'passed': bool(final_gate.get('passed')),
        'failedRows': [row for row in final_gate.get('rows') or []
                       if not row.get('passed')],
        'radiusNorm': final_gate.get('radiusNorm'),
        'radiusLimit': final_gate.get('radiusLimit'),
    }

    try:
        if context is None:
            context = _capture_context(inputs, DEFAULT_CAPTURE_TIMEOUT_SECONDS)
    except Exception as error:
        report['status'] = 'evaluated_saved_capture_failed'
        report['failures'].append('%s: %s' % (type(error).__name__, error))
        report['capture'] = {'captured': False, 'error': str(error)}
        return report
    report['counters']['captures'] = 1
    report['capture'] = {'captured': True, 'error': None}

    base_payload = inputs['candidate']['candidatePayload']
    base_coordinates = np.asarray(
        base_payload['fixedRig']['coordinates'], dtype=float).reshape(-1)
    q0 = np.asarray(context['q0'], dtype=float).reshape(-1)
    q0_difference = float(np.max(np.abs(q0 - base_coordinates), initial=0.))
    residual_difference = float(np.max(
        np.abs(np.asarray(context['baseResidual'], dtype=float)
               - inputs['baselineResidual']), initial=0.))
    basis = np.asarray(inputs['basis'], dtype=float)
    expected_basis_shape = (q0.size, program.column_count)
    if basis.shape != expected_basis_shape:
        raise ReplayError(
            'basis shape %s does not match q0/columns %s'
            % (basis.shape, expected_basis_shape))
    delta = basis @ z
    q_new = q0 + delta
    if not np.all(np.isfinite(q_new)):
        raise ReplayError('q0+Bz produced non-finite coordinates')
    report['coordinateApplication'] = {
        'formula': 'q = q0 + B z',
        'radius': program.radius,
        'coordinateTransform': (
            'y = z / radius; t is the separate 103rd entry'
            if restoration else
            'y = z / radius; h is the separate 103rd entry'),
        'q0Sha256': sha256_array(q0),
        'q0MaxAbsDifferenceFromParentCoordinatesMeters': q0_difference,
        'baselineResidualMaxAbsDifference': residual_difference,
        'basisSha256': inputs['basisSha256'],
        'basisShape': list(basis.shape),
        'zL2Norm': float(np.linalg.norm(z)),
        'deltaL2NormMeters': float(np.linalg.norm(delta)),
        'deltaMaxAbsMeters': float(np.max(np.abs(delta), initial=0.)),
        'qNewSha256': sha256_array(q_new),
        'qNewFinite': True,
    }
    if q0_difference > 1e-12 or residual_difference > 0.:
        report['status'] = 'evaluated_saved_blocked_context_mismatch'
        report['failures'].append(
            'captured q0/residual does not match the parent producer context')
        return report

    sink = context['sink']
    if exact_events is not None:
        live_events = cm.ExactEventVectors(
            inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
            q0=q0, basis=basis)
        comparisons = {}
        for label, coefficients in (('candidate', z), ('anchor', anchor_z)):
            live = live_events.samples(coefficients)['raw']
            frozen = exact_events.samples(coefficients)['raw']
            comparisons[label] = {
                'liveSha256': _canonical_sha256(live),
                'frozenSha256': _canonical_sha256(frozen)}
        vectors_match = all(row['liveSha256'] == row['frozenSha256']
                            for row in comparisons.values())
        _write_new_json(Path(args.output_dir) / 'evaluation-context.json', {
            'producer': _identity_report(inputs), 'q0': q0.tolist(),
            'eventContext': sink['eventContext'], 'anchorZ': anchor_z.tolist(),
            'candidateZ': z.tolist(), 'liveFrozenVectorsExact': vectors_match,
            'comparisons': comparisons})
        if not vectors_match:
            raise ReplayError('live/frozen exact event mismatch')
    if restoration:
        q_baseline = q0 + basis @ anchor_z
        if not np.all(np.isfinite(q_baseline)):
            raise ReplayError('q0+B*anchor produced non-finite coordinates')
        baseline_source_pose = 'run03_recovered_anchor'
    else:
        q_baseline = q0
        baseline_source_pose = 'original_parent_q0'
    baseline_ready = sink['readinessMetrics'](q_baseline)
    baseline_actual_cost = baseline_ready['admission'].get('fullCost')
    candidate_ready = sink['readinessMetrics'](
        q_new, baseline_coordinates=q_baseline,
        baseline_residual_cost=baseline_actual_cost)
    baseline_admission = baseline_ready['admission']
    candidate_admission = candidate_ready['admission']
    candidate_payload, serialization = _serialize_saved_candidate(
        inputs, context, q_new)
    provenance = {
        'parentCandidate': str(inputs['candidatePath']),
        'parentCandidateSha256': inputs['candidateSha256'],
        'producerReceipt': inputs['receiptPath'],
        'producerReceiptSha256': inputs['receiptSha256'],
        'sourceInput': str(inputs['solverInputPath']),
        'sourceInputSha256': inputs['solverInputSha256'],
        'code': str(inputs['codePath']),
        'codeSha256': inputs['codeSha256'],
        'sourceAuthority': inputs['sourceAuthority'],
        'model': str(inputs['modelPath']),
        'modelSha256': inputs['modelSha256'],
        'operators': str(inputs['operatorsPath']),
        'basisSha256': inputs['basisSha256'],
        'jacobian': str(inputs['jacobianPath']),
        'jacobianSha256': inputs['jacobianSha256'],
        'savedStep': str(step_path),
        'savedStepSha256': file_sha256(step_path),
        't0': float(step.get('t0')),
        'hDegrees': h,
        'h0Degrees': float(program.h0),
        'radius': program.radius,
        'zSha256': sha256_array(z),
        'zL2Norm': float(np.linalg.norm(z)),
        'q0Sha256': sha256_array(q0),
        'deltaL2NormMeters': float(np.linalg.norm(delta)),
        'qNewSha256': sha256_array(q_new),
        'coordinateBasis': 'q = q0 + B z; z = radius * scaledCoefficients[:102]',
        'rig': serialization['rig'],
        'clock': serialization['clock'],
        'material': serialization['material'],
        'sampled': serialization['sampled'],
        'originalSourceCapture': None,
    }
    original_capture = _load_original_generation_capture(inputs)
    provenance['originalSourceCapture'] = {
        'path': original_capture['path'],
        'sha256': original_capture['sha256'],
    }
    wrapper = {
        'schemaVersion': 1,
        'kind': 'scaled_feasible_phase_saved_result_candidate',
        'provenance': provenance,
        'candidatePayload': candidate_payload,
    }
    candidate_path = Path(args.output_dir) / 'evaluated-candidate.json'
    _write_new_json(candidate_path, wrapper)
    report['evaluatedCandidate'] = {
        'path': str(candidate_path.resolve()),
        'sha256': file_sha256(candidate_path),
        'kind': wrapper['kind'],
        'provenance': provenance,
    }

    if restoration and baseline_report is not None:
        baseline_checks = dict(baseline_report['immutable25']['baseline']['checks'])
        baseline_source = 'bound_saved_run03_validation'
        report['baselineValidation'] = {
            'source': baseline_source, 'pose': 'q0+B*anchor_z',
            'sha256': _canonical_sha256(baseline_report)}
    elif restoration:
        baseline_payload, _ = _serialize_saved_candidate(
            inputs, context, q_baseline)
        _, baseline_report = cm.validate_retained_rejected_candidate(
            {'candidatePayload': baseline_payload,
             'report': original_capture['report']},
            inputs['solverInput'], timeout_seconds=_context_remaining_seconds(context))
        report['counters']['full25Validations'] += 1
        baseline_checks = dict(baseline_report.get('checks') or {})
        baseline_source = 'live_recovered_anchor'
        report['baselineValidation'] = {
            'path': None, 'sha256': None, 'source': baseline_source,
            'reportKind': baseline_report.get('kind'),
            'pose': 'q0+B*anchor_z',
        }
    else:
        baseline = _load_bound_baseline_validation(inputs)
        if baseline is not None:
            baseline_checks = baseline['checks']
            baseline_source = 'bound_retained_validation'
            report['baselineValidation'] = {
                'path': baseline['path'],
                'sha256': baseline['sha256'],
                'source': baseline_source,
                'reportKind': baseline['report'].get('kind'),
            }
        else:
            _, baseline_report = cm.validate_retained_rejected_candidate(
                {'candidatePayload': copy.deepcopy(base_payload),
                 'report': original_capture['report']},
                inputs['solverInput'], timeout_seconds=_context_remaining_seconds(context))
            report['counters']['full25Validations'] += 1
            baseline_checks = dict(baseline_report.get('checks') or {})
            baseline_source = 'live_validation'
            report['baselineValidation'] = {
                'path': None, 'sha256': None, 'source': baseline_source,
                'reportKind': baseline_report.get('kind'),
            }
    validated, final_report = cm.validate_retained_rejected_candidate(
        {'candidatePayload': candidate_payload,
         'report': original_capture['report']},
        inputs['solverInput'], timeout_seconds=_context_remaining_seconds(context))
    report['counters']['full25Validations'] += 1
    if exact_events is not None:
        _write_new_json(Path(args.output_dir) / 'immutable25-report.json',
                        final_report)
    candidate_checks = dict(final_report.get('checks') or {})
    baseline_counts = _check_counts({'checks': baseline_checks})
    candidate_counts = _check_counts({'checks': candidate_checks})
    if baseline_counts['total'] != 25 or candidate_counts['total'] != 25:
        report['status'] = 'evaluated_saved_blocked_incomplete_validation'
        report['failures'].append(
            'immutable validation did not return the complete 25-check vector')
        return report
    base_height = float(baseline_ready['heightMetricMillimeters'])
    new_height = float(candidate_ready['heightMetricMillimeters'])
    base_heading = dict(baseline_ready['headingP95Degrees'] or {})
    new_heading = dict(candidate_ready['headingP95Degrees'] or {})
    eps = 1e-9
    improved_height = bool(new_height < base_height - 1e-12)
    improved_right = bool(new_heading.get('right') is not None
                          and base_heading.get('right') is not None
                          and new_heading['right'] < base_heading['right'] - eps)
    improved_left = bool(new_heading.get('left') is not None
                         and base_heading.get('left') is not None
                         and new_heading['left'] < base_heading['left'] - eps)
    height_not_worse = bool(new_height <= base_height + eps)
    right_not_worse = bool(new_heading.get('right') is not None
                           and base_heading.get('right') is not None
                           and new_heading['right'] <= base_heading['right'] + eps)
    left_not_worse = bool(new_heading.get('left') is not None
                          and base_heading.get('left') is not None
                          and new_heading['left'] <= base_heading['left'] + eps)
    height_limit_mm = 1000. * float(
        candidate_admission.get('relativeHeightLimitMeters') or 0.002)
    heading_limit = 15.0
    height_closed = bool(new_height <= height_limit_mm + eps)
    right_closed = bool(new_heading.get('right') is not None
                        and new_heading['right'] <= heading_limit + eps)
    coupled_progress = bool(
        (improved_height and improved_right)
        or (height_closed and right_not_worse)
        or (right_closed and height_not_worse))
    lost_passes = sorted(
        name for name, value in baseline_checks.items()
        if value is True and candidate_checks.get(name) is not True)
    new_failures = sorted(
        set(candidate_counts['failedChecks'])
        - set(baseline_counts['failedChecks']))
    actual_events = None
    if restoration:
        actual_events = _actual_event_comparison(sink, q_baseline, q_new)
        fixed_rows = actual_events['rows']
        fixed_row_failures = actual_events['rowFailures']
        playback_regressions = []
        no_fixed_growth = bool(actual_events['noGrowthPassed']
                               and actual_events['noNewIdentities'])
        baseline_full_cost = baseline_admission.get('fullCost')
        candidate_full_cost = candidate_admission.get('fullCost')
        cost_not_increase = bool(
            baseline_full_cost is not None and candidate_full_cost is not None
            and candidate_full_cost <= baseline_full_cost + eps)
        event_progress = bool(actual_events['strictMaximumDecrease'])
        headings_not_worse = bool(right_not_worse and left_not_worse)
        useful = bool(event_progress and no_fixed_growth
                      and headings_not_worse and cost_not_increase)
        core_admission = all(bool(candidate_admission.get(key)) for key in (
            'materialPassed', 'worldShakePassed', 'relativeShakePassed',
            'introducedSpikesPassed', 'bodyRotationPassed', 'worldJerkPassed',
            'relativeHeightPassed')) and bool(no_fixed_growth
                                              and cost_not_increase)
    else:
        fixed_rows = (candidate_admission.get('fixedEventNonIncrease') or {}).get(
            'rows') or []
        fixed_row_failures = [
            row.get('identity') for row in fixed_rows
            if not row.get('nonIncrease', True) or row.get('missingCandidate')]
        playback_regressions = (
            (candidate_admission.get('playbackIntraClip') or {}).get(
                'regressions') or [])
        no_fixed_growth = bool(
            candidate_admission.get('fixedEventNonIncreasePassed')
            and candidate_admission.get('playbackIntraClipPassed')
            and not fixed_row_failures
            and not playback_regressions)
        core_admission = all(bool(candidate_admission.get(key)) for key in (
            'materialPassed', 'worldShakePassed', 'relativeShakePassed',
            'introducedSpikesPassed', 'bodyRotationPassed', 'worldJerkPassed',
            'playbackIntraClipPassed', 'fixedEventNonIncreasePassed',
            'fullCostNonIncrease', 'relativeHeightPassed'))
        useful = bool(coupled_progress and left_not_worse
                      and right_not_worse and height_not_worse)
    all25 = bool(candidate_counts['passed'] == 25
                 and candidate_counts['unavailable'] == 0)
    retain = bool(useful and not lost_passes and no_fixed_growth
                  and core_admission
                  and candidate_counts['unavailable'] == 0)
    if joint:
        experiment_screen = _joint_experiment_screen(
            base_heading['right'], new_heading['right'],
            actual_events['baselineMaximum'], actual_events['candidateMaximum'])
        report['jointPhysicalExperimentScreen'] = experiment_screen
        retain = bool(retain and experiment_screen['passed'])
    if all25:
        status = 'evaluated_saved_all25_pass'
    elif retain and restoration:
        status = 'evaluated_saved_event_restoration_retained'
    elif retain:
        status = 'evaluated_saved_phase1_retained'
    elif lost_passes or new_failures or not no_fixed_growth:
        status = 'evaluated_saved_rejected_regression'
    else:
        status = 'evaluated_saved_rejected_no_useful_progress'
    source_checks = {
        name: candidate_checks.get(name) for name in (
            'sourceArticulation', 'sourceKneeEnvelope', 'sourceFootPatchClock',
            'sourceFootContactArticulation', 'sourceSupportAuthority',
            'sourceSupportTrajectory')}
    temporal_checks = {
        name: candidate_checks.get(name) for name in (
            'jerk', 'rootContinuity', 'motionDiscontinuity', 'settling',
            'jointShake', 'relativeJointShake', 'trajectoryFit',
            'rootTravel')}
    report['physicalEvaluation'] = {
        'baseline': {
            'heightMetricMillimeters': base_height,
            'headingP95Degrees': base_heading,
            'admission': baseline_admission,
        },
        'candidate': {
            'heightMetricMillimeters': new_height,
            'headingP95Degrees': new_heading,
            'admission': candidate_admission,
        },
        'deltas': {
            'heightDeltaMillimeters': new_height - base_height,
            'rightHeadingDeltaDegrees':
                (None if new_heading.get('right') is None
                 or base_heading.get('right') is None
                 else new_heading['right'] - base_heading['right']),
            'leftHeadingDeltaDegrees':
                (None if new_heading.get('left') is None
                 or base_heading.get('left') is None
                 else new_heading['left'] - base_heading['left']),
            'improvedHeight': improved_height,
            'improvedRightHeading': improved_right,
            'improvedLeftHeading': improved_left,
            'heightNotWorse': height_not_worse,
            'rightNotWorse': right_not_worse,
            'leftNotWorse': left_not_worse,
            'heightClosed': height_closed,
            'rightClosed': right_closed,
            'coupledProgress': coupled_progress,
            'usefulPhysicalProgress': useful,
            'eventProgress': (None if actual_events is None
                              else actual_events['strictMaximumDecrease']),
            'actualEventMaximumBaseline': (None if actual_events is None
                                           else actual_events['baselineMaximum']),
            'actualEventMaximumCandidate': (None if actual_events is None
                                            else actual_events['candidateMaximum']),
            'actualEventBaselinePose': baseline_source_pose,
        },
        'actualEventComparison': actual_events,
        'fixedEventNonIncrease': candidate_admission.get(
            'fixedEventNonIncrease'),
        'playbackIntraClip': candidate_admission.get('playbackIntraClip'),
        'rawContactMaterial': candidate_admission.get('material'),
        'fullCost': {
            'provenance': {
                'baselinePose': baseline_source_pose,
                'baselineIsRecoveredAnchor': bool(restoration),
                'note': ('actual physical full residual cost on the captured '
                         'production rig; the event-restoration baseline is '
                         'the recovered run03 anchor, not parent q0'),
            },
            'actual': {
                'candidate': candidate_admission.get('fullCost'),
                'baseline': candidate_admission.get('baselineFullCost'),
                'nonIncrease': candidate_admission.get('fullCostNonIncrease'),
            },
            'linear': {
                'change': final_gate.get('fullCostLinearChange'),
                'nonIncrease': final_gate.get('fullCostLinearPassed'),
            },
            'modelQuadratic': {
                'candidate': final_gate.get('fullCostModel'),
                'anchor': final_gate.get('fullCostAnchor'),
                'slack': final_gate.get('fullCostModelSlack'),
                'nonIncrease': final_gate.get('fullCostQuadraticPassed'),
                'semantics': final_gate.get('fullCostSemantics'),
            },
            'candidate': candidate_admission.get('fullCost'),
            'baseline': candidate_admission.get('baselineFullCost'),
            'nonIncrease': candidate_admission.get('fullCostNonIncrease'),
        },
        'strictHeadingGatePassed': candidate_admission.get('headingPassed'),
        'strictHeadingGateNote': (
            'the unchanged final strict 15 degree gate is reported, not '
            'relaxed for Phase-I retention'),
    }
    report['immutable25'] = {
        'baseline': {
            'source': baseline_source,
            'counts': {key: baseline_counts[key] for key in
                       ('total', 'passed', 'failed', 'unavailable')},
            'failedChecks': baseline_counts['failedChecks'],
            'checks': baseline_checks,
        },
        'candidate': {
            'counts': {key: candidate_counts[key] for key in
                       ('total', 'passed', 'failed', 'unavailable')},
            'failedChecks': candidate_counts['failedChecks'],
            'unavailableChecks': candidate_counts['unavailableChecks'],
            'checks': candidate_checks,
            'sourceChecks': source_checks,
            'temporalChecks': temporal_checks,
            'maximumHeightOnlyContactErrorMeters':
                final_report.get('maximumHeightOnlyContactErrorMeters'),
            'maximumPlaybackHeightOnlyContactErrorMeters':
                final_report.get('maximumPlaybackHeightOnlyContactErrorMeters'),
            'cameraHeading': (final_report.get(
                'sourceFootContactArticulation') or {}).get('cameraHeading'),
        },
        'lostBaselinePasses': lost_passes,
        'newFailureChecks': new_failures,
        'sameFailureChecks': sorted(
            set(candidate_counts['failedChecks'])
            & set(baseline_counts['failedChecks'])),
    }
    report['decision'] = {
        'baselineImmutableVector': '%d/%d' % (
            baseline_counts['passed'], baseline_counts['total']),
        'candidateImmutableVector': '%d/%d' % (
            candidate_counts['passed'], candidate_counts['total']),
        'all25Pass': all25,
        'phase1Retained': bool(retain and not all25),
        'lostBaselinePasses': lost_passes,
        'newFailureChecks': new_failures,
        'noFixedEventGrowthOrNewIdentities': no_fixed_growth,
        'fixedEventRowFailures': fixed_row_failures,
        'playbackRegressions': playback_regressions,
        'corePhysicalAdmissionPassed': core_admission,
        'strictHeadingGatePassed': bool(
            candidate_admission.get('headingPassed')),
        'usable': False,
        'promoted': False,
        'baselineRemainsAcceptanceAuthority': True,
        'reason': (
            'exact physical evaluation of the saved model point through the '
            'captured production rig; the immutable 25-owner and final strict '
            'gate are unchanged'),
    }
    report['status'] = status
    if not all25:
        report['rendering'] = {
            'status': 'not_run_not_all25',
            'note': ('front/side/top full-phase/seam render and visual '
                     'inspection are authorized only after all25 pass'),
        }
    else:
        report['rendering'] = {'status': 'required_next_all25_passed'}
    return report


def _joint_closure_row_map(program, model):
    """Explain the joint row layout against the original 118-row layout.

    The joint-closure program replaces the 22 event-restoration epigraph ``t``
    branch rows with 22 rho rows covering ALL mandatory finite event branches
    (both initially positive and non-positive at the anchor) plus one
    right-heading closure row, and keeps every other original guard unchanged.
    A non-positive branch therefore still has a rho bound and its original
    no-growth ceiling; it cannot silently become positive when rho -> 0.
    """
    from collections import Counter
    deficits = program.closure_deficits
    family_counts = Counter(row.family for row in program.rows)
    branch_entries = list(deficits['branches'])
    kept = ['epigraph:%s:%s:%s' % (
        entry['identity'].get('joint'),
        entry['identity'].get('metricSampleIndex'), entry['branch'])
        for entry in branch_entries]
    positive = [entry for entry in branch_entries
                if float(entry['anchorValue']) > 0.]
    nonpositive = [entry for entry in branch_entries
                   if float(entry['anchorValue']) <= 0.]
    added = [row.row_id for row in program.rows
             if row.row_id == 'heading:right:closure']
    heading_non_growth = [row.row_id for row in program.rows
                          if row.row_id in ('heading:left',
                                            'heading:right:elastic')]
    event_ceiling_ids = {row.row_id for row in program.rows
                         if row.family == 'event_ceiling'}
    original_event_ceilings = {
        'event_ceiling:%s:%s:%s' % (
            (item.get('identity') or {}).get('joint'),
            (item.get('identity') or {}).get('metricSampleIndex'),
            item.get('branch'))
        for item in model.get('eventCeilingConstraints') or []
        if item.get('normKind') == 'finite_vector_norm'}
    gate_closed_guard_families = Counter(
        row.family for row in program.rows
        if row.family in ('event_neighbour_gate', 'event_neighbour_branch'))
    non_epigraph_families = {
        family: count for family, count in family_counts.items()
        if family != 'epigraph_branch'}
    missing_ceilings = sorted(original_event_ceilings - event_ceiling_ids)
    program_epigraph = {row.row_id for row in program.rows
                        if row.row_id.startswith('epigraph:')}
    original_count = len(program.rows) + 0 - len(added)
    return {
        'originalEventRestorationRowCount': int(original_count),
        'jointClosureRowCount': int(len(program.rows)),
        'formula': ('original + addedHeadingClosureRow = joint row count; '
                    'all original epigraph branch rows replaced 1:1 by rho '
                    'rows over every mandatory finite event branch'),
        'allFiniteEventBranchesCovered': {
            'count': len(kept), 'ids': kept,
            'initiallyPositive': len(positive),
            'initiallyNonPositive': len(nonpositive),
            'nonPositiveStillBoundedByRho': [entry['branch'] for entry in
                                             nonpositive],
        },
        'removedEpigraphBranchRows': {'count': 0, 'rows': []},
        'addedRows': {'count': len(added), 'ids': added},
        'preservedFamilyCounts': non_epigraph_families,
        'gateClosedNeighbourGuardFamilyCounts': dict(gate_closed_guard_families),
        'preservedHeadingNonGrowthRows': heading_non_growth,
        'bothHeadingNonGrowthRowsPreserved': bool(
            set(heading_non_growth) == {'heading:left',
                                        'heading:right:elastic'}),
        'preservedEventCeilingRowCount': len(event_ceiling_ids),
        'originalEventCeilingRowCount': len(original_event_ceilings),
        'allOriginalEventCeilingsPreserved': bool(not missing_ceilings),
        'missingEventCeilingIds': missing_ceilings,
        'everyFiniteBranchAccountedFor': bool(
            set(program_epigraph) == set(kept)),
        'rowCountExplained': bool(
            len(program.rows) == original_count + len(added)),
    }


def _joint_closure_start(inputs, model, radius, z, h_seed):
    """Reuse the certified event interior seed and derive the rho start.

    No optimizer, capture or model build is performed.  The coefficient block
    of the existing least-curvature event interior seed is reused unchanged;
    only the shared closure fraction rho is set so every rho row starts
    strictly interior.  This is the ``initialized from the existing certified
    seed`` requirement, not a seed search.
    """
    residual = inputs['baselineResidual']
    jacobian = inputs['jacobian']
    start = cm.reduced_coupled_event_restoration_initial_point(
        model, radius=radius, anchor_z=z, h_seed=h_seed)
    event_program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=residual, jacobian=jacobian,
        initial_point=start['x'], phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    interior = cm.reduced_coupled_event_restoration_interior_seed(
        event_program, start['x'])
    if not interior.get('certified'):
        raise ReplayError(
            'existing event interior seed is not certified: %s'
            % (interior.get('reason'),))
    y_seed = np.asarray(interior['z'], dtype=float) / float(radius)
    placeholder = np.concatenate([y_seed, [1.0]])
    probe = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=residual, jacobian=jacobian,
        initial_point=placeholder, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    rho = cm.reduced_coupled_joint_closure_rho_start(probe, y_seed)
    x_start = np.concatenate([y_seed, [float(rho['rhoStart'])]])
    return {'eventStart': start, 'interiorSeed': interior,
            'ySeed': y_seed, 'rhoStart': rho, 'xStart': x_start}


def _joint_closure_certificate(args, inputs, report):
    """No-optimizer certificate of the joint normalized closure start/rows."""
    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    residual = inputs['baselineResidual']
    step_path, step = _load_saved_step(args)
    phase1_program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=residual, jacobian=jacobian)
    z, h_seed = _original_coefficients(step, phase1_program)
    startinfo = _joint_closure_start(inputs, model, radius, z, h_seed)
    x_start = startinfo['xStart']
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=residual, jacobian=jacobian,
        initial_point=x_start, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    rho = float(x_start[program.rho_index])
    z_seed = radius * x_start[:program.column_count]
    certificate = program.certificate(x_start)
    mask, boundary_rows, _ = cm.reduced_coupled_phase1_keep_feasible_mask(
        program, x_start)
    independent = _independent_row_values(
        model, z_seed, rho, h_seed, radius, jacobian, residual,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, anchor_z=z, h_seed=h_seed)
    program_rows = _program_row_values(program, z_seed, rho, h_seed)
    compared = _compare_independent_certificate(program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared if not row.get('feasible')]
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, x_start, step=1e-6)
    metrics = cm.reduced_coupled_joint_closure_metrics(model, z_seed)
    anchor_metrics = cm.reduced_coupled_joint_closure_metrics(model, z)
    boundary = _run_preflight(inputs)
    api_ready = bool(boundary.get('algebraApiReady'))
    deficits = program.closure_deficits
    ready = bool(
        bool(certificate.get('feasible')) and not boundary_rows
        and len(compared) == len(program.rows)
        and not agreement_failures and not feasibility_failures
        and bool(derivative.get('passed')) and api_ready)
    families = {}
    for row in compared:
        families.setdefault(row['family'], []).append(row)
    report['jointClosureCertificate'] = {
        'ready': ready,
        'mode': 'no_solve_joint_normalized_closure_certificate',
        'phase': program.phase,
        'variables': 'x=(y[%d], rho)' % program.column_count,
        'objective': 'minimize rho (common normalized closure fraction)',
        'coordinateTransform': 'y = z/radius; z = radius*y',
        'rowCount': len(program.rows),
        'deficits': {
            'headingDegrees': float(deficits['headingDeficitDegrees']),
            'event': float(deficits['eventDeficit']),
            'positiveBranchCount': int(deficits['positiveBranchCount']),
            'headingTenPercentDegrees': 0.1 * float(
                deficits['headingDeficitDegrees']),
            'eventTenPercent': 0.1 * float(deficits['eventDeficit']),
        },
        'rhoStart': rho,
        'rhoStartDerivation': startinfo['rhoStart'],
        'seedMetrics': metrics,
        'anchorMetrics': anchor_metrics,
        'startSource': {
            'stepPath': str(step_path),
            'stepSha256': file_sha256(step_path),
            'z': z.tolist(),
            'zNorm': float(np.linalg.norm(z)),
            'hSeedDegrees': float(h_seed),
            'eventInteriorSeed': {
                'modelBranchMaxAtAnchor': startinfo['interiorSeed'].get(
                    'modelBranchMaxAtAnchor'),
                'modelBranchMaxAtSeed': startinfo['interiorSeed'].get(
                    'modelBranchMaxAtSeed'),
                'alpha': startinfo['interiorSeed'].get('alpha'),
                'strictlyInterior': startinfo['interiorSeed'].get(
                    'strictlyInterior'),
                'activeRowIds': startinfo['interiorSeed'].get('activeRowIds'),
            },
        },
        'program': _program_summary(program),
        'rowMap': _joint_closure_row_map(program, model),
        'initialization': {
            'feasible': bool(certificate.get('feasible')),
            'rowCount': certificate.get('rowCount'),
            'excludedRows': certificate.get('excludedRows'),
            'strictlyInterior': bool(not boundary_rows),
            'boundaryRows': list(boundary_rows),
            'minNormalizedSlack': min(
                (float(row['normalizedSlack'])
                 for row in certificate.get('rows') or []), default=None),
        },
        'independentRowCheck': {
            'rowCount': len(compared),
            'agreementFailureIds': [row['id'] for row in agreement_failures],
            'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
            'allRowsAgreeWithIndependentZSpace': bool(not agreement_failures),
            'allRowsFeasibleAtStart': bool(not feasibility_failures),
            'rows': compared,
        },
        'derivativeCheck': derivative,
        'algebraApiReady': api_ready,
        'note': ('no capture, model build, Jacobian acquisition or optimizer; '
                 'all rows reconstructed from stored z-space arrays'),
    }
    report['status'] = ('joint_closure_certificate_ready' if ready
                        else 'joint_closure_certificate_blocked')
    if not ready:
        report['failures'].append(
            'joint-closure start certificate failed; see jointClosureCertificate')
    return report


def _run_joint_closure_execution(args, inputs, report):
    """ONE bounded joint normalized closure optimizer call on the recovered anchor."""
    if not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append('joint-closure run requires --saved-step')
        return report
    deadline_seconds = args.deadline_seconds
    if deadline_seconds is None or deadline_seconds <= 0.:
        report['status'] = 'blocked_explicit_deadline_required'
        report['failures'].append(
            'run mode requires an explicit positive --deadline-seconds; '
            'no optimizer was started')
        return report
    started = time.perf_counter()
    deadline = started + float(deadline_seconds)
    report['deadline'] = {'seconds': float(deadline_seconds),
                          'startedMonotonic': started,
                          'deadlineMonotonic': deadline}
    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    base_residual = inputs['baselineResidual']
    baseline_cost = 0.5 * float(base_residual @ base_residual)
    phase1_program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=base_residual, jacobian=jacobian)
    step_path, saved_step = _load_saved_step(args)
    z, h_seed = _original_coefficients(saved_step, phase1_program)
    startinfo = _joint_closure_start(inputs, model, radius, z, h_seed)
    x_start = startinfo['xStart']
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=base_residual, jacobian=jacobian,
        initial_point=x_start, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    rho_start = float(x_start[program.rho_index])
    initial_certificate = program.certificate(x_start)
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, x_start, step=1e-6)
    boundary = _run_preflight(inputs)
    api_ready = bool(boundary.get('algebraApiReady'))
    report['jointClosureStart'] = {
        'stepPath': str(step_path),
        'stepSha256': file_sha256(step_path),
        'zNorm': float(np.linalg.norm(z)),
        'hSeedDegrees': float(h_seed),
        'rhoStart': rho_start,
        'rhoStartDerivation': startinfo['rhoStart'],
        'deficits': {
            'headingDegrees': float(program.closure_deficits[
                'headingDeficitDegrees']),
            'event': float(program.closure_deficits['eventDeficit']),
            'positiveBranchCount': int(program.closure_deficits[
                'positiveBranchCount']),
        },
        'rowCount': len(program.rows),
        'initializationFeasible': bool(initial_certificate.get('feasible')),
        'initializationExcludedRows': initial_certificate.get('excludedRows'),
        'initializationStrictlyInterior': bool(all(
            float(row['normalizedSlack']) > float(row['tolerance'])
            for row in initial_certificate.get('rows') or [])),
        'derivativeCheckPassed': bool(derivative.get('passed')),
        'algebraApiReady': api_ready,
    }
    if (not initial_certificate.get('feasible')
            or not derivative.get('passed') or not api_ready):
        report['status'] = 'joint_closure_not_started_certificate_failed'
        report['failures'].append(
            'joint-closure start certificate, derivative check or API check failed')
        return report
    remaining = deadline - time.perf_counter()
    if remaining < MINIMUM_SOLVE_WINDOW_SECONDS:
        report['status'] = 'stopped_before_optimizer_budget'
        report['failures'].append(
            'remaining solve window %.3f s is below %.3f s'
            % (remaining, MINIMUM_SOLVE_WINDOW_SECONDS))
        return report
    counter = {'optimizerCalls': 0}
    step_started = time.perf_counter()
    step = cm.solve_reduced_coupled_feasible_phase1(
        residual=base_residual, jacobian=jacobian, model=model, radius=radius,
        deadline=deadline, optimizer_call_counter=counter,
        feasibility_preserving=True, initial_point=x_start,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=z, restoration_h_seed=h_seed,
        require_strict_seed=True,
        max_iterations=JOINT_CLOSURE_MAX_ITERATION_SAFETY_CAP)
    report['timings'] = {'jointClosureSeconds':
                         time.perf_counter() - step_started}
    report['counters']['optimizerCalls'] = int(
        counter.get('optimizerCalls', 0))
    step['restorationAnchorZ'] = z.tolist()
    step['restorationHSeedDegrees'] = float(h_seed)
    step['phase'] = cm.REDUCED_COUPLED_JOINT_CLOSURE
    step['rhoStart'] = rho_start
    step['closureDeficits'] = {
        'headingDegrees': float(program.closure_deficits[
            'headingDeficitDegrees']),
        'event': float(program.closure_deficits['eventDeficit']),
        'positiveBranchCount': int(program.closure_deficits[
            'positiveBranchCount']),
    }
    report['jointClosureStepPath'] = 'joint-closure-step.json'
    _write_new_json(Path(args.output_dir) / 'joint-closure-step.json', step)
    scaled = np.asarray(step.get('scaledCoefficients')
                        or (list(x_start)), dtype=float)
    if scaled.size != program.dimension:
        report['status'] = 'joint_closure_invalid_result_dimension'
        report['failures'].append(
            'joint-closure step has %d entries; expected %d'
            % (scaled.size, program.dimension))
        return report
    y = scaled[:program.column_count]
    z_result = radius * y
    rho_result = float(scaled[program.rho_index])
    independent = _independent_row_values(
        model, z_result, rho_result, h_seed, radius, jacobian, base_residual,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, anchor_z=z, h_seed=h_seed)
    program_rows = _program_row_values(program, z_result, rho_result, h_seed)
    compared = _compare_independent_certificate(program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared if not row.get('feasible')]
    guard = cm.reduced_feasibility_model_constraint_check(
        z_result, model, radius=radius, baseline_cost=baseline_cost,
        jacobian=jacobian, residual=base_residual,
        heading_mode='event_restoration', anchor_z=z)
    anchor_metrics = cm.reduced_coupled_joint_closure_metrics(model, z)
    result_metrics = cm.reduced_coupled_joint_closure_metrics(model, z_result)
    deficits = program.closure_deficits
    d_heading = float(deficits['headingDeficitDegrees'])
    d_event = float(deficits['eventDeficit'])
    strict_limit = float(deficits['strictRightLimitDegrees'])
    heading_reduction = (float(anchor_metrics['rightHeadingDegrees'])
                         - float(result_metrics['rightHeadingDegrees']))
    event_reduction = (float(anchor_metrics['eventBranchMax'])
                       - float(result_metrics['eventBranchMax']))
    heading_tolerance = cm.reduced_primal_row_tolerance(strict_limit)
    event_tolerance = cm.reduced_primal_row_tolerance(1., dimensionless=True)
    heading_closed = bool(
        float(result_metrics['rightHeadingDegrees'])
        <= strict_limit + heading_tolerance)
    event_closed = bool(
        float(result_metrics['eventBranchMax']) <= event_tolerance)
    heading_ten = bool(heading_reduction >= 0.1 * d_heading)
    event_ten = bool(event_reduction >= 0.1 * d_event)
    closed = bool(heading_closed and event_closed)
    ten_percent = bool(heading_ten and event_ten)
    rows_ok = bool(len(compared) == len(program.rows)
                   and not agreement_failures and not feasibility_failures)
    guard_ok = bool(guard.get('passed') and rows_ok)
    seed_only = bool(
        step.get('retention', {}).get('retainedImprovedOverSeed') is not True)
    primal_feasible = bool(step.get('primalFeasible'))
    screen_passed = bool(guard_ok and (closed or ten_percent))
    report['jointClosure'] = {
        'status': step.get('status'),
        'primalFeasible': primal_feasible,
        'seedOnly': seed_only,
        'retainedBestSource': step.get('retainedBestSource'),
        'retainedBestMetric': step.get('retention', {}).get('bestMetricValue'),
        'seedMetric': step.get('retention', {}).get('seedMetric'),
        'rhoStart': rho_start,
        'rhoResult': rho_result,
        'rowCount': len(compared),
        'agreementFailureIds': [row['id'] for row in agreement_failures],
        'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
        'allRowsAgreeWithIndependentZSpace': bool(not agreement_failures),
        'allRowsFeasible': bool(not feasibility_failures),
        'rowMap': _joint_closure_row_map(program, model),
        'guard': guard,
        'anchorMetrics': {k: anchor_metrics[k] for k in (
            'rightHeadingDegrees', 'leftHeadingDegrees', 'heightMeters',
            'eventBranchMax')},
        'resultMetrics': {k: result_metrics[k] for k in (
            'rightHeadingDegrees', 'leftHeadingDegrees', 'heightMeters',
            'eventBranchMax')},
        'headingReductionDegrees': float(heading_reduction),
        'eventReduction': float(event_reduction),
        'deficits': {'headingDegrees': d_heading, 'event': d_event},
        'screen': {
            'headingClosed': heading_closed,
            'eventClosed': event_closed,
            'bothClosed': closed,
            'headingReductionAtLeastTenPercent': heading_ten,
            'eventReductionAtLeastTenPercent': event_ten,
            'bothReducedAtLeastTenPercent': ten_percent,
            'headingTenPercentThresholdDegrees': 0.1 * d_heading,
            'eventTenPercentThreshold': 0.1 * d_event,
            'unchangedGuardsPassed': guard_ok,
            'passed': screen_passed,
        },
        'finalStrictGateApplied': False,
    }
    if not primal_feasible or seed_only or not rows_ok:
        report['status'] = 'joint_closure_no_improving_primal'
        report['failures'].append(
            'joint-closure did not retain an independently certified improving '
            'primal under every unchanged guard')
        return report
    report['status'] = ('joint_closure_ready' if screen_passed
                        else 'joint_closure_screen_failed')
    if not screen_passed:
        report['failures'].append(
            'decisive model screen failed: neither both model deficits closed '
            'nor both fell by at least 10% under the unchanged guards; stop '
            'without capture or rerun')
    return report


def _run_event_restoration_execution(args, inputs, report):
    """One bounded event-restoration optimizer call on the recovered anchor.

    This is the only authorized future execution path.  It uses the stored
    original model/Jacobian, the recovered run-03 ``z*`` as start, the explicit
    t-only lift, no capture, no model rebuild and no retry.
    """
    if not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append(
            'event-restoration run requires --saved-step')
        return report
    deadline_seconds = args.deadline_seconds
    if deadline_seconds is None or deadline_seconds <= 0.:
        report['status'] = 'blocked_explicit_deadline_required'
        report['failures'].append(
            'run mode requires an explicit positive --deadline-seconds; '
            'no optimizer was started')
        return report
    started = time.perf_counter()
    deadline = started + float(deadline_seconds)
    report['deadline'] = {'seconds': float(deadline_seconds),
                          'startedMonotonic': started,
                          'deadlineMonotonic': deadline}
    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    base_residual = inputs['baselineResidual']
    baseline_cost = 0.5 * float(base_residual @ base_residual)
    phase1_program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=base_residual, jacobian=jacobian)
    step_path, saved_step = _load_saved_step(args)
    z, h_seed = _original_coefficients(saved_step, phase1_program)
    start = cm.reduced_coupled_event_restoration_initial_point(
        model, radius=radius, anchor_z=z, h_seed=h_seed)
    event_seed = inputs.get('eventSeed')
    start_x = (start['x'] if event_seed is None else event_seed['x'])
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=base_residual, jacobian=jacobian,
        initial_point=start_x, phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed)
    initial_certificate = program.certificate(start_x)
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, start_x, step=1e-6)
    report['eventRestorationStart'] = {
        'stepPath': str(step_path),
        'stepSha256': file_sha256(step_path),
        'zNorm': float(np.linalg.norm(z)),
        'tModelMaxAtAnchor': start['tModelMax'],
        'tLift': start['tLift'],
        'tStart': start['tStart'],
        'hSeedDegrees': h_seed,
        'seedSource': ('receipt_bound_event_interior_seed'
                       if event_seed is not None
                       else 'recovered_run03_continuation_anchor'),
        'seedReceiptPath': (event_seed['path']
                            if event_seed is not None else None),
        'seedReceiptSha256': (event_seed['sha256']
                              if event_seed is not None else None),
        'seedModelBranchMax': (event_seed['modelBranchMax']
                               if event_seed is not None else start['tModelMax']),
        'seedT': (event_seed['t']
                  if event_seed is not None else start['tStart']),
        'initializationFeasible': bool(initial_certificate.get('feasible')),
        'initializationExcludedRows': initial_certificate.get('excludedRows'),
        'initializationStrictlyInterior': bool(all(
            float(row['normalizedSlack']) > float(row['tolerance'])
            for row in initial_certificate.get('rows') or [])),
        'derivativeCheckPassed': bool(derivative.get('passed')),
    }
    if not initial_certificate.get('feasible') or not derivative.get('passed'):
        report['status'] = 'event_restoration_not_started_certificate_failed'
        report['failures'].append(
            'event-restoration start certificate or derivative check failed')
        return report
    remaining = deadline - time.perf_counter()
    if remaining < MINIMUM_SOLVE_WINDOW_SECONDS:
        report['status'] = 'stopped_before_optimizer_budget'
        report['failures'].append(
            'remaining solve window %.3f s is below %.3f s'
            % (remaining, MINIMUM_SOLVE_WINDOW_SECONDS))
        return report
    counter = {'optimizerCalls': 0}
    step_started = time.perf_counter()
    step = cm.solve_reduced_coupled_feasible_phase1(
        residual=base_residual, jacobian=jacobian, model=model, radius=radius,
        deadline=deadline, optimizer_call_counter=counter,
        feasibility_preserving=True, initial_point=start_x,
        phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
        restoration_anchor_z=z, restoration_h_seed=h_seed,
        require_strict_seed=bool(event_seed is not None))
    report['timings'] = {'eventRestorationSeconds':
                         time.perf_counter() - step_started}
    report['counters']['optimizerCalls'] = int(
        counter.get('optimizerCalls', 0))
    step['restorationAnchorZ'] = z.tolist()
    step['restorationHSeedDegrees'] = float(h_seed)
    step['phase'] = cm.REDUCED_COUPLED_EVENT_RESTORATION
    report['eventRestorationStepPath'] = 'event-restoration-step.json'
    _write_new_json(Path(args.output_dir) / 'event-restoration-step.json', step)
    scaled = np.asarray(step.get('scaledCoefficients')
                        or (list(start_x)), dtype=float)
    if scaled.size != program.dimension:
        report['status'] = 'event_restoration_invalid_result_dimension'
        report['failures'].append(
            'event-restoration step has %d entries; expected %d'
            % (scaled.size, program.dimension))
        return report
    y = scaled[:program.column_count]
    z_result = radius * y
    t_result = float(scaled[program.t_index])
    independent = _independent_row_values(
        model, z_result, t_result, h_seed, radius, jacobian, base_residual,
        phase=cm.REDUCED_COUPLED_EVENT_RESTORATION, anchor_z=z, h_seed=h_seed)
    program_rows = _program_row_values(program, z_result, t_result, h_seed)
    compared = _compare_independent_certificate(program, independent, program_rows)
    agreement_failures = [row for row in compared
                          if not row.get('agreementPassed')]
    feasibility_failures = [row for row in compared if not row.get('feasible')]
    restoration_gate = cm.reduced_feasibility_model_constraint_check(
        z_result, model, radius=radius, baseline_cost=baseline_cost,
        jacobian=jacobian, residual=base_residual,
        heading_mode='event_restoration', anchor_z=z)
    seed_only = bool(
        step.get('retention', {}).get('retainedImprovedOverSeed') is not True)
    model_max = float(cm.reduced_coupled_event_branch_values_at_state(
        model, z_result)['t'])
    report['eventRestoration'] = {
        'status': step.get('status'),
        'primalFeasible': bool(step.get('primalFeasible')),
        'retainedBestSource': step.get('retainedBestSource'),
        'retainedBestMetric': step.get('retention', {}).get('bestMetricValue'),
        'seedMetric': step.get('retention', {}).get('seedMetric'),
        'modelBranchMaxResult': model_max,
        'tResult': t_result,
        'seedOnly': seed_only,
        'rowCount': len(compared),
        'agreementFailureIds': [row['id'] for row in agreement_failures],
        'feasibilityFailureIds': [row['id'] for row in feasibility_failures],
        'allRowsAgreeWithIndependentZSpace': bool(not agreement_failures),
        'allRowsFeasible': bool(not feasibility_failures),
        'restorationGate': restoration_gate,
        'finalStrictGateApplied': False,
        'seedDerived': bool(inputs.get('eventSeed') is not None),
        'seedReceiptPath': (inputs['eventSeed']['path']
                            if inputs.get('eventSeed') else None),
        'actualGuard': ('downstream production measurement required; not '
                        'installed in the stored model'),
    }
    ready = bool(step.get('primalFeasible') and not seed_only
                 and not agreement_failures and not feasibility_failures
                 and restoration_gate.get('passed'))
    report['status'] = ('event_restoration_ready' if ready
                        else 'event_restoration_no_improving_primal')
    if not ready:
        report['failures'].append(
            'event-restoration did not retain an independently certified '
            'improving primal')
    return report


def _run_execution(args, inputs, report, boundary):
    if args.phase == PHASE_EVENT_RESTORATION:
        return _run_event_restoration_execution(args, inputs, report)
    if args.phase == PHASE_JOINT_CLOSURE:
        return _run_joint_closure_execution(args, inputs, report)
    deadline_seconds = args.deadline_seconds
    if deadline_seconds is None or deadline_seconds <= 0.:
        report['status'] = 'blocked_explicit_deadline_required'
        report['failures'].append(
            'run mode requires an explicit positive --deadline-seconds; '
            'no optimizer was started')
        return report
    started = time.perf_counter()
    deadline = started + float(deadline_seconds)
    report['deadline'] = {
        'seconds': float(deadline_seconds),
        'startedMonotonic': started,
        'deadlineMonotonic': deadline,
    }
    try:
        context = _capture_context(inputs, deadline - time.perf_counter(),
                                   numerical_deadline=deadline)
    except Exception as error:
        report['status'] = 'capture_failed'
        report['failures'].append('%s: %s' % (type(error).__name__, error))
        report['capture'] = {'captured': False, 'error': str(error)}
        return report
    report['counters']['captures'] = 1
    report['capture'] = {'captured': True, 'error': None}
    remaining = deadline - time.perf_counter()
    if remaining < MINIMUM_SOLVE_WINDOW_SECONDS:
        report['status'] = 'stopped_before_optimizer_budget'
        report['failures'].append(
            'remaining solve window %.3f s is below %.3f s'
            % (remaining, MINIMUM_SOLVE_WINDOW_SECONDS))
        return report

    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    base_residual = context['baseResidual']
    baseline_cost = context['baselineCost']
    seed = inputs.get('seed')
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=base_residual, jacobian=jacobian,
        initial_point=None if seed is None else seed['x'])
    x0 = program.start_x()
    derivative = cm.reduced_coupled_scaled_derivative_check(
        program, x0, step=1e-6, relative_tolerance=1e-3,
        absolute_tolerance=1e-7)
    zero_independent = _independent_phase1_rows(
        program, model, base_residual, jacobian, radius,
        np.zeros(program.column_count), program.h0)
    certificate = cm.reduced_coupled_zero_point_certificate(
        program, independent_values=zero_independent,
        derivative_check=derivative)
    report['program'] = _program_summary(program)
    report['zeroPointCertificate'] = {
        'passed': certificate.get('passed'),
        'rowCount': certificate.get('rowCount'),
        'excludedRows': certificate.get('excludedRows'),
        'derivativeCheckPassed': derivative.get('passed'),
    }
    if not certificate.get('passed') or not derivative.get('passed'):
        report['status'] = 'not_started_zero_point_unverified'
        report['failures'].append('current zero-point certificate/derivative failed')
        return report
    remaining = deadline - time.perf_counter()
    if remaining < MINIMUM_SOLVE_WINDOW_SECONDS:
        report['status'] = 'stopped_before_optimizer_budget'
        report['failures'].append(
            'remaining solve window %.3f s is below %.3f s'
            % (remaining, MINIMUM_SOLVE_WINDOW_SECONDS))
        return report

    counter = {'optimizerCalls': 0}
    step_started = time.perf_counter()
    step = cm.solve_reduced_coupled_feasible_phase1(
        residual=base_residual, jacobian=jacobian, model=model, radius=radius,
        deadline=deadline, optimizer_call_counter=counter,
        feasibility_preserving=True,
        initial_point=None if seed is None else seed['x'])
    report['timings'] = {
        'phase1Seconds': time.perf_counter() - step_started,
        'totalSeconds': time.perf_counter() - started,
    }
    report['counters']['optimizerCalls'] = int(
        counter.get('optimizerCalls', 0))
    report['phase1StepPath'] = 'phase1-step.json'
    _write_new_json(Path(args.output_dir) / 'phase1-step.json', step)
    z, h = _original_coefficients(step, program)
    independent = _independent_phase1_rows(
        program, model, base_residual, jacobian, radius, z, h)
    failed = []
    max_diff = None
    certificate_rows = {
        row['id']: row for row in
        ((step.get('primalCertificate') or {}).get('rows') or [])}
    for item in independent:
        tolerance = cm.reduced_primal_row_tolerance(
            item.get('effectiveLimit', item.get('limit', 1.)),
            dimensionless=item['family'] in (
                'dimensionless', 'normalized_branch_threshold'))
        if not bool(float(item['value']) >= -tolerance):
            failed.append({'id': item['id'], 'value': float(item['value']),
                           'tolerance': tolerance})
        program_row = certificate_rows.get(item['id'])
        if program_row is not None and program_row.get('scale'):
            difference = abs(
                float(program_row['normalizedSlack'])
                / float(program_row['scale']) - float(item['value']))
            max_diff = (difference if max_diff is None
                        else max(max_diff, difference))
    phase1_gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=radius, baseline_cost=baseline_cost,
        jacobian=jacobian, residual=base_residual,
        heading_mode='phase1_elastic', h=h, h0=program.h0)
    seed_only = bool(
        seed is not None
        and step.get('retainedBestSource') in (None, 'seed')
        and step.get('seedPoint'))
    phase1_ready = (bool(step.get('primalFeasible')) and not failed
                    and not seed_only)
    report['phase1Continuation'] = {
        'status': step.get('status'),
        'seedPoint': step.get('seedPoint'),
        'seedHDegrees': (None if seed is None else float(seed['h'])),
        'primalFeasible': bool(step.get('primalFeasible')),
        'readinessDefinition': (
            'assembled Phase-I rows with the elastic right heading limit '
            '(15 + h); the final strict 15 deg gate is not applied here'),
        'finalStrictGateApplied': False,
        'retainedBestSource': step.get('retainedBestSource'),
        'retainedBestHDegrees': step.get('headingElasticDegrees'),
        'solverStatus': step.get('solverStatus'),
        'solverMessage': step.get('solverMessage'),
        'solverIterations': step.get('solverIterations'),
        'traceEntries': len(step.get('trace') or []),
        'independentRows': len(independent),
        'independentFailedRows': failed,
        'maxProgramDifference': max_diff,
        'sharedContinuationGate': phase1_gate,
        'ready': bool(phase1_ready and phase1_gate.get('passed')),
    }
    report['finalAcceptance'] = {
        'status': 'not_evaluated',
        'reason': ('phase1-continuation mode stops at Phase-I readiness; '
                   'the final strict gate and actual trial require '
                   '--phase final-acceptance'),
        'finalStrictGateApplied': False,
    }
    if not report['phase1Continuation']['ready']:
        report['status'] = 'phase1_no_ready_primal'
        return report
    if args.phase == PHASE1_CONTINUATION:
        report['status'] = 'phase1_continuation_ready'
        return report

    final_gate = cm.reduced_feasibility_model_constraint_check(
        z, model, radius=radius, baseline_cost=baseline_cost,
        jacobian=jacobian, residual=base_residual, heading_mode='final')
    report['finalAcceptance'] = {
        'status': ('passed_final_gate' if final_gate.get('passed')
                   else 'rejected_final_strict_gate'),
        'finalStrictGateApplied': True,
        'gate': ('final hard families, including strict right heading 15 deg '
                 'and the original G @ z algebra'),
        'passed': bool(final_gate.get('passed')),
        'failedRows': [row for row in final_gate.get('rows') or []
                       if not row.get('passed')],
        'radiusNorm': final_gate.get('radiusNorm'),
        'radiusLimit': final_gate.get('radiusLimit'),
    }
    if not final_gate.get('passed'):
        report['status'] = 'final_acceptance_rejected_final_strict_gate'
        return report
    # Final 15 + immutable 25/25 remain the unchanged admission owner.  This
    # CLI does not duplicate the physical trial, serialization or full-25
    # machinery without a separately authorized execution.
    report['finalAcceptance']['status'] = (
        'ready_for_unchanged_immutable_validation')
    report['finalAcceptance']['note'] = (
        'the unchanged final 15 gate and immutable 25/25 owner must run; '
        'this entry point does not duplicate the physical trial')
    report['physicalTrial'] = {'status': 'deferred_to_unchanged_owner'}
    report['failures'].append(
        'immutable 25/25 validation deferred to the unchanged owner')
    report['status'] = 'final_acceptance_gate_passed_validation_deferred'
    return report


TARGET_SEPARATION_CERTIFICATE = 'target-separation-certificate'


def _independent_target_rows(model, radius, z, rho, jacobian, residual, *,
                            anchor_z):
    """Rebuild every joint-closure row value AND gradient from original arrays.

    This deliberately re-implements the row math from ``model-complete.json``
    and the stored residual/Jacobian (never from the live program rows), so the
    supporting-bound verifier is independent of the program that emitted the
    weights.  Every returned row is either affine or concave in ``(y, rho)``.
    """
    z = np.asarray(z, dtype=float).reshape(-1)
    radius = float(radius)
    anchor = np.asarray(anchor_z, dtype=float).reshape(-1)
    dimension = z.size + 1
    deficits = cm.reduced_coupled_joint_closure_deficits(model, anchor)
    event_deficit = float(deficits['eventDeficit'])
    heading_deficit = float(deficits['headingDeficitDegrees'])
    strict_limit = float(deficits['strictRightLimitDegrees'])
    caps = cm.reduced_coupled_event_no_growth_caps_at_state(model, anchor)
    rows = []

    def add(row_id, family, value, gradient, concavity):
        rows.append({'id': str(row_id), 'family': str(family),
                     'value': float(value),
                     'gradient': np.asarray(gradient, dtype=float),
                     'concavity': str(concavity)})

    def ball_gradient(A, affine, denominator):
        out = np.zeros(dimension, dtype=float)
        out[:z.size] = -2. * radius * (A.T @ affine) / denominator
        return out

    for index, item in enumerate(model.get('contactConstraints') or []):
        effective = float(item['effectiveLimit'])
        A = np.asarray(item['A'], dtype=float)
        affine = np.asarray(item['c0'], dtype=float) + A @ z
        denominator = effective * effective
        add('contact:%d' % index, 'contact',
            1. - float(affine @ affine) / denominator,
            ball_gradient(A, affine, denominator), 'concave_ball')
    for index, item in enumerate(model.get('temporalConstraints') or []):
        effective = float(item['effectiveLimit'])
        sample_count = int(item.get('sampleCount') or 1)
        A = np.asarray(item['V'], dtype=float)
        affine = np.asarray(item['v0'], dtype=float) + A @ z
        denominator = float(sample_count) * effective * effective
        add('temporal:%d' % index, 'temporal',
            1. - float(affine @ affine) / denominator,
            ball_gradient(A, affine, denominator), 'concave_ball')
    roles = cm._reduced_phase1_scalar_roles(model)
    left = roles.get('left')
    if left is not None:
        G = np.asarray(left['G'], dtype=float)
        g0 = float(left['g0'])
        limit = g0 + float(G @ anchor)
        predicted = g0 + float(G @ z)
        gradient = np.zeros(dimension, dtype=float)
        gradient[:z.size] = -radius * G / 15.
        add('heading:left', 'heading_left', (limit - predicted) / 15.,
            gradient, 'affine')
    right = roles.get('right')
    if right is not None:
        G = np.asarray(right['G'], dtype=float)
        g0 = float(right['g0'])
        limit = g0 + float(G @ anchor)
        predicted = g0 + float(G @ z)
        elastic_gradient = np.zeros(dimension, dtype=float)
        elastic_gradient[:z.size] = -radius * G / 15.
        add('heading:right:elastic', 'heading_right_elastic',
            (limit - predicted) / 15., elastic_gradient, 'affine')
        closure_gradient = elastic_gradient.copy()
        closure_gradient[z.size] = heading_deficit / 15.
        add('heading:right:closure', 'heading_right_closure',
            (heading_deficit * float(rho) - (predicted - strict_limit)) / 15.,
            closure_gradient, 'affine')
    height = roles.get('height')
    if height is not None:
        G = np.asarray(height['G'], dtype=float)
        g0 = float(height['g0'])
        limit = float(height['limit'])
        predicted = g0 + float(G @ z)
        gradient = np.zeros(dimension, dtype=float)
        gradient[:z.size] = -radius * G / 0.002
        add('height', 'height', (limit - predicted) / 0.002, gradient,
            'affine')
    for item in model.get('eventCeilingConstraints') or []:
        if item.get('normKind') != 'finite_vector_norm':
            continue
        identity = item.get('identity') or {}
        cap = caps.get((identity.get('joint'),
                        int(identity.get('metricSampleIndex')),
                        str(item.get('branch'))), {})
        effective = float(cap.get('capMeters', item['radiusMeters']))
        A = np.asarray(item['A'], dtype=float)
        affine = np.asarray(item['vector'], dtype=float) + A @ z
        denominator = effective * effective
        row_id = 'event_ceiling:%s:%s:%s' % (
            identity.get('joint'), identity.get('metricSampleIndex'),
            item.get('branch'))
        add(row_id, 'event_ceiling',
            1. - float(affine @ affine) / denominator,
            ball_gradient(A, affine, denominator), 'concave_ball')
    for item in model.get('epigraphConstraints') or []:
        identity = dict(item.get('identity') or {})
        branches = cm._reduced_phase1_norm_branches(item)
        if branches:
            for name, spec in branches:
                A = np.asarray(spec['A'], dtype=float)
                affine = np.asarray(spec['vector'], dtype=float) + A @ z
                norm = float(np.linalg.norm(affine))
                rhs = float(spec['physicalRightHandSideMeters'])
                floor = float(spec['floorMeters'])
                gradient = np.zeros(dimension, dtype=float)
                if norm > 1e-12:
                    gradient[:z.size] = (
                        -radius * (A.T @ affine) / (norm * floor))
                gradient[z.size] = event_deficit
                row_id = 'epigraph:%s:%s:%s' % (
                    identity.get('joint'), identity.get('metricSampleIndex'),
                    name)
                add(row_id, 'epigraph_branch',
                    event_deficit * float(rho) - (norm - rhs) / floor,
                    gradient, 'concave_norm')
            continue
        derivative = item.get('candidateDerivative')
        candidate0 = item.get('signedCandidateResidualMeters')
        if derivative is None or candidate0 is None:
            continue
        A = np.asarray(derivative, dtype=float)
        c0 = np.asarray(candidate0, dtype=float).reshape(-1)
        if A.ndim != 2 or A.shape[0] != 3 or A.shape[1] != z.size:
            continue
        body_scale = float(model.get('eventBodyScaleMeters') or 0.)
        fps = float(model.get('eventEvaluationFps') or 30.)
        rate = max(30., fps) / 30.
        changes = (float(np.linalg.norm(c0 + A @ anchor))
                   / max(body_scale, 1e-8) * rate ** 3)
        joint = identity.get('joint')
        sample = identity.get('metricSampleIndex')
        if not bool(changes > cm.REDUCED_COUPLED_EVENT_GATE_RATIO):
            threshold = (body_scale * cm.REDUCED_COUPLED_EVENT_GATE_RATIO
                         / rate ** 3)
            affine = c0 + A @ z
            denominator = threshold * threshold
            add('event_neighbour:%s:%s:gate_closed_norm' % (joint, sample),
                'event_neighbour_gate',
                1. - float(affine @ affine) / denominator,
                ball_gradient(A, affine, denominator), 'concave_ball')
        else:
            reference = np.asarray(item['signedReferenceResidualMeters'],
                                   dtype=float).reshape(-1)
            added0 = np.asarray(item['signedAddedResidualMeters'],
                                dtype=float).reshape(-1)
            magnitude_floor = float(item['magnitudeBranchFloorMeters'])
            vector_floor = float(item['vectorBranchFloorMeters'])
            magnitude_cap = float(np.linalg.norm(reference)) + magnitude_floor
            magnitude_affine = c0 + A @ z
            vector_affine = added0 + A @ z
            add('event_neighbour:%s:%s:magnitude_zero_cap' % (joint, sample),
                'event_neighbour_branch',
                1. - float(magnitude_affine @ magnitude_affine)
                / (magnitude_cap * magnitude_cap),
                ball_gradient(A, magnitude_affine,
                              magnitude_cap * magnitude_cap), 'concave_ball')
            add('event_neighbour:%s:%s:vector_zero_cap' % (joint, sample),
                'event_neighbour_branch',
                1. - float(vector_affine @ vector_affine)
                / (vector_floor * vector_floor),
                ball_gradient(A, vector_affine,
                              vector_floor * vector_floor), 'concave_ball')
    if jacobian is not None and residual is not None:
        J = np.asarray(jacobian, dtype=float)
        r = np.asarray(residual, dtype=float).reshape(-1)
        anchor_residual = r + J @ anchor
        anchor_cost = 0.5 * float(anchor_residual @ anchor_residual)
        if anchor_cost <= 0.:
            add('full_cost:nonincrease', 'cost_finite_quadratic', 1.,
                np.zeros(dimension, dtype=float), 'affine')
        else:
            affine = r + J @ z
            gradient = np.zeros(dimension, dtype=float)
            gradient[:z.size] = -radius * (J.T @ affine) / anchor_cost
            add('full_cost:nonincrease', 'cost_finite_quadratic',
                1. - float(affine @ affine) / (2. * anchor_cost),
                gradient, 'concave_ball')
    gradient = np.zeros(dimension, dtype=float)
    gradient[:z.size] = -2. * (z / radius)
    add('radius:euclidean', 'radius',
        1. - float(z @ z) / (radius * radius), gradient, 'concave_ball')
    return rows


def _independent_target_separation_bound(
        model, radius, residual, jacobian, step, certificate, *,
        probe_count=3):
    """Recompute the robust supporting bound from emitted weights + originals.

    The weights, point and bounds come from the serialized certificate file;
    the row values and gradients are rebuilt by ``_independent_target_rows``.
    Concavity is checked by the supporting inequality ``c(x) <= c(x0) + g.(x-x0)``
    at deterministic interior probe points; nonnegativity, finite values and
    coordinate/order consistency are checked explicitly.
    """
    anchor = np.asarray(step['restorationAnchorZ'], dtype=float).reshape(-1)
    point = np.asarray(certificate['point'], dtype=float).reshape(-1)
    weights = np.asarray(certificate['weights'], dtype=float).reshape(-1)
    column_count = point.size - 1
    y = point[:column_count]
    rho = float(point[column_count])
    z = float(radius) * y
    rows = _independent_target_rows(model, radius, z, rho, jacobian, residual,
                                    anchor_z=anchor)
    row_ids = [row['id'] for row in rows]
    A = np.vstack([row['gradient'] for row in rows])
    c0 = np.asarray([row['value'] for row in rows], dtype=float)
    lower = np.asarray([-1.] * column_count + [0.], dtype=float)
    upper = np.asarray([1.] * column_count + [1.], dtype=float)
    program_row_ids = list(certificate['rowIds'])
    program_gradients = np.asarray(certificate['gradients'], dtype=float)
    program_values = np.asarray(certificate['rowValues'], dtype=float)
    program_bounds = certificate['bounds']
    program_lower = np.asarray(program_bounds['lower'], dtype=float)
    program_upper = np.asarray(program_bounds['upper'], dtype=float)
    # Coordinate/order consistency against the emitting program.  The emitted
    # weights are ordered by the certificate's rowIds, so the independent rows
    # MUST be reordered into that same order before applying them.
    program_index = {row_id: index for index, row_id in enumerate(program_row_ids)}
    missing = sorted(set(program_row_ids) - set(row_ids))
    extra = sorted(set(row_ids) - set(program_row_ids))
    duplicate_ids = (len(row_ids) != len(set(row_ids))
                     or len(program_row_ids) != len(set(program_row_ids)))
    value_error = 0.
    gradient_error = 0.
    if not missing and not extra and not duplicate_ids:
        independent_index = {row_id: index
                             for index, row_id in enumerate(row_ids)}
        order = [independent_index[row_id] for row_id in program_row_ids]
        A = A[order]
        c0 = c0[order]
        row_ids = list(program_row_ids)
        value_error = float(np.max(np.abs(c0 - program_values)))
        gradient_error = float(np.max(np.abs(A - program_gradients)))
    objective_gradient = np.zeros(point.size, dtype=float)
    objective_gradient[column_count] = 1.
    d_lo = lower - point
    d_hi = upper - point
    residual_vector = objective_gradient - A.T @ weights
    box_terms = np.minimum(residual_vector * d_lo, residual_vector * d_hi)
    bound = float(rho) - float(c0 @ weights) + float(box_terms.sum())
    bounds_match = bool(
        np.allclose(lower, program_lower, rtol=0., atol=0.)
        and np.allclose(upper, program_upper, rtol=0., atol=0.))
    width_sum = float((upper - lower).sum())
    roundoff = 1e-10
    margin = (float(weights.sum()) * (value_error + gradient_error * width_sum)
              + roundoff)
    robust_bound = float(bound - margin)
    # Concavity / supporting-inequality probes inside the fixed box.
    rng = np.random.default_rng(1607)
    probes = []
    probe_violation = 0.
    probe_tolerance = 1e-6
    for _ in range(int(probe_count)):
        probe = np.empty(point.size, dtype=float)
        probe[:column_count] = rng.uniform(-1., 1., size=column_count)
        probe[column_count] = rng.uniform(0., 1.)
        probe_rows = _independent_target_rows(
            model, radius, float(radius) * probe[:column_count],
            float(probe[column_count]), jacobian, residual, anchor_z=anchor)
        probe_values = {row['id']: row['value'] for row in probe_rows}
        displacement = probe - point
        worst = 0.
        for index, row_id in enumerate(row_ids):
            if row_id not in probe_values:
                continue
            rhs = (c0[index] + float(A[index] @ displacement))
            lhs = float(probe_values[row_id])
            allowed = probe_tolerance * (1. + abs(rhs))
            worst = max(worst, lhs - rhs - allowed)
        probe_violation = max(probe_violation, worst)
        probes.append({
            'maxSupportingViolation': float(worst),
            'rho': float(probe[column_count]),
        })
    finite = bool(np.all(np.isfinite(A)) and np.all(np.isfinite(c0))
                  and np.all(np.isfinite(weights))
                  and np.all(np.isfinite(point)))
    nonnegative = bool(weights.size and float(weights.min()) >= -1e-12)
    concavity_ok = bool(probe_violation <= 0.)
    checks = {
        'finiteValues': finite,
        'nonnegativeWeights': nonnegative,
        'concaveRows': concavity_ok,
        'supportingInequalityProbesPassed': concavity_ok,
        'rowIdentityCoverage': bool(not missing and not extra
                                    and not duplicate_ids),
        'coordinateConsistency': bool(bounds_match and not missing
                                      and not extra),
        'boundsMatchProgram': bounds_match,
        'passed': bool(finite and nonnegative and concavity_ok
                       and not missing and not extra and not duplicate_ids
                       and bounds_match),
    }
    return {
        'bound': float(bound),
        'boundRobust': robust_bound,
        'errorMargin': float(margin),
        'errorMarginComponents': {
            'weightSum': float(weights.sum()),
            'maxRowValueError': float(value_error),
            'maxGradientError': float(gradient_error),
            'boxWidthSum': width_sum,
            'absoluteRoundoff': roundoff,
        },
        'weightedRowValues': float(c0 @ weights),
        'boxTerm': float(box_terms.sum()),
        'residualInfinityNorm': float(np.max(np.abs(residual_vector))),
        'residualL1Norm': float(np.abs(residual_vector).sum()),
        'objectiveAtPoint': float(rho),
        'target': float(certificate['target']),
        'rowCount': len(rows),
        'rowIds': row_ids,
        'rowValues': c0.tolist(),
        'gradients': A.tolist(),
        'bounds': {'lower': lower.tolist(), 'upper': upper.tolist()},
        'weights': weights.tolist(),
        'missingRows': missing,
        'extraRows': extra,
        'duplicateIds': bool(duplicate_ids),
        'concavityProbes': probes,
        'maxSupportingViolation': float(probe_violation),
        'checks': checks,
        'concavityKinds': {row['id']: row['concavity'] for row in rows},
        'note': ('independent original-array recomputation of the emitted '
                 'nonnegative supporting lower bound; residual penalised over '
                 'the full coordinate box'),
    }


def _target_separation_certificate(args, inputs, report):
    """ONE bounded stored-model useful-target separation check (no motion solve)."""
    model = inputs['model']
    radius = inputs['radius']
    jacobian = inputs['jacobian']
    residual = inputs['baselineResidual']
    step_path, step = _load_saved_step(args)
    if step.get('phase') != cm.REDUCED_COUPLED_JOINT_CLOSURE:
        raise ReplayError(
            'target-separation-certificate requires a joint-closure saved step')
    x0 = np.asarray(step['scaledCoefficients'], dtype=float).reshape(-1)
    anchor = np.asarray(step['restorationAnchorZ'], dtype=float).reshape(-1)
    h_seed = float(step['restorationHSeedDegrees'])
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=residual, jacobian=jacobian,
        initial_point=x0, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor, restoration_h_seed=h_seed)
    if x0.size != program.dimension:
        raise ReplayError(
            'saved point has %d entries; joint program needs %d'
            % (x0.size, program.dimension))
    target = float(0.9 if args.target is None else args.target)
    time_limit = float(55.0 if args.certificate_time_limit is None
                       else args.certificate_time_limit)
    started = time.perf_counter()
    certificate = cm.reduced_coupled_target_separation_certificate(
        program, x0, target=target, time_limit=time_limit)
    solve_seconds = time.perf_counter() - started
    report['counters']['optimizerCalls'] = 0
    if not certificate.get('solved'):
        report['status'] = 'target_separation_inconclusive'
        report['failures'].append(
            'supporting-bound LP did not solve: %s'
            % certificate.get('message'))
        report['targetSeparationCertificate'] = {
            'solved': False,
            'target': target,
            'solverStatus': certificate.get('status'),
            'solverMessage': certificate.get('message'),
            'timeLimitSeconds': time_limit,
            'solveSeconds': solve_seconds,
        }
        return report
    output_dir = Path(args.output_dir)
    certificate_artifact = {
        'kind': 'useful_target_separation_certificate',
        'target': target,
        'point': certificate['point'],
        'weights': certificate['weights'],
        'rowIds': certificate['rowIds'],
        'families': certificate['families'],
        'rowValues': certificate['rowValues'],
        'gradients': certificate['gradients'],
        'objectiveGradient': certificate['objectiveGradient'],
        'bounds': certificate['bounds'],
        'coordinateTransform': certificate['coordinateTransform'],
        'sourceHashes': {
            'modelCompleteSha256': inputs['modelSha256'],
            'residualJacobianArraySha256': inputs['jacobianSha256'],
            'producerReceiptSha256': inputs['receiptSha256'],
            'savedStepSha256': file_sha256(step_path),
            'controlledMotionSha256': inputs['codeSha256'],
            'replayScriptSha256': file_sha256(Path(__file__).resolve()),
        },
    }
    _write_new_json(output_dir / 'target-certificate.json',
                    certificate_artifact)
    reloaded = _load_json(output_dir / 'target-certificate.json',
                          'target certificate artifact')
    independent = _independent_target_separation_bound(
        model, radius, residual, jacobian, step, reloaded)
    _write_new_json(output_dir / 'target-separation-verification.json',
                    independent)
    top_contributions = certificate.get('rowContributions') or []
    cost_weight = sum(entry['weight'] for entry in top_contributions
                      if entry['family'] == 'cost_finite_quadratic')
    excluded = bool(independent['checks']['passed']
                    and independent['boundRobust'] > target)
    if excluded:
        dominant = top_contributions[0] if top_contributions else None
        if cost_weight > 1e-6:
            next_operation = (
                'At the existing controlled_motion.py residual assembly, '
                'retain disjoint per-family residual slices and recompute the '
                'weighted certificate residual decomposition from the stored '
                'anchor; map each weighted family slice to its source '
                'requirement and physical margin. This is measurement only, '
                'not a policy change or row relaxation.')
        else:
            next_operation = (
                'Trace the owning residual/motion slice behind the dominant '
                'supporting row %r through its producer and evaluate on the '
                'stored anchor whether that row responds to a controlled '
                'input perturbation. Participation in the certificate does '
                'not by itself prove relaxing it permits progress.'
                % (dominant['id'] if dominant else None,))
        report['status'] = 'target_separation_excluded'
    else:
        next_operation = (
            'Stop at this bounded decision: the certificate is inconclusive. '
            'No more solver runs, policy change, model refresh or capture '
            'without a new parent decision.')
        report['status'] = 'target_separation_inconclusive'
    report['targetSeparationCertificate'] = {
        'target': target,
        'status': report['status'],
        'excludesUsefulTarget': excluded,
        'feasibleWitnessRhoAtOrBelowTarget': None,
        'witnessSearchAttempted': False,
        'boundProgram': float(certificate['bound']),
        'boundIndependent': float(independent['bound']),
        'boundRobust': float(independent['boundRobust']),
        'errorMargin': float(independent['errorMargin']),
        'errorMarginComponents': independent['errorMarginComponents'],
        'objectiveAtPoint': float(certificate['objectiveAtPoint']),
        'rhoIndex': certificate['rhoIndex'],
        'rowCount': certificate['programRowCount'],
        'dimension': certificate['dimension'],
        'columnCount': certificate['columnCount'],
        'weightSum': certificate['weightSum'],
        'minWeight': certificate['minWeight'],
        'weightedRowValues': float(certificate['weightedRowValues']),
        'boxTerm': float(certificate['boxTerm']),
        'boxWidthSum': certificate['boxWidthSum'],
        'residualInfinityNorm': certificate['residualInfinityNorm'],
        'residualL1Norm': certificate['residualL1Norm'],
        'auxiliaryResidualMax': certificate['auxiliaryResidualMax'],
        'rowContributionsTop': top_contributions[:12],
        'costWeight': float(cost_weight),
        'independentVerifier': {
            'bound': independent['bound'],
            'boundRobust': independent['boundRobust'],
            'errorMargin': independent['errorMargin'],
            'errorMarginComponents': independent['errorMarginComponents'],
            'residualInfinityNorm': independent['residualInfinityNorm'],
            'residualL1Norm': independent['residualL1Norm'],
            'maxSupportingViolation': independent['maxSupportingViolation'],
            'checks': independent['checks'],
        },
        'savedPoint': {
            'stepPath': str(step_path),
            'stepSha256': file_sha256(step_path),
            'rho': float(x0[program.rho_index]),
            'maxAbsY': float(np.max(np.abs(x0[:program.column_count]))),
            'anchorZNorm': float(np.linalg.norm(anchor)),
            'hSeedDegrees': h_seed,
        },
        'sourceHashes': certificate_artifact['sourceHashes'],
        'solver': {
            'method': 'highs_linprog',
            'optimizerCalls': 0,
            'timeLimitSeconds': time_limit,
            'solveSeconds': solve_seconds,
            'status': certificate['status'],
            'message': certificate['message'],
            'auxiliaryResidualMax': certificate['auxiliaryResidualMax'],
        },
        'nextCausalOperation': next_operation,
        'interpretation': (
            'A verified bound above the target excludes the 0.9 useful-progress '
            'goal for the unchanged retained joint model under all preserved '
            'guards. It is a local stored-model supporting bound, never a '
            'global exercise infeasibility or exact stationarity claim.'),
        'note': ('one bounded SciPy LP over nonnegative supporting weights; '
                 'no motion optimizer, capture, model/J rebuild, render or '
                 'generation'),
    }
    return report

def _prepare_exact_events(args, inputs, report, anchor, *, deadline):
    """One context capture; compare both saved physical probes and run03."""
    if args.vector_error_evidence or not args.minimize_rho:
        raise ReplayError('exact events require common-rho mode without reserves')
    pairs = [(args.saved_step, args.expansion_actual_report),
             (args.comparison_step, args.comparison_actual_report)]
    if not all(path for pair in pairs for path in pair):
        raise ReplayError('exact events require both saved step/actual-report pairs')
    evidence = []
    for step_path, actual_path in pairs:
        step = _load_json(Path(step_path), 'saved probe')
        actual = _load_json(Path(actual_path), 'saved actual report')
        provenance = actual['evaluatedCandidate']['provenance']
        if (actual['savedStep']['sha256'] != file_sha256(Path(step_path))
                or actual['coordinateApplication']['basisSha256'] != inputs['basisSha256']
                or provenance['sourceInputSha256'] != inputs['solverInputSha256']
                or provenance['modelSha256'] != inputs['modelSha256']
                or not np.array_equal(step['restorationAnchorZ'], anchor)):
            raise ReplayError('saved physical evidence lineage mismatch')
        evidence.append((step, actual))
    context = _capture_context(inputs, deadline - time.perf_counter(),
                               numerical_deadline=deadline)
    report['counters']['captures'] += 1
    if (not np.array_equal(context['baseResidual'], inputs['baselineResidual'])
            or any(actual['coordinateApplication']['q0Sha256']
                   != sha256_array(context['q0']) for _, actual in evidence)):
        raise ReplayError('exact event context differs from fixed producer')
    provider = cm.ExactEventVectors(
        inputs['model'], event_signed_vectors=context['sink']['eventSignedVectors'],
        q0=context['q0'], basis=inputs['basis'], step=1e-6)
    comparisons = []
    for index, (step, actual) in enumerate(evidence):
        for label, z, prefix in (
                ('probe_%d' % index, np.asarray(step['coefficients']), 'candidate'),
                ('anchor_%d' % index, anchor, 'baseline')):
            samples = provider.samples(z)['samples']
            for row in actual['physicalEvaluation']['actualEventComparison']['rows']:
                identity = row['identity']
                sample = samples[(identity['joint'], int(identity['metricSampleIndex']))]
                for suffix in ('Candidate', 'Added', 'Reference'):
                    field = 'signed%sResidualMeters' % suffix
                    saved_field = prefix + 'Signed%sResidualMeters' % suffix
                    # Older reports store the reference once, without a prefix.
                    measured = row.get(saved_field, row.get(field))
                    if measured is None:
                        if suffix == 'Reference':
                            continue
                        raise ReplayError('missing saved signed vector')
                    error = float(np.max(np.abs(np.asarray(sample[field]) - measured)))
                    comparisons.append({'point': label, 'identity': identity,
                                        'field': field, 'maxErrorMeters': error})
    if any(row['maxErrorMeters'] > 1e-12 for row in comparisons):
        raise ReplayError('exact provider fails saved production-vector agreement')
    output = Path(args.output_dir)
    _write_new_json(output / 'exact-replay-fixture.json', {
        'eventContext': context['sink']['eventContext'],
        'q0': context['q0'].tolist(), 'basis': inputs['basis'].tolist(),
        'fixedRig': inputs['candidate']['candidatePayload']['fixedRig'],
        'positions': provider.positions, 'anchorZ': anchor.tolist(),
        'probeZ': evidence[0][0]['coefficients'],
        'producer': _identity_report(inputs),
        'scriptSha256': file_sha256(Path(__file__)),
        'note': 'Fixed-source reference; serialized candidate reference is a separate final playback guard.'})
    _write_new_json(output / 'exact-context.json', {
        'producer': _identity_report(inputs),
        'q0': context['q0'].tolist(), 'q0Sha256': sha256_array(context['q0']),
        'eventInputFps': context['sink']['eventInputFps'],
        'eventInputBodyScaleMeters': context['sink']['eventInputBodyScaleMeters'],
        'basisSha256': inputs['basisSha256'], 'positions': provider.positions,
        'anchorZ': anchor.tolist(),
        'savedEvidence': {str(path): file_sha256(Path(path))
                          for pair in pairs for path in pair},
        'comparisons': comparisons})
    return context, provider, evidence[0][1]


def _exact_event_readiness(program, inputs, context, probe_z, output):
    """Nonzero real-path, independent value/norm derivative and cache check."""
    from exercise_motion_pkg.rig_playback import _playback_loop_reference_tracks
    from exercise_motion_pkg.temporal_quality import intra_clip_event_signed_vectors
    provider = program.exact_events
    x = np.r_[np.asarray(probe_z) / program.radius, 1.]
    J = program.jacobian(x)
    count = provider.stats['actualCalls']
    program.values(x)
    program.jacobian(x)
    cache_ok = count == provider.stats['actualCalls']
    direction = np.cos(np.arange(program.dimension, dtype=float) + 1.)
    direction /= np.linalg.norm(direction)
    step = 1e-5
    fd = (program.values(x + step * direction)
          - program.values(x - step * direction)) / (2 * step)
    analytic = J @ direction
    derivative_ok = np.allclose(analytic, fd, rtol=1e-3, atol=1e-6)
    q = context['q0'] + inputs['basis'] @ probe_z
    payload, serialization = _serialize_saved_candidate(inputs, context, q)
    points = np.asarray([[frame['joints'][name] for name in context['names']]
                         for frame in payload['frames']])
    doubled = np.concatenate((points, points), axis=0)
    fps = context['sink']['eventInputFps']
    event_context = context['sink']['eventContext']
    fixed_reference = _playback_loop_reference_tracks(
        inputs['solverInput'], context['names'])
    reference_identity = (
        _canonical_sha256(fixed_reference)
        == _canonical_sha256(event_context['referenceTracks']))
    raw = intra_clip_event_signed_vectors(
        {name: doubled[:, i].tolist() for i, name in enumerate(context['names'])},
        root_joint='pelvis', fps=fps,
        body_height=context['sink']['eventInputBodyScaleMeters'],
        reference_tracks=fixed_reference,
        reference_fps=fps, fixed_positions=provider.positions)
    cached = provider.samples(probe_z)['samples']
    errors = []
    for sample in raw['fixedSamples']:
        other = cached[(sample['joint'], int(sample['metricSampleIndex']))]
        for field in ('signedCandidateResidualMeters', 'signedAddedResidualMeters',
                      'signedReferenceResidualMeters'):
            errors.append(float(np.max(np.abs(np.asarray(sample[field]) - other[field]))))
    agreement = _verify_saved_agreement(
        inputs, program, probe_z, program.restoration_h_seed, t=1.,
        anchor_z=program.anchor_z, h_seed=program.restoration_h_seed)
    result = {
        'passed': bool(cache_ok and derivative_ok and reference_identity
                       and max(errors) <= 1e-12
                       and agreement['allRowsAgreeWithIndependentZSpace']),
        'cachePassed': cache_ok, 'derivativePassed': bool(derivative_ok),
        'direction': direction.tolist(), 'analyticDirectional': analytic.tolist(),
        'centralDirectional': fd.tolist(),
        'serialization': serialization, 'projectionReferenceClockMaxError': max(errors),
        'fixedSourceReferenceIdentityPassed': reference_identity,
        'fixedSourceReferenceSha256': _canonical_sha256(fixed_reference),
        'serializedCandidateReferenceSha256': _canonical_sha256(
            _playback_loop_reference_tracks(payload, context['names'])),
        'independentProductionVectors': raw,
        'independentProductionCalls': 1, 'rowAgreement': agreement,
        'eventEpigraphBranches': sum(row.family == 'epigraph_branch'
                                     for row in program.rows),
        'stats': dict(provider.stats)}
    _write_new_json(output / 'exact-readiness.json', result)
    return result


def _admitted_warm_start(saved, actual, step_path, radius):
    """Keep physical admission, optimization initialization and cap origin distinct."""
    if (actual.get('status') != 'evaluated_saved_event_restoration_retained'
            or actual['savedStep']['sha256'] != file_sha256(Path(step_path))
            or not saved.get('exactEventConstraints')):
        raise ReplayError('warm start requires hash-bound actual retained exact point')
    z = np.asarray(saved['coefficients'], dtype=float)
    x = np.asarray(saved['scaledCoefficients'], dtype=float)
    if (x.size != z.size + 1 or not np.all(np.isfinite(x))
            or not np.array_equal(z, radius * x[:-1])
            or float(saved['radius']) != radius
            or x[-1] != saved['rho']):
        raise ReplayError('admitted warm start coordinate/scalar layout mismatch')
    return x.copy()


def _direct_target_feasibility(args, inputs, report):
    """One elastic SLSQP restoration; artificial slack never grants admission."""
    from scipy.optimize import minimize

    if not args.saved_step or not 0 < float(args.deadline_seconds or 0) <= 120:
        raise ReplayError('direct target requires saved joint step and <=120s budget')
    step_path, saved = _load_saved_step(args)
    if saved.get('phase') != cm.REDUCED_COUPLED_JOINT_CLOSURE:
        raise ReplayError('direct target requires the retained joint layout')
    anchor = np.asarray(saved['restorationAnchorZ'], dtype=float)
    x0 = np.asarray(saved['scaledCoefficients'], dtype=float)
    warm = bool(getattr(args, 'admitted_warm_start', False))
    if warm:
        if not args.exact_events or not args.minimize_rho:
            raise ReplayError('admitted continuation requires exact common rho')
        x0 = _admitted_warm_start(
            saved, _load_json(Path(args.expansion_actual_report), 'admission'),
            step_path, inputs['radius'])
    started = time.perf_counter()
    deadline = started + float(args.deadline_seconds)
    context = exact_events = baseline_report = None
    if getattr(args, 'exact_events', False):
        context, exact_events, baseline_report = _prepare_exact_events(
            args, inputs, report, anchor, deadline=deadline)
        # A rejected saved point is validation evidence, never the incumbent.
        if not warm:
            x0 = np.r_[anchor / inputs['radius'], 1.]
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        inputs['model'], radius=inputs['radius'],
        residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
        initial_point=x0, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
        restoration_anchor_z=anchor,
        restoration_h_seed=saved['restorationHSeedDegrees'],
        exact_events=exact_events)
    incumbent_z = np.asarray(saved['coefficients'], dtype=float)
    incumbent_rows = []
    if warm:
        incumbent_program = cm.ReducedCoupledScaledFeasibilityProgram(
            inputs['model'], radius=inputs['radius'],
            residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
            initial_point=x0, phase=cm.REDUCED_COUPLED_JOINT_CLOSURE,
            restoration_anchor_z=incumbent_z,
            restoration_h_seed=saved['restorationHSeedDegrees'],
            exact_events=exact_events)
        incumbent_rows = [row for row in incumbent_program.rows
                          if row.family in ('event_ceiling', 'cost_finite_quadratic')]
    target = float(args.target if args.target is not None else .9)
    if not 0 <= target <= .9:
        raise ReplayError('target must be in [0, .9]')
    boundary = _run_preflight(inputs)
    derivative = (_exact_event_readiness(
        program, inputs, context, np.asarray(saved['coefficients']),
        Path(args.output_dir)) if exact_events is not None else
        cm.reduced_coupled_scaled_derivative_check(program, x0, step=1e-6))
    if not boundary['algebraApiReady'] or not derivative['passed']:
        raise ReplayError('downstream boundary or derivative check failed')
    bounds = program.bounds()
    minimize_rho = bool(getattr(args, 'minimize_rho', False))
    bounds[program.rho_index] = (0., 1. if minimize_rho else target)
    x0 = x0.copy()
    if not warm:
        x0[program.rho_index] = 1. if minimize_rho else target
    def guarded_values(x):
        return np.r_[program.values(x),
                     [row.value(x) for row in incumbent_rows]]
    # Existing positive row scaling is retained, including the cost curvature.
    if exact_events is not None:
        exact_events.deadline = deadline
    v0 = guarded_values(x0)
    restoration_rows = [*program.rows, *incumbent_rows]
    failed_identities = {
        (str(row.identity['joint']), int(row.identity['metricSampleIndex']))
        for index, row in enumerate(restoration_rows)
        if row.restoration_role is cm.RestorationRowRole.TARGET
        and v0[index] < 0. and 'joint' in row.identity}
    layout = cm.restoration_row_layout(restoration_rows, v0, failed_identities)
    initial = np.r_[x0, max(0., -float(
        cm.restoration_constraint_values(layout, v0, 0.).min())) + 1e-8]
    if minimize_rho:
        initial[-1] = 0.
    best = initial.copy()
    best_violation = max(0., -float(v0.min()))
    best_rho = float(x0[program.rho_index]) if warm else float('inf')
    trace = []
    checkpoints = {}

    class Finished(Exception):
        pass

    def constraints(w):
        nonlocal best, best_violation, best_rho
        if time.perf_counter() >= deadline:
            raise Finished('wall deadline')
        values = guarded_values(w[:-1])
        violation = max(0., -float(values.min()))
        agreement_at_point = _verify_saved_agreement(
            inputs, program, inputs['radius'] * w[:program.column_count],
            program.restoration_h_seed, t=float(w[program.rho_index]),
            anchor_z=anchor, h_seed=program.restoration_h_seed)
        feasible = (agreement_at_point['allRowsFeasibleAtSavedPoint']
                    and agreement_at_point['allRowsAgreeWithIndependentZSpace']) and all(
            lo <= value <= hi for value, (lo, hi) in zip(w[:-1], bounds))
        # Additional incumbent guards are conservative: no tolerance growth.
        feasible = feasible and all(row.value(w[:-1]) >= 0.
                                    for row in incumbent_rows)
        rho = float(w[program.rho_index])
        selected = ((not minimize_rho and violation < best_violation)
                    or (minimize_rho and feasible and rho < best_rho))
        if selected or not feasible:
            checkpoint = {
                'scaledCoefficients': w[:-1].tolist(),
                'exactCoordinates': (None if context is None else
                    (context['q0'] + inputs['basis'] @ (
                        inputs['radius'] * w[:program.column_count])).tolist()),
                'sourceInputSha256': inputs['solverInputSha256'],
                'certificate': agreement_at_point,
                'exactVectors': (None if exact_events is None else
                    exact_events.samples(
                        inputs['radius'] * w[:program.column_count])['raw'])}
        if selected:
            best, best_violation = w.copy(), violation
            best_rho = rho
            checkpoints['selected'] = checkpoint
        if not feasible:
            checkpoints['failure'] = checkpoint
        if minimize_rho:
            trace.append({'seconds': time.perf_counter() - started,
                          'scaledCoefficientNorm': float(np.linalg.norm(w[:-1])),
                          'rho': rho, 'violation': violation,
                          'feasible': feasible,
                          'rowsAgree': agreement_at_point['allRowsAgreeWithIndependentZSpace']})
        return cm.restoration_constraint_values(layout, values, w[-1])

    def constraint_jacobian(w):
        if time.perf_counter() >= deadline:
            raise Finished('wall deadline')
        jac = program.jacobian(w[:-1])
        if incumbent_rows:
            jac = np.vstack((jac, [row.gradient(w[:-1]) for row in incumbent_rows]))
        return cm.restoration_constraint_jacobian(layout, jac)

    def callback(w):
        trace.append({'seconds': time.perf_counter() - started,
                      'artificialSlack': float(w[-1]),
                      'bestActualViolation': best_violation,
                      'rho': float(w[program.rho_index])})
        if best_violation == 0. and not minimize_rho:
            raise Finished('exact row feasible witness')

    gradient = np.zeros(initial.size)
    gradient[program.rho_index if minimize_rho else -1] = 1.
    if minimize_rho:
        initial[-1] = 0.
    report['counters']['optimizerCalls'] = 1
    _write_new_json(Path(args.output_dir) / 'optimizer-started.json', {
        'optimizerCalls': 1, 'method': 'SLSQP', 'target': target,
        'deadlineSeconds': args.deadline_seconds,
        'savedStepSha256': file_sha256(step_path)})
    try:
        result = minimize(lambda w: float(w[program.rho_index] if minimize_rho
                                         else w[-1]), initial, jac=lambda w: gradient,
                          method='SLSQP', bounds=bounds + [
                              (0., 0.) if minimize_rho else (0., None)],
                          constraints={'type': 'ineq', 'fun': constraints,
                                       'jac': constraint_jacobian},
                          callback=callback,
                          options={'maxiter': 20000, 'ftol': 1e-12})
        termination = {'status': int(result.status), 'message': str(result.message),
                       'success': bool(result.success), 'iterations': int(result.nit)}
    except (Finished, TimeoutError) as error:
        termination = {'message': str(error), 'success': False}
    elapsed = time.perf_counter() - started
    if exact_events is not None:
        exact_events.deadline = None
    x = best[:-1]
    z = inputs['radius'] * x[:program.column_count]
    independent = _independent_target_rows(
        inputs['model'], inputs['radius'], z, float(x[program.rho_index]),
        inputs['jacobian'], inputs['baselineResidual'], anchor_z=anchor)
    values = {row['id']: row['value'] for row in independent}
    agreement = max(abs(values[row.row_id] - value)
                    for row, value in zip(program.rows, program.values(x)))
    bound_ok = all(lo <= value <= hi for value, (lo, hi) in zip(x, bounds))
    metrics = cm.reduced_coupled_joint_closure_metrics(inputs['model'], z)
    baseline = cm.reduced_coupled_joint_closure_metrics(inputs['model'], anchor)
    if exact_events is not None:
        def exact_max(point):
            sample_x = np.r_[point / program.radius, 0.]
            return max(-row.value(sample_x) for row in program.rows
                       if row.family == 'epigraph_branch')
        metrics['eventBranchMax'] = exact_max(z)
        baseline['eventBranchMax'] = exact_max(anchor)
    experiment_screen = _joint_experiment_screen(
        baseline['rightHeadingDegrees'], metrics['rightHeadingDegrees'],
        baseline['eventBranchMax'], metrics['eventBranchMax'], target=target)
    progress = experiment_screen['passed']
    original_agreement = _verify_saved_agreement(
        inputs, program, z, saved['restorationHSeedDegrees'],
        t=float(x[program.rho_index]), anchor_z=anchor,
        h_seed=saved['restorationHSeedDegrees'])
    if exact_events is not None:
        values = {row['id']: row['normalized']
                  for row in original_agreement['rows']}
        agreement = max(row['normalizedDiff']
                        for row in original_agreement['rows'])
    passed = bool(len(values) == len(program.rows) and agreement <= 1e-9
                  and original_agreement['allRowsFeasibleAtSavedPoint']
                  and original_agreement['allRowsAgreeWithIndependentZSpace']
                  and bound_ok and progress)
    if warm:
        passed = bool(passed and float(x[program.rho_index]) < saved['rho'] - 1e-8
                      and all(row.value(x) >= 0. for row in incumbent_rows))
        report['admittedContinuation'] = {
            'warmStart': x0.tolist(), 'acceptanceAnchorZ': anchor.tolist(),
            'incumbentGuardCount': len(incumbent_rows),
            'originalRadius': inputs['radius'],
            'incumbentNorm': float(np.linalg.norm(incumbent_z)),
            'rhoImprovement': float(saved['rho'] - x[program.rho_index]),
            'usefulModelImprovement': passed}
    # Preserve layout/provenance, never the previous optimizer's certificates,
    # trace or termination (they describe a different point and method).
    step = {key: saved[key] for key in (
        'kind', 'phase', 'radius', 'columnCount', 'programDimension', 't0',
        'restorationAnchorZ', 'restorationHSeedDegrees', 'closureDeficits')}
    step.update(scaledCoefficients=x.tolist(), coefficients=z.tolist(),
                optimizerCalls=1, primalFeasible=passed,
                rho=float(x[program.rho_index]),
                solverMethod='SLSQP', solverTermination=termination,
                wallSeconds=elapsed, objective=('minimize_common_normalized_rho'
                    if minimize_rho else 'minimize_artificial_violation'),
                sourceSavedStepSha256=file_sha256(step_path),
                status='direct_target_ready' if passed else 'direct_target_failed')
    if report.get('vectorErrorReserve'):
        step['vectorErrorEvidenceSha256'] = report['vectorErrorReserve']['evidenceSha256']
    if exact_events is not None:
        step['exactEventConstraints'] = True
    _write_new_json(Path(args.output_dir) / 'joint-closure-step.json', step)
    _write_new_json(Path(args.output_dir) / 'trace.json', trace)
    _write_new_json(Path(args.output_dir) / 'trial-checkpoints.json', checkpoints)
    report['directTarget'] = {
        'passed': passed, 'target': target, 'seconds': elapsed,
        'termination': termination, 'bestActualNormalizedViolation': best_violation,
        'independentWorstRows': sorted(
            [{'id': key, 'value': value} for key, value in values.items()],
            key=lambda row: row['value'])[:12],
        'allIndependentRows': values, 'boundsPassed': bound_ok,
        'rowAgreementMaxError': agreement, 'rowCount': len(values),
        'baselineMetrics': baseline, 'resultMetrics': metrics,
        'bothDeficitsReducedAtLeastTenPercent': bool(progress),
        'experimentScreen': experiment_screen,
        'originalGuardAgreement': original_agreement,
        'artificialSlack': float(best[-1]), 'bounds': bounds,
        'sourceScriptSha256': file_sha256(Path(__file__))}
    report['status'] = step['status']
    if exact_events is not None:
        report['exactEventStats'] = dict(exact_events.stats)
        _write_new_json(Path(args.output_dir) / 'selected-exact-vectors.json', {
            'coefficients': z.tolist(), 'anchorZ': anchor.tolist(),
            'candidate': exact_events.samples(z)['raw'],
            'anchor': exact_events.samples(anchor)['raw']})
        selected_payload, selected_serialization = _serialize_saved_candidate(
            inputs, context, context['q0'] + inputs['basis'] @ z)
        _write_new_json(Path(args.output_dir) / 'selected-candidate.json', {
            'candidatePayload': selected_payload, 'serialization': selected_serialization,
            'producer': _identity_report(inputs), 'savedStepSha256': file_sha256(
                Path(args.output_dir) / 'joint-closure-step.json')})
        if passed and (warm or 'deadline' not in termination['message']):
            # Actual fixed/no-new-event screen precedes the one all25 call.
            actual = _actual_event_comparison(
                context['sink'], context['q0'] + inputs['basis'] @ anchor,
                context['q0'] + inputs['basis'] @ z)
            report['prePhysicalExactEvents'] = actual
            if warm:
                q_incumbent = context['q0'] + inputs['basis'] @ incumbent_z
                q_selected = context['q0'] + inputs['basis'] @ z
                incumbent_events = _actual_event_comparison(
                    context['sink'], q_incumbent, q_selected)
                residuals = [np.asarray(context['sink']['residual'](q))
                             for q in (q_incumbent, q_selected)]
                costs = [.5 * float(r @ r) for r in residuals]
                incumbent_ok = (incumbent_events['noGrowthPassed']
                                and incumbent_events['noNewIdentities']
                                and costs[1] <= costs[0])
                report['admittedContinuation']['actualIncumbentGuard'] = {
                    'events': incumbent_events, 'costs': costs,
                    'passed': incumbent_ok}
                if not incumbent_ok:
                    report['status'] = 'stopped_incumbent_regression'
                    return report
            if actual['noGrowthPassed'] and actual['noNewIdentities']:
                physical_args = copy.copy(args)
                physical_args.saved_step = str(Path(args.output_dir) / 'joint-closure-step.json')
                physical_args.output_dir = str(Path(args.output_dir) / 'physical')
                physical = _base_report(physical_args)
                physical = _evaluate_saved(
                    physical_args, inputs, physical, boundary, context=context,
                    exact_events=exact_events, baseline_report=baseline_report)
                physical['counters']['captures'] = 0
                _write_report(Path(physical_args.output_dir), physical)
                report['physicalStatus'] = physical['status']
                report['counters']['full25Validations'] += physical['counters']['full25Validations']
                report['counters']['trials'] += 1
            else:
                report['physicalStatus'] = 'stopped_exact_event_actual_guard'
    if not passed:
        report['failures'].append(
            'strict independent target screen failed; no physical capture or rerun')
    return report


def _load_saved_exact_events(step_path, inputs):
    """Restore the producer's exact event boundary without a live capture."""
    directory = Path(step_path).parent
    fixture_path = directory / 'exact-replay-fixture.json'
    fixture = _load_json(fixture_path, 'exact replay fixture')
    readiness = _load_json(directory / 'exact-readiness.json', 'readiness')
    captured = _load_json(directory / 'exact-context.json', 'exact context')
    identity = fixture['producer']
    if (identity['candidate']['sha256'] != inputs['candidateSha256']
            or identity['solverInput']['sha256'] != inputs['solverInputSha256']
            or identity['artifacts']['model']['sha256'] != inputs['modelSha256']
            or identity['artifacts']['jacobian']['arraySha256'] != inputs['jacobianSha256']
            or sha256_array(fixture['q0']) != captured['q0Sha256']):
        raise ReplayError('frozen exact producer binding mismatch')
    artifact = fixture['fixedRig']
    # FixedRig.__init__ infers/calibrates geometry: deliberately do not call it.
    rig = cm.FixedRig.__new__(cm.FixedRig)
    rig.names = list(artifact['jointNames'])
    rig.parents, rig.order = artifact['parents'], artifact['order']
    rig.root = rig.names.index(fixture['eventContext']['rootJoint'])
    rig.active = [rig.names.index(name) for name in artifact['rotationJointNames']]
    rig.slots = {j: 3 + 3 * i for i, j in enumerate(rig.active)}
    rig.width = 3 + 3 * len(rig.active)
    rig.offsets = np.asarray(artifact['offsets'])
    binding = readiness['serialization']['rig']
    if (sha256_array(rig.offsets) != binding['offsetsSha256']
            or rig.active != binding['activeSlots']
            or rig.parents != binding['parents']
            or sha256_array(fixture['basis']) != inputs['basisSha256']):
        raise ReplayError('frozen FK or basis binding mismatch')
    execution = cm.ReducedExecutionContext(
        fixture['q0'], fixture['eventContext'],
        source_identity=inputs['solverInputSha256'],
        configuration={'coordinateWidth': rig.width,
                       'frameCount': len(artifact['coordinates']),
                       'basisSha256': inputs['basisSha256'],
                       'radius': fixture['producer']['radius'],
                       'modelSha256': inputs['modelSha256'],
                       'jacobianSha256': inputs['jacobianSha256']},
        deadline=None, mode='frozen')
    reference = execution.event_context
    def exact(q, positions=None):
        return cm.exact_intra_clip_signed_vectors(
            rig, q, reference, positions)
    exact.directional_batch = lambda q, positions: cm.exact_intra_clip_directional_vectors(
        rig, q, reference, positions)
    provider = cm.ExactEventVectors(
        inputs['model'], event_signed_vectors=exact, q0=execution.coordinates,
        basis=fixture['basis'], step=1e-6)
    provider.frozen_rig = rig
    provider.execution_context = execution
    probe = provider.samples(fixture['probeZ'])['raw']
    if _canonical_sha256(probe) != _canonical_sha256(
            readiness['independentProductionVectors']):
        raise ReplayError('frozen production replay differs from captured nonzero point')
    return provider, fixture


def _accepted_checkpoint(directory, inputs, *, complete=False, configuration=None):
    """Publish a manifest last; an interrupted refresh never looks reusable."""
    directory = Path(directory)
    candidate = _load_json(directory / 'validated-candidate.json', 'accepted candidate')
    measured = _load_json(directory / 'immutable25-report.json', 'accepted report')
    q = np.asarray(candidate['fixedRig']['coordinates'], dtype=float).reshape(-1)
    if (not np.all(np.isfinite(q))
            or measured.get('outputPoseDigest') != pose_digest(candidate)
            or measured.get('immutableCandidateUnchanged') is not True
            or measured.get('fitSourceEvidenceDigest')
            != cm.controlled_motion_fit_source_evidence_digest(candidate)):
        raise ReplayError('checkpoint pose/report identity mismatch')
    if not configuration or 'eventContext' not in configuration:
        raise ReplayError('checkpoint requires the complete execution configuration')
    execution = cm.ReducedExecutionContext(
        q, configuration['eventContext'], source_identity=inputs['solverInputSha256'],
        configuration={**configuration,
                       'coordinateWidth': len(candidate['fixedRig']['coordinates'][0]),
                       'frameCount': len(candidate['frames'])},
        deadline=None, mode='frozen')
    paths = ['validated-candidate.json', 'immutable25-report.json',
             'selected-candidate.json', 'actual-candidate-guards.json']
    if complete:
        model = _load_json(directory / 'refreshed-model.json', 'checkpoint model')
        with np.load(directory / 'refreshed-operators.npz') as operators:
            if (not np.array_equal(operators['origin'], q)
                    or not np.array_equal(operators['basis'], inputs['basis'])
                    or operators['jacobian'].shape != (
                        operators['residual'].size, inputs['basis'].shape[1])
                    or not np.all(np.isfinite(operators['residual']))
                    or not np.all(np.isfinite(operators['jacobian']))
                    or model['sequentialDomain']['originCoordinatesSha256'] != sha256_array(q)):
                raise ReplayError('checkpoint model/operators do not bind exact accepted coordinates')
        paths += ['refreshed-model.json', 'refreshed-operators.npz']
    receipt = {
        'complete': complete, 'modelState': 'complete' if complete else 'incomplete',
        'poseDigest': pose_digest(candidate), 'coordinatesSha256': sha256_array(q),
        'sourceInputSha256': inputs['solverInputSha256'],
        'sourceEvidenceDigest': cm.controlled_motion_fit_source_evidence_digest(candidate),
        'configuration': configuration,
        'executionContext': execution.snapshot,
        'files': {name: file_sha256(directory / name) for name in paths},
    }
    _write_new_json(directory / ('checkpoint-complete.json' if complete
                                 else 'checkpoint-incomplete.json'), receipt)
    return receipt


def _verify_accepted_checkpoint(directory, inputs):
    directory = Path(directory)
    receipt = _load_json(directory / 'checkpoint-complete.json', 'complete accepted checkpoint')
    required_files = {'validated-candidate.json', 'immutable25-report.json',
                      'selected-candidate.json', 'actual-candidate-guards.json',
                      'refreshed-model.json', 'refreshed-operators.npz'}
    if (receipt.get('complete') is not True
            or receipt.get('modelState') != 'complete'
            or set(receipt.get('files') or {}) != required_files
            or receipt.get('sourceInputSha256') != inputs['solverInputSha256']):
        raise ReplayError('checkpoint is incomplete or source mismatched')
    for name, digest in receipt['files'].items():
        if file_sha256(directory / name) != digest:
            raise ReplayError('checkpoint artifact changed: ' + name)
    candidate = _load_json(directory / 'validated-candidate.json', 'checkpoint candidate')
    q = np.asarray(candidate['fixedRig']['coordinates'], dtype=float).reshape(-1)
    state = receipt['executionContext']
    execution = cm.ReducedExecutionContext(
        q, state['eventContext'], source_identity=state['sourceIdentity'],
        configuration=state['configuration'], deadline=None, mode='frozen')
    if (receipt.get('poseDigest') != pose_digest(candidate)
            or receipt.get('coordinatesSha256') != sha256_array(q)
            or receipt.get('sourceEvidenceDigest')
            != cm.controlled_motion_fit_source_evidence_digest(candidate)
            or execution.snapshot['sourceIdentity'] != inputs['solverInputSha256']
            or execution.snapshot['configuration']['basisSha256'] != sha256_array(inputs['basis'])):
        raise ReplayError('checkpoint identity differs from accepted candidate')
    return receipt


def _verify_retained_origin_identity(inputs, step_path, candidate, origin,
                                    original_q0, basis, expansion):
    """Check the real serialization boundary before acquiring a live context."""
    provider, _ = _load_saved_exact_events(step_path, inputs)
    context = {'rig': provider.frozen_rig, 'count': len(candidate['frames']),
               'width': provider.frozen_rig.width}
    serialized, _ = _serialize_saved_candidate(inputs, context, origin)
    if pose_digest(serialized) != pose_digest(candidate):
        raise ReplayError('exact retained origin does not serialize to accepted identity')
    reconstructed = original_q0 + basis @ expansion
    np.testing.assert_allclose(origin, reconstructed, rtol=0., atol=1e-14)
    return {'acceptedPoseDigest': pose_digest(candidate),
            'serializedPoseDigest': pose_digest(serialized),
            'exactOriginSha256': sha256_array(origin),
            'algebraOriginSha256': sha256_array(reconstructed),
            'roundtripMaximumError': float(np.max(np.abs(origin - reconstructed))),
            'changedCoordinates': int(np.count_nonzero(origin != reconstructed))}


def _load_exact_origin_refresh(directory, inputs, origin, original_q0, expansion):
    """Fail on missing/stale bindings before the replacement capture."""
    directory = Path(directory)
    old_context = _load_json(directory / 'context.json', 'refresh context')
    model = _load_json(directory / 'origin-model.json', 'complete refresh')
    with np.load(directory / 'origin-operators.npz') as operators:
        if (sha256_array(operators['origin']) != old_context['originSha256']
                or not np.array_equal(operators['q0'], original_q0)
                or not np.array_equal(operators['basis'], inputs['basis'])
                or old_context['source']['solverInput']['sha256'] != inputs['solverInputSha256']
                or not np.array_equal(model['sequentialDomain']['originOriginalZ'], expansion)):
            raise ReplayError('completed refresh provenance mismatch')
        np.testing.assert_allclose(origin, operators['origin'], rtol=0., atol=1e-14)
        numerical_origin = operators['origin'].copy()
    exact_path = directory.parent / 'scalar-operators.npz'
    with np.load(exact_path) as exact:
        if (not np.array_equal(exact['origin'], origin)
                or not np.array_equal(exact['basis'], inputs['basis'])):
            raise ReplayError('correctness operators do not bind exact accepted origin')
        residual, jacobian = exact['residual'].copy(), exact['jacobian'].copy()
    return model, residual, jacobian, numerical_origin, exact_path


def _audit_exact_trials(args, inputs, report):
    """Read fully evaluated saved trials; deserialize FK, never recalibrate it."""
    directory = Path(args.saved_step).parent
    fixture_path = directory / 'exact-replay-fixture.json'
    provider, fixture = _load_saved_exact_events(args.saved_step, inputs)
    artifact = fixture['fixedRig']
    trace = _load_json(directory / 'trace.json', 'trace')
    checkpoint_path = directory / 'trial-checkpoints.json'
    if checkpoint_path.exists():
        trace = list(_load_json(checkpoint_path, 'complete trial checkpoints').values())
    saved = _load_json(Path(args.saved_step), 'saved step')
    anchor = np.asarray(fixture['anchorZ'])
    baseline_heading = cm.reduced_coupled_joint_closure_metrics(
        inputs['model'], anchor)['rightHeadingDegrees']
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        inputs['model'], radius=inputs['radius'],
        residual=inputs['baselineResidual'], jacobian=inputs['jacobian'],
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, restoration_anchor_z=anchor,
        restoration_h_seed=saved['restorationHSeedDegrees'], exact_events=provider)
    def maximum(z):
        x = np.r_[z / program.radius, 0.]
        return max(-row.value(x) for row in program.rows if row.family == 'epigraph_branch')
    baseline_max = maximum(anchor)
    anchor_raw = provider.samples(anchor)['raw']
    def introduced_keys(raw):
        fps = fixture['eventContext']['fps']
        seam = len(artifact['coordinates']) / fps
        tolerance = max(1.5 / fps, 1.5 / raw['evaluationFps'])
        return {(r['joint'], int(r['metricSampleIndex']))
                for r in raw['events'] if r.get('introducedByProcessing') is True
                and r.get('metricSampleIndex') is not None
                and float(r.get('metricTimeSec', 0.)) < seam - tolerance}
    baseline_keys = introduced_keys(anchor_raw)
    baseline_samples = [s for s in anchor_raw['fixedSamples']
                        if (s['joint'], s['metricSampleIndex']) in baseline_keys]
    audited, best = [], None
    for index, trial in enumerate(trace):
        if 'scaledCoefficients' not in trial:
            continue  # Never infer a completed value evaluation from callback/rho.
        x = np.asarray(trial['scaledCoefficients'])
        z = program.radius * x[:program.column_count]
        agreement = _verify_saved_agreement(
            inputs, program, z, program.restoration_h_seed, t=x[-1],
            anchor_z=anchor, h_seed=program.restoration_h_seed)
        bounds_ok = all(lo <= value <= hi for value, (lo, hi) in zip(x, program.bounds()))
        heading = cm.reduced_coupled_joint_closure_metrics(
            inputs['model'], z)['rightHeadingDegrees']
        event_max = maximum(z)
        raw = provider.samples(z)['raw']
        actual_rows = cm.reduced_event_no_growth_violations(
            baseline_samples, raw['fixedSamples'],
            body_scale=anchor_raw['bodyScaleMeters'],
            evaluation_fps=anchor_raw['evaluationFps'])
        new_keys = introduced_keys(raw) - baseline_keys
        screen = _joint_experiment_screen(
            baseline_heading, heading, baseline_max, event_max)
        entry = {
            'traceIndex': index, 'scaledCoefficients': x.tolist(),
            'coefficients': z.tolist(), 'originalStrictScreen': trial,
            'agreement': agreement, 'boundsPassed': bounds_ok, 'screen': screen,
            'exactVectors': raw,
            'actualNoGrowthRows': actual_rows,
            'actualNoGrowthPassed': cm.reduced_event_no_growth_passed(actual_rows),
            'newIdentityKeys': sorted(new_keys),
            'headingDegreesModel': heading, 'eventMaximumExact': event_max,
            'admissibleModelPoint': bool(bounds_ok
                and agreement['allRowsAgreeWithIndependentZSpace']
                and agreement['allRowsFeasibleAtSavedPoint']),
        }
        audited.append(entry)
        if (entry['admissibleModelPoint'] and screen['passed']
                and entry['actualNoGrowthPassed'] and not new_keys
                and (best is None or x[-1] < best['scaledCoefficients'][-1])):
            best = entry
    output = Path(args.output_dir)
    _write_new_json(output / 'all-trials.json', audited)
    _write_new_json(output / 'actual-anchor-caps.json', [
        {'identity': key, **value} for key, value in program.event_caps.items()])
    if best is not None:
        selected = dict(saved)
        selected.update(coefficients=best['coefficients'],
                        scaledCoefficients=best['scaledCoefficients'],
                        rho=best['scaledCoefficients'][-1],
                        primalFeasible=True, status='saved_trial_model_admissible',
                        selectionSource='completed_value_callback_in_original_trace',
                        traceSha256=file_sha256(directory / 'trace.json'),
                        traceIndex=best['traceIndex'])
        _write_new_json(output / 'selected-step.json', selected)
    report['audit'] = {
        'fullyEvaluatedTrials': len(audited),
        'admissibleModelPoints': sum(r['admissibleModelPoint'] for r in audited),
        'usefulModelPoint': best is not None,
        'selectedTraceIndex': None if best is None else best['traceIndex'],
        'fixtureSha256': file_sha256(fixture_path), 'events': provider.stats,
        'capturedNonzeroReplayExact': True,
        'captureCalls': 0, 'optimizerCalls': 0, 'jacobianAcquisitions': 0,
        'liveResidualContextAvailable': False}
    report['status'] = 'saved_trial_audit_complete'
    return report


def _continue_sequential_local(args, inputs, report):
    """Recover one live context and keep it through the conditional final check."""
    from scipy.optimize import minimize

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    readiness_path = Path(args.local_readiness)
    retained = _load_json(readiness_path, 'sequential refresh')
    directory = readiness_path.parent
    for name, digest in retained['artifacts'].items():
        if file_sha256(directory / name) != digest:
            raise ReplayError('refreshed artifact hash mismatch: ' + name)
    radius = float(args.local_radius)
    fresh_continuation = bool(getattr(args, 'fresh_continuation', False))
    # Historical probes certify their historical domain, not the new origin.
    # Fresh-origin probes below must independently certify the requested radius.
    retained_radius = .0075 if fresh_continuation else radius
    contraction = _contract_sequential_domain(retained, retained_radius)
    if not (contraction['boundaryProbePasses']
            and contraction['allAvailableInDomainNonEventRowsPass']):
        raise ReplayError('retained in-domain probes do not support contraction')
    if not 0 < float(args.deadline_seconds or 0) <= 600:
        raise ReplayError('sequential continuation requires <=600s numerical deadline')
    step_path, saved = _load_saved_step(args)
    actual_path = Path(args.expansion_actual_report)
    actual = _load_json(actual_path, 'admitted actual point')
    _admitted_warm_start(saved, actual, step_path, inputs['radius'])
    if (file_sha256(step_path) != retained['savedStepSha256']
            or file_sha256(actual_path) != retained['admissionSha256']):
        raise ReplayError('sequential admitted point differs from refresh')
    with np.load(directory / 'operators.npz') as operators:
        original_q0 = operators['q0'].copy()
        origin = operators['modelOrigin'].copy()
        expansion = operators['expansionZ'].copy()
        anchor_original = operators['acceptanceAnchorZ'].copy()
        if not np.array_equal(operators['basis'], inputs['basis']):
            raise ReplayError('sequential basis changed')
    r = np.load(directory / 'residual.npy')
    J = np.load(directory / 'residual-jacobian.npy')
    fresh = _load_json(directory / 'model-complete.json', 'fresh nonexact model')
    fresh = cm.contract_reduced_sequential_model(fresh, retained_radius)
    contraction = _contract_sequential_domain(retained, retained_radius, model=fresh)
    _write_new_json(output / 'contracted-domain.json', contraction)
    if not contraction['allAvailableInDomainNonEventRowsPass']:
        report['status'] = 'sequential_contracted_probe_disagreement'
        report['sequentialDomain'] = contraction
        return report
    resumed = None
    previous_seconds = 0.
    previous_updates = 0
    fresh_continuation = bool(getattr(args, 'fresh_continuation', False))
    update_limit = 12 if fresh_continuation else 8
    if args.resume_continuation:
        resume_path = Path(args.resume_continuation)
        resumed = _load_json(resume_path, 'accepted continuation')
        previous_updates = int(resumed['acceptedSteps'])
        previous_seconds = float(resumed['numericalSeconds'])
        if not resumed.get('steps') and resumed.get('resumedFrom'):
            # A failed readiness audit still spent numerical time, but did not
            # supersede the previously accepted physical point.
            parent = resumed['resumedFrom']
            parent_path = Path(parent['path'])
            if file_sha256(parent_path) != parent['sha256']:
                raise ReplayError('resume readiness parent receipt changed')
            resumed = _load_json(parent_path, 'preserved readiness parent')
            if int(resumed['acceptedSteps']) != previous_updates:
                raise ReplayError('readiness receipt changed accepted update count')
        if ((not fresh_continuation and
             (not 0 < previous_updates < 8 or not 0 < previous_seconds < args.deadline_seconds))
                or resumed['physicalResult']['sourceSha256'] != inputs['solverInputSha256']
                or resumed['physicalResult']['lostPasses']
                or not resumed['physicalResult']['immutableCandidateUnchanged']
                or not resumed['steps'][-1]['preserved']):
            raise ReplayError('resume requires a source-bound preserved accepted point and remaining budget')
        resume_step = Path(resumed['steps'][-1]['directory'])
        if not fresh_continuation:
            _verify_accepted_checkpoint(resume_step, inputs)
        resume_selected = _load_json(resume_step / 'selected-candidate.json', 'accepted pose')
        resume_guards = _load_json(resume_step / 'actual-candidate-guards.json', 'accepted actual guards')
        resume_validation = _load_json(resume_step / 'immutable25-report.json', 'accepted checks')
        if (not resume_guards['passed']
                or resume_validation['outputPoseDigest'] != pose_digest(resume_selected['candidatePayload'])
                or not resume_validation['immutableCandidateUnchanged']):
            raise ReplayError('resume accepted pose/check binding failed')
        origin = np.asarray(
            resume_selected['candidatePayload']['fixedRig']['coordinates']).reshape(-1)
        if not fresh_continuation:
            with np.load(resume_step / 'refreshed-operators.npz') as operators:
                if (not np.array_equal(operators['q0'], original_q0)
                        or not np.array_equal(operators['basis'], inputs['basis'])):
                    raise ReplayError('resume source/basis changed')
                if not np.array_equal(origin, operators['origin']):
                    raise ReplayError('saved refreshed origin differs from accepted pose')
                r, J = operators['residual'].copy(), operators['jacobian'].copy()
        expansion = np.asarray(resume_selected['totalOriginalZ'])
        if not fresh_continuation:
            fresh = cm.bind_sequential_physical_limits(
                _load_json(resume_step / 'refreshed-model.json', 'saved refreshed model'), fresh)
        report['resumedFrom'] = {'path': str(resume_path), 'sha256': file_sha256(resume_path),
                                 'previousSeconds': previous_seconds,
                                 'previousAcceptedSteps': previous_updates,
                                 'savedModelReused': not fresh_continuation,
                                 'savedJacobianReused': not fresh_continuation}
        for key in ('steps', 'physicalResult', 'lastAcceptedCandidate', 'lastAcceptedReport'):
            if key in resumed:
                report[key] = copy.deepcopy(resumed[key])
        if fresh_continuation:
            previous_seconds, previous_updates = 0., 0
            report['steps'] = []
            _write_new_json(output / 'origin-identity-preflight.json',
                           _verify_retained_origin_identity(
                               inputs, step_path, resume_selected['candidatePayload'],
                               origin, original_q0, inputs['basis'], expansion))
            reuse_directory = getattr(args, 'reuse_origin_refresh', None)
            if reuse_directory:
                reuse_directory = Path(reuse_directory)
                reuse_report = _load_json(reuse_directory / 'run-report.json', 'spent budget')
                previous_seconds = float(reuse_report['numericalSeconds'])
                if not 0. < previous_seconds < args.deadline_seconds:
                    raise ReplayError('no authorized numerical budget remains')
                reused_refresh = _load_exact_origin_refresh(
                    reuse_directory, inputs, origin, original_q0, expansion)
        else:
            _write_new_json(output / 'resumed-model.json', fresh)
    numerical_started = time.perf_counter()
    report['numericalClock'] = {'started': numerical_started, 'priorSeconds': previous_seconds}
    report['acceptedSteps'] = previous_updates
    deadline = numerical_started + float(args.deadline_seconds) - previous_seconds
    context = _capture_context(inputs, deadline - time.perf_counter(),
                               retain_validation=True, numerical_deadline=deadline,
                               origin_coordinates=origin)
    origin = context['executionContext'].coordinates
    report['counters']['captures'] = 1
    sink = context['sink']
    if (not np.array_equal(context['q0'], original_q0)
            or not np.array_equal(context['baseResidual'], inputs['baselineResidual'])):
        raise ReplayError('recovered context changed original source/residual')
    refresh_seconds = 0.
    if fresh_continuation:
        refresh_started = time.perf_counter()
        if reuse_directory:
            # The independent correctness pass already computed all columns at
            # the exact accepted coordinates. Reuse those exact-bound operators,
            # not the ulp-shifted derivative (which is measurably different).
            fresh, r, J, numerical_model_origin, exact_path = reused_refresh
            np.testing.assert_allclose(sink['residual'](origin), r, rtol=0., atol=1e-10)
            refresh_seconds = float(reuse_report['initialRefreshSeconds'])
            _write_new_json(output / 'refresh-reuse-lineage.json', {
                'modelPath': str(reuse_directory / 'origin-model.json'),
                'modelSha256': file_sha256(reuse_directory / 'origin-model.json'),
                'modelNumericalOriginSha256': sha256_array(numerical_model_origin),
                'exactOriginSha256': sha256_array(origin),
                'operatorPath': str(exact_path), 'operatorSha256': file_sha256(exact_path),
                'modelOriginDifferenceMaximum': float(np.max(np.abs(origin - numerical_model_origin))),
                'policy': 'unchanged empirical model; exact-origin scalar residual/J; mandatory zero-point model-agreement check',
                'priorNumericalSeconds': previous_seconds})
        else:
            fresh, refreshed_origin, r, J = cm.reduced_sequential_local_model(
                fresh, model_factory=sink['feasibilityModelFactory'],
                residual=sink['residual'], q0=original_q0, basis=inputs['basis'],
                expansion_z=expansion, radius=radius, deadline=deadline,
                origin_coordinates=origin)
            np.testing.assert_array_equal(origin, refreshed_origin)
            refresh_seconds = time.perf_counter() - refresh_started
        report['initialRefreshSeconds'] = refresh_seconds
        report['counters']['modelBuilds'] += int(not reuse_directory)
        report['counters']['jacobianAcquisitions'] += int(not reuse_directory)
        np.savez(output / 'origin-operators.npz', q0=original_q0, origin=origin,
                 basis=inputs['basis'], residual=r, jacobian=J)
        _write_new_json(output / 'origin-model.json', fresh)
    context['physicalAnchorCoordinates'] = original_q0 + inputs['basis'] @ np.asarray(saved['coefficients'])
    anchor = anchor_original - expansion
    original_provider, frozen_fixture = _load_saved_exact_events(step_path, inputs)
    if _canonical_sha256(sink['eventContext']) != _canonical_sha256(frozen_fixture['eventContext']):
        raise ReplayError('recovered event source/reference/calibration/clock changed')
    provider = cm.ExactEventVectors(
        inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
        q0=origin, basis=inputs['basis'])
    provider.deadline = deadline
    provider.cover_production_domain()
    original_provider.cover_production_domain()
    event_checks = []
    for label, delta in (('origin', np.zeros_like(expansion)), ('run03', anchor)):
        live = provider.samples(delta)['raw']
        frozen = original_provider.samples(expansion + delta)['raw']
        # Addition order differs by roundoff at run03; compare signed vectors
        # in producer units rather than requiring byte-equal floating points.
        frozen_samples = {(s['joint'], int(s['metricSampleIndex'])): s
                          for s in frozen['fixedSamples']}
        for sample in live['fixedSamples']:
            old = frozen_samples[(sample['joint'], int(sample['metricSampleIndex']))]
            for field in ('signedCandidateResidualMeters', 'signedAddedResidualMeters',
                          'signedReferenceResidualMeters'):
                error = float(np.max(np.abs(np.asarray(sample[field]) - old[field])))
                event_checks.append({'point': label, 'joint': sample['joint'],
                                     'sample': sample['metricSampleIndex'],
                                     'field': field, 'error': error,
                                     'passed': error <= cm.reduced_primal_row_tolerance(
                                         float(np.linalg.norm(old[field])) )})
    _write_new_json(output / 'exact-replay-fixture.json', {
        **frozen_fixture, 'q0': origin.tolist(), 'originalQ0': original_q0.tolist(),
        'positions': provider.positions,
        'exactDerivativeStep': provider.step,
        'modelOriginOriginalZ': expansion.tolist(), 'anchorZ': anchor.tolist(),
        'localRadius': radius, 'eventContext': sink['eventContext'],
        'originalSourceSha256': inputs['solverInputSha256'],
        'refreshReadinessSha256': file_sha256(readiness_path)})
    _write_new_json(output / 'context.json', {
        'source': _identity_report(inputs), 'originalQ0Sha256': sha256_array(original_q0),
        'originSha256': sha256_array(origin), 'eventChecks': event_checks,
        'eventContextSha256': _canonical_sha256(sink['eventContext']),
        'baselineActualReportSha256': file_sha256(actual_path),
        'refreshArtifacts': retained['artifacts']})
    cost_limit = float(resume_guards['fullCost'] if resumed else
                       actual['physicalEvaluation']['fullCost']['actual']['candidate'])
    recovered_probes = []
    probe_points = retained['comparisons']
    if resumed:
        direction = np.asarray(resume_selected['localDelta'])
        direction *= radius * .25 / np.linalg.norm(direction)
        probe_points = [{'point': 'zero', 'delta': np.zeros_like(expansion), 'rows': []},
                        {'point': 'local_direction', 'delta': direction, 'rows': []}]
    for point in probe_points:
        delta = np.asarray(point['delta'])
        residual = np.asarray(sink['residual'](origin + inputs['basis'] @ delta)).reshape(-1)
        np.save(output / ('probe-' + point['point'] + '-residual.npy'), residual)
        predicted = r + J @ delta
        actual_cost = .5 * float(residual @ residual)
        predicted_cost = .5 * float(predicted @ predicted)
        error = abs(actual_cost - predicted_cost)
        tolerance = cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * max(1., cost_limit)
        # At zero, exact normalization is mandatory. At nonzero points,
        # require model error to fit inside distance to the immutable cost
        # ceiling: it must not reverse the tested cost-row classification.
        budget = (tolerance if np.linalg.norm(delta) == 0
                  else abs(cost_limit - predicted_cost) + tolerance)
        recovered_probes.append({
            'point': point['point'], 'delta': delta.tolist(),
            'inDomain': bool(np.linalg.norm(delta) <= radius),
            'actualFullCost': actual_cost, 'predictedFullCost': predicted_cost,
            'costError': error, 'costErrorBudget': budget,
            'passed': error <= budget,
            'actualResidualSha256': sha256_array(residual),
            'residualModelErrorNorm': float(np.linalg.norm(residual - predicted)),
            'nonEventRows': point['rows']})
        if np.linalg.norm(delta) == 0 and (
                not np.allclose(residual, r, rtol=0., atol=1e-10)
                or abs(actual_cost - cost_limit) > tolerance):
            recovered_probes[-1]['passed'] = False
        if resumed:
            local_agreement = _sequential_actual_model_agreement(
                fresh, sink['localQuantities'](origin + inputs['basis'] @ delta),
                delta, r, J, residual, cost_limit)
            recovered_probes[-1]['nonEventActualAgreement'] = local_agreement
            # This empirical reserve is a trust signal, not a physical gate.
            # Every retained proposal is still measured by the immutable owner.
            recovered_probes[-1]['modelAgreementWithinReserve'] = local_agreement['passed']
            if (fresh_continuation and reuse_directory and np.linalg.norm(delta) == 0
                    and not local_agreement['passed']):
                raise ReplayError('reused numerical model fails exact-origin agreement')
    _write_new_json(output / 'actual-probes.json', {
        'probes': recovered_probes,
        'costErrorContract': 'error must not reverse cost-row classification at tested nonzero point; zero reproduces actual admitted cost',
        'provisionalDomainOnly': True,
        'residualJacobianSha256': sha256_array(J), 'residualSha256': sha256_array(r)})
    baseline_metrics = actual['physicalEvaluation']['baseline']
    incumbent_metrics = (resume_guards['metrics'] if resumed else
                         actual['physicalEvaluation']['candidate'])
    # Bind the physical starting point to the actual retained artifact, not its
    # summary or the coordinate model's origin alone.
    incumbent_path = (resume_step / 'validated-candidate.json' if resumed else
                      Path(actual['evaluatedCandidate']['path']))
    if not resumed and file_sha256(incumbent_path) != actual['evaluatedCandidate']['sha256']:
        raise ReplayError('retained physical incumbent file hash differs')
    incumbent_payload = _load_json(incumbent_path, 'retained physical incumbent')
    if not resumed:
        incumbent_payload = incumbent_payload['candidatePayload']
    incumbent_report = (resume_validation if resumed else
                       _load_json(actual_path.parent / 'immutable25-report.json',
                                  'retained physical incumbent checks'))
    serialized_origin, _ = _serialize_saved_candidate(inputs, context, origin)
    if (pose_digest(serialized_origin) != pose_digest(incumbent_payload)
            or incumbent_report.get('outputPoseDigest') != pose_digest(incumbent_payload)
            or incumbent_report.get('immutableCandidateUnchanged') is not True
            or incumbent_report.get('checks') != actual['immutable25']['candidate']['checks']):
        raise ReplayError('physical incumbent pose/report binding differs from local origin')
    required_checks = {key for key, value in incumbent_report['checks'].items()
                       if value is True}
    required_checks.update(key for key, value in actual['immutable25']['baseline']['checks'].items()
                           if value is True)
    validation_cache = {}
    if fresh_continuation:
        key = (pose_digest(incumbent_payload),
               cm.controlled_motion_fit_source_evidence_digest(incumbent_payload),
               inputs['solverInputSha256'])
        validation_cache[key] = (copy.deepcopy(incumbent_payload),
                                 copy.deepcopy(incumbent_report))

    def immutable_measure(candidate):
        key = (pose_digest(candidate),
               cm.controlled_motion_fit_source_evidence_digest(candidate),
               inputs['solverInputSha256'])
        if key not in validation_cache:
            if time.perf_counter() >= deadline:
                raise TimeoutError('sequential numerical deadline before validation')
            before = time.perf_counter()
            report['counters']['full25Validations'] += 1
            try:
                validated, measured = sink['validateCandidate'](
                    candidate, deadline=deadline)
            finally:
                _write_new_json(output / ('validation-attempt-%02d.json'
                                          % report['counters']['full25Validations']),
                                sink.get('lastValidationAttempt', {}))
                report.setdefault('numericValidationSeconds', []).append(
                    time.perf_counter() - before)
            validation_cache[key] = (validated, measured)
        return validation_cache[key]

    origin_before_validation = copy.deepcopy(serialized_origin)
    origin_validated, origin_report = immutable_measure(serialized_origin)
    origin_events = _actual_event_comparison(
        sink, context['physicalAnchorCoordinates'], origin)
    origin_cost = recovered_probes[0]['actualFullCost']
    original_cost = actual['physicalEvaluation']['fullCost']['actual']['candidate']
    origin_actual_guards = bool(
        origin_events['noGrowthPassed'] and origin_events['noNewIdentities']
        and origin_cost <= original_cost
        + cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * max(1., original_cost))
    origin_preservation = _sequential_actual_preservation(
        origin_before_validation, origin_validated, origin_report, required_checks,
        actual_guards_passed=origin_actual_guards)
    origin_preserved = origin_preservation['passed']
    _write_new_json(output / 'origin-immutable25.json', {
        'report': origin_report, 'candidatePayload': origin_validated,
        'requiredChecks': sorted(required_checks), 'preserved': origin_preserved,
        'actualPreservation': origin_preservation,
        'fixedAnchorEvents': origin_events, 'actualCost': origin_cost,
        'retainedPoseDigest': pose_digest(incumbent_payload),
        'retainedCandidateSha256': file_sha256(incumbent_path),
        'retainedReportSha256': file_sha256(actual_path.parent / 'immutable25-report.json')})
    if not origin_preserved:
        report['status'] = 'sequential_live_validation_readiness_failed'
        return report
    acceptance = {
        'leftHeadingDegrees': min(baseline_metrics['headingP95Degrees']['left'],
                                  incumbent_metrics['headingP95Degrees']['left']),
        'rightHeadingDegrees': min(baseline_metrics['headingP95Degrees']['right'],
                                   incumbent_metrics['headingP95Degrees']['right']),
        'headingDeficitDegrees': saved['closureDeficits']['headingDegrees'],
        'eventDeficit': saved['closureDeficits']['event'],
        'originalH0': cm._reduced_phase1_heading_state(inputs['model'])['h0Degrees'],
        'fullCost': cost_limit,
        'actualReportSha256': file_sha256(actual_path),
        'normalization': 'unchanged original run03 common-rho deficits',
    }
    model = cm.bind_sequential_exact_events(fresh, inputs['model'], provider, anchor, acceptance)
    accepted_identities = {
        (r['identity']['joint'], int(r['identity']['metricSampleIndex']))
        for r in inputs['model']['eventCeilingConstraints']}
    counterexample_path = Path(args.event_domain_counterexample)
    counterexample = _load_json(counterexample_path, 'retained rejected point')
    replay = {
        'counterexampleSha256': file_sha256(counterexample_path),
        'origin': provider.separate_domain(np.zeros_like(expansion), accepted_identities),
        'counterexample': provider.separate_domain(
            np.asarray(counterexample['totalOriginalZ']) - expansion, accepted_identities)}
    _write_new_json(output / 'domain-replay.json', replay)
    if (not replay['origin']['passed'] or replay['counterexample']['passed']
            or not replay['counterexample']['detectorEquivalent']):
        raise ReplayError('full-domain retained counterexample replay failed')
    _write_new_json(output / 'program-model.json', model)
    local_inputs = dict(inputs, model=model, radius=radius,
                        baselineResidual=r, jacobian=J)
    zero = np.zeros_like(expansion)
    # Actual-origin constants, not the stale old affine rho.
    heading_rho = (incumbent_metrics['headingP95Degrees']['right'] - 15.) / acceptance['headingDeficitDegrees']
    branches = cm.reduced_coupled_joint_closure_deficits(model, anchor)
    event_rho = max(
        (np.linalg.norm(provider.vectors(zero, entry['identity'], entry['branch']))
         - entry['spec']['physicalRightHandSideMeters']) / entry['spec']['floorMeters']
        for entry in branches['branches']) / acceptance['eventDeficit']
    x0 = np.r_[zero, max(0., heading_rho, event_rho)]
    program = cm.ReducedCoupledScaledFeasibilityProgram(
        model, radius=radius, residual=r, jacobian=J, initial_point=x0,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, restoration_anchor_z=anchor,
        restoration_h_seed=saved['restorationHSeedDegrees'], exact_events=provider)
    strict_contracts = [
        {'identity': row.identity, 'branch': row.extra['branch'],
         'contract': row.extra['strictDetectorContract'],
         'originVector': row._affine(x0).tolist(),
         'originInnerMarginMeters': row.extra['effectiveLimit']
         - float(np.linalg.norm(row._affine(x0)))}
        for row in program.rows if row.extra.get('strictDetectorContract')]
    _write_new_json(output / 'strict-domain-contract.json', {
        'logic': 'not introduced = closed gate OR (magnitude <= floor AND vector <= floor)',
        'rows': strict_contracts, 'originFullDomain': provider.samples(zero)['raw'],
        'rowToleranceUnchanged': True,
        'noInteriorRows': [r for r in strict_contracts
                           if r['originInnerMarginMeters'] < 0.]})
    def certificate(x):
        return _verify_saved_agreement(
            local_inputs, program, radius * x[:-1], program.restoration_h_seed,
            t=x[-1], anchor_z=anchor, h_seed=program.restoration_h_seed)
    certificates = []
    for point in recovered_probes:
        if point['inDomain']:
            x = np.r_[np.asarray(point['delta']) / radius, x0[-1]]
            certificates.append({'point': point['point'], 'certificate': certificate(x)})
    readiness = {
        'fullDomainReplay': replay,
        'strictDomainContractsPassed': bool(strict_contracts) and all(
            row['contract']['maxAcceptedNormMeters'] < row['contract']['thresholdMeters']
            for row in strict_contracts),
        'contraction': contraction, 'zeroDeltaWarmStart': x0.tolist(),
        'eventChecksPassed': all(p['passed'] for p in event_checks),
        'actualCostProbesPassed': all(p['passed'] for p in recovered_probes if p['inDomain']),
        'independentRows': certificates,
        'rowCount': len(program.rows),
        'sourceAndAcceptanceUnchanged': True,
    }
    probe_delta = next(np.asarray(p['delta']) for p in recovered_probes
                       if p['inDomain'] and np.linalg.norm(p['delta']) > 0)
    derivative = _exact_event_readiness(
        program, local_inputs, dict(context, q0=origin), probe_delta, output)
    readiness['downstreamDerivative'] = derivative
    readiness['passed'] = bool(
        readiness['eventChecksPassed'] and readiness['actualCostProbesPassed']
        and readiness['strictDomainContractsPassed']
        and derivative['passed']
        and all(p['certificate']['allRowsAgreeWithIndependentZSpace'] for p in certificates)
        # The independently validated physical origin may lie outside an
        # additional conservative inner approximation. Only proposals must
        # satisfy that approximation; origin admission is authoritative23.
        and origin_preserved)
    _write_new_json(output / 'readiness.json', readiness)
    report['sequentialReadiness'] = readiness
    if not readiness['passed']:
        report['status'] = 'sequential_recovery_readiness_failed'
        report['contextLifecycle'] = {
            'captures': 1, 'releasedAfter': 'failed_readiness_no_optimizer',
            'frozenFixture': str(output / 'exact-replay-fixture.json'),
            'programModel': str(output / 'program-model.json'),
            'savedNonEventArtifacts': str(readiness_path),
            'exactEventStats': dict(provider.stats)}
        return report
    # Recenter only after actual preservation in this one live context.
    # No re-entry, source reconstruction, enlarged ball, or reset wall budget.
    accepted_steps = previous_updates
    report['steps'] = copy.deepcopy(resumed['steps']) if resumed and not fresh_continuation else []
    report['status'] = 'sequential_no_useful_gain'
    initial_fresh = copy.deepcopy(fresh)
    pending_directory = Path(args.pending_proposal) if args.pending_proposal else None
    if pending_directory is not None and resumed is None:
        raise ReplayError('a pending proposal requires its accepted continuation')
    try:
        agreeing_steps = 0
        for index in range(previous_updates, update_limit):
            if fresh_continuation and refresh_seconds:
                # Reserve measured refresh time and validation/serialization
                # before starting the next solve; keep the prior complete model.
                provider.deadline = deadline - 1.25 * refresh_seconds - 15.
            provider.check_deadline()
            step_output = output / ('step-%02d' % (index + 1))
            step_output.mkdir()
            best = x0.copy()
            trace = []
            checkpoints = {}

            def values(x):
                nonlocal best
                provider.check_deadline()
                check = certificate(x)
                domain = provider.separate_domain(radius * x[:-1], accepted_identities)
                feasible = (check['allRowsAgreeWithIndependentZSpace']
                            and check['allRowsFeasibleAtSavedPoint'] and domain['passed']
                            and all(lo <= v <= hi for v, (lo, hi) in zip(x, program.bounds())))
                if feasible and x[-1] < best[-1]:
                    best = np.asarray(x).copy()
                    checkpoints['best'] = {
                        'scaledLocalCoefficients': best.tolist(),
                        'certificate': check, 'domain': domain,
                        'exactVectors': provider.samples(radius * x[:-1])['raw']}
                if not feasible:
                    checkpoints['failure'] = {
                        'scaledLocalCoefficients': np.asarray(x).tolist(),
                        'certificate': check, 'domain': domain,
                        'exactVectors': provider.samples(radius * x[:-1])['raw']}
                trace.append({'seconds': time.perf_counter() - numerical_started,
                              **_compact_trial_trace(x, feasible, check, domain)})
                return program.values(x)

            _write_new_json(step_output / 'origin.json', {
                'q': origin.tolist(), 'totalOriginalZ': expansion.tolist(),
                'sourceSha256': inputs['solverInputSha256'],
                'radius': radius, 'warmStart': x0.tolist(), 'deadline': deadline})
            try:
                if pending_directory is not None:
                    pending_step = _load_json(pending_directory / 'selected-step.json',
                                              'pending certified proposal')
                    pending_pose = _load_json(pending_directory / 'selected-candidate.json',
                                              'pending exact pose')
                    trial = np.asarray(pending_step['scaledLocalCoefficients'])
                    values(trial)
                    if not trace[-1]['feasible'] or not np.array_equal(best, trial):
                        raise ReplayError('pending proposal does not pass the current exact model/domain')
                    _write_new_json(step_output / 'pending-provenance.json', {
                        'directory': str(pending_directory),
                        'files': {name: file_sha256(pending_directory / name)
                                  for name in ('selected-step.json', 'selected-candidate.json',
                                               'actual-model-agreement.json', 'trace.json')}})
                    termination = {'success': True, 'message': 'reused certified pending proposal; no optimizer'}
                else:
                    report['counters']['optimizerCalls'] += 1
                    result = minimize(
                        program.objective, x0, jac=program.objective_gradient,
                        method='SLSQP', bounds=program.bounds(),
                        constraints={'type': 'ineq', 'fun': values, 'jac': program.jacobian},
                        options={'maxiter': JOINT_CLOSURE_MAX_ITERATION_SAFETY_CAP,
                                 'ftol': cm.REDUCED_COUPLED_FEASIBILITY_FTOL})
                    termination = {'status': int(result.status), 'message': str(result.message),
                                   'success': bool(result.success)}
            finally:
                _write_new_json(step_output / 'trace.json', trace)
                _write_new_json(step_output / 'trial-checkpoints.json', checkpoints)
                _write_new_json(step_output / 'exact-stats.json', dict(provider.stats))
                provider.deadline = deadline
            if np.array_equal(best[:-1], x0[:-1]):
                report['status'] = 'sequential_actual_stagnation'
                break
            delta = radius * best[:-1]
            total_z = expansion + delta
            q_new = origin + inputs['basis'] @ delta
            selected, serialization = _serialize_saved_candidate(inputs, context, q_new)
            if pending_directory is not None:
                pending_q = np.asarray(
                    pending_pose['candidatePayload']['fixedRig']['coordinates']).reshape(-1)
                if (not np.allclose(pending_q, q_new, rtol=0., atol=1e-14)
                        or not np.allclose(pending_pose['totalOriginalZ'], total_z,
                                           rtol=0., atol=1e-14)):
                    raise ReplayError('pending exact pose differs from its coordinate proposal')
                q_new = pending_q
                selected = pending_pose['candidatePayload']
                serialization = pending_pose['serialization']
                pending_directory = None
            _write_new_json(step_output / 'selected-candidate.json', {
                'candidatePayload': selected, 'serialization': serialization,
                'localDelta': delta.tolist(), 'totalOriginalZ': total_z.tolist()})
            _write_new_json(step_output / 'selected-step.json', {
                'fullDomainSeparation': provider.separate_domain(delta, accepted_identities),
                'scaledLocalCoefficients': best.tolist(), 'localDelta': delta.tolist(),
                'totalOriginalZ': total_z.tolist(),
                'acceptanceAnchorOriginalZ': anchor_original.tolist(),
                'certificate': certificate(best), 'termination': termination,
                'seconds': time.perf_counter() - numerical_started})
            # Detect finite-model disagreement before trusting another ball.
            local_values = sink['localQuantities'](q_new)
            agreement = _sequential_actual_model_agreement(
                fresh, local_values, delta, r, J, sink['residual'](q_new), cost_limit)
            _write_new_json(step_output / 'actual-model-agreement.json', agreement)
            preserved = _evaluate_sequential_candidate(
                inputs, context, actual, origin, q_new, selected, step_output, report,
                immutable_measure=immutable_measure)
            report['steps'].append({
                'directory': str(step_output), 'preserved': preserved,
                'modelAgreementWithinReserve': agreement['passed'],
                'rhoBefore': float(x0[-1]), 'rhoAfter': float(best[-1])})
            if not preserved:
                break
            accepted_steps += 1
            report['acceptedSteps'] = accepted_steps
            report['lastAcceptedCandidate'] = str(step_output / 'validated-candidate.json')
            report['lastAcceptedReport'] = str(step_output / 'immutable25-report.json')
            checkpoint_configuration = {
                'radius': radius, 'phase': cm.REDUCED_COUPLED_JOINT_CLOSURE,
                'deadlineMonotonic': deadline,
                'eventContext': sink['eventContext'],
                'basisSha256': inputs['basisSha256'],
            }
            _accepted_checkpoint(step_output, inputs,
                                 configuration=checkpoint_configuration)
            if report['physicalResult']['admitted']:
                # This exact selected point already owns the final25 receipt.
                report['finalReport'] = str(step_output / 'immutable25-report.json')
                report['finalCandidate'] = str(step_output / 'validated-candidate.json')
                break
            guards = _load_json(step_output / 'actual-candidate-guards.json', 'accepted guards')
            new_heading = guards['metrics']['headingP95Degrees']
            previous_heading = sink['headingP95'](origin)
            if (guards['fullCost'] > cost_limit
                    or not _sequential_actual_progress(
                        previous_heading, new_heading, guards['events'])):
                report['status'] = 'sequential_actual_stagnation'
                break
            origin, expansion = q_new, total_z
            cost_limit = guards['fullCost']
            acceptance.update(leftHeadingDegrees=min(acceptance['leftHeadingDegrees'],
                                                       new_heading['left']),
                              rightHeadingDegrees=new_heading['right'], fullCost=cost_limit)
            if not agreement['passed']:
                # Same halving policy used by the owning fit's trust update;
                # physical limits and actual acceptance remain unchanged.
                previous_radius = radius
                radius *= .5
                report['steps'][-1]['trustContraction'] = {
                    'before': previous_radius, 'after': radius,
                    'reason': 'empirical approximation reserve exceeded; actual23 preserved'}
                agreeing_steps = 0
            else:
                agreeing_steps += 1
                if fresh_continuation and agreeing_steps >= 2 and radius < .0075:
                    previous_radius = radius
                    radius = min(.0075, 2. * radius)
                    agreeing_steps = 0
                    report['steps'][-1]['trustRecovery'] = {
                        'before': previous_radius, 'after': radius,
                        'policy': 'two consecutive actual-preserved model-agreeing steps; factor two; cap .0075'}
            remaining = deadline - time.perf_counter()
            if refresh_seconds and remaining < 1.25 * refresh_seconds + 10.:
                report['status'] = 'sequential_checkpoint_budget_stop'
                break
            provider.check_deadline()
            refresh_started = time.perf_counter()
            refresh_attempt = {'completed': False}
            report['steps'][-1]['refreshAttempt'] = refresh_attempt
            try:
                fresh, refreshed_origin, r, J = cm.reduced_sequential_local_model(
                    initial_fresh, model_factory=sink['feasibilityModelFactory'],
                    residual=sink['residual'], q0=original_q0, basis=inputs['basis'],
                    expansion_z=expansion, radius=radius, deadline=deadline,
                    origin_coordinates=origin)
                refresh_attempt['completed'] = True
            finally:
                refresh_attempt['seconds'] = time.perf_counter() - refresh_started
                refresh_seconds = max(refresh_seconds, refresh_attempt['seconds'])
            report['counters']['modelBuilds'] += 1
            report['counters']['jacobianAcquisitions'] += 1
            # Same coordinate expression as the source model; roundoff only.
            if not np.array_equal(refreshed_origin, origin):
                raise ReplayError('recenter changed physical coordinate identity')
            origin = refreshed_origin
            np.savez(step_output / 'refreshed-operators.npz',
                     q0=original_q0, origin=origin, basis=inputs['basis'], residual=r, jacobian=J)
            _write_new_json(step_output / 'refreshed-model.json', fresh)
            _accepted_checkpoint(step_output, inputs, complete=True,
                                 configuration=checkpoint_configuration)
            report['lastCompleteCheckpoint'] = str(step_output / 'checkpoint-complete.json')
            report['steps'][-1]['refreshSeconds'] = time.perf_counter() - refresh_started
            if index == update_limit - 1:
                report['status'] = 'sequential_accepted_update_limit'
                break
            provider = cm.ExactEventVectors(
                inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
                q0=origin, basis=inputs['basis'])
            provider.deadline = deadline
            provider.cover_production_domain()
            anchor = anchor_original - expansion
            model = cm.bind_sequential_exact_events(
                fresh, inputs['model'], provider, anchor, acceptance)
            local_inputs = dict(inputs, model=model, radius=radius, baselineResidual=r, jacobian=J)
            branches = cm.reduced_coupled_joint_closure_deficits(model, anchor)
            event_rho = max(0., max(
                (np.linalg.norm(provider.vectors(zero, entry['identity'], entry['branch']))
                 - entry['spec']['physicalRightHandSideMeters']) / entry['spec']['floorMeters']
                for entry in branches['branches'])) / acceptance['eventDeficit']
            heading_rho = max(0., new_heading['right'] - 15.) / acceptance['headingDeficitDegrees']
            x0 = np.r_[zero, max(heading_rho, event_rho)]
            program = cm.ReducedCoupledScaledFeasibilityProgram(
                model, radius=radius, residual=r, jacobian=J, initial_point=x0,
                phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, restoration_anchor_z=anchor,
                restoration_h_seed=saved['restorationHSeedDegrees'], exact_events=provider)
            _write_new_json(step_output / 'next-program-model.json', model)
            check = certificate(x0)
            _write_new_json(step_output / 'recenter-certificate.json', check)
            if not check['allRowsAgreeWithIndependentZSpace']:
                report['status'] = 'sequential_recenter_not_feasible'
                break
    except (TimeoutError, ValueError, ReplayError) as error:
        report['status'] = 'sequential_stopped'
        report['stopError'] = '%s: %s' % (type(error).__name__, error)
    report['acceptedSteps'] = accepted_steps
    if report.get('lastAcceptedReport'):
        report['finalReport'] = report['lastAcceptedReport']
        report['finalCandidate'] = report['lastAcceptedCandidate']
        report['finalPromoted'] = bool(report['physicalResult']['admitted'])
    report['numericalSeconds'] = previous_seconds + time.perf_counter() - numerical_started
    report['contextLifecycle'] = {
        'captures': 1, 'releasedAfter': report['status'],
        'exactEventStats': dict(provider.stats)}
    return report


def _direct_policy_program(fresh, original, provider, anchor, acceptance,
                           radius, residual, jacobian, h_seed, failed,
                           *, redistribute):
    """Bind the exact provider at the actual downstream program boundary."""
    model = cm.bind_sequential_exact_events(fresh, original, provider, anchor, acceptance)
    program = cm.ReducedCoupledScaledFeasibilityProgram.nonlinear_program(
        model, radius=radius, residual=residual, jacobian=jacobian,
        phase=cm.REDUCED_COUPLED_JOINT_CLOSURE, exact_events=provider,
        restoration_anchor_z=anchor, restoration_h_seed=h_seed)
    rows = program.direct_policy_rows(failed, redistribute_failed=redistribute)
    left_limit = 15. if redistribute else acceptance['leftHeadingDegrees']
    return program, rows, left_limit


def _direct_policy_trial(program, rows, left_limit, provider, origin, basis,
                         y, sink, failed):
    """Shared live/frozen value boundary; no affine physical row substitution."""
    provider.check_deadline()
    q = origin + basis @ (program.radius * y)
    quantities = sink['localQuantities'](q)
    residual = np.asarray(sink['residual'](q)).reshape(-1)
    values = program.nonlinear_values(
        np.r_[y, 0.], rows, quantities, residual, left_heading_limit=left_limit)
    if not np.all(np.isfinite(values)):
        raise ReplayError('nonfinite actual nonlinear constraint values')
    domain = provider.separate_domain(program.radius * y, failed)
    return {'y': y.copy(), 'q': q, 'quantities': quantities,
            'residual': residual, 'values': values, 'domain': domain}


def _surface_restoration_origin(path, incumbent, q0, basis):
    """Bind an unpromoted, immutable all-but-playback candidate to its source."""
    path = Path(path)
    candidate = _load_json(path, 'provisional surface origin')
    measured = _load_json(path.parent / 'immutable25-report.json', 'provisional actual25')
    proof = _load_json(path.parent / 'best-proof.json', 'provisional actual constraints')
    if (pose_digest(candidate) != measured['outputPoseDigest']
            or any(v is not True for k, v in measured['checks'].items() if k != 'playback')
            or measured['checks'].get('playback') is not False
            or proof['domain']['severeIdentities']
            or any(v > 15. for v in proof['quantities']['heading'].values())
            or cm.controlled_motion_fit_source_evidence_digest(candidate)
            != cm.controlled_motion_fit_source_evidence_digest(incumbent)):
        raise ReplayError('surface origin is not the exact source-bound provisional24')
    with np.load(path.parent / 'best.npz') as archive:
        q, expansion = archive['q'].copy(), archive['totalOriginalZ'].copy()
    np.testing.assert_array_equal(q, np.asarray(candidate['fixedRig']['coordinates']).reshape(-1))
    np.testing.assert_allclose(q0 + basis @ expansion, q, rtol=0., atol=1e-14)
    return candidate, measured, q, expansion


def _nonlinear_closure(args, inputs, report, context, summary, checks, fresh,
                       origin, basis, r, J, expansion, anchor, acceptance,
                       saved, failed, deadline):
    """Closure-sized actual feasibility; no monotonic composite-cost proxy.

    Keep actual contact/temporal limits, heading, height and all detector
    identities. Only the initially failing targets own artificial slack.
    Original25 and immutable source ownership remain the final authority.
    """
    from scipy.optimize import minimize

    output = Path(args.output_dir) / 'closure'
    output.mkdir()
    sink = context['sink']
    surface_path = getattr(args, 'surface_restoration', None)
    surfaces = None
    if surface_path:
        provisional = _load_json(Path(surface_path), 'unpromoted surface restoration origin')
        np.testing.assert_array_equal(
            origin, np.asarray(provisional['fixedRig']['coordinates']).reshape(-1))
        surfaces = cm.ProductionSurfaceConstraints(provisional)
        _write_new_json(output / 'provisional-origin.json', dict(
            path=str(surface_path), sha256=file_sha256(Path(surface_path)),
            poseDigest=pose_digest(provisional), accepted=False,
            policy='restore surface feasibility; all existing heading/event/physical rows hard'))
    radius = args.local_radius
    zero = np.zeros(basis.shape[1])
    provider = cm.ExactEventVectors(
        inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
        q0=origin, basis=basis)
    provider.deadline = deadline - 15.
    sink['setNumericalDeadline'](deadline - 15.)
    provider.cover_production_domain()
    program, all_rows, _ = _direct_policy_program(
        fresh, inputs['model'], provider, anchor, acceptance, radius, r, J,
        saved['restorationHSeedDegrees'], failed, redistribute=True)
    rows = [row for row in all_rows if row.family in (
        'contact', 'temporal', 'height', 'heading_left', 'heading_right_closure')]
    # Empirical affine-model reserves are not physical caps. Actual values are
    # evaluated at every trial, so use the owning producer's physical limits.
    for row in rows:
        if row.family in ('contact', 'temporal'):
            row.denominator = row.extra['physicalLimit'] ** 2 * (
                row.extra.get('sampleCount', 1) if row.family == 'temporal' else 1)
    ids = [row.row_id for row in rows] + [
        'detector:%s:%s' % (p['joint'], p['metricSampleIndex']) for p in provider.positions]
    failed_set = set(map(tuple, failed))
    elastic = np.asarray([row.family == 'heading_right_closure' for row in rows] + [
        (p['joint'], p['metricSampleIndex']) in failed_set for p in provider.positions])
    if surfaces is not None:
        ids.extend(surfaces.ids)
        elastic = np.zeros(len(ids), dtype=bool)
    cache, trace, derivative_cache = {}, [], {}
    best, best_score, last = None, float('inf'), None
    started = time.perf_counter()

    def scalar(y, quantities):
        return program.nonlinear_values(np.r_[y, 0.], rows, quantities, r,
                                        left_heading_limit=15.)

    def evaluate(y):
        nonlocal best, best_score, last
        provider.check_deadline()
        key = np.asarray(y).tobytes()
        if key in cache:
            return cache[key]
        q = origin.copy() if not np.any(y) else origin + basis @ (radius * y)
        quantities = sink['localQuantities'](q)
        events = provider.closure_constraints(radius * y)
        values = np.r_[scalar(y, quantities), events,
                       surfaces(q) if surfaces is not None else np.empty(0)]
        domain = provider.separate_domain(radius * y, failed)
        if not domain['detectorEquivalent'] or not np.all(np.isfinite(values)):
            raise ReplayError('nonlinear full-domain detector equivalence failed')
        if not np.array_equal(events < 0., np.asarray([
                (p['joint'], p['metricSampleIndex']) in set(map(tuple, domain['severeIdentities']))
                for p in provider.positions])):
            raise ReplayError('closure union disagrees with production detector')
        entry = dict(y=y.copy(), q=q, quantities=quantities, values=values, domain=domain)
        cache.clear()
        cache[key] = entry
        last = entry
        hard = max(0., -float(np.min(values[~elastic])))
        deficit = max(0., -float(np.min(values)))
        if hard <= 1e-9 and domain['passed'] and np.linalg.norm(y) <= 1. + 1e-9:
            if deficit < best_score:
                best, best_score = entry, deficit
        trace.append(dict(seconds=time.perf_counter() - started, hardViolation=hard,
                          deficit=deficit, norm=float(np.linalg.norm(y)),
                          heading=quantities['heading'], events=len(domain['severeIdentities']),
                          newEvents=len(domain['newIdentities'])))
        return entry

    initial = evaluate(zero)
    if surfaces is not None:
        # Phase I may restore only surfaces already violated at this diagnostic
        # origin. Contact, heading and clear event rows never borrow that slack.
        elastic[-len(surfaces.ids):] = initial['values'][-len(surfaces.ids):] < 0.
        best, best_score = None, float('inf')
        cache.clear()
        initial = evaluate(zero)
    scales = np.where(elastic, np.maximum(-initial['values'], 1e-8), 1.)

    # Strict production predicates need a numerical interior, not a tolerance
    # that admits a slightly negative event margin. This is a solver roundoff
    # reserve; the physical caps and the final detector are unchanged.
    interior = 100. * np.sqrt(np.finfo(float).eps)

    def values(w):
        return evaluate(w[:-1])['values'] / scales - interior + w[-1] * elastic

    def derivative(w):
        y = w[:-1]
        key = np.asarray(y).tobytes()
        if key in derivative_cache:
            return derivative_cache[key].copy()
        entry = evaluate(y)
        step = cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP
        matrix = np.empty((len(rows), len(y)))
        for column in range(len(y)):
            provider.check_deadline()
            offset = step * basis[:, column]
            plus = sink['localQuantities'](entry['q'] + offset)
            minus = sink['localQuantities'](entry['q'] - offset)
            matrix[:, column] = radius * (scalar(y, plus) - scalar(y, minus)) / (2. * step)
        _, event_matrix = provider.closure_constraints(radius * y, derivative=True)
        matrix = np.vstack((matrix, radius * event_matrix))
        if surfaces is not None:
            _, surface_matrix = cm.residual_directional_jacobian(
                surfaces, entry['q'], basis,
                step=cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP,
                deadline=provider.deadline)
            matrix = np.vstack((matrix, radius * surface_matrix))
        np.savez(output / 'latest-derivatives.npz', q=entry['q'], y=y,
                 values=entry['values'], constraintJacobian=matrix)
        report['counters']['jacobianAcquisitions'] += 1
        result = np.column_stack((matrix / scales[:, None], elastic))
        derivative_cache.clear()
        derivative_cache[key] = result
        return result.copy()

    _write_new_json(output / 'policy.json', dict(
        rows=ids, elastic=elastic.tolist(), scales=scales.tolist(), radius=radius,
        physicalRows=[dict(id=row.row_id, denominator=getattr(row, 'denominator', None),
                           extra=row.extra) for row in rows],
        removedSearchProxies=['monotonic composite cost', 'fixed event gate state',
                              'empirical affine-model reserves', 'left heading monotonicity',
                              'individual already-failed event monotonicity'],
        preserved='original25, actual physical limits, source, complete no-new event domain',
        target='all580 detector margins nonnegative and both headings <=15',
        source=_identity_report(inputs), originSha256=sha256_array(origin)))
    seed = zero
    if args.closure_start:
        seed_path = Path(args.closure_start)
        with np.load(seed_path) as archive:
            seed = archive['y'].copy()
            np.testing.assert_array_equal(origin + basis @ (radius * seed), archive['q'])
        bound = _load_json(seed_path.parent / 'validated-candidate.json', 'rejected closure candidate')
        np.testing.assert_array_equal(
            origin + basis @ (radius * seed),
            np.asarray(bound['fixedRig']['coordinates']).reshape(-1))
        _write_new_json(output / 'seed-binding.json', dict(
            path=str(seed_path), sha256=file_sha256(seed_path),
            candidateSha256=file_sha256(seed_path.parent / 'validated-candidate.json'),
            accepted=False, reason='corrected nonzero boundary replay; not an accepted incumbent'))
    seed_entry = evaluate(seed)
    if args.closure_start:
        measured_seed = _load_json(
            Path(args.closure_start).parent / 'immutable25-report.json', 'rejected actual25')
        actual_stationary = max(np.linalg.norm(item['vector'])
                                for item in seed_entry['quantities']['contact']
                                if item['identity']['mode'] == 'stationary')
        validator_stationary = measured_seed['contactConstraintEvidence'][
            'nativeMaterialProof']['raw']['metrics']['keyframeStationaryMaximumErrorMeters']
        same_pose = measured_seed['outputPoseDigest'] == pose_digest(bound)
        agreement = bool(same_pose and abs(actual_stationary - validator_stationary) < 1e-12)
        _write_new_json(output / 'nonzero-contact-validator-agreement.json', dict(
            passed=agreement, samePose=same_pose, poseDigest=pose_digest(bound),
            callbackMeters=float(actual_stationary), validatorMeters=validator_stationary,
            limitMeters=cm.KEYFRAME_CONTACT_LIMIT_METERS,
            clock='raw keyframe', units='meters', aggregation='maximum stationary vector norm',
            contacts=seed_entry['quantities']['contact']))
        if not agreement:
            raise ReplayError('corrected nonzero material callback differs from same-candidate validator')
    seed_values = seed_entry['values'] / scales
    w0 = np.r_[seed, (max(0., -float(np.min(seed_values[elastic]))) + interior
                     if np.any(elastic) else 0.)]
    jac0 = derivative(w0)
    direction = np.arange(1., len(zero) + 1.)
    direction[::2] *= -1.
    direction /= np.linalg.norm(direction)
    epsilon = 1e-6
    numerical = (values(w0 + np.r_[epsilon * direction, 0.])
                 - values(w0 - np.r_[epsilon * direction, 0.])) / (2. * epsilon)
    predicted = jac0[:, :-1] @ direction
    allowed = 1e-4 + 2e-3 * np.maximum(np.abs(numerical), np.abs(predicted))
    ready = bool(np.all(np.abs(numerical - predicted) <= allowed))
    _write_new_json(output / 'readiness.json', dict(
        passed=ready, maxRatio=float(np.max(np.abs(numerical - predicted) / allowed)),
        fullDomain=provider.stats['domainIdentities'],
        derivativeStep=cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP,
        directionalStep=epsilon, direction=direction.tolist(),
        rows=[dict(id=identity, predicted=float(p), actual=float(a),
                   scale=float(scale), allowed=float(tolerance),
                   ratio=float(abs(a-p)/tolerance))
              for identity, p, a, scale, tolerance in
              zip(ids, predicted, numerical, scales, allowed)]))
    if not ready:
        raise ReplayError('closure actual directional readiness failed')
    report['counters']['optimizerCalls'] += 1
    termination = {}
    try:
        result = minimize(
            lambda w: float(w[-1]),
            w0, jac=lambda w: np.r_[zero, 1.],
            method='SLSQP', bounds=[(-1., 1.)] * len(zero) + [(0., None)],
            constraints=[{'type': 'ineq', 'fun': values, 'jac': derivative},
                         {'type': 'ineq', 'fun': lambda w: 1. - w[:-1] @ w[:-1],
                          'jac': lambda w: np.r_[-2. * w[:-1], 0.]}],
            options={'maxiter': 100, 'ftol': 1e-10})
        termination = dict(success=bool(result.success), message=str(result.message),
                           iterations=int(result.nit))
        evaluate(result.x[:-1])
    except TimeoutError as error:
        termination = dict(success=False, message=str(error))
    finally:
        provider.deadline = None
        sink['setNumericalDeadline'](deadline)
        _write_new_json(output / 'trace.json', trace)
        for label, entry in (('last', last), ('best', best)):
            if entry is not None:
                np.savez(output / (label + '.npz'), q=entry['q'], y=entry['y'],
                         values=entry['values'], totalOriginalZ=expansion + radius * entry['y'])
                _write_new_json(output / (label + '-proof.json'), dict(
                    quantities=entry['quantities'], domain=entry['domain'],
                    surfaces=surfaces(entry['q'], evidence=True)[1]
                    if surfaces is not None else None,
                    vectors=provider.samples(radius * entry['y'])['raw']))
    if best is None:
        report.update(status='direct_policy_no_hard_feasible_candidate',
                      termination=termination, retainedIncumbent=summary['candidate'],
                      executionPurpose='closure_sized_actual_detector_union')
        return report
    selected = best
    candidate, serialization = _serialize_saved_candidate(inputs, context, selected['q'])
    residual = np.asarray(sink['residual'](selected['q']))
    np.save(output / 'selected-residual.npy', residual)
    _write_new_json(output / 'selected-candidate.json', dict(
        candidatePayload=candidate, serialization=serialization))
    report['counters']['full25Validations'] += 1
    try:
        validated, measured = sink['validateCandidate'](candidate, deadline=deadline)
    finally:
        attempt = sink.get('lastValidationAttempt')
        if attempt is not None:
            _write_new_json(output / 'validation-attempt.json', attempt)
    _write_new_json(output / 'validated-candidate.json', validated)
    _write_new_json(output / 'immutable25-report.json', measured)
    preservation = _sequential_actual_preservation(
        candidate, validated, measured, {k for k, v in checks['checks'].items() if v is True},
        actual_guards_passed=bool(np.min(selected['values']) >= -1e-9))
    closed = bool(preservation['passed'] and all(v is True for v in measured['checks'].values())
                  and not selected['domain']['severeIdentities']
                  and all(v <= 15. for v in selected['quantities']['heading'].values()))
    if surfaces is not None:
        surface_evidence = surfaces(selected['q'], evidence=True)[1]
        actual_shoes = measured['playback']['materialShoes']
        surface_agreement = all(
            abs(surface_evidence['shoes'].get(key, 0.) - actual_shoes.get(key, 0.)) <= 1e-12
            for key in ('maximumSurfacePenetrationMeters', 'maximumFullSoleContactErrorMeters',
                        'maximumSupportSurfaceContactErrorMeters'))
        report['surfaceValidatorAgreement'] = dict(
            passed=surface_agreement, callback=surface_evidence, validator=actual_shoes)
        closed = closed and surface_agreement
    report.update(status='direct_policy_closed' if closed else 'direct_policy_no_closure',
                  termination=termination, physicalResult=preservation,
                  selectedHeading=selected['quantities']['heading'],
                  selectedEvents=len(selected['domain']['severeIdentities']),
                  selectedCost=.5 * float(residual @ residual),
                  retainedIncumbent=summary['candidate'],
                  executionPurpose='closure_sized_actual_detector_union',
                  contextLifecycle={'captures': 1, 'releasedAfter': 'final_actual25'})
    return report


def _direct_policy_comparison(args, inputs, report):
    """One frozen context, two independent direct rho=0 feasibility attempts."""
    from scipy.optimize import minimize

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    summary_path = Path(args.comparison_summary)
    summary = _load_json(summary_path, 'accepted complete summary')
    for key in ('candidate', 'cachedAll25', 'completeModel', 'completeOperators'):
        path = Path(summary[key])
        if file_sha256(path) != summary['fileSha256'][str(path)]:
            raise ReplayError('accepted artifact hash mismatch: ' + key)
    incumbent = _load_json(Path(summary['candidate']), 'accepted candidate')
    checks = _load_json(Path(summary['cachedAll25']), 'accepted checks')
    fresh = _load_json(Path(summary['completeModel']), 'accepted model')
    directory = Path(summary['candidate']).parent
    selected = _load_json(directory / 'selected-candidate.json', 'accepted coordinates')
    selected_step = _load_json(directory / 'selected-step.json', 'accepted step')
    with np.load(summary['completeOperators']) as archive:
        # NPZ reads already own their arrays; copying doubles the peak storage
        # of the retained full residual Jacobian before capture.
        q0, origin, basis, r, J = (archive[k] for k in
                                  ('q0', 'origin', 'basis', 'residual', 'jacobian'))
    np.testing.assert_array_equal(basis, inputs['basis'])
    np.testing.assert_array_equal(
        origin, np.asarray(incumbent['fixedRig']['coordinates']).reshape(-1))
    if (pose_digest(incumbent) != summary['poseDigest']
            or checks['outputPoseDigest'] != summary['poseDigest']
            or checks['immutableCandidateUnchanged'] is not True
            or fresh['sequentialDomain']['originCoordinatesSha256'] != sha256_array(origin)):
        raise ReplayError('accepted exact pose/model/report binding mismatch')
    expansion = np.asarray(selected['totalOriginalZ'])
    anchor = np.asarray(selected_step['acceptanceAnchorOriginalZ']) - expansion
    saved_path, saved = _load_saved_step(args)
    frozen, fixture = _load_saved_exact_events(saved_path, inputs)
    _write_new_json(output / 'retained-origin-proof.json',
                    _verify_retained_origin_identity(
                        inputs, saved_path, incumbent, origin, q0, basis, expansion))
    closure = bool(getattr(args, 'nonlinear_closure', False))
    corrected = bool(args.hard_restoration)
    if closure:
        if corrected or not 0 < args.local_radius <= 1. or not 0 < args.deadline_seconds <= 600:
            raise ReplayError('closure requires its own <=600s budget and explicit radius <=1')
    elif args.local_radius != .03 or not 0 < args.deadline_seconds <= (900 if corrected else 480):
        raise ReplayError('invalid authorized nonlinear domain or numerical budget')
    readiness_trial = None
    if corrected:
        if args.prior_comparison_report or args.finish_arm_b or not args.readiness_trial:
            raise ReplayError('corrected restoration requires its own budget and saved nonzero readiness trial')
        readiness_trial = Path(args.readiness_trial)
        with np.load(readiness_trial / 'latest-complete-derivatives.npz') as artifact:
            retained_derivative = {key: artifact[key].copy() for key in artifact.files}
        retained_row_policy = _load_json(readiness_trial / 'row-policy.json', 'nonzero derivative row policy')
        if retained_row_policy['originSha256'] != sha256_array(origin):
            raise ReplayError('nonzero derivative has another coordinate origin')
    prior_seconds = 0.
    previous_arms = []
    safeguarded = bool(getattr(args, 'feasible_backtracking', False))
    if safeguarded and (not corrected or args.deadline_seconds > 240.):
        raise ReplayError('feasible backtracking requires corrected roles and at most 240 seconds')
    arm_budget = 120. if safeguarded else 720. if corrected else 180.
    if args.prior_comparison_report:
        prior = _load_json(Path(args.prior_comparison_report), 'spent comparison budget')
        if args.finish_arm_b:
            previous_arms = prior.get('arms', [])
            if (prior['counters']['optimizerCalls'] != 1
                    or len(previous_arms) != 1 or previous_arms[0]['label'] != 'A'):
                raise ReplayError('finish B requires exactly one completed A, no B optimizer')
            previous_trace = _load_json(
                Path(args.prior_comparison_report).parent / 'A' / 'trace.json', 'A timing')
            # Old receipt measured from arm setup, not minimize entry. Subtract
            # the first value callback, and explicitly retain this timing gap.
            arm_budget = min(180., previous_arms[0]['optimizerSeconds']
                             - previous_trace[0]['seconds'])
            report['matchingLimitation'] = (
                'A lacked an exact minimize-entry timestamp; B uses A first-value-to-result '
                'exposure proxy, not an exact causal runtime match. Exploratory comparison.')
        elif prior['counters']['optimizerCalls'] != 0 or prior['counters']['captures'] != 1:
            raise ReplayError('replacement only allowed for pre-optimizer capture failure')
        prior_seconds = float(prior['numericalSeconds'])
        report['priorComparison'] = {
            'path': args.prior_comparison_report,
            'sha256': file_sha256(Path(args.prior_comparison_report))}
    if closure and args.closure_start:
        prior_path = Path(args.closure_start).parent.parent / 'run-report.json'
        prior = _load_json(prior_path, 'first closure experiment')
        if prior.get('executionPurpose') != 'closure_sized_actual_detector_union':
            raise ReplayError('closure seed must belong to the first bounded experiment')
        prior_seconds = float(prior['numericalSeconds'])
        report['priorExperiment'] = dict(path=str(prior_path), sha256=file_sha256(prior_path))
    started = time.perf_counter()
    deadline = started + args.deadline_seconds - prior_seconds
    report['numericalClock'] = {'started': started, 'priorSeconds': prior_seconds}
    context = _capture_context(inputs, deadline - time.perf_counter(),
                               retain_validation=True, numerical_deadline=deadline,
                               origin_coordinates=origin)
    origin = context['executionContext'].coordinates
    report['counters']['captures'] = 1
    sink = context['sink']
    if sink.get('activeNumericalDeadline') != deadline:
        raise ReplayError('residual owner did not accept the absolute numerical deadline')
    np.testing.assert_array_equal(q0, context['q0'])
    np.testing.assert_array_equal(inputs['baselineResidual'], context['baseResidual'])
    np.testing.assert_allclose(sink['residual'](origin), r, rtol=0., atol=1e-10)
    if _canonical_sha256(sink['eventContext']) != _canonical_sha256(fixture['eventContext']):
        raise ReplayError('live source/reference/calibration/clock differs')
    radius = args.local_radius
    zero = np.zeros(basis.shape[1])
    baseline_quantities = sink['localQuantities'](origin)
    cost_limit = float(summary['fullCost'])
    if abs(.5 * float(r @ r) - cost_limit) > 1e-9:
        raise ReplayError('actual cost origin mismatch')
    # Discover failed identities from the actual production receipt, not model
    # row names or a fixed count. The complete clear domain remains protected.
    probe = cm.ExactEventVectors(inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
                                q0=origin, basis=basis)
    probe.cover_production_domain()
    failed = probe.separate_domain(zero, set())['severeIdentities']
    frozen_actual = frozen.call(origin, probe.positions)
    live_actual = probe.samples(zero)['raw']
    if _canonical_sha256(frozen_actual) != _canonical_sha256(live_actual):
        raise ReplayError('real retained fixture/live full-domain equality failed')
    _write_new_json(output / 'fixture-equality.json', {
        'passed': True, 'fullDomainSha256': _canonical_sha256(live_actual),
        'failedIdentities': failed, 'sourceSha256': inputs['solverInputSha256']})
    _write_new_json(output / 'exact-replay-fixture.json', {
        **fixture, 'q0': origin.tolist(), 'originalQ0': q0.tolist(),
        'positions': probe.positions, 'modelOriginOriginalZ': expansion.tolist(),
        'eventContext': sink['eventContext']})
    np.savez(output / 'origin-operators.npz', q0=q0, origin=origin, basis=basis,
             residual=r, jacobian=J, expansion=expansion)
    _write_new_json(output / 'origin-model.json', fresh)
    _write_new_json(output / 'context.json', {
        'source': _identity_report(inputs), 'summary': str(summary_path),
        'summarySha256': file_sha256(summary_path), 'poseDigest': summary['poseDigest'],
        'sourceEvidenceDigest': cm.controlled_motion_fit_source_evidence_digest(incumbent),
        'baselineQuantities': baseline_quantities, 'costCeiling': cost_limit,
        'radius': radius, 'targetRho': 0., 'armSeconds': arm_budget,
        'overallDeadline': deadline, 'residualOwnerDeadline': sink['activeNumericalDeadline'],
        'priorNumericalSeconds': prior_seconds,
        'policy': 'only producer-declared actual unclosed target rows are elastic; all physical/cost/clear-domain/remaining preservation rows hard; left<=15',
        'derivatives': 'exact retained-origin derivatives, then actual central differences; no affine feasibility certificate outside old ball'})
    plan = ((('corrected', True),) if corrected else
            (('B', True),) if args.finish_arm_b else (('A', False), ('B', True)))
    if not closure and deadline - time.perf_counter() < len(plan) * arm_budget + 10.:
        raise ReplayError('insufficient remaining budget for planned attempts and final screens')
    acceptance = {
        'leftHeadingDegrees': baseline_quantities['heading']['left'],
        'rightHeadingDegrees': baseline_quantities['heading']['right'],
        'headingDeficitDegrees': saved['closureDeficits']['headingDegrees'],
        'eventDeficit': saved['closureDeficits']['event'],
        'originalH0': cm._reduced_phase1_heading_state(inputs['model'])['h0Degrees'],
        'fullCost': cost_limit}
    if closure:
        if getattr(args, 'surface_restoration', None):
            if args.closure_start or args.deadline_seconds > 600.:
                raise ReplayError('surface restoration requires its own <=600s budget and provisional origin')
            provisional, checks, origin, expansion = _surface_restoration_origin(
                args.surface_restoration, incumbent, q0, basis)
            anchor = np.asarray(selected_step['acceptanceAnchorOriginalZ']) - expansion
            r = np.asarray(sink['residual'](origin))
            report['provisionalOrigin'] = dict(
                path=args.surface_restoration, poseDigest=pose_digest(provisional),
                accepted=False, completeModelJacobian=False)
        return _nonlinear_closure(
            args, inputs, report, context, summary, checks, fresh, origin, basis,
            r, J, expansion, anchor, acceptance, saved, failed, deadline)
    report['arms'] = copy.deepcopy(previous_arms)
    for label, redistribute in plan:
        arm_output = output / label
        arm_output.mkdir()
        arm_started = time.perf_counter()
        arm_deadline = deadline
        provider = cm.ExactEventVectors(
            inputs['model'], event_signed_vectors=sink['eventSignedVectors'],
            q0=origin, basis=basis)
        provider.deadline = arm_deadline
        provider.cover_production_domain()
        program, rows, left_limit = _direct_policy_program(
            fresh, inputs['model'], provider, anchor, acceptance, radius, r, J,
            saved['restorationHSeedDegrees'], failed, redistribute=redistribute)
        _write_new_json(arm_output / 'model.json', program.model)
        _write_new_json(arm_output / 'row-policy.json', {
            'rows': [row.row_id for row in rows], 'leftLimit': left_limit,
            'failedIdentities': failed, 'costCeiling': cost_limit,
            'targetRho': 0., 'originSha256': sha256_array(origin)})
        cache = {}
        trace = []
        best = None
        best_violation = float('inf')
        derivatives = 0
        layout = None
        first_trial_written = False
        first_derivative_written = False

        def evaluate(y):
            nonlocal best, best_violation
            provider.check_deadline()
            key = np.asarray(y).tobytes()
            if key not in cache:
                entry = _direct_policy_trial(
                    program, rows, left_limit, provider, origin, basis, y, sink, failed)
                quantities, residual, values, domain = (
                    entry[k] for k in ('quantities', 'residual', 'values', 'domain'))
                if safeguarded:
                    trial_number = len(trace)
                    np.savez(arm_output / ('trial-%03d.npz' % trial_number),
                             q=entry['q'], y=y, residual=residual, values=values)
                    _write_new_json(arm_output / ('trial-%03d-proof.json' % trial_number), {
                        'quantities': quantities, 'domain': domain,
                        'exactVectors': provider.samples(radius * y)['raw']})
                # Keep one callback cache and one complete best point, not
                # hundreds of full residuals/certificates.
                cache.clear()
                cache[key] = entry
                normalized = (values if layout is None else
                              cm.restoration_constraint_values(layout, values, 0.))
                violation = max(0., -float(np.min(normalized)))
                hard_pass = (layout is None or bool(np.all(
                    normalized[~layout['elastic']] >= -cm.REDUCED_PRIMAL_ROW_ABSOLUTE_FLOOR)))
                in_ball = np.linalg.norm(y) <= 1. + 1e-10
                if (in_ball and domain['passed'] and hard_pass
                        and .5 * float(residual @ residual) <= cost_limit
                        and violation < best_violation):
                    best, best_violation = entry, violation
                trace.append({
                    'seconds': time.perf_counter() - arm_started,
                    'maximumViolation': violation, 'scaledNorm': float(np.linalg.norm(y)),
                    'rightHeading': quantities['heading']['right'],
                    'leftHeading': quantities['heading']['left'],
                    'cost': .5 * float(residual @ residual),
                    'hardFeasible': hard_pass,
                    'newIdentityCount': len(domain['newIdentities']),
                    'introducedEventCount': len(domain['severeIdentities'])})
            return cache[key]

        def constraints(w):
            nonlocal first_trial_written
            entry = evaluate(w[:-1])
            values = cm.restoration_constraint_values(layout, entry['values'], w[-1])
            trace[-1].update(
                artificialSlack=float(w[-1]),
                solverConstraintViolation=max(0., -float(np.min(values))))
            if not first_trial_written and np.linalg.norm(w[:-1]) > 0.:
                first_trial_written = True
                np.savez(arm_output / 'first-trial.npz', q=entry['q'], w=w,
                         residual=entry['residual'], actualValues=entry['values'],
                         solverValues=values)
                _write_new_json(arm_output / 'first-trial-proof.json', {
                    'quantities': entry['quantities'], 'domain': entry['domain'],
                    'exactVectors': provider.samples(radius * w[:-1])['raw']})
            return values

        def derivative(w):
            nonlocal derivatives, first_derivative_written
            provider.check_deadline()
            y = w[:-1]
            entry = evaluate(y)
            x = np.r_[y, 0.]
            # Exact event gradients share their existing batched FK cache.
            matrix = np.asarray([row.gradient(x)[:-1] for row in rows])
            non_event = [i for i, row in enumerate(rows) if row.family in (
                'contact', 'temporal', 'heading_left', 'heading_right_elastic',
                'heading_right_closure', 'height', 'cost_finite_quadratic')]
            if np.linalg.norm(y) != 0.:
                # Complete actual scalar-row central differences. Full residual
                # probes use the already validated bounded batch implementation.
                residual, jac = cm.residual_directional_jacobian(
                    sink['residual'], entry['q'], basis,
                    step=cm.REDUCED_COUPLED_FEASIBILITY_MODEL_STEP, deadline=arm_deadline - 3.)
                step = cm.REDUCED_ACTUAL_CONSTRAINT_DERIVATIVE_STEP
                scalar_rows = [rows[i] for i in non_event
                               if rows[i].family != 'cost_finite_quadratic']
                scalar_indices = [i for i in non_event
                                  if rows[i].family != 'cost_finite_quadratic']
                for column in range(len(y)):
                    provider.check_deadline()
                    plus = sink['localQuantities'](entry['q'] + step * basis[:, column])
                    minus = sink['localQuantities'](entry['q'] - step * basis[:, column])
                    vp = program.nonlinear_values(x, scalar_rows, plus, residual,
                                                   left_heading_limit=left_limit)
                    vm = program.nonlinear_values(x, scalar_rows, minus, residual,
                                                   left_heading_limit=left_limit)
                    matrix[scalar_indices, column] = radius * (vp - vm) / (2. * step)
                for i in non_event:
                    if rows[i].family == 'cost_finite_quadratic':
                        matrix[i] = -radius * (residual @ jac) / cost_limit
                derivatives += 1
                report['counters']['jacobianAcquisitions'] += 1
                np.savez(arm_output / 'latest-complete-derivatives.npz',
                         q=entry['q'], y=y, residual=residual, jacobian=jac,
                         constraintJacobian=matrix)
                if not first_derivative_written:
                    first_derivative_written = True
                    np.savez(arm_output / 'first-nonzero-derivatives.npz',
                             q=entry['q'], y=y, residual=residual, jacobian=jac,
                             constraintJacobian=matrix)
            return cm.restoration_constraint_jacobian(layout, matrix)

        initial = evaluate(zero)
        layout = cm.restoration_row_layout(rows, initial['values'], failed)
        best_violation = max(0., -float(np.min(
            cm.restoration_constraint_values(layout, initial['values'], 0.))))
        _write_new_json(arm_output / 'restoration-layout.json', {
            'rows': [{'id': row.row_id, 'producerRole': row.restoration_role.value,
                      'elastic': bool(layout['elastic'][i]),
                      'scale': float(layout['scales'][i]),
                      'tolerance': float(layout['tolerance'][i])}
                     for i, row in enumerate(rows)],
            'baselineHardFeasible': bool(np.all(
                (initial['values'] + layout['tolerance'])[~layout['elastic']]
                >= -cm.REDUCED_PRIMAL_ROW_ABSOLUTE_FLOOR))})
        if corrected:
            if retained_row_policy['rows'] != [row.row_id for row in rows]:
                raise ReplayError('saved current-point Jacobian row ownership differs')
            np.testing.assert_array_equal(
                origin + basis @ (radius * retained_derivative['y']), retained_derivative['q'])
            readiness = []
            direction = np.arange(1., len(zero) + 1.)
            direction[::2] *= -1.
            direction /= np.linalg.norm(direction)
            step = 1e-5
            for label_point, y, matrix in (
                    ('origin', zero, derivative(np.r_[zero, 1.])),
                    ('retained_nonzero', retained_derivative['y'],
                     cm.restoration_constraint_jacobian(
                         layout, retained_derivative['constraintJacobian']))):
                values = []
                for sign in (1., -1.):
                    point = _direct_policy_trial(
                        program, rows, left_limit, provider, origin, basis,
                        y + sign * step * direction, sink, failed)
                    values.append(cm.restoration_constraint_values(layout, point['values'], 1.))
                numerical = (values[0] - values[1]) / (2. * step)
                predicted = matrix[:, :-1] @ direction
                error = np.abs(numerical - predicted)
                allowed = 1e-5 + 1e-3 * np.maximum(np.abs(numerical), np.abs(predicted))
                readiness.append({
                    'point': label_point, 'passed': bool(np.all(error <= allowed)),
                    'maxAbsoluteError': float(np.max(error)),
                    'worstRatio': float(np.max(error / allowed)),
                    'slackColumnExact': bool(np.array_equal(matrix[:, -1], layout['elastic']))})
            _write_new_json(arm_output / 'actual-derivative-readiness.json', readiness)
            if not all(row['passed'] and row['slackColumnExact'] for row in readiness):
                raise ReplayError('current-point nonlinear derivative readiness failed')
        w0 = np.r_[zero, best_violation + 1e-8]
        gradient = np.r_[zero, 1.]
        optimizer_started = time.perf_counter()
        arm_deadline = min(optimizer_started + arm_budget, deadline - 5.)
        provider.deadline = arm_deadline
        sink['setNumericalDeadline'](arm_deadline)
        _write_new_json(arm_output / 'deadlines.json', {
            'overall': deadline, 'activeArm': arm_deadline,
            'residualOwner': sink['activeNumericalDeadline'],
            'optimizerStarted': optimizer_started, 'exposureCapSeconds': arm_budget,
            'priorNumericalSeconds': prior_seconds})
        if safeguarded:
            report['counters']['feasibleLineSearches'] = 1
        else:
            report['counters']['optimizerCalls'] += 1
        termination = {}
        try:
            if safeguarded:
                with np.load(readiness_trial / 'first-trial.npz') as artifact:
                    proposal = artifact['w'][:-1].copy()
                    retained_values = artifact['actualValues'].copy()
                    retained_q = artifact['q'].copy()
                replay = evaluate(proposal)
                np.testing.assert_array_equal(replay['q'], retained_q)
                np.testing.assert_allclose(replay['values'], retained_values, rtol=0., atol=1e-12)
                origin_matrix = derivative(np.r_[zero, 1.])[:, :-1]
                initial_values = cm.restoration_constraint_values(layout, initial['values'], 0.)
                actual_values = cm.restoration_constraint_values(layout, replay['values'], 0.)
                linear_values = initial_values + origin_matrix @ proposal
                hard = ~layout['elastic']
                _write_new_json(arm_output / 'causal-mechanism.json', {
                    'actualCallbackReplayPassed': True,
                    'derivativeReadiness': readiness,
                    'proposalSource': str(readiness_trial / 'first-trial.npz'),
                    'proposalSourceSha256': file_sha256(readiness_trial / 'first-trial.npz'),
                    'hardFailures': [
                        {'id': rows[i].row_id, 'origin': float(initial_values[i]),
                         'linear': float(linear_values[i]), 'actual': float(actual_values[i])}
                        for i in range(len(rows)) if hard[i] and actual_values[i] < -1e-10],
                    'decision': 'test bounded actual-feasibility backtracking; no infeasibility claim'})
                np.savez(arm_output / 'origin-constraint-derivatives.npz',
                         q=origin, constraintJacobian=origin_matrix,
                         values=initial_values, proposal=proposal)
                point, backtrack_trace = cm.backtrack_hard_feasible_progress(
                    proposal, evaluate, layout)
                _write_new_json(arm_output / 'backtracking-trace.json', backtrack_trace)
                termination = {'success': point is not None,
                               'message': 'actual hard-feasible line search',
                               'iterations': len(backtrack_trace)}
            else:
                result = minimize(
                    lambda w: float(w[-1]), w0, jac=lambda w: gradient,
                    method='SLSQP', bounds=[(-1., 1.)] * len(zero) + [(0., None)],
                    constraints=[
                        {'type': 'ineq', 'fun': constraints, 'jac': derivative},
                        {'type': 'ineq', 'fun': lambda w: 1. - float(w[:-1] @ w[:-1]),
                         'jac': lambda w: np.r_[-2. * w[:-1], 0.]}],
                    options={'maxiter': JOINT_CLOSURE_MAX_ITERATION_SAFETY_CAP, 'ftol': 1e-10})
                termination = {'success': bool(result.success), 'message': str(result.message),
                               'iterations': int(result.nit)}
        except TimeoutError as error:
            termination = {'success': False, 'message': str(error)}
        finally:
            optimizer_ended = time.perf_counter()
            provider.deadline = None
            sink['setNumericalDeadline'](deadline)
            _write_new_json(arm_output / 'trace.json', trace)
            if cache:
                last = next(iter(cache.values()))
                np.savez(arm_output / 'last-trial.npz', q=last['q'], y=last['y'],
                         residual=last['residual'], values=last['values'])
                _write_new_json(arm_output / 'last-trial-proof.json', {
                    'domain': last['domain'], 'quantities': last['quantities'],
                    'rows': [row.row_id for row in rows],
                    'exactVectors': provider.samples(radius * last['y'])['raw']})
        arm = {'label': label, 'termination': termination,
               'optimizerSeconds': time.perf_counter() - arm_started,
               'optimizerExposureSeconds': optimizer_ended - optimizer_started,
               'optimizerStarted': optimizer_started, 'optimizerEnded': optimizer_ended,
               'exposureCapSeconds': arm_budget,
               'completeRelinearizations': derivatives, 'closed': False}
        if best is not None:
            q = best['q']
            candidate, serialization = _serialize_saved_candidate(inputs, context, q)
            _write_new_json(arm_output / 'selected-candidate.json', {
                'candidatePayload': candidate, 'serialization': serialization,
                'localDelta': (radius * best['y']).tolist(),
                'totalOriginalZ': (expansion + radius * best['y']).tolist()})
            np.save(arm_output / 'selected-actual-residual.npy', best['residual'])
            agreement = _sequential_actual_model_agreement(
                fresh, best['quantities'], radius * best['y'], r, J, best['residual'], cost_limit)
            _write_new_json(arm_output / 'actual-model-agreement.json', agreement)
            # Final exact screen is independent of the optimizer's artificial
            # slack and status; no partial-rho point is admitted.
            heading = best['quantities']['heading']
            domain = best['domain']
            screen = bool(best_violation <= 1e-10 and domain['passed']
                          and not domain['severeIdentities']
                          and all(value <= 15. for value in heading.values())
                          and .5 * float(best['residual'] @ best['residual']) <= cost_limit)
            arm.update(maximumViolation=best_violation, heading=heading,
                       introducedEvents=len(domain['severeIdentities']),
                       cost=.5 * float(best['residual'] @ best['residual']),
                       targetScreen=screen, actual23='not validated: target screen failed')
            _write_new_json(arm_output / 'selected-proof.json', {
                'rows': [{'id': row.row_id, 'family': row.family, 'value': float(value)}
                         for row, value in zip(rows, best['values'])],
                'domain': domain, 'quantities': best['quantities'],
                'exactVectors': provider.samples(radius * best['y'])['raw'],
                'targetScreen': screen})
            if screen or (corrected and best_violation < 1. - 1e-6):
                report['counters']['full25Validations'] += 1
                validated, measured = sink['validateCandidate'](candidate, deadline=deadline)
                _write_new_json(arm_output / 'immutable25-report.json', measured)
                _write_new_json(arm_output / 'validated-candidate.json', validated)
                preservation = _sequential_actual_preservation(
                    candidate, validated, measured,
                    {k for k, v in checks['checks'].items() if v is True},
                    actual_guards_passed=True)
                arm['actual23'] = preservation
                arm['closed'] = bool(screen and preservation['passed']
                                     and all(v is True for v in measured['checks'].values()))
        arm['seconds'] = time.perf_counter() - arm_started
        arm['exactEventStats'] = dict(provider.stats)
        _write_new_json(arm_output / 'result.json', arm)
        report['arms'].append(arm)
    report['status'] = ('direct_policy_closed' if any(a['closed'] for a in report['arms'])
                        else 'direct_policy_no_closure')
    report['executionPurpose'] = (
        'actual_hard_feasible_backtracking' if safeguarded else
        'corrected_hard_preservation_restoration' if corrected else
        'direct_policy_comparison')
    report['retainedIncumbent'] = summary['candidate']
    report['contextLifecycle'] = {'captures': 1, 'releasedAfter': report['status']}
    return report


def _compact_trial_trace(x, feasible, certificate, domain):
    """Scalar telemetry only; complete evidence belongs to bounded checkpoints."""
    return {
        'rho': float(x[-1]),
        'scaledCoefficientNorm': float(np.linalg.norm(x[:-1])),
        'feasible': bool(feasible),
        'rowsAgree': bool(certificate['allRowsAgreeWithIndependentZSpace']),
        'rowsFeasible': bool(certificate['allRowsFeasibleAtSavedPoint']),
        'domainPassed': bool(domain['passed']),
        'newIdentityCount': len(domain['newIdentities']),
    }


def _sequential_actual_model_agreement(model, values, delta, r, J, actual_residual, cost_limit):
    rows = []
    for family, actual_family, base, matrix, margin in (
            ('contactConstraints', 'contact', 'c0', 'A', 'marginMeters'),
            ('temporalConstraints', 'temporal', 'v0', 'V', 'margin')):
        actual = {_canonical_sha256(row['identity']): row for row in values[actual_family]}
        for row in model[family]:
            vector = np.asarray(actual[_canonical_sha256(row['identity'])]['vector'])
            predicted = np.asarray(row[base]) + np.asarray(row[matrix]) @ delta
            error = float(np.linalg.norm(vector - predicted) / np.sqrt(row.get('sampleCount', 1)))
            rows.append({'identity': row['identity'], 'error': error,
                         'budget': row[margin], 'passed': error <= row[margin] + 1e-12})
    for row in model['scalarConstraints']:
        identity = row['identity']
        measured = values['heading'][identity['side']] if identity['family'] == 'heading' else values['height']
        predicted = row['g0'] + np.asarray(row['G']) @ delta
        error = abs(float(measured - predicted))
        rows.append({'identity': identity, 'actual': measured, 'predicted': float(predicted),
                     'error': error, 'budget': row['margin'],
                     'passed': error <= row['margin'] + 1e-12})
    predicted = r + J @ delta
    residual = np.asarray(actual_residual).reshape(-1)
    actual_cost, model_cost = .5 * float(residual @ residual), .5 * float(predicted @ predicted)
    budget = abs(cost_limit - model_cost) + cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE * max(1., cost_limit)
    return {'rows': rows, 'actualCost': actual_cost, 'modelCost': model_cost,
            'costErrorBudget': budget, 'actualResidual': residual.tolist(),
            'passed': all(row['passed'] for row in rows) and abs(actual_cost - model_cost) <= budget}


def _sequential_actual_preservation(candidate, validated, measured, required_checks,
                                    *, actual_guards_passed):
    """One physical admission predicate for origins and accepted intermediates.

    Local approximation reserves are deliberately absent. Callers supply
    independently measured cost/event guards; the authoritative report owns
    contact, temporal, range, source articulation and the other retained gates.
    """
    checks = measured.get('checks') or {}
    lost = sorted(key for key in required_checks if checks.get(key) is not True)
    unchanged = bool(
        measured.get('immutableCandidateUnchanged') is True
        and pose_digest(validated) == pose_digest(candidate)
        and measured.get('outputPoseDigest') == pose_digest(candidate)
        and measured.get('fitSourceEvidenceDigest')
        == cm.controlled_motion_fit_source_evidence_digest(candidate)
        and cm.controlled_motion_fit_source_evidence_digest(validated)
        == cm.controlled_motion_fit_source_evidence_digest(candidate))
    preserved = bool(actual_guards_passed and len(checks) == 25
                     and not lost and unchanged)
    return {'passed': preserved,
            'promotable': bool(preserved and all(value is True for value in checks.values())),
            'lostPasses': lost, 'immutableCandidateUnchanged': unchanged,
            'actualGuardsPassed': bool(actual_guards_passed)}


def _sequential_actual_progress(before_heading, after_heading, events):
    """An already-closed target need not improve below its physical limit."""
    tolerance = cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE
    limit = cm.REDUCED_COUPLED_PHASE1_HEADING_REFERENCE_DEGREES
    heading_deficit_before = sum(max(0., before_heading[side] - limit)
                                 for side in ('left', 'right'))
    heading_deficit_after = sum(max(0., after_heading[side] - limit)
                                for side in ('left', 'right'))
    return bool(
        all(after_heading[side] <= before_heading[side] + tolerance
            for side in ('left', 'right'))
        and events['noGrowthPassed'] and events['noNewIdentities']
        and (heading_deficit_after < heading_deficit_before - tolerance
             or events['strictMaximumDecrease']))


def _evaluate_sequential_candidate(inputs, context, actual, origin, q_new,
                                   candidate, output, report, *, immutable_measure=None):
    """Conditional one immutable25 call while the captured residual is alive."""
    sink = context['sink']
    incumbent_events = _actual_event_comparison(sink, origin, q_new)
    fixed_events = _actual_event_comparison(
        sink, context.get('physicalAnchorCoordinates', origin), q_new)
    residual = np.asarray(sink['residual'](q_new)).reshape(-1)
    np.save(output / 'selected-actual-residual.npy', residual)
    cost = .5 * float(residual @ residual)
    original_floor = actual['physicalEvaluation']['fullCost']['actual']['candidate']
    origin_residual = np.asarray(sink['residual'](origin)).reshape(-1)
    floor = min(original_floor, .5 * float(origin_residual @ origin_residual))
    metrics = sink['readinessMetrics'](q_new, baseline_coordinates=origin,
                                        baseline_residual_cost=floor)
    old_heading = sink['headingP95'](origin)
    heading = metrics['headingP95Degrees']
    tolerance = cm.REDUCED_COUPLED_EVENT_NO_GROWTH_TOLERANCE
    physical_guards = {
        'events': incumbent_events, 'fixedAnchorEvents': fixed_events,
        'fullCost': cost, 'incumbentCost': floor,
        'metrics': metrics,
        'passed': bool(incumbent_events['noGrowthPassed']
                       and fixed_events['noGrowthPassed']
                       and fixed_events['noNewIdentities']
                       and incumbent_events['noNewIdentities']
                       and _sequential_actual_progress(old_heading, heading, incumbent_events)
                       and cost <= floor + tolerance * max(1., floor)),
    }
    _write_new_json(output / 'actual-candidate-guards.json', physical_guards)
    if not physical_guards['passed']:
        report['status'] = 'sequential_stopped_actual_guard'
        return False
    before_hash = _canonical_sha256(candidate)
    admission_candidate = copy.deepcopy(candidate)
    if immutable_measure is None:
        original = _load_original_generation_capture(inputs)
        validated, final_report = cm.validate_retained_rejected_candidate(
            {'candidatePayload': candidate, 'report': original['report']},
            inputs['solverInput'], timeout_seconds=_context_remaining_seconds(context))
        report['counters']['full25Validations'] += 1
    else:
        validated, final_report = immutable_measure(candidate)
    _write_new_json(output / 'immutable25-report.json', final_report)
    _write_new_json(output / 'validated-candidate.json', validated)
    checks = final_report.get('checks') or {}
    original_checks = actual['immutable25']['baseline']['checks']
    incumbent_checks = actual['immutable25']['candidate']['checks']
    required = {name for group in (original_checks, incumbent_checks)
                for name, value in group.items() if value is True}
    # Validation attaches evidence; metadata changes are not pose mutations.
    # Bind the report to the unchanged pose, and require actual closure rather
    # than merely preservation of the incumbent's already-passing checks.
    preservation = _sequential_actual_preservation(
        admission_candidate, validated, final_report, required,
        actual_guards_passed=physical_guards['passed'])
    lost = preservation['lostPasses']
    unchanged = preservation['immutableCandidateUnchanged']
    admitted = preservation['promotable']
    report['physicalResult'] = {
        'counts': _check_counts(final_report), 'lostPasses': lost,
        'immutableCandidateUnchanged': unchanged, 'admitted': admitted,
        'sourceSha256': inputs['solverInputSha256'],
        'candidateSha256': before_hash}
    report['status'] = ('sequential_actual_admitted' if admitted
                        else 'sequential_actual_rejected')
    return preservation['passed']


def _contract_sequential_domain(readiness, radius, *, model=None):
    """Audit all retained points in a contracted domain, without new sampling.

    A passing boundary probe supports a provisional radius, not a uniform
    error bound. In particular non-event vector checks cannot certify the
    full-residual quadratic cost row.
    """
    original_radius = float(readiness['producer']['radius'])
    radius = float(radius)
    if not math.isfinite(radius) or not 0 < radius <= original_radius:
        raise ReplayError('contracted radius must be positive and not enlarge the domain')
    points = []
    for point in readiness['comparisons']:
        norm = float(np.linalg.norm(point['delta']))
        inside = norm <= radius
        checked = []
        for row in point['rows']:
            budget = row['budget']
            if model is not None:
                source = next(item for item in model[row['family']]
                              if item['identity'] == row['identity'])
                budget = source['marginMeters' if row['family'] == 'contactConstraints'
                                else 'margin']
            checked.append({
                **{key: row[key] for key in ('family', 'identity', 'error')},
                'budget': budget, 'originalRefreshBudget': row['budget'],
                'passed': row['error'] <= budget + 1e-12})
        points.append({
            'point': point['point'], 'norm': norm, 'inside': inside,
            'rowCount': len(point['rows']),
            'failedRows': [row for row in checked if not row['passed']],
            'allRows': checked,
            'actualFullCostAvailable': 'actualFullCost' in point,
        })
    failures = [point for point in points if point['inside'] and point['failedRows']]
    boundary = any(point['inside'] and point['norm'] == radius
                   and not point['failedRows'] for point in points)
    missing = []
    if not boundary:
        missing.append('no retained passing probe on the requested boundary')
    if not any(point['inside'] and point['norm'] > 0
               and point['actualFullCostAvailable'] for point in points):
        missing.append('actual full residual/cost at a retained nonzero in-domain probe')
    # This refresh receipt has no assembled local-coordinate program or
    # independent certificate. Never turn the vector check into solve approval.
    if not readiness.get('downstreamIndependentRowsPassed'):
        missing.append('local program all-row independent certificate with frozen actual caps')
    return {
        'radius': radius, 'maximumAuthorizedRadius': original_radius,
        'warmStartDelta': 'zero', 'points': points,
        'allAvailableInDomainNonEventRowsPass': not failures,
        'boundaryProbePasses': boundary, 'uniformAccuracyProven': False,
        'missingReadinessEvidence': missing,
        'readyForSolve': not failures and not missing,
        'optimizerCalls': 0, 'captures': 0, 'modelBuilds': 0,
        'jacobianAcquisitions': 0, 'full25Validations': 0,
    }


def _sequential_local_model(args, inputs, report):
    """One producer-owned refresh; fail closed on actual row disagreement."""
    step_path, saved = _load_saved_step(args)
    actual = _load_json(Path(args.expansion_actual_report), 'admitted actual report')
    _admitted_warm_start(saved, actual, step_path, inputs['radius'])
    expansion = np.asarray(saved['coefficients'])
    anchor = np.asarray(saved['restorationAnchorZ'])
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    context = _capture_context(inputs, DEFAULT_CAPTURE_TIMEOUT_SECONDS)
    report['counters']['captures'] += 1
    if actual['coordinateApplication']['q0Sha256'] != sha256_array(context['q0']):
        raise ReplayError('sequential capture changed source coordinates')
    sink = context['sink']
    started = time.perf_counter()
    fresh, origin, residual, jacobian = cm.reduced_sequential_local_model(
        inputs['model'], model_factory=sink['feasibilityModelFactory'],
        residual=sink['residual'], q0=context['q0'], basis=inputs['basis'],
        expansion_z=expansion, radius=inputs['radius'], deadline=float('inf'))
    report['counters']['modelBuilds'] += 1
    report['counters']['jacobianAcquisitions'] += 1
    np.save(output / 'residual.npy', residual)
    np.save(output / 'residual-jacobian.npy', jacobian)
    np.savez(output / 'operators.npz', basis=inputs['basis'], q0=context['q0'],
             modelOrigin=origin, acceptanceAnchorZ=anchor, expansionZ=expansion)
    _write_new_json(output / 'model-complete.json', fresh)
    candidate, serialization = _serialize_saved_candidate(inputs, context, origin)
    _write_new_json(output / 'origin-candidate.json', candidate)
    expected_cost = actual['physicalEvaluation']['fullCost']['actual']['candidate']
    cost = .5 * float(residual @ residual)
    failures, comparisons = [], []
    if abs(cost - expected_cost) > 1e-9 * max(1., expected_cost):
        failures.append({'family': 'cost_origin', 'actual': cost,
                         'admitted': expected_cost})
    direction = expansion - anchor
    direction *= inputs['radius'] * .25 / np.linalg.norm(direction)
    for label, delta in (('zero', np.zeros_like(expansion)),
                         ('run03_endpoint', anchor - expansion),
                         ('local_direction', direction)):
        values = sink['localQuantities'](origin + inputs['basis'] @ delta)
        rows = []
        for family, actual_family, base, matrix, margin in (
                ('contactConstraints', 'contact', 'c0', 'A', 'marginMeters'),
                ('temporalConstraints', 'temporal', 'v0', 'V', 'margin')):
            measured = {_canonical_sha256(row['identity']): row
                        for row in values[actual_family]}
            for row in fresh[family]:
                vector = np.asarray(measured[_canonical_sha256(row['identity'])]['vector'])
                prediction = np.asarray(row[base]) + np.asarray(row[matrix]) @ delta
                divisor = np.sqrt(row.get('sampleCount', 1))
                error = float(np.linalg.norm(vector - prediction) / divisor)
                budget = float(row[margin])
                rows.append({'family': family, 'identity': row['identity'],
                             'actualVector': vector.tolist(),
                             'predictionVector': prediction.tolist(),
                             'error': error, 'budget': budget,
                             'passed': error <= budget + 1e-12})
        for row in fresh['scalarConstraints']:
            identity = row['identity']
            measured = (values['heading'][identity['side']]
                        if identity['family'] == 'heading' else values['height'])
            predicted = row['g0'] + np.asarray(row['G']) @ delta
            error = abs(float(measured - predicted))
            budget = float(row['margin'])
            rows.append({'family': 'scalarConstraints', 'identity': identity,
                         'actual': measured, 'predicted': float(predicted),
                         'error': error, 'budget': budget,
                         'passed': error <= budget + 1e-12})
        in_domain = np.linalg.norm(delta) <= inputs['radius']
        comparisons.append({'point': label, 'delta': delta.tolist(),
                            'inDomain': bool(in_domain), 'rows': rows})
        if in_domain:
            failures.extend(dict(row, point=label) for row in rows if not row['passed'])
    result = {
        'originCost': cost, 'admittedActualCost': expected_cost,
        'oldAffineCostNotUsed': actual['physicalEvaluation']['fullCost']['modelQuadratic']['candidate'],
        'comparisons': comparisons, 'failures': failures,
        'nonEventAgreementPassed': not failures,
        'ready': False, 'refreshSeconds': time.perf_counter() - started,
        'producer': _identity_report(inputs), 'serialization': serialization,
        'admissionSha256': file_sha256(Path(args.expansion_actual_report)),
        'savedStepSha256': file_sha256(step_path),
        'sourceSha256': file_sha256(Path(cm.__file__)),
        'artifacts': {p.name: file_sha256(p) for p in output.iterdir() if p.is_file()},
    }
    _write_new_json(output / 'readiness.json', result)
    report['sequentialLocalModel'] = result
    report['status'] = ('sequential_local_model_agreement_failed' if failures
                        else 'sequential_local_model_refreshed')
    return report


def _refresh_event_local_model(args, inputs, report):
    """One event-only refresh and saved-point agreement screen, never a solve."""
    paths = [args.saved_step, args.expansion_actual_report,
             args.comparison_step, args.comparison_actual_report,
             args.vector_error_evidence]
    if not all(paths):
        raise ReplayError('event refresh needs both saved steps/actual reports and error evidence')
    expansion_step, expansion_report, previous_step, previous_report, evidence = [
        _load_json(Path(path), 'event local-model evidence') for path in paths]
    expansion = np.asarray(expansion_step['coefficients'], dtype=float)
    anchor = np.asarray(expansion_step['restorationAnchorZ'], dtype=float)
    previous = np.asarray(previous_step['coefficients'], dtype=float)
    if not np.array_equal(anchor, previous_step['restorationAnchorZ']):
        raise ReplayError('saved probes have different physical acceptance anchors')
    for step_path, actual in ((paths[0], expansion_report),
                              (paths[2], previous_report)):
        if actual['savedStep']['sha256'] != file_sha256(Path(step_path)):
            raise ReplayError('actual report is not bound to the supplied saved step')
        if actual['coordinateApplication']['basisSha256'] != inputs['basisSha256']:
            raise ReplayError('actual report uses a different original basis')
    # State the proposed domain and budget before inspecting refreshed errors.
    # The saved probe supplies a measured length, not an error bound.
    local_radius = min(inputs['radius'], float(np.linalg.norm(previous - expansion)))
    reserves = cm.reduced_event_vector_error_reserves(evidence['rows'])
    for path, digest in evidence['inputs'].items():
        if file_sha256(Path(path)) != digest:
            raise ReplayError('saved vector evidence hash mismatch')
    started = time.perf_counter()
    context = _capture_context(inputs, DEFAULT_CAPTURE_TIMEOUT_SECONDS)
    report['counters']['captures'] += 1
    if any(actual['coordinateApplication']['q0Sha256'] != sha256_array(context['q0'])
           for actual in (expansion_report, previous_report)):
        raise ReplayError('captured original q0 differs from saved physical probes')
    local = cm.reduced_event_local_vector_model(
        inputs['model'], event_signed_vectors=context['sink']['eventSignedVectors'],
        q0=context['q0'], basis=inputs['basis'], expansion_z=expansion,
        acceptance_anchor_z=anchor, local_radius=local_radius,
        original_radius=inputs['radius'])
    local['provenance'] = {
        'inputs': {str(path): file_sha256(Path(path)) for path in paths},
        'producer': _identity_report(inputs),
        'q0Sha256': sha256_array(context['q0']),
        'transform': 'q=q0+Bz; event=v_actual(exp)+Jevent*(z-exp)',
        'physicalModelSha256': inputs['modelSha256'],
        'budgetPolicy': 'unchanged per-identity saved vector error budgets; no multiplier',
    }
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    _write_new_json(output / 'event-local-model.json', local)
    lookup = {(r['identity']['joint'], int(r['identity']['metricSampleIndex'])): r
              for r in local['rows']}
    comparisons, failures = [], []
    for label, z, actual, prefix in (
            ('expansion_probe', expansion, expansion_report, 'candidate'),
            ('previous_probe', previous, previous_report, 'candidate'),
            ('run03_anchor', anchor, expansion_report, 'baseline')):
        rows = actual['physicalEvaluation']['actualEventComparison']['rows']
        distance = float(np.linalg.norm(z - expansion))
        in_domain = distance <= local_radius + 1e-15
        for row in rows:
            identity = row['identity']
            key = (identity['joint'], int(identity['metricSampleIndex']))
            predicted = cm.reduced_event_local_vector_prediction(local, lookup[key], z)
            for branch, field in (('candidate', 'SignedCandidateResidualMeters'),
                                  ('added', 'SignedAddedResidualMeters')):
                measured = np.asarray(row[prefix + field], dtype=float)
                error = measured - predicted[branch]
                budget = reserves.get(key)
                within_budget = budget is not None and np.linalg.norm(error) <= budget
                entry = {
                    'point': label, 'identity': identity, 'branch': branch,
                    'coefficients': z.tolist(), 'expansionDistance': distance,
                    'inProvisionalLocalBall': in_domain,
                    'domainSlacks': cm.reduced_event_local_domain_slacks(local, z),
                    'actualVectorMeters': measured.tolist(),
                    'predictedVectorMeters': predicted[branch].tolist(),
                    'errorVectorMeters': error.tolist(),
                    'errorNormMeters': float(np.linalg.norm(error)),
                    'budgetMeters': budget, 'withinBudget': bool(within_budget),
                }
                comparisons.append(entry)
                if in_domain and not within_budget:
                    failures.append(entry)
    comparison = {
        'rows': comparisons, 'mismatches': failures,
        'localDomain': local['domain'],
        'availablePhysicalIdentities': len({(
            r['identity']['joint'], r['identity']['metricSampleIndex'])
            for r in comparisons}),
        'modelIdentities': len(lookup),
        'readiness': False,
        'reason': ('saved_probe_vector_budget_mismatch' if failures else
                   'requires_full_consumer_and_independent_derivative_certificate'),
        'optimizerCalls': 0, 'physicalTrials': 0,
        'elapsedSeconds': time.perf_counter() - started,
    }
    _write_new_json(output / 'saved-probe-agreement.json', comparison)
    report['eventLocalModel'] = comparison
    report['counters']['eventDerivativeRefreshes'] = 1
    report['status'] = 'event_local_model_readiness_stopped'
    return report


def _execute(args) -> tuple[dict, int]:
    report = _base_report(args)
    if args.mode == EVALUATE_SAVED and not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append(
            'evaluate-saved requires --saved-step; no optimizer was started')
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == 'run' and not args.phase:
        report['status'] = 'blocked_explicit_phase_required'
        report['failures'].append(
            'run mode requires an explicit --phase; no optimizer was started')
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == EVENT_RESTORATION_CERTIFICATE and not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append(
            'event-restoration-certificate requires --saved-step; '
            'no optimizer was started')
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == JOINT_CLOSURE_CERTIFICATE and not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append(
            'joint-closure-certificate requires --saved-step; '
            'no optimizer was started')
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == TARGET_SEPARATION_CERTIFICATE and not args.saved_step:
        report['status'] = 'blocked_explicit_saved_step_required'
        report['failures'].append(
            'target-separation-certificate requires --saved-step; '
            'no optimizer was started')
        _write_report(Path(args.output_dir), report)
        return report, 2
    try:
        inputs = load_producer_inputs(
            Path(args.producer_receipt),
            fix_receipt_path=args.fix_receipt)
    except Exception as error:
        report['status'] = 'preflight_blocked_identity'
        report['failures'].append('%s: %s' % (type(error).__name__, error))
        report['identity'] = None
        report['boundary'] = {
            'ready': False,
            'algebraApiReady': False,
            'independentPhysicalAgreement': {'ready': False},
        }
        _write_report(Path(args.output_dir), report)
        return report, 2

    if args.mode == 'direct-policy-comparison':
        try:
            report = _direct_policy_comparison(args, inputs, report)
        except Exception as error:
            report['status'] = 'direct_policy_technical_gap'
            report['failures'].append('%s: %s' % (type(error).__name__, error))
            report['traceback'] = traceback.format_exc()
        finally:
            clock = report.get('numericalClock')
            if clock:
                report['numericalSeconds'] = (
                    clock['priorSeconds'] + time.perf_counter() - clock['started'])
        _write_report(Path(args.output_dir), report)
        return report, 0 if report['status'] == 'direct_policy_closed' else 2
    if args.mode == 'continue-sequential-local':
        try:
            report = _continue_sequential_local(args, inputs, report)
        except Exception as error:
            report['status'] = 'sequential_readiness_error'
            report['failures'].append('%s: %s' % (type(error).__name__, error))
        finally:
            clock = report.get('numericalClock')
            if clock:
                report['numericalSeconds'] = (
                    clock['priorSeconds'] + time.perf_counter() - clock['started'])
        _write_report(Path(args.output_dir), report)
        return report, 0 if report['status'] == 'sequential_actual_admitted' else 2
    if args.mode == 'contract-sequential-domain':
        readiness_path = Path(args.local_readiness)
        readiness = _load_json(readiness_path, 'retained sequential readiness')
        for name, digest in readiness['artifacts'].items():
            if file_sha256(readiness_path.parent / name) != digest:
                raise ReplayError('sequential refresh artifact hash mismatch: %s' % name)
        contracted = _contract_sequential_domain(readiness, args.local_radius)
        contracted['readinessSha256'] = file_sha256(readiness_path)
        contracted['readinessPath'] = str(readiness_path)
        _write_new_json(Path(args.output_dir) / 'contracted-domain.json', contracted)
        report['sequentialDomain'] = contracted
        report['status'] = 'sequential_contracted_domain_readiness_incomplete'
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == 'sequential-local-model':
        report = _sequential_local_model(args, inputs, report)
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == 'audit-exact-trials':
        report = _audit_exact_trials(args, inputs, report)
        _write_report(Path(args.output_dir), report)
        return report, 0
    if args.mode == 'refresh-event-local-model':
        report = _refresh_event_local_model(args, inputs, report)
        _write_report(Path(args.output_dir), report)
        return report, 2

    if getattr(args, 'vector_error_evidence', None):
        evidence_path = Path(args.vector_error_evidence)
        evidence = _load_json(evidence_path, 'vector error evidence')
        for path, digest in evidence['inputs'].items():
            if file_sha256(Path(path)) != digest:
                raise ReplayError('vector error evidence input hash mismatch')
        reserves = cm.reduced_event_vector_error_reserves(evidence['rows'])
        covered = set()
        for item in inputs['model'].get('eventCeilingConstraints', []):
            if item.get('normKind') != 'finite_vector_norm':
                continue
            identity = item['identity']
            key = (identity['joint'], int(identity['metricSampleIndex']))
            if key not in reserves:
                raise ReplayError('protected event lacks vector error evidence')
            item['measuredVectorErrorReserveMeters'] = reserves[key]
            covered.add(key)
        if covered != set(reserves):
            raise ReplayError('vector error evidence identity coverage mismatch')
        report['vectorErrorReserve'] = {
            'evidenceSha256': file_sha256(evidence_path),
            'evidencePath': str(evidence_path),
            'domain': {'coordinateSystem': 'original_z', 'center': 'model_zero',
                       'radiusL2': inputs['radius'],
                       'enforcedBy': 'existing radius row and coordinate bounds'},
            'validity': 'empirical proposal reserve only; not uniform bound',
            'requiresActualValidation': True,
            'identities': [{'joint': key[0], 'metricSampleIndex': key[1],
                            'reserveMeters': value}
                           for key, value in reserves.items()]}

    if args.seed_receipt:
        try:
            if args.phase == PHASE_EVENT_RESTORATION:
                if not args.saved_step:
                    raise ReplayError(
                        'event-restoration seed loading requires --saved-step')
                phase1_program = cm.ReducedCoupledScaledFeasibilityProgram(
                    inputs['model'], radius=inputs['radius'],
                    residual=inputs['baselineResidual'],
                    jacobian=inputs['jacobian'])
                _, saved_step = _load_saved_step(args)
                anchor_z, h_seed = _original_coefficients(
                    saved_step, phase1_program)
                seed_program = cm.ReducedCoupledScaledFeasibilityProgram(
                    inputs['model'], radius=inputs['radius'],
                    residual=inputs['baselineResidual'],
                    jacobian=inputs['jacobian'],
                    phase=cm.REDUCED_COUPLED_EVENT_RESTORATION,
                    restoration_anchor_z=anchor_z,
                    restoration_h_seed=h_seed)
                inputs['eventSeed'] = load_seed_point(
                    args.seed_receipt, inputs, seed_program)
                inputs['seed'] = None
            else:
                seed_program = cm.ReducedCoupledScaledFeasibilityProgram(
                    inputs['model'], radius=inputs['radius'],
                    residual=inputs['baselineResidual'],
                    jacobian=inputs['jacobian'])
                inputs['seed'] = load_seed_point(
                    args.seed_receipt, inputs, seed_program)
        except Exception as error:
            report['status'] = 'preflight_blocked_seed'
            report['failures'].append(
                '%s: %s' % (type(error).__name__, error))
            report['identity'] = _identity_report(inputs)
            report['boundary'] = {
                'ready': False,
                'algebraApiReady': False,
                'seedReceipt': report['seedReceipt'],
            }
            _write_report(Path(args.output_dir), report)
            return report, 2
        seed_record = (inputs.get('eventSeed') if args.phase
                       == PHASE_EVENT_RESTORATION else inputs['seed'])
        report['seedReceipt'].update({
            'phase': seed_record.get('phase', 'phase1_heading'),
            'rowCount': seed_record['rowCount'],
            'hDegrees': seed_record['h'],
            'h0Degrees': float(seed_program.h0),
            'minNormalizedSlack': seed_record['minNormalizedSlack'],
            'minSlackRow': seed_record['minSlackRow'],
            'producerReceiptSha256':
                seed_record['producerReceiptSha256'],
        })
        if args.phase == PHASE_EVENT_RESTORATION:
            report['seedReceipt'].update({
                't': seed_record['t'],
                'modelBranchMaxAtAnchor':
                    seed_record['modelBranchMaxAtAnchor'],
                'modelBranchMax': seed_record['modelBranchMax'],
                'modelBranchMaxDecrease':
                    seed_record['modelBranchMaxDecrease'],
                'capsDigest': seed_record['capsDigest'],
            })

    report['identity'] = _identity_report(inputs)
    if args.mode == 'direct-target-feasibility':
        report = _direct_target_feasibility(args, inputs, report)
        _write_report(Path(args.output_dir), report)
        return report, (0 if report['directTarget']['passed'] else 2)
    if args.mode == TARGET_SEPARATION_CERTIFICATE:
        try:
            report = _target_separation_certificate(args, inputs, report)
        except Exception as error:
            report['status'] = 'target_separation_error'
            report['failures'].append(
                '%s: %s' % (type(error).__name__, error))
            _write_report(Path(args.output_dir), report)
            return report, 2
        _write_report(Path(args.output_dir), report)
        return report, (0 if report['status'] in (
            'target_separation_excluded',
            'target_separation_inconclusive') else 2)
    if args.mode == JOINT_CLOSURE_CERTIFICATE:
        try:
            report = _joint_closure_certificate(args, inputs, report)
        except Exception as error:
            report['status'] = 'joint_closure_certificate_error'
            report['failures'].append(
                '%s: %s' % (type(error).__name__, error))
            _write_report(Path(args.output_dir), report)
            return report, 2
        _write_report(Path(args.output_dir), report)
        return report, (0 if report['status']
                        == 'joint_closure_certificate_ready' else 2)
    if args.mode == EVENT_RESTORATION_CERTIFICATE:
        try:
            report = _event_restoration_certificate(args, inputs, report, None)
        except Exception as error:
            report['status'] = 'event_restoration_certificate_error'
            report['failures'].append(
                '%s: %s' % (type(error).__name__, error))
            _write_report(Path(args.output_dir), report)
            return report, 2
        _write_report(Path(args.output_dir), report)
        return report, (0 if report['status']
                        == 'event_restoration_certificate_ready' else 2)
    boundary = _run_preflight(inputs)
    report['boundary'] = {'ready': bool(boundary['algebraApiReady']),
                          **boundary}
    report['numerical'] = {
        'evaluated': False,
        'status': 'not_evaluated',
        'note': ('preflight proves the execution boundary only; numerical '
                 'feasibility is intentionally separate'),
    }
    preflight_status = _preflight_status(boundary)
    report['preflight'] = {'status': preflight_status}
    if preflight_status != 'preflight_ready':
        report['status'] = preflight_status
        report['failures'].append('execution API boundary is not ready')
        _write_report(Path(args.output_dir), report)
        return report, 2
    if args.mode == 'preflight':
        report['status'] = 'preflight_ready'
        _write_report(Path(args.output_dir), report)
        return report, 0
    if args.mode == 'certificate-only':
        report = _certificate_only(args, inputs, report, boundary)
        _write_report(Path(args.output_dir), report)
        return report, (0 if report['status'] == 'certificate_ready' else 2)
    if args.mode == EVALUATE_SAVED:
        try:
            report = _evaluate_saved(args, inputs, report, boundary)
        except ReplayError as error:
            report['status'] = 'evaluated_saved_blocked_error'
            report['failures'].append('%s: %s' % (type(error).__name__, error))
            _write_report(Path(args.output_dir), report)
            return report, 2
        _write_report(Path(args.output_dir), report)
        ok = report['status'] in ('evaluated_saved_all25_pass',
                                  'evaluated_saved_phase1_retained',
                                  'evaluated_saved_event_restoration_retained')
        return report, (0 if ok else 2)
    report = _run_execution(args, inputs, report, boundary)
    _write_report(Path(args.output_dir), report)
    # Only an explicit Phase-I continuation result is a complete run here.
    # A passed final gate with deferred 25/25 is not final admission.
    ok = report['status'] in ('phase1_continuation_ready',
                              'event_restoration_ready',
                              'joint_closure_ready')
    return report, (0 if ok else 2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mode', required=True, choices=MODES,
                        help='preflight, certificate-only or run; run never '
                             'happens by default')
    parser.add_argument('--resume-continuation',
                        help='preserved continuation run-report; consumes remaining original budget')
    parser.add_argument('--comparison-summary',
                        help='hash-bound complete accepted pose/model/operator final-summary.json')
    parser.add_argument('--prior-comparison-report',
                        help='explicitly authorized replacement: charge prior pre-optimizer capture time')
    parser.add_argument('--finish-arm-b', action='store_true',
                        help='explicit authorized recovery: preserve prior A and execute only unspent B')
    parser.add_argument('--feasible-backtracking', action='store_true',
                        help='one <=240s actual-feasibility line search of the retained first proposal')
    parser.add_argument('--nonlinear-closure', action='store_true',
                        help='authorized <=600s actual physical/detector-union closure solve')
    parser.add_argument('--closure-start',
                        help='one corrected second experiment from retained rejected best.npz; charges first run')
    parser.add_argument('--surface-restoration',
                        help='unpromoted exact origin payload; hard production surface rows and all prior physical/event/heading rows')
    parser.add_argument('--hard-restoration', action='store_true',
                        help='one explicitly authorized corrected hard-preservation restoration, <=900s')
    parser.add_argument('--readiness-trial',
                        help='retained nonzero actual trial with complete current-point derivatives')
    parser.add_argument('--fresh-continuation', action='store_true',
                        help='explicitly authorized new <=600s/12-update run; refresh actual accepted origin, never reuse stale J')
    parser.add_argument('--reuse-origin-refresh',
                        help='authorized replacement context: completed refresh directory; charge its spent numerical budget')
    parser.add_argument('--pending-proposal',
                        help='certified unaccepted step directory to measure without another optimizer')
    parser.add_argument('--phase', choices=(PHASE1_CONTINUATION,
                                             FINAL_ACCEPTANCE,
                                             PHASE_EVENT_RESTORATION,
                                             PHASE_JOINT_CLOSURE),
                        help='run-mode phase; phase1-continuation stops at the '
                             'explicit continuation boundary, final-acceptance '
                             'adds the unchanged final 15 gate and actual trial')
    parser.add_argument('--producer-receipt', required=True,
                        help='producer run-report.json carrying identity, model, '
                             'operator and Jacobian hashes')
    parser.add_argument('--output-dir', required=True,
                        help='new per-run evidence directory; existing files are '
                             'never overwritten')
    parser.add_argument('--fix-receipt',
                        help='current source-authority receipt (afterSha256); '
                             'defaults to identity.intentionalSourceChange.receipt')
    parser.add_argument('--z', help='explicit JSON coefficient vector for '
                                    'certificate-only (requires --t and --h)')
    parser.add_argument('--t', type=float,
                        help='explicit fixed minimax t for certificate-only')
    parser.add_argument('--h', type=float,
                        help='explicit elastic heading h for certificate-only')
    parser.add_argument('--seed-receipt',
                        help='receipt-bound strictly feasible initial point: a '
                             'certificate-only run-report for the same producer '
                             'receipt; the seed is a continuation point, not a '
                             'result')
    parser.add_argument('--deadline-seconds', type=float,
                        help='explicit run-mode budget; required for --mode run')
    parser.add_argument('--saved-step',
                        help='existing phase1-step.json; required for '
                             '--mode evaluate-saved or '
                             '--mode event-restoration-certificate. No optimizer '
                             'is called by the certificate.')
    parser.add_argument('--target', type=float, default=None,
                        help='useful-progress rho target for '
                             '--mode target-separation-certificate (default 0.9)')
    parser.add_argument('--minimize-rho', action='store_true',
                        help='direct SLSQP common-rho objective; no target stop')
    parser.add_argument('--exact-events', action='store_true')
    parser.add_argument('--admitted-warm-start', action='store_true',
                        help='continue the hash-bound physically retained saved point')
    parser.add_argument('--expansion-actual-report')
    parser.add_argument('--comparison-step')
    parser.add_argument('--comparison-actual-report')
    parser.add_argument('--local-readiness', help='retained sequential refresh readiness.json')
    parser.add_argument('--local-radius', type=float, help='one explicit contracted local radius')
    parser.add_argument('--event-domain-counterexample',
                        help='retained rejected sequential selected-step for full-domain replay')
    parser.add_argument('--vector-error-evidence',
                        help='hash-bound saved actual/affine meter errors; '
                             'tightens proposal caps only, requires actual check')
    parser.add_argument('--certificate-time-limit', type=float, default=None,
                        help='wall-clock limit for the single supporting-bound '
                             'LP (default 55 s); no motion optimizer is called')
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    report, code = _execute(args)
    print(json.dumps({
        'mode': report.get('mode'),
        'phase': report.get('phase'),
        'status': report.get('status'),
        'preflight': report.get('preflight'),
        'algebraApiReady': (report.get('boundary') or {}).get(
            'algebraApiReady'),
        'independentPhysicalAgreementReady': (
            (report.get('boundary') or {}).get(
                'independentPhysicalAgreement') or {}).get('ready'),
        'certificateRowCount': ((report.get('certificateOnly') or {})
                                .get('rowCount')),
        'optimizerCalls': report.get('counters', {}).get('optimizerCalls'),
        'failures': report.get('failures'),
    }, indent=2))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
