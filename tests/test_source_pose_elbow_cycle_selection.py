import math

from exercise_motion_pkg import bake_and_rank as bake

CONTRACT = {"motionContext": {"exerciseDefinition": {
    "completionMode": "return_to_start",
    "definingAction": "Bend both elbows to lower the weights, then extend the elbows again."}}}


def _frame(time, angle):
    radians = math.radians(angle)
    joints = {}
    for side, x in (("left", .4), ("right", .6)):
        joints[f"{side}_shoulder"] = [x, .3]
        joints[f"{side}_elbow"] = [x, .5]
        joints[f"{side}_wrist"] = [x + .2 * math.sin(radians), .5 - .2 * math.cos(radians)]
    return {"sourceTimeSec": time, "joints": joints, "jointConfidence": {n: 1.0 for n in joints}}


def _pose(angles):
    return {"coordinateSpace": "normalized_image_xy", "imageWidth": 100, "imageHeight": 100,
            "frames": [_frame(i / 10, angle) for i, angle in enumerate(angles)]}


def test_cycle_must_show_both_elbow_extremes_on_the_source_pose():
    pose = _pose([160, 160, 160, 90, 60, 60, 90, 160, 160, 160])
    assert bake.source_pose_elbow_cycle_covers(pose, CONTRACT, 0.0, 0.9)
    # Descent-only window: flexed samples but never extended, as in the rejected skull-crusher cut.
    assert not bake.source_pose_elbow_cycle_covers(pose, CONTRACT, 0.3, 0.6)
