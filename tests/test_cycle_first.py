from exercise_motion_pkg import bake_and_rank as b, controlled_motion as c
import pytest


def test_whole_cycle_binding_rejects_unrelated_input(monkeypatch):
    from exercise_motion_pkg import loop_cycles
    choice = dict(startFrame=0, stopFrameExclusive=2)
    parent = dict(frames=[1, 2], observedCycleProposals=[choice],
                  sourceCyclePreflight=[dict(selection=choice, passed=True)])
    def sliced(payload, selection):
        return dict(payload, loopCycleSelection=selection)
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle', sliced)
    digest = c.canonical_solver_input_digest(parent)
    report = dict(applied=True, cycleSelectionAttempts=[dict(selection=choice, completeIntervalFirst=True)],
                  trajectoryFitTargetSourceDigest=c.canonical_solver_input_digest(sliced(parent, choice)))
    assert c._verified_whole_cycle_link(parent, digest, report)
    report['cycleSelectionAttempts'][-1].pop('completeIntervalFirst')
    assert c._verified_whole_cycle_link(parent, digest, report)
    assert not c._verified_whole_cycle_link(parent, '0'*64, report)
    report['trajectoryFitTargetSourceDigest'] = '0'*64
    assert not c._verified_whole_cycle_link(parent, digest, report)


def test_parent_kept_for_reviewed_and_paired_cuts():
    parent = b.EligibleLoop(-1, {}, 5., 0., 5., artifact_class=b.FULL_CLIP_BAKE)
    cycle = b.EligibleLoop(0, {'type':'detected_cycle'}, 4., 0., 4., artifact_class=b.CYCLE_SELECTION)
    loops = [parent, cycle]
    source = dict(authoritative=True, reason='exact_pre_reconstruction_return_cycle_validated',
                  movementInstance=dict(trimmed=False, reason='cyclic_boundaries_owned_by_observed_3d_cycle_selection'))
    assert b._single_cycle_pass(loops, source, 'primary') == ([cycle], True)
    assert b._single_cycle_pass(loops, source, 'parent') == ([parent], False)
    for field in ('sourcePairExecutionUnit', 'reviewedFullCut'):
        assert b._single_cycle_pass(loops, dict(source, **{field: {'required':True}}), 'primary') == (loops, False)


@pytest.mark.parametrize("status, passes", [
    ("rejected_baked_motion_validation", ["primary", "parent"]),
    ("needs_motion_processing", ["primary"]),
    ("needs_source_review", ["primary"]),
    ("ready_for_selection", ["primary"]),
])
def test_cycle_first_respects_pending_work_and_original_deadline(tmp_path, monkeypatch, status, passes):
    monkeypatch.delenv('EXERCISE_MOTION_CYCLE_FIRST', raising=False)
    request = b.BakeAndRankRequest(tmp_path/'c.json',tmp_path/'out',None, candidate_timeout_seconds=300,
        pre_reconstruction_source_validation=True, final_output_validation=True, max_selected_results=1)
    candidate = b.RankedCandidate(exercise_index=0,candidate_rank=0,exercise_id='row',exercise_name='Row',
                                  exercise_slug='row',candidate={'videoId':'clip','title':'clip'})
    calls=[]
    def run(c, **kw):
        calls.append((kw['interval_pass'],kw['deadline']))
        if status == "ready_for_selection":
            kw["review_items"].append(object())
        return dict(status=status,candidate=c.candidate,
                    deferredFullInterval=kw['interval_pass']=='primary', reconstructionAttempted=True)
    monkeypatch.setattr(b,'process_ranked_candidate',run)
    def unresolved(items, rankings, **kwargs):
        return None, (items[0], b.LoopRanking(score=0., reasons=[], payload={
            "acceptanceDecision": {"status": "needs_manual_review", "failure_owner": "review"}}))
    monkeypatch.setattr(b, 'choose_best_materialized_review_item', unresolved)
    result=b.process_ranked_candidates_until_final_selection([candidate],request=request,
        preview_baker=None,effective_ranker=None,support_dominance_classifier=None,
        prepared_candidate_video_paths={candidate.workspace_slug:tmp_path/'clip.mp4'})
    assert calls == [(name, calls[0][1]) for name in passes]
    assert len(result[0])==1
