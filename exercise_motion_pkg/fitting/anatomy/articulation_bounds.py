"""Shared span and hinge bounds, reference compatibility and per-grid context."""
from __future__ import annotations

import numpy as np

from ...anatomy_constraints import (
    ARTICULATIONS, SPAN_TOLERANCE_METERS, SPAN_TOLERANCE_RATIO,
    angles, span_rigidity_violations,
)
from ...contracts.articulation_limits import SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES


# Leave a little room beneath the hard playback boundary so the fitter does
# not land on a numerically fragile span near-miss.
SPAN_FIT_ACTIVATION_FRACTION = .8
# A reported anatomical repair can leave a millimetre of girdle leftover
# against the 30 mm span cap. That must not void an otherwise legal output.
ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS = .002


def span_rigidity_fit_residuals(points, names, span_targets, *, body_scale_m):
    """Softly constrain girdle spans to source-derived targets during fitting.

    Physical validation uses the same tolerance after fitting. Activating the
    residual before that hard boundary gives the optimizer room to correct a
    span without replacing the observed shoulder or hip width with a template.
    """
    if not span_targets:
        return np.empty((len(points), 0)), []
    violations = span_rigidity_violations(points, names, span_targets)
    rows = []
    labels = []
    scale = max(float(body_scale_m), 1e-9)
    for label, (deviation, target) in violations.items():
        tolerance = max(SPAN_TOLERANCE_METERS, target * SPAN_TOLERANCE_RATIO)
        safe_deviation = SPAN_FIT_ACTIVATION_FRACTION * tolerance
        rows.append(np.maximum(deviation - safe_deviation, 0.) / scale)
        labels.append(label)
    return (np.stack(rows, axis=1) if rows else np.empty((len(points), 0))), labels


def source_hinge_angle_bounds(clip, *, phase_tolerance_degrees=10., envelope_tolerance_degrees=1.):
    """One authoritative knee/elbow envelope for solving and final validation."""
    bounds = {}
    for label,a,h,b,_ in ARTICULATIONS:
        if not label.endswith(('_knee','_elbow')) or any(
            any(n not in f.joints for n in (a,h,b)) for f in clip.frames
        ):
            continue
        values=angles(*(np.asarray([f.joints[n] for f in clip.frames]) for n in (a,h,b)))
        phase=np.deg2rad(phase_tolerance_degrees)
        envelope=np.deg2rad(envelope_tolerance_degrees)
        bounds[label]=np.column_stack([np.maximum(values-phase,values.min()-envelope),
                                       np.minimum(values+phase,values.max()+envelope)]).tolist()
    return bounds


def foot_direction_mask(authority, names):
    """An ankle-to-foot direction needs both constituent observations."""
    return np.column_stack([np.all(np.asarray(authority)[:, [names.index(side+'_ankle'),
                                                            names.index(side+'_foot')]], axis=1)
                            for side in ('left', 'right')])


def hinge_direction_mask(authority, names):
    """Constituent-joint authority for existing hinge specifications."""
    specs = [spec for spec in ARTICULATIONS if spec[0].endswith(('_knee', '_elbow'))]
    return np.stack([np.all(authority[:, [names.index(n) for n in (a, b, c)]], axis=1)
                     for _, a, b, c, _ in specs], axis=1)


class PreparedHingeContext:
    """One bounded grid cache, invalidated by exact immutable-context content."""

    def __init__(self):
        self.identity = None
        self.blocks = {}

    def bind(self, names, reference, fps, authority):
        names = tuple(names)
        old = self.identity
        if old is None or not (
                old[0] == names and old[2] == fps
                and np.array_equal(old[1], reference)
                and ((old[3] is None and authority is None) or
                     (old[3] is not None and authority is not None
                      and np.array_equal(old[3], authority)))):
            self.identity = (names, np.asarray(reference).copy(), fps,
                             None if authority is None else np.asarray(authority).copy())
            self.blocks.clear()
            self.source_frames = None


def anatomical_reference_is_usable(points, names, *, reference=None):
    """True when a stored source-repair pose may still authorise output checks."""
    from exercise_motion_pkg.fitting.anatomy.repair_residuals import repair_residuals

    if points is None or not np.isfinite(points).all():
        return False
    residuals, labels = (repair_residuals(points, names) if reference is None else
                         repair_residuals(points, names, reference=reference))
    if residuals.size == 0 or not np.any(residuals > 1e-6):
        return True
    leftover = residuals.max(axis=0)
    for value, label in zip(leftover, labels):
        if value <= 1e-6:
            continue
        if not str(label).startswith('anatomy_span_variation:'):
            return False
        if float(value) > ANATOMICAL_REFERENCE_SPAN_LEFTOVER_METERS:
            return False
    return True



def source_articulation_fit_bounds(reference_angles, specs, *, global_reference_angles=None):
    """Fit within both phase allowance and the existing final knee envelope."""
    reference_angles = np.asarray(reference_angles, dtype=float)
    global_angles = (reference_angles if global_reference_angles is None
                     else np.asarray(global_reference_angles, dtype=float))
    tolerance = np.deg2rad([min(tolerance, 10.) - .5 for _, _, tolerance in specs])
    low, high = reference_angles - tolerance, reference_angles + tolerance
    for column, (label, _, _) in enumerate(specs):
        if label.endswith('_knee'):
            allowance = np.deg2rad(SOURCE_ARTICULATION_FIT_ALLOWANCE_DEGREES)
            low[:, column] = np.maximum(low[:, column], global_angles[:, column].min() - allowance)
            high[:, column] = np.minimum(high[:, column], global_angles[:, column].max() + allowance)
    return low, high
