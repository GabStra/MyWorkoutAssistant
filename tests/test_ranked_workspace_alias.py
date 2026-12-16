import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

from exercise_motion_pkg.bake_and_rank import RankedCandidate, _reuse_ranked_workspaces


def test_rank_change_reuses_exact_window_but_not_changed_bytes_or_clock(tmp_path):
    source = tmp_path / 'original.mp4'
    source.write_bytes(b'original')
    request = SimpleNamespace(workspace=tmp_path)
    hint = {'startSeconds': 1., 'endSeconds': 4.}
    original = RankedCandidate(0, 0, 'hinge', 'Hinge', 'hinge', {
        'videoPath': str(source), 'videoId': 'demo', 'sourceWindowHint': hint})
    changed = replace(original, candidate_rank=2)
    root = tmp_path / original.workspace_slug
    (root / 'segment_detection').mkdir(parents=True)
    (root / 'generation_checkpoint.json').write_text('{}')
    (root / 'segment_detection/segment_selection.json').write_text(json.dumps({
        'exerciseName': 'Hinge', 'sourceChunkHint': hint,
        'sourceVideoSha256': hashlib.sha256(source.read_bytes()).hexdigest()}))
    alias, = _reuse_ranked_workspaces([changed], request)
    assert alias.workspace_slug == original.workspace_slug
    assert alias.candidate_rank == 2
    shifted = replace(changed, candidate={**changed.candidate,
                                        'sourceWindowHint': dict(hint, startSeconds=1.0001)})
    assert _reuse_ranked_workspaces([shifted], request)[0].workspace_slug == shifted.workspace_slug
    source.write_bytes(b'other')
    assert _reuse_ranked_workspaces([changed], request)[0].workspace_slug == changed.workspace_slug
