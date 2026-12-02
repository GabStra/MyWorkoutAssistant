"""Focused regression for verified per-frame visible sole contact.

A source-bound visible review proves only that the lowest visible surface is on
the ground. It must become a one-frame height-only (rolling) contact, never a
stationary plant, and the native material binder must accept it.
"""
import numpy as np

from exercise_motion_pkg.body_support_observation import (
    materialize_visible_contact_support,
)
from exercise_motion_pkg.contact_interpolation import _priority_ordered_native_contacts


DIGEST = "a" * 64


LEFT_STATES = ["grounded_lowest_surface", "toe_only", "grounded_lowest_surface",
               "toe_only", "unknown"]
RIGHT_STATES = ["grounded_lowest_surface"] * 5


def _evidence(states_left=LEFT_STATES, states_right=RIGHT_STATES):
    return {
        "sourceVideoSha256": DIGEST,
        "_fitFrameStateIndices": [0, 2, 4],
        "_fitFrameCount": 3,
        "visibleContactEvidence": {
            "sourceVideoSha256": DIGEST,
            "verification": {"passed": True, "checkedFrameCount": 5},
            "reviewBasis": "unit-test source pixels",
            "feet": {
                "left": {"states": list(states_left)},
                "right": {"states": list(states_right)},
            },
        },
    }


def test_visible_contact_materializes_one_frame_rolling_contacts_on_fit_clock():
    evidence = _evidence()
    added = materialize_visible_contact_support(evidence, frame_count=3)
    assert added == 5
    contacts = evidence["contacts"]
    # fit frame 0 -> native 0 (G), fit frame 1 -> native 2 (T), fit frame 2 -> native 4 (U)
    left = [row for row in contacts if row["jointName"] == "left_foot"]
    right = [row for row in contacts if row["jointName"] == "right_foot"]
    assert [(row["startFrame"], row["endFrame"]) for row in left] == [(0, 0), (1, 1)]
    assert [(row["startFrame"], row["endFrame"]) for row in right] == [(0, 0), (1, 1), (2, 2)]
    for row in contacts:
        assert row["supportKind"] == "observed_visible_contact"
        assert row["contactMotion"] == "rolling"
        assert row["verticalOnly"] is True
        assert row["surfaceKind"] == "ground"
        assert row["_fitFrameBounds"] == [row["startFrame"], row["endFrame"]]
    summary = evidence["visibleContactSupport"]
    assert summary["contactCount"] == 5
    assert summary["states"] == {"left": "GTGTU", "right": "GGGGG"}
    assert summary["verification"]["passed"] is True


def test_visible_contact_requires_verified_exact_source():
    evidence = _evidence()
    evidence["visibleContactEvidence"]["verification"] = {"passed": False}
    assert materialize_visible_contact_support(evidence, frame_count=3) == 0
    assert "contacts" not in evidence or not evidence["contacts"]

    evidence = _evidence()
    evidence["visibleContactEvidence"]["sourceVideoSha256"] = "b" * 64
    assert materialize_visible_contact_support(evidence, frame_count=3) == 0


def test_native_contact_priority_accepts_rolling_height_only_contacts():
    contact = {
        "jointName": "left_foot",
        "contactState": "toe_only",
        "contactMotion": "rolling",
        "verticalOnly": True,
        "startFrame": 4,
        "endFrame": 9,
    }
    ordered = _priority_ordered_native_contacts([contact], "left_foot", 10)
    assert [row[0] for row in ordered] == [0]


def test_native_contact_priority_still_rejects_unqualified_motion():
    contact = {
        "jointName": "left_foot",
        "contactState": "toe_only",
        "contactMotion": "rolling",
        "verticalOnly": False,
        "startFrame": 4,
        "endFrame": 9,
    }
    assert _priority_ordered_native_contacts([contact], "left_foot", 10) == []


def test_partial_visible_review_resolves_coarse_continuity_without_claiming_interval():
    """A coarse model answer cannot force contact on unresolved source frames.

    The verified pixel review is the per-frame authority. When it leaves some
    frames unknown, readiness may still accept the qualified presence for a
    non-explicit ground requirement, but it must report no interval or
    whole-cycle coverage proof and must never invent contact on the unknowns.
    """
    from exercise_motion_pkg.body_support_observation import POLICY_VERSION
    from exercise_motion_pkg.support_geometry import support_contact_readiness

    evidence = _evidence()
    evidence["bodySupportObservation"] = {
        "status": "observed",
        "source": "exact_source_visual_support_observation",
        "sourceVideoSha256": DIGEST,
        "policyVersion": POLICY_VERSION,
        "observation": {
            "torsoSurface": "horizontal", "pelvisAndUpperBackSameSurface": True,
            "pelvis": "stationary_support", "upperBack": "stationary_support",
            "pelvisContactSurface": "floor", "upperBackContactSurface": "floor",
            "head": "moving", "headContactSurface": "none",
            "leftFoot": "stationary_full_sole", "leftFootSurface": "ground",
            "rightFoot": "stationary_full_sole", "rightFootSurface": "ground",
            "leftFootContactContinuity": "continuous",
            "rightFootContactContinuity": "continuous",
            "leftHand": "stationary_support", "rightHand": "stationary_support",
            "handsSameHorizontalSurface": False,
            "observations": "Feet claimed planted by a coarse whole-clip answer.",
        },
    }
    payload = {
        "sourceFootSupportEvidence": evidence,
        "frames": [{"sourceTimeSec": index / 5.} for index in range(5)],
    }
    readiness = support_contact_readiness(payload)
    assert readiness["passed"], readiness
    coverage = readiness["stationaryContactCoverage"]["left"]
    assert coverage["coveredFrames"] == 4       # G/T frames only
    assert coverage["requiredFrames"] == 5
    assert coverage["unqualifiedFrames"] == [4]
    assert coverage["stationarityClaimed"] is False
    assert coverage["jointAnchorsCreated"] is False
    assert coverage["intervalCoverageProven"] is False
    assert coverage["wholeCycleCoverageProven"] is False
