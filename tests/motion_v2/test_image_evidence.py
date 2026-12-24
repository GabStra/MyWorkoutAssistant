"""SpinePose's image points: produced on the detector's clock, bound to it, and observed by the source fit."""
import numpy as np
import pytest

from exercise_motion_v2.reconstruct import image_evidence
from exercise_motion_v2.reconstruct.spinepose import SPINE_2D
from exercise_motion_v2.source.evidence import with_spine
from exercise_motion_v2.source.load import SourceError
from exercise_motion_v2.source.projection import Camera, Pose2D
from exercise_motion_v2.source.refine import observe_spine

DETECTOR = {"imageWidth": 200, "imageHeight": 100, "sourceVideoSha256": "v", "sourceFrameClockSha256": "c",
            "frames": [{"sourceFrameOrdinal": i, "sourceTimeSec": i / 30, "joints": {}} for i in range(3)]}


class Seen:
    def image_points(self, video, work_dir):
        points = np.zeros((3, len(SPINE_2D), 3))
        points[...] = 100, 50, 0.9
        points[1, :, 2] = 0  # lost in the middle frame
        return points


def _pose(spine=None, frames=3):
    return Pose2D(np.arange(frames) / 30, np.zeros((frames, 0, 2)), np.zeros((frames, 0)), (), spine)


def test_evidence_round_trips_into_the_pose():
    record = image_evidence.build("clip.mp4", DETECTOR, "work", spine=Seen())
    spine = with_spine(_pose(), DETECTOR, record).spine
    assert spine[0, 0] == pytest.approx([1.0, 0.5, 0.9])  # x in image heights
    assert not spine[1, :, 2].any()


def test_evidence_of_other_exposures_is_refused():
    record = image_evidence.build("clip.mp4", DETECTOR, "work", spine=Seen())
    with pytest.raises(SourceError):
        with_spine(_pose(), {**DETECTOR, "sourceFrameClockSha256": "other"}, record)


def test_only_the_change_of_the_spine_bow_is_observed():
    frames, names = 5, ("pelvis", "spine2", "neck")
    points = np.zeros((frames, 3, 3))
    points[:, 1] = 0.02, 0.25, 0.0   # the model's own fixed offset from the chord
    points[:, 2, 1] = 0.5
    bend = np.array([0.0, 0.0, 0.05, 0.0, 0.0])
    spine = np.ones((frames, len(SPINE_2D), 3))
    height = np.linspace(0, 0.5, len(SPINE_2D))
    spine[..., 0] = -0.04 + bend[:, None] * (height == height[3])   # vertebrae sit behind the joints
    spine[..., 1] = -height   # image rows grow downward
    camera = Camera(np.eye(3), (1.0, 0.0, 0.0, 0.0, 0.0, 0.0), False)
    target, weights = points.copy(), np.zeros((frames, 3))
    observe_spine(_pose(spine, frames), camera, names, [1, 2, 0], points, np.arange(frames) / 30, target, weights)
    assert target[:, 1, 0] == pytest.approx(0.02 + bend, abs=1e-9)
    assert target[:, 1, 1] == pytest.approx(0.25)
    assert weights[:, 0] == pytest.approx(1.0) and not weights[:, 1:].any()
