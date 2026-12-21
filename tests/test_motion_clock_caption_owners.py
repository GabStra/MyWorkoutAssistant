import json
from fractions import Fraction
from types import SimpleNamespace
import pytest


def test_receipt_identity_and_clock_recheck(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_frame_clock as old
    from exercise_motion_pkg.infrastructure import verified_frame_clock as impl
    from exercise_motion_pkg import inferred_foot_support as consumer
    assert consumer.verified_review_frame_rows is old.verified_review_frame_rows is impl.verified_review_frame_rows
    video = tmp_path / 'fixture.mp4'
    video.write_bytes(b'fake1')
    clock_path = old.source_frame_clock_path_for_video(video)
    digest = old.sha256_file(video)
    frames = [dict(outputFrameIndex=i, sourceFrameIndex=i, sourceTimeSec=i/25) for i in range(5)]
    receipt = dict(schemaVersion=2, sourceVideoPath=str(video), sourceVideoSha256=digest,
                   outputVideoPath=str(video), outputVideoSha256=digest, outputFrameCount=5,
                   sourceFrameCount=5, sourceFps=25., outputFps=25., frames=frames)
    clock_path.write_text(json.dumps(receipt))
    monkeypatch.setattr(impl, '_read_verified_clock_metadata', lambda *_: SimpleNamespace(fps=25., frame_count=5))
    monkeypatch.setattr(impl, '_read_decoded_frame_timestamps', lambda *a, **k: ([i/25 for i in range(5)],1/10000))
    monkeypatch.setattr(impl, '_read_decoded_frame_pts_ticks', lambda *a, **k: ([400*i for i in range(5)],Fraction(1,10000)))
    with old._verified_clock_decode_scope():
        for _ in range(2):
            rows = consumer.verified_review_frame_rows(receipt, expected_video_path=video, frame_ordinals=[0,1,2], excluded_ordinals={1})
            assert [r['parentFrameIndex'] for r in rows] == [0,2]
        frames[1]['sourceTimeSec'] += .01
        clock_path.write_text(json.dumps(receipt))
        with pytest.raises(ValueError,match='exposure time'):
            old.load_verified_source_frame_clock(clock_path)
        video.write_bytes(b'fake2')
        with pytest.raises(ValueError,match='source identity'):
            consumer.load_verified_source_frame_clock(clock_path)


def test_caption_callback_deadline_and_options():
    from exercise_motion_pkg import source_pose_metrics as old
    from exercise_motion_pkg.infrastructure import caption_request as impl
    assert old.call_caption_images_json is impl.call_caption_images_json
    seen = []
    def callback(**kwargs):
        seen.append(kwargs)
        raise TimeoutError('fixed')
    with pytest.raises(TimeoutError,match='fixed'):
        old.call_caption_images_json(callback,frame_paths=[],prompt='test',max_tokens=0,request_timeout_seconds=.2,
                                     disable_reasoning=True,json_response=True,temperature=-1,top_p=2,top_k=-1)
    assert seen == [dict(frame_paths=[],prompt='test',max_tokens=1,request_timeout_seconds=1.,
                         disable_reasoning=True,json_response=True,temperature=0.,top_p=1.,top_k=0)]
