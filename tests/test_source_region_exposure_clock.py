import numpy as np
import pytest

from exercise_motion_pkg.coupled_trajectory_initialization import source_region_observations


def _payload(*, duplicate=False, verified=True):
    clock = [0.0, 1.0, 1.0 if duplicate else 2.0, 3.0]
    frames = [{"sourceTimeSec": value, "sourceFrameIndex": i if value != 1.0 else 1}
              for i, value in enumerate(clock)]
    lineage = [{"selectedFrameIndex": i, "selectedFrameTimeSec": float(i),
                "parentSourceFrameIndex": i, "parentSourceTimeSec": float(i)}
               for i in range(len(frames))]
    return {
        "jointNames": ["root"],
        "frames": frames,
        "sourcePoseCameraReference": {
            "sourceTimelineMapping": {
                "schemaVersion": 1, "verified": verified,
                "mappingKind": "selected_segment_to_parent_source",
                "selectedFrameClockReceiptSha256": "a" * 64,
                "selectedSegmentSha256": "b" * 64, "parentSourceSha256": "c" * 64,
                "selectedFrameLineage": lineage,
            },
            "camera": {
                "cameraRotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                "cameraImageTransform": [1, 0, 0, 0],
            },
        },
        "sourcePoseReference": {},
        "sourceFootSupportEvidence": {
            "sourceVideoSha256": "source",
            "footPatchEvidence": {"imageWidth": 100, "imageHeight": 100},
            "sourceRegionMaterialStationarityEvidence": {"episodes": [{
                "regionMotionTrajectory": {
                    "sourceVideoSha256": "source",
                    "reference": "registered_scene",
                    "side": "left",
                    "sourceTimesSec": [0.0, 1.0, 2.0, 3.0],
                    "positionsPixels": [[0, 0], [1, 0], [2, 0], [3, 0]],
                    "uncertaintyRadiusPixels": [1, 1, 1, 1],
                    "supportStates": ["a", "b", "c", "d"],
                }
            }]},
        },
    }


def test_duplicate_exposure_preserves_playback_cursor_indices(monkeypatch):
    from exercise_motion_pkg import support_contacts, anatomy_constraints
    from exercise_motion_pkg.fitting.anatomy import pose_projection as pose_fidelity
    monkeypatch.setattr(pose_fidelity, "materialized_camera_placement_transform",
                        lambda *_: {"available": True, "orientation": np.eye(3), "scale": 1.0})
    monkeypatch.setattr(anatomy_constraints, "immutable_articulation_context", lambda *_: {})
    monkeypatch.setattr(support_contacts, "_foot_patch_times_in_parent_clock",
                        lambda _, __, times: times)
    result = source_region_observations(_payload(duplicate=True))
    assert result["sourceTimesSec"].tolist() == [0., 1., 1., 3.]
    assert result["regions"][0]["cursors"].tolist() == [0., 1., 2., 3.]


@pytest.mark.parametrize("verified, index", [(False, 1), (True, 2), (True, None)])
def test_duplicate_exposure_needs_bound_identity(verified, index):
    payload = _payload(duplicate=True, verified=verified)
    payload["frames"][2]["sourceFrameIndex"] = index
    with pytest.raises(ValueError, match="verified frame lineage"):
        source_region_observations(payload)
