"""Resolve a stationary stance discontinuity without treating a batch edge as motion."""
from copy import deepcopy
import hashlib


def suspect_intervals(finding, page_size, group_size):
    """Only whole, uniform batches with a full-sole observation on BOTH sides."""
    rows = finding.get('frameObservations') or []
    decisions = finding.get('decisions') or []
    if (not finding.get('confirmed') or not rows or not page_size or not group_size
            or len(rows) != finding.get('reviewedFrameCount')
            or len(decisions) != (len(rows) + page_size - 1) // page_size):
        return
    for start in range(group_size, len(decisions) - group_size, group_size):
        stop = start + group_size
        if decisions[start:stop] != ['stationary_forefoot_ground'] * group_size:
            continue
        if not all(decisions[j] == 'stationary_full_sole_ground' for j in (start-1, stop)):
            continue
        first, end = start * page_size, stop * page_size
        left, right = first - page_size, min(len(rows), end + page_size)
        if all(rows[i].get('outputFrameIndex') == i
               and rows[i].get('heelMotion') == rows[i].get('forefootMotion') == 'stationary'
               and rows[i].get('contactState') == (
                   'forefoot_ground' if first <= i < end else 'full_sole_ground')
               for i in range(left, right)):
            yield dict(first=first, end=end, contextFirst=left, contextEnd=right)


def full_stance(answer, side):
    return (answer.get(side+'Foot') == 'stationary_full_sole'
            and answer.get(side+'FootSurface') == 'ground'
            and answer.get(side+'FootContactContinuity') == 'continuous'
            and answer.get(side+'FootSurfaceMotion') == 'stationary')


def review_boundaries(finding, side, answer, pages, cache_dir, model, caption_images,
                      page_size, group_size):
    from exercise_motion_pkg.infrastructure.caption_request import call_caption_images_json
    from exercise_motion_pkg.infrastructure.model_json import extract_json_object
    from exercise_motion_pkg.review_questions import answer_question
    if not full_stance(answer, side):
        return
    for interval in suspect_intervals(finding, page_size, group_size):
        group = pages[interval['first']//page_size-1:interval['end']//page_size+1]
        images = [page['sheet'] for page in group]
        identity = dict(model=model, side=side, sampling=[p['sourceboundIdentity'] for p in group],
                        schema=SCHEMA, policy=1)

        def ask():
            raw = call_caption_images_json(
                caption_images, frame_paths=images, prompt=PROMPT, max_tokens=64,
                disable_reasoning=True, json_response=True, response_schema=SCHEMA,
                temperature=0., top_p=1., top_k=1)
            return raw, extract_json_object(raw)

        def valid(value):
            return (isinstance(value, dict) and set(value) == {'sole'}
                    and value['sole'] in SCHEMA['properties']['sole']['enum'])

        _, parsed = answer_question(
            directory=cache_dir/'questions', name='sole-boundary-v1',
            prompt=PROMPT, frames=images, max_tokens=64, identity=identity, operation=ask,
            reusable=valid)
        finding.setdefault('boundaryReviews', []).append({
            **interval, 'sole': parsed['sole'] if valid(parsed) else 'unclear',
            'sheetHashes': [hashlib.sha256(path.read_bytes()).hexdigest() for path in images],
            'promptSha256': hashlib.sha256(PROMPT.encode()).hexdigest(),
            'reviewer': model, 'policy': 1})


def _verified_span(evidence, side, interval):
    digest = evidence.get('sourceVideoSha256')
    material = evidence.get('sourceMaterialStationarityEvidence') or {}
    if not digest or material.get('sourceVideoSha256') != digest:
        return False
    for episode in material.get('episodes', []):
        if (episode.get('side') != side or episode.get('contactState') != 'full_sole'
                or episode.get('sourceVideoSha256') != digest or episode.get('passed') is not True
                or episode['startFrame'] > interval['contextFirst']
                or episode['endFrame'] < interval['contextEnd'] - 1):
            continue
        length = episode['endFrame'] - episode['startFrame'] + 1
        if all(track.get('reference') == 'registered_scene'
               and track.get('validFrameCount') == track.get('frameCount') == length
               and track.get('available') is True
               for track in (episode.get('heel') or {}, episode.get('toe') or {})):
            return True
    return False


def reconcile(evidence, refresh):
    """Try a fresh classifier derivation; retain it only with independent video proof."""
    review = evidence['stationarySoleIntervalReview']
    if not any(finding.get('boundaryReviews') for finding in (review.get('feet') or {}).values()):
        return refresh(evidence)
    proposed = deepcopy(review)
    size = review['framesPerChunk']
    changed = []
    for side, finding in proposed['feet'].items():
        for interval in finding.get('boundaryReviews', []):
            if interval['sole'] != 'grounded_throughout':
                continue
            first, end = interval['first'], interval['end']
            rows = finding['frameObservations'][first:end]
            interval['originalContactStates'] = [row['contactState'] for row in rows]
            interval['originalDecisions'] = finding['decisions'][first//size:end//size]
            for row in rows:
                row['contactState'] = 'full_sole_ground'
            finding['decisions'][first//size:end//size] = [
                'stationary_full_sole_ground'] * ((end-first)//size)
            changed.append((side, interval))
    if changed:
        candidate = refresh(dict(evidence, stationarySoleIntervalReview=proposed))
        if candidate and all(_verified_span(candidate, side, iv) for side, iv in changed):
            return candidate
    return refresh(evidence)


PROMPT = ('The chronological images show consecutive sole close-ups of one target foot identified by the yellow tick. '
        'Compare the rear edge of the target shoe to the floor and its own toe throughout ALL images including first and last. '
        'Does the back of that shoe visibly lift or pivot, is it held elevated, or does it remain in contact with the floor? '
        'Ignore the other shoe. Do not infer contact from lack of horizontal motion. A curved outsole or a light midsole alone is not a gap. '
        'Choose grounded_throughout only if heel AND forefoot remain visibly on the ground across all panels. '
        'Choose raised_or_moving for any visible heel gap, rocking, sliding, heel or toe lift. Otherwise choose unclear, including if obscured.')
SCHEMA = {'type':'object','additionalProperties':False,'required':['sole'],'properties':{'sole':{'type':'string','enum':['grounded_throughout','raised_or_moving','unclear']}}}


def conflicts(evidence):
    """Only stop contradictory held stances. A positive motion observation owns a real pivot."""
    from exercise_motion_pkg.support_answers import (
        _CONTACT_TIMELINE_FOOT_BATCH_SIZE, _STATIONARY_SOLE_REVIEW_IMAGES_PER_REQUEST,
        validated_body_support_answer,
    )
    review = evidence.get('stationarySoleIntervalReview') or {}
    digest = evidence.get('sourceVideoSha256')
    body = evidence.get('bodySupportObservation') or {}
    if (not digest or not isinstance(review, dict) or review.get('sourceVideoSha256') != digest
            or not isinstance(body, dict) or body.get('sourceVideoSha256') != digest
            or review.get('framesPerChunk') != _CONTACT_TIMELINE_FOOT_BATCH_SIZE):
        return []
    answer = validated_body_support_answer(body) or {}
    failures = []
    for side in ('left', 'right'):
        finding = (review.get('feet') or {}).get(side) or {}
        if not full_stance(answer, side):
            continue
        decisions = finding.get('boundaryReviews') or []
        for iv in suspect_intervals(finding, review['framesPerChunk'],
                                    _STATIONARY_SOLE_REVIEW_IMAGES_PER_REQUEST):
            check = next((entry for entry in decisions if all(
                entry.get(k) == v for k, v in iv.items())), {})
            if check.get('sole') != 'raised_or_moving':
                failures.append(dict(iv, side=side, contrast=check.get('sole', 'missing')))
        for iv in decisions:
            if ('originalContactStates' in iv and iv.get('sole') == 'grounded_throughout'
                    and not _verified_span(evidence, side, iv)):
                failures.append(dict(side=side, first=iv['first'], end=iv['end'],
                                     contrast='unverified_material'))
    return failures
