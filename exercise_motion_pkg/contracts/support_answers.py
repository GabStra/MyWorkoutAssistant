"""Validate body support observations, visibility and contact timeline answers."""

import numpy as np
from copy import deepcopy


POLICY_VERSION = 7
_SUPPORT_SURFACES = {'floor', 'bench', 'seat', 'wall', 'other'}
_HAND_SUPPORT_SURFACES = _SUPPORT_SURFACES | {'fixed_bar'}
_ANKLE_SUPPORT_SURFACES = {'fixed_bar', 'other'}
_OBSERVATION_FIELDS = {
    'torsoSurface', 'pelvisAndUpperBackSameSurface', 'pelvis', 'upperBack', 'head',
    'pelvisContactSurface', 'upperBackContactSurface', 'headContactSurface',
    'leftFoot', 'rightFoot', 'leftFootSurface', 'rightFootSurface',
    'leftFootSurfaceMotion', 'rightFootSurfaceMotion',
    'leftFootSurfaceOrientation', 'rightFootSurfaceOrientation',
    'leftFootContactContinuity', 'rightFootContactContinuity',
    'leftFootSurfaceImageRegion', 'rightFootSurfaceImageRegion',
    'leftHand', 'rightHand', 'leftHandContactSurface', 'rightHandContactSurface',
    'handsSameHorizontalSurface', 'observations',
    'leftKnee', 'rightKnee', 'leftKneeContactSurface', 'rightKneeContactSurface',
    'leftAnkle', 'rightAnkle', 'leftAnkleContactSurface', 'rightAnkleContactSurface',
}
CONTACT_TIMELINE_POLICY_VERSION = 8
_SUPPORTED_CONTACT_TIMELINE_POLICY_VERSIONS = {5, 6, CONTACT_TIMELINE_POLICY_VERSION}
NONFOOT_VISIBILITY_POLICY_VERSION = 1
_NONFOOT_VISIBILITY_CHOICES = ('visible', 'occluded', 'unknown')
_CONTACT_STATES = {'full_sole', 'forefoot', 'heel_only', 'airborne', 'unknown', 'direct_contact', 'no_contact'}
_CONTACT_SURFACES = {'ground', 'raised_surface', 'none', 'unknown',
                     *_SUPPORT_SURFACES, *_HAND_SUPPORT_SURFACES, *_ANKLE_SUPPORT_SURFACES}
_CONTACT_TIMELINE_FOOT_BATCH_SIZE = 6
_STATIONARY_SOLE_REVIEW_IMAGES_PER_REQUEST = 5
_NONFOOT_STATES = ('stationary_support', 'moving', 'unsupported', 'unknown')
_NONFOOT_FIELDS = ('pelvis', 'upperBack', 'head',
                   *(f'{side}{part}' for side in ('left', 'right') for part in ('Hand', 'Knee', 'Ankle')))
# One table owns the non-foot state/surface vocabulary: the canonical surface
# field, the surfaces that count as actual stationary support, and the surfaces
# that may accompany an explicit unknown. Moving accepts the union of both sets.
_NONFOOT_PAIR_FIELD_SPECS = (
    ('pelvis', 'pelvisContactSurface', _SUPPORT_SURFACES, {'none', 'unknown'}),
    ('upperBack', 'upperBackContactSurface', _SUPPORT_SURFACES, {'none', 'unknown'}),
    ('head', 'headContactSurface', _SUPPORT_SURFACES, {'none', 'unknown'}),
    ('leftHand', 'leftHandContactSurface', _HAND_SUPPORT_SURFACES,
     _HAND_SUPPORT_SURFACES | {'moving_implement', 'none', 'unknown'}),
    ('rightHand', 'rightHandContactSurface', _HAND_SUPPORT_SURFACES,
     _HAND_SUPPORT_SURFACES | {'moving_implement', 'none', 'unknown'}),
    ('leftKnee', 'leftKneeContactSurface', _SUPPORT_SURFACES,
     _SUPPORT_SURFACES | {'none', 'unknown'}),
    ('rightKnee', 'rightKneeContactSurface', _SUPPORT_SURFACES,
     _SUPPORT_SURFACES | {'none', 'unknown'}),
    ('leftAnkle', 'leftAnkleContactSurface', _ANKLE_SUPPORT_SURFACES,
     _ANKLE_SUPPORT_SURFACES | {'none', 'unknown'}),
    ('rightAnkle', 'rightAnkleContactSurface', _ANKLE_SUPPORT_SURFACES,
     _ANKLE_SUPPORT_SURFACES | {'none', 'unknown'}),
)
_SUPPORT_ENUM_FIELDS = {
    **{field: _NONFOOT_STATES for field in _NONFOOT_FIELDS},
    **{f'{side}FootContactContinuity': {'continuous', 'intermittent', 'unknown'} for side in ('left', 'right')},
    **{f'{side}FootSurfaceMotion': {'stationary', 'moving', 'unknown'} for side in ('left', 'right')},
    **{f'{side}FootSurfaceOrientation': {'horizontal', 'inclined', 'vertical', 'unknown'} for side in ('left', 'right')},
    **{surface_field: set(stationary) | set(unknown_surfaces)
       for _, surface_field, stationary, unknown_surfaces in _NONFOOT_PAIR_FIELD_SPECS},
    'torsoSurface': {'horizontal', 'inclined', 'vertical', 'unknown'},
    'leftFoot': {'stationary_full_sole', 'stationary_forefoot', 'supported_dorsum', 'moving', 'unknown'},
    'rightFoot': {'stationary_full_sole', 'stationary_forefoot', 'supported_dorsum', 'moving', 'unknown'},
    'leftFootSurface': {'ground', 'raised_surface', 'unknown'},
    'rightFootSurface': {'ground', 'raised_surface', 'unknown'},
}


def validated_body_support_answer(observed):
    """Return only current, schema-valid support claims; incomplete fields stay unknown."""
    if (not isinstance(observed, dict)
            or observed.get('status') != 'observed'
            or observed.get('source') != 'exact_source_visual_support_observation'
            or not isinstance(observed.get('sourceVideoSha256'), str)
            or not observed['sourceVideoSha256'].strip()
            or observed.get('policyVersion') != POLICY_VERSION):
        return None
    answer = observed.get('observation')
    if not isinstance(answer, dict) or not answer or set(answer) - _OBSERVATION_FIELDS:
        return None
    if not set(answer).intersection(_OBSERVATION_FIELDS - {'observations'}):
        return None
    answer = deepcopy(answer)
    for field, choices in _SUPPORT_ENUM_FIELDS.items():
        if field in answer and (not isinstance(answer[field], str) or answer[field] not in choices):
            return None
    for field in ('pelvisAndUpperBackSameSurface', 'handsSameHorizontalSurface'):
        if field in answer and not isinstance(answer[field], bool):
            return None
    if 'observations' in answer and not isinstance(answer['observations'], str):
        return None
    for region in ('pelvis', 'upperBack', 'head'):
        state, surface = answer.get(region), answer.get(f'{region}ContactSurface')
        if state == 'stationary_support' and surface not in _SUPPORT_SURFACES:
            answer.pop(region, None)
            answer.pop(f'{region}ContactSurface', None)
        elif state == 'unknown' and surface in _SUPPORT_SURFACES:
            answer.pop(region, None)
            answer.pop(f'{region}ContactSurface', None)
    if answer.get('pelvisAndUpperBackSameSurface') is True:
        same_surface = (
            answer.get('pelvis') == answer.get('upperBack') == 'stationary_support'
            and answer.get('pelvisContactSurface') in _SUPPORT_SURFACES
            and answer.get('pelvisContactSurface') == answer.get('upperBackContactSurface')
        )
        if not same_surface:
            answer.pop('pelvisAndUpperBackSameSurface', None)
    for side in ('left', 'right'):
        region = answer.get(f'{side}FootSurfaceImageRegion')
        if region is not None:
            try:
                polygon = np.asarray(region.get('polygonNormalizedXY'), dtype=float)
                valid = (polygon.ndim == 2 and polygon.shape[1] == 2 and len(polygon) >= 3
                         and np.isfinite(polygon).all() and np.all((polygon >= 0.) & (polygon <= 1.))
                         and region.get('sourceVideoSha256') == observed.get('sourceVideoSha256')
                         and region.get('sourceClock') == 'video_frame_zero_seconds'
                         and isinstance(region.get('nativeVideoFrameIndex'), int)
                         and region['nativeVideoFrameIndex'] >= 0)
                if valid:
                    edges = np.roll(polygon, -1, axis=0)-polygon
                    turns = edges[:, 0]*np.roll(edges[:, 1], -1)-edges[:, 1]*np.roll(edges[:, 0], -1)
                    uncertainty = float(region.get('uncertaintyPixels') or 0.)
                    valid = (bool(np.all(turns > 0.) or np.all(turns < 0.))
                             and np.isfinite(uncertainty) and uncertainty >= 0.)
            except (AttributeError, TypeError, ValueError):
                valid = False
            if not valid:
                answer.pop(f'{side}FootSurfaceImageRegion', None)
        if (answer.get(f'{side}Foot') == 'supported_dorsum'
                and answer.get(f'{side}FootSurface') != 'raised_surface'):
            answer.pop(f'{side}Foot', None)
            answer.pop(f'{side}FootSurface', None)
        if (answer.get(f'{side}Foot') in {'stationary_full_sole', 'stationary_forefoot'}
                and answer.get(f'{side}FootSurface') not in {'ground', 'raised_surface'}):
            answer.pop(f'{side}Foot', None)
            answer.pop(f'{side}FootSurface', None)
        if answer.get(f'{side}Foot') == 'unknown':
            if answer.get(f'{side}FootSurface') in {'ground', 'raised_surface'}:
                answer.pop(f'{side}Foot', None)
                answer.pop(f'{side}FootSurface', None)
    for side in ('left', 'right'):
        if (answer.get(f'{side}Ankle') == 'stationary_support'
                and answer.get(f'{side}AnkleContactSurface') not in _ANKLE_SUPPORT_SURFACES):
            answer.pop(f'{side}Ankle', None)
            answer.pop(f'{side}AnkleContactSurface', None)
        if (answer.get(f'{side}Knee') == 'stationary_support'
                and answer.get(f'{side}KneeContactSurface') not in _SUPPORT_SURFACES):
            answer.pop(f'{side}Knee', None)
            answer.pop(f'{side}KneeContactSurface', None)
        if (answer.get(f'{side}Hand') == 'stationary_support'
                and answer.get(f'{side}HandContactSurface') not in _HAND_SUPPORT_SURFACES):
            answer.pop(f'{side}Hand', None)
    for field in _NONFOOT_FIELDS:
        if answer.get(field) == 'unsupported' and answer.get(f'{field}ContactSurface') != 'none':
            answer.pop(field, None)
            answer.pop(f'{field}ContactSurface', None)
    if answer.get('handsSameHorizontalSurface') is True and not (
            answer.get('leftHand') == answer.get('rightHand') == 'stationary_support'):
        answer.pop('handsSameHorizontalSurface', None)
    if not set(answer).intersection(_OBSERVATION_FIELDS - {'observations'}):
        return None
    return answer


def _contact_region_for_locator(joint):
    if joint in {'left_shoulder', 'right_shoulder'}:
        return 'upper_back'
    return 'hand' if joint.endswith('_wrist') else joint.rsplit('_', 1)[-1]


def _validated_nonfoot_visibility_by_sample(review, *, expected_video_sha256=None):
    """Validate an independent source-bound non-foot visibility review receipt."""
    if (not isinstance(review, dict)
            or review.get('schemaVersion') != 1
            or review.get('policyVersion') != NONFOOT_VISIBILITY_POLICY_VERSION
            or review.get('source') != 'exact_source_visual_nonfoot_visibility_review'
            or review.get('sourceClock') != 'video_frame_zero_seconds'
            or review.get('status') != 'observed'
            or not isinstance(review.get('sourceVideoSha256'), str)
            or not review['sourceVideoSha256']
            or not isinstance(review.get('requestSha256'), str)
            or not review['requestSha256']
            or not isinstance(review.get('responseSha256'), str)
            or not review['responseSha256']
            or not isinstance(review.get('reviewIdentity'), dict)
            or not review['reviewIdentity']):
        return None
    digest = review['sourceVideoSha256']
    if expected_video_sha256 is not None and digest != expected_video_sha256:
        return None
    rows = review.get('samples')
    if not isinstance(rows, list):
        return None
    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        sample_id = row.get('sampleId')
        side = row.get('side')
        landmark = row.get('landmark')
        joint_name = row.get('jointName')
        contact_region = row.get('contactRegion')
        visibility = row.get('visibility')
        source_frame_index = row.get('sourceFrameIndex')
        pose_frame_index = row.get('sourcePoseFrameIndex')
        try:
            source_time = float(row.get('sourceTimeSec'))
            source_fps = float(row.get('sourceFps'))
        except (TypeError, ValueError, OverflowError):
            return None
        if (not isinstance(sample_id, str) or not sample_id or sample_id in by_id
                or side not in {'left', 'right', 'center'}
                or landmark not in {'knee', 'joint', 'region'}
                or (joint_name is not None and (not isinstance(joint_name, str) or not joint_name))
                or (contact_region is not None and (not isinstance(contact_region, str) or not contact_region))
                or visibility not in _NONFOOT_VISIBILITY_CHOICES
                or type(source_frame_index) is not int or source_frame_index < 0
                or type(pose_frame_index) is not int or pose_frame_index < 0
                or not np.isfinite(source_fps) or source_fps <= 0.
                or not np.isfinite(source_time)
                or abs(source_time - source_frame_index / source_fps) > 1e-6):
            return None
        by_id[sample_id] = {
            **row,
            'sourceTimeSec': source_time,
            'sourceFps': source_fps,
        }
    return by_id


def validated_body_support_contact_timeline(observed, *, expected_video_sha256=None,
                                            require_complete=False):
    """Return exact-video, code-timed contact rows; malformed or stale proof is absent."""
    if not isinstance(observed, dict):
        return None
    timeline = observed.get('contactTimeline', observed)
    if (not isinstance(timeline, dict)
            or timeline.get('schemaVersion') != 1
            or timeline.get('policyVersion') not in _SUPPORTED_CONTACT_TIMELINE_POLICY_VERSIONS
            or timeline.get('source') != 'exact_source_visual_contact_timeline'
            or timeline.get('sourceClock') != 'video_frame_zero_seconds'
            or timeline.get('status') != 'observed'
            or not isinstance(timeline.get('sourceVideoSha256'), str)
            or not timeline['sourceVideoSha256']):
        return None
    digest = timeline['sourceVideoSha256']
    if expected_video_sha256 is not None and digest != expected_video_sha256:
        return None
    if 'contactTimeline' in observed:
        if (observed.get('sourceVideoSha256') != digest
                or observed.get('status') != 'observed'
                or observed.get('source') != 'exact_source_visual_support_observation'):
            return None
    visibility_review = observed.get('nonfootVisibilityReview')
    if visibility_review is None and isinstance(timeline, dict):
        visibility_review = timeline.get('nonfootVisibilityReview')
    visibility_by_id = (_validated_nonfoot_visibility_by_sample(
        visibility_review, expected_video_sha256=digest)
        if visibility_review is not None else None)
    rows = timeline.get('samples')
    if not isinstance(rows, list):
        return None
    seen = set()
    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        sample_id, side = row.get('sampleId'), row.get('side')
        landmark = row.get('landmark', 'foot')
        joint_name = row.get('jointName')
        state, surface, visible = row.get('contactState'), row.get('surface'), row.get('visible')
        try:
            source_time = float(row.get('sourceTimeSec'))
            source_fps = float(row.get('sourceFps'))
        except (TypeError, ValueError, OverflowError):
            return None
        source_frame_index = row.get('sourceFrameIndex')
        pose_frame_index = row.get('sourcePoseFrameIndex')
        if (not isinstance(sample_id, str) or not sample_id or sample_id in seen
                or side not in {'left', 'right', 'center'}
                or landmark not in {'foot', 'knee', 'joint', 'region'}
                or not np.isfinite(source_time)
                or type(source_frame_index) is not int or source_frame_index < 0
                or type(pose_frame_index) is not int or pose_frame_index < 0
                or not np.isfinite(source_fps) or source_fps <= 0.
                or abs(source_time - source_frame_index / source_fps) > 1e-6
                or state not in _CONTACT_STATES or surface not in _CONTACT_SURFACES
                or type(visible) is not bool
                or type(row.get('sourceTrackStationary')) is not bool
                or (row.get('sourceTrackStationary') is False
                    and not (landmark == 'joint'
                             and joint_name in {'left_shoulder', 'right_shoulder'}
                             and row.get('contactRegion') == 'upper_back')
                    and not (landmark == 'foot' and row.get('reviewOnly') is True)
                    and not (landmark == 'region' and row.get('contactRegion') in {'upper_back', 'foot'}))):
            return None
        if landmark == 'region':
            region = row.get('contactRegion')
            valid_region = (
                joint_name is None
                and ((region == 'upper_back' and side == 'center'
                      and timeline.get('policyVersion') in {6, CONTACT_TIMELINE_POLICY_VERSION})
                     or (region == 'foot' and side in {'left', 'right'}
                         and timeline.get('policyVersion') == CONTACT_TIMELINE_POLICY_VERSION))
            )
            if not valid_region:
                return None
        if landmark == 'knee' and joint_name != f'{side}_knee':
            return None
        if landmark == 'joint' and (not isinstance(joint_name, str)
                                    or joint_name not in {
                                        'pelvis', 'head', 'left_shoulder', 'right_shoulder',
                                        'left_wrist', 'right_wrist', 'left_ankle', 'right_ankle'}):
            return None
        if landmark == 'joint' and joint_name.startswith(('left_', 'right_')) \
                and side != joint_name.split('_', 1)[0]:
            return None
        if landmark == 'joint' and not joint_name.startswith(('left_', 'right_')) and side != 'center':
            return None
        if landmark == 'foot' and (joint_name is not None or row.get('contactRegion') is not None):
            return None
        if row.get('reviewOnly') is True and (
                landmark != 'foot' or row.get('sourceTrackStationary') is not False):
            return None
        if landmark in {'knee', 'joint'} and row.get(
                'contactRegion', _contact_region_for_locator(joint_name)) != _contact_region_for_locator(joint_name):
            return None
        if visible is False and state not in {'unknown', 'direct_contact', 'no_contact'}:
            return None
        if state in {'full_sole', 'forefoot', 'heel_only', 'airborne'} and landmark != 'foot':
            return None
        if state in {'full_sole', 'forefoot', 'heel_only'}:
            if visible is not True or surface not in {'ground', 'raised_surface'}:
                return None
        elif state == 'airborne' and surface not in {'none', 'unknown'}:
            return None
        elif state == 'unknown' and surface not in {'none', 'unknown'}:
            return None
        elif state == 'direct_contact':
            allowed_surfaces = (_SUPPORT_SURFACES | _HAND_SUPPORT_SURFACES
                                | _ANKLE_SUPPORT_SURFACES)
            if landmark == 'region' and row.get('contactRegion') == 'foot':
                allowed_surfaces = allowed_surfaces | {'raised_surface'}
            if (landmark not in {'knee', 'joint', 'region'}
                    or surface not in allowed_surfaces):
                return None
        elif state == 'no_contact' and (landmark not in {'knee', 'joint', 'region'}
                                         or surface not in {'none', 'unknown'}):
            return None
        seen.add(sample_id)
        vis_row = visibility_by_id.get(sample_id) if visibility_by_id is not None else None
        independently_visible = (
            vis_row is not None
            and vis_row.get('visibility') == 'visible'
            and vis_row.get('side') == side
            and vis_row.get('landmark') == landmark
            and vis_row.get('jointName') == joint_name
            and vis_row.get('contactRegion') == row.get('contactRegion')
            and vis_row.get('sourceFrameIndex') == source_frame_index
            and vis_row.get('sourcePoseFrameIndex') == pose_frame_index
            and abs(vis_row['sourceFps'] - source_fps) <= 1e-6
            and abs(vis_row['sourceTimeSec'] - source_time) <= 1e-6
        )
        # This atlas's choice is the model's contact label, not an independent
        # finding that the interface was visible. Preserve it as raw evidence
        # until an exact-source visibility review confirms the interface was visible.
        unverified_nonfoot_label = (
            landmark in {'knee', 'joint', 'region'}
            and state in {'direct_contact', 'no_contact'}
            and not independently_visible)
        effective_state = 'unknown' if unverified_nonfoot_label else state
        effective_surface = ('unknown' if unverified_nonfoot_label else surface)
        if unverified_nonfoot_label:
            normalized.append({
                **row, 'sourceTimeSec': source_time,
                'contactState': effective_state, 'surface': effective_surface,
                'rawContactState': row.get('rawContactState', state),
                'rawContactSurface': row.get('rawContactSurface', surface),
                'effectiveVisibility': 'unknown',
            })
        elif landmark in {'knee', 'joint', 'region'} and state in {'direct_contact', 'no_contact'}:
            normalized.append({
                **row, 'sourceTimeSec': source_time,
                'visible': True, 'effectiveVisibility': 'visible',
            })
        else:
            normalized.append({**row, 'sourceTimeSec': source_time})
    sample_ids = {row['sampleId'] for row in normalized}
    declared_complete = timeline.get('complete')
    if declared_complete is not None and type(declared_complete) is not bool:
        return None
    missing = timeline.get('missingSampleIds')
    expected = timeline.get('expectedSampleIds')
    if missing is not None:
        if (not isinstance(missing, list) or len(set(missing)) != len(missing)
                or any(not isinstance(item, str) or not item for item in missing)):
            return None
        missing_set = set(missing)
        if sample_ids & missing_set:
            return None
        if expected is not None:
            if (not isinstance(expected, list) or len(set(expected)) != len(expected)
                    or any(not isinstance(item, str) or not item for item in expected)
                    or not sample_ids <= set(expected)
                    or set(expected) - sample_ids != missing_set):
                return None
        if declared_complete is True and missing_set:
            return None
    elif expected is not None:
        if (not isinstance(expected, list) or len(set(expected)) != len(expected)
                or any(not isinstance(item, str) or not item for item in expected)
                or sample_ids != set(expected)):
            return None
    if declared_complete is False and expected is not None and sample_ids == set(expected):
        return None
    if declared_complete is True and expected is None:
        # A completeness claim that cannot name its expected sample set is not
        # verifiable and must not masquerade as full coverage.
        return None
    if require_complete and declared_complete is not True:
        return None
    return normalized
