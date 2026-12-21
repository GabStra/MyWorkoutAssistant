"""Rank reconstruction evidence without rejecting every occluded source."""
import math
import re
import hashlib
import json

from exercise_motion_pkg.contracts.foot_endpoint_evidence import (
    evidence_digest, foot_endpoint_evidence_status,
    source_foot_endpoint_readiness, source_observability_review_failure,
)


def observability_ranking_adjustment(observability):
    """Use the same advisory evidence weight at every source ordering stage."""
    if not isinstance(observability, dict) or not observability.get('available'):
        return 0.
    score = observability.get('score')
    if not isinstance(score, (int, float)) or not math.isfinite(score):
        return 0.
    return .15 * (max(0., min(1., score)) - .5)


REGION_JOINTS = {
    'hands': ('left_wrist', 'right_wrist'),
    'elbows': ('left_elbow', 'right_elbow'),
    'shoulders': ('left_shoulder', 'right_shoulder'),
    'torso': ('left_shoulder', 'right_shoulder', 'left_hip', 'right_hip'),
    'hips': ('left_hip', 'right_hip'), 'knees': ('left_knee', 'right_knee'),
    'feet': ('left_ankle', 'right_ankle'), 'head': ('nose',),
    'upper_limb': ('left_shoulder', 'right_shoulder', 'left_elbow', 'right_elbow', 'left_wrist', 'right_wrist'),
    'lower_limb': ('left_hip', 'right_hip', 'left_knee', 'right_knee', 'left_ankle', 'right_ankle'),
}
HEAD_REGION_JOINTS = ('head', 'neck', *REGION_JOINTS['head'],
                      'left_eye', 'right_eye', 'left_ear', 'right_ear')


def associated_observable_moving_regions(regions, motion_pattern):
    """Measure limb-away motion at the limb as well as its stationary pivot."""
    if motion_pattern != 'limb_away_from_body':
        return list(regions)
    associated = {'shoulders': 'upper_limb', 'hips': 'lower_limb'}
    expanded = []
    for region in regions:
        for candidate in (region, associated.get(region)):
            if candidate and candidate not in expanded:
                expanded.append(candidate)
    return expanded


def required_region_observation_metrics(payload, contract=None):
    """Require some observed evidence of every explicitly required region.

    This only rejects completely absent regions. One visible side is enough:
    ordinary self-occlusion must not impose a frontal camera or symmetry.
    Intermittent gaps remain a separate reconstruction-quality concern.
    """
    contract = contract if isinstance(contract, dict) else {}
    spec = contract.get('observableMotionSpec') or contract
    regions = spec.get('mustBeVisibleRegions', []) if isinstance(spec, dict) else []
    context = contract.get('motionContext')
    definition = context.get('exerciseDefinition') if isinstance(context, dict) else None
    if (contract.get('contractScope') == 'definition_only'
            and contract.get('actionDefinitionAuthority') == 'structured_definition'
            and isinstance(spec, dict) and isinstance(definition, dict)
            and isinstance(definition.get('definingAction'), str)):
        from exercise_motion_pkg.target_motion import ANATOMICAL_MOTION_REGION_ALIASES
        # A generated visibility checklist cannot replace the approved action.
        text = ' '.join(value for value in [definition['definingAction'],
                         *(definition.get('requiredPhases') or []),
                         *(definition.get('variantQualifiers') or [])]
                        if isinstance(value, str)).casefold()
        regions = [*(spec.get('primaryMovingRegions') or []), *(
            region for term, region in ANATOMICAL_MOTION_REGION_ALIASES.items()
            if re.search(r'\b' + re.escape(term) + r'\b', text))]
        for disposition in ('required', 'prohibited'):
            for support in (contract.get('bodySupportRequirements') or {}).get(disposition, []):
                name = support.get('region')
                regions.append('torso' if name == 'upper_back' else
                               ANATOMICAL_MOTION_REGION_ALIASES.get(name, name))
        regions = list(dict.fromkeys(regions))
    regions = [region for region in regions if region in REGION_JOINTS]
    frames = payload.get('frames') or []
    normalized = payload.get('coordinateSpace') == 'normalized_image_xy'
    active_side = str(contract.get('activeSide') or '').lower()
    counts = {}
    for region in regions:
        names = REGION_JOINTS[region]
        if region == 'head':
            names = HEAD_REGION_JOINTS
        if active_side in ('left', 'right'):
            other = 'right_' if active_side == 'left' else 'left_'
            names = tuple(name for name in names if not name.startswith(other))
        count = 0
        for frame in frames:
            joints = frame.get('joints') or {}
            confidence = frame.get('jointConfidence') or {}
            for name in names:
                point = joints.get(name)
                if (isinstance(point, (list, tuple)) and len(point) >= 2
                        and all(isinstance(v, (int, float)) and math.isfinite(v) for v in point[:2])
                        and (not normalized or all(0. <= v <= 1. for v in point[:2]))
                        and isinstance(confidence.get(name, 1.), (int, float))
                        and confidence.get(name, 1.) >= .35):
                    count += 1
                    break
        counts[region] = count
    missing = [region for region, count in counts.items() if count == 0]
    return {'required': bool(regions), 'available': bool(frames), 'passed': not missing,
            'evidenceBasis': 'estimated_keypoint_coverage',
            'directVisibilityEstablished': False,
            'estimatedFrameCounts': counts,
            # Compatibility name, not a certificate of directly visible pixels.
            'observedFrameCounts': counts, 'missingRegions': missing,
            'reason': 'required_source_regions_unobserved' if missing else 'required_source_regions_estimated'}


def reconstruction_observability(frames, contract=None):
    """Measure relevant-joint coverage and gaps; returned score is advisory."""
    contract = contract if isinstance(contract, dict) else {}
    spec = contract.get('observableMotionSpec') or contract
    if not isinstance(spec, dict):
        spec = contract
    regions = spec.get('mustBeVisibleRegions') or spec.get('primaryMovingRegions') or []
    names = sorted({name for region in regions for name in REGION_JOINTS.get(region, ())})
    if not names:
        names = sorted({name for region in ('hands', 'elbows', 'torso', 'feet') for name in REGION_JOINTS[region]})
    active_side = str(contract.get('activeSide') or '').lower()
    if active_side not in ('left', 'right') and contract.get('handRelationship') == 'single':
        # The observed active hand determines the side; exercise labels do not.
        counts = {side: sum(side+'_wrist' in (frame.get('joints') or {}) for frame in frames)
                  for side in ('left', 'right')}
        if counts['left'] != counts['right']:
            active_side = max(counts, key=counts.get)
    if active_side in ('left', 'right'):
        other = 'right_' if active_side == 'left' else 'left_'
        names = [name for name in names if not name.startswith(other)]
    if not frames:
        return {'available': False, 'score': .5, 'advisoryOnly': True, 'reason': 'no_pose_samples'}
    coverage = {}
    longest_gaps = {}
    for name in names:
        observed = []
        for frame in frames:
            point = (frame.get('joints') or {}).get(name)
            observed.append(isinstance(point, (list, tuple)) and len(point) >= 2
                            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in point[:2]))
        coverage[name] = sum(observed)/len(frames)
        longest = current = 0
        for present in observed:
            current = 0 if present else current+1
            longest = max(longest, current)
        longest_gaps[name] = longest/len(frames)
    average = sum(coverage.values())/len(names)
    minimum = min(coverage.values())
    worst_gap = max(longest_gaps.values())
    # Brief occlusion is a ranking cost, never a new binary visibility gate.
    score = .5*average + .3*minimum + .2*(1.-worst_gap)
    return {'available': True, 'advisoryOnly': True, 'policyVersion': 1,
            'score': score, 'frameCount': len(frames), 'jointCoverage': coverage,
            'longestMissingRunRatios': longest_gaps,
            'persistentMissingJoints': [name for name in names if coverage[name] < .5],
            'reason': 'observed_reconstruction_evidence'}


# --- Contract-aware support observability (ranking evidence, never a rejection) -------------
FOOT_VISIBILITY_THRESHOLD = .5  # MediaPipe's own "likely visible" convention
SUPPORT_OBSERVABILITY_POLICY_VERSION = 1
UNOBSERVED_SUPPORT_RANKING_PENALTY = .15


def contract_required_foot_support_sides(contract):
    """Sides whose planted-foot evidence the contract needs, from the contract alone.

    Returns ``{'sides': [...], 'anyOf': bool}``. A contract without ground support needs none.
    Mirrors the readiness gate's explicit-definition derivation; coarse legacy contracts fall
    back to the ground-contact mode (continuous: both feet, intermittent: either foot).
    """
    contract = contract if isinstance(contract, dict) else {}
    if contract.get('groundContactMode') not in ('continuous', 'intermittent'):
        return {'sides': [], 'anyOf': False}
    from exercise_motion_pkg.support_masks import _validated_structured_definition_support
    explicit = _validated_structured_definition_support(contract)
    if explicit is None:
        both = ['left', 'right']
        return {'sides': both, 'anyOf': contract.get('groundContactMode') == 'intermittent'}
    sides, any_of = set(), False
    for requirement in explicit['required']:
        if requirement.get('region') != 'foot' or requirement.get('contactMode', 'stationary') != 'stationary':
            continue
        side = requirement.get('side')
        if side in ('left', 'right'):
            sides.add(side)
        elif side == 'both':
            sides.update(('left', 'right'))
        elif side == 'either':
            sides.update(('left', 'right'))
            any_of = True
    if explicit['bilateralExecution'].get('stance') == 'stationary_bilateral':
        sides.update(('left', 'right'))
        any_of = False
    return {'sides': sorted(sides), 'anyOf': any_of and len(sides) > 1}


def foot_landmark_visibility_measurement(landmarks):
    """Contract-independent facts about how visible each foot is in a cut's landmark frames."""
    frames = landmarks.get('frames') if isinstance(landmarks, dict) else None
    if not frames:
        return None
    sides = {}
    for side in ('left', 'right'):
        per_frame = []
        for frame in frames:
            joints = frame.get('joints') or {}
            values = [(joints.get(f'{side}_{part}') or {}).get('confidence') for part in ('heel', 'toe')]
            values = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
            if values:
                per_frame.append(sum(values)/len(values))
        sides[side] = {
            'frames': len(per_frame),
            'meanVisibility': round(sum(per_frame)/len(per_frame), 4) if per_frame else None,
            'visibleFraction': round(sum(v >= FOOT_VISIBILITY_THRESHOLD for v in per_frame)/len(per_frame), 4)
            if per_frame else None,
        }
    return {'policyVersion': SUPPORT_OBSERVABILITY_POLICY_VERSION, 'source': 'foot_landmark_visibility',
            'landmarkPolicyVersion': landmarks.get('policyVersion'),
            'modelSha256': landmarks.get('modelSha256'), 'frameCount': len(frames), 'sides': sides}


def support_observability_assessment(measurement, contract):
    """Missing-observation assessment of a measurement against what this contract needs.

    Only absent evidence is reported here. Contradictory evidence (observed states that
    disagree with the contract) is owned by the support conflict checks and never ranked.
    """
    need = contract_required_foot_support_sides(contract)
    base = {'policyVersion': SUPPORT_OBSERVABILITY_POLICY_VERSION, 'evidenceKind': 'missing_observation',
            'requiredSides': need['sides'], 'anyOf': need['anyOf']}
    if not need['sides']:
        return {**base, 'status': 'not_required', 'unobservedSides': [], 'score': 1.}
    if (not isinstance(measurement, dict)
            or measurement.get('policyVersion') != SUPPORT_OBSERVABILITY_POLICY_VERSION):
        return {**base, 'status': 'unknown', 'unobservedSides': [], 'score': None}
    fractions = {}
    for side in need['sides']:
        value = ((measurement.get('sides') or {}).get(side) or {}).get('visibleFraction')
        fractions[side] = value if isinstance(value, (int, float)) else None
    if any(value is None for value in fractions.values()):
        return {**base, 'status': 'unknown', 'unobservedSides': [], 'score': None}
    score = max(fractions.values()) if need['anyOf'] else min(fractions.values())
    unobserved = sorted(side for side, value in fractions.items() if value < .5)
    status = ('observed' if score >= .5 else 'unobserved')
    return {**base, 'status': status, 'unobservedSides': unobserved if status == 'unobserved' else [],
            'score': round(score, 4), 'sideVisibleFractions': fractions}


def support_observability_ranking_adjustment(assessment):
    """Lower the priority of a source known to hide a required support foot; never reject it."""
    if not isinstance(assessment, dict) or assessment.get('status') != 'unobserved':
        return 0.
    return -UNOBSERVED_SUPPORT_RANKING_PENALTY * (1. - float(assessment.get('score') or 0.))


def support_observability_root(source_outcome_index=None, workspace=None):
    from pathlib import Path
    if source_outcome_index is not None:
        return Path(source_outcome_index).parent / 'source_support_observability'
    return None if workspace is None else Path(workspace).parent / 'source_support_observability'


def _ledger_path(root, video_id):
    from pathlib import Path
    safe = re.sub(r'[^A-Za-z0-9_-]', '_', str(video_id))[:80]
    return Path(root) / f'{safe}.json'


def record_support_observability(root, video_id, cut_sha256, measurement):
    """Persist measured facts per video (latest measurement per cut); atomic and best-effort."""
    from pathlib import Path
    if root is None or not video_id or not isinstance(measurement, dict):
        return False
    path = _ledger_path(root, video_id)
    try:
        existing = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
        cuts = existing.get('cuts') if isinstance(existing.get('cuts'), dict) else {}
        cuts[str(cut_sha256)] = measurement
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'videoId': str(video_id), 'cuts': cuts}, sort_keys=True), encoding='utf-8')
        temporary.replace(path)
        return True
    except (OSError, ValueError):
        return False


def load_support_observability(root, video_id):
    """The best-evidenced current measurement for a video (most frames), or None."""
    if root is None or not video_id:
        return None
    try:
        cuts = json.loads(_ledger_path(root, video_id).read_text(encoding='utf-8')).get('cuts') or {}
    except (OSError, ValueError, AttributeError):
        return None
    current = [m for m in cuts.values()
               if isinstance(m, dict) and m.get('policyVersion') == SUPPORT_OBSERVABILITY_POLICY_VERSION]
    return max(current, key=lambda m: m.get('frameCount') or 0, default=None)
