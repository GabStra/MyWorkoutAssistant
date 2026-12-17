"""Refit a retained terminal cycle into a new workspace for production revalidation."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.acceptance import invalidate_retained_acceptance
from exercise_motion_pkg.preview import write_baked_preview_html


def refit(selected: Path, output: Path, *, fit_input: Path | None = None):
    selected, output = selected.resolve(), output.resolve()
    if output.exists() or selected in output.parents or output.name != 'selected':
        raise ValueError('Use a new exercise workspace ending in /selected')
    skeleton, = selected.glob('*_wear_skeleton.json')
    video, = selected.glob('*_selected_input.mp4')
    manifest = json.loads((selected / 'selection_manifest.json').read_text(encoding='utf-8-sig'))
    entry = manifest['selected']
    if len(manifest.get('selectedResults', [])) != 1:
        raise ValueError('Expected one retained selection')
    if bake.selected_skeleton_file_identity(skeleton) != entry['selectedSkeletonIdentity']:
        raise ValueError('Retained skeleton identity mismatch')
    payload = json.loads(skeleton.read_bytes())
    state = bake.validate_artifact_state(payload['artifactState'], movement_payload=payload)
    if state['artifactClass'] != bake.CYCLIC_REBAKE or not state['terminal']:
        raise ValueError('Expected a retained terminal cycle')
    pose = payload['sourcePoseReference']
    if hashlib.sha256(video.read_bytes()).hexdigest() != pose['sourceVideoSha256']:
        raise ValueError('Retained video and pose differ')
    contract = payload['exerciseMotionContract']
    if fit_input is not None:
        source = json.loads(fit_input.read_bytes())['payload']
        prior = bake.validate_artifact_state(source['artifactState'], movement_payload=source)
        def frame_clock(item):
            return [(frame['sourceFrameIndex'], frame['sourceTimeSec'], frame.get('inferenceFrameIndex'))
                    for frame in item['frames']]
        if (source.get('fixedRig') or source.get('exerciseMotionContract') != contract
                or source.get('sourcePoseReference') != pose or frame_clock(source) != frame_clock(payload)
                or not prior['terminal'] or prior['artifactClass'] != bake.CYCLIC_REBAKE
                or any(prior['selectionEvidence'][key] != state['selectionEvidence'][key]
                       for key in ('fullClipBake', 'cycleSelection'))):
            raise ValueError('Pre-fit input does not match the retained source cycle')
        payload = source
        state = prior
    elif payload.get('fixedRig'):
        raise ValueError('A fitted rig requires the matching pre-fit capture via --fit-input')
    capture = output.parent / 'retained-refit'
    (capture / 'input').mkdir(parents=True, exist_ok=False)
    shutil.copyfile(video, capture / 'input/selected_segment.mp4')
    digest = bake._selected_section_bake_code_digest()['sha256']
    payload.pop('preRenderDeterministicGate', None)
    payload.pop('controlledMotionFit', None)
    payload.pop('selectedSectionBakePathCodeDigest', None)
    fitted, _ = bake.constrain_baked_payload_to_source_articulation(
        payload, source_foot_support_evidence=payload['sourceFootSupportEvidence'],
        exercise_motion_contract=contract, source_pose_reference=pose,
        fit_input_capture_directory=capture, fit_input_variant_identity='retained-cycle',
        source_interval_authority=payload.get('preReconstructionSourceIntervalAuthority'),
        lineage_selection_evidence=state['selectionEvidence'])
    bake.write_json_atomic(capture / 'result.json', fitted)
    if not (fitted.get('controlledMotionFit') or {}).get('applied'):
        raise ValueError('Retained fit failed: ' + str(fitted.get('controlledMotionFit', {}).get('reason')))
    fitted['artifactState'] = bake.artifact_state_for_baked_payload(
        fitted, contract=contract, selection_class=bake.CYCLE_SELECTION,
        selection_evidence=state['selectionEvidence'])
    gate = bake.pre_render_deterministic_gate(
        fitted, bake.source_pose_reference_for_motion(pose, fitted, include_adjacent_boundary_evidence=True),
        exercise_motion_contract=contract, require_terminal=True)
    if not gate['passed'] or bake.postprocess_geometry_rejections(fitted, contract):
        raise ValueError(f"Retained cycle failed final geometry: {gate['rejectionReasons']}")
    if digest != bake._selected_section_bake_code_digest()['sha256']:
        raise RuntimeError('Bake implementation changed during refit')
    fitted['preRenderDeterministicGate'] = gate
    fitted['selectedSectionBakePathCodeDigest'] = digest
    fitted['selectedSectionBakeCacheVersion'] = bake.SELECTED_SECTION_BAKE_CACHE_VERSION
    output.mkdir()
    for path in selected.iterdir():
        if path.name.endswith(('_selected_input.mp4', '_selected_input.webm', '.js')):
            shutil.copy2(path, output / path.name)
    shutil.copytree(selected / 'segment_detection', output / 'segment_detection')
    target = output / skeleton.name
    bake.write_json_atomic(target, fitted)
    render_for_review(selected, output)


@bake.browser_worker(task_name='retained_refit_preview')
def render_for_review(selected: Path, output: Path):
    selected, output = selected.resolve(), output.resolve()
    target, = output.glob('*_wear_skeleton.json')
    fitted = json.loads(target.read_bytes())
    if (fitted['selectedSectionBakePathCodeDigest'] != bake._selected_section_bake_code_digest()['sha256']
            or bake.postprocess_geometry_rejections(fitted, fitted['exerciseMotionContract'])):
        raise ValueError('Stale or invalid refit')
    manifest = json.loads((selected / 'selection_manifest.json').read_text(encoding='utf-8-sig'))
    entry = manifest['selected']
    prefix = target.name.removesuffix('_wear_skeleton.json')
    preview = output / f'{prefix}_interactive_preview.html'
    write_baked_preview_html(preview, fitted, three_module_path=next(output.glob('three.module*.js')))
    shutil.copyfile(preview, output / f'{prefix}_selected_preview.html')
    with bake.browser_session(bake.launch_chromium_browser) as browser:
        page = browser.new_page(viewport={'width': 960, 'height': 720})
        page.goto(preview.as_uri(), wait_until='networkidle')
        page.wait_for_function('() => !!window.exerciseMotionAutomation')
        urls = bake.render_baked_wear_frames_with_playwright(
            page, export_payload=fitted, frame_indices=bake.dense_loop_review_video_frame_indices(fitted),
            options={})
        rendered, quality = bake.write_validated_review_video_from_data_urls(
            urls, output / f'{prefix}_selected_preview.webm',
            fps=bake.parse_review_video_fps(fitted, frame_count=len(urls)))
        if not quality['passed'] or rendered.suffix != '.webm':
            raise RuntimeError(f'Review video not ready: {quality}')
        page.close()
    for key in ('packagedSkeletonReviewParity', 'packagedArtifactClass', 'packagedArtifactState',
                'selectedSkeletonIdentity', 'packagedWearSkeletonPath'):
        entry.pop(key, None)
    # A retained backup still records the original selection directory.
    recorded = Path(entry['selectedWearSkeletonPath']).parent
    for key, value in list(entry.items()):
        if isinstance(value, str) and Path(value).parent in (selected, recorded):
            entry[key] = str(output / Path(value).name)
    entry['artifactState'] = fitted['artifactState']
    ranking = entry['ranking']['payload']
    for key in list(ranking):
        if key.startswith('materialized') or key in ('finalOutputValidation', 'acceptanceDecision'):
            del ranking[key]
    manifest.update(selected=entry, selectedResults=[entry], retainedRefitPending=True,
                    selectionStatus='needs_manual_review', selectedPreviewHtmlPath=str(preview))
    bake.write_json_atomic(output / 'selection_manifest.json', manifest)
    invalidate_retained_acceptance(output, 'retained_refit_requires_fresh_review')
    print(f'Refit ready for production review: {target}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('selected', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--fit-input', type=Path)
    args = parser.parse_args()
    refit(args.selected, args.output, fit_input=args.fit_input)
