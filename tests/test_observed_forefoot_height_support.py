"""Observed forefoot height-only support (vertical, no stationary ankle).

A heel-up forefoot pivot can keep the toe on the ground while the ankle and the
horizontal toe position both move.  The dense toe-run stationarity test rejects
that whole run, so the observed plant used to be discarded.  These tests pin the
evidence boundary of the generic representation:

* the image ground line is *compatibility* evidence, not independent proof of
  contact, stationarity, toe-only (vs flat-sole) state, or the support surface;
* the run is still kept as a height-only (``verticalOnly``) binding so the
  observed plant is not lost;
* a surface is only named when a separate frame-bound review establishes it.
"""
import numpy as np

from exercise_motion_pkg.contact_constraints import (
    _fit_local_timed_support_evidence,
    contact_frame_bounds,
    is_observed_ground_contact,
    is_stationary_contact,
    source_contact_is_ankle_height_only,
)
from exercise_motion_pkg.foot_contact_observation import (
    _materialize_foot_patch_contacts,
)

HEIGHT_ONLY_SOURCE = "observed_image_ground_line_forefoot_height_only"


def _produce(states, observed_toe_grounded, *, toe_drift=0.08, uncalibrated=True,
             surface_kind=None, independent_surface_kind=None,
             support_contacts=()):
    count = len(states)
    toe_points = np.column_stack([
        np.linspace(0.5, 0.5 + toe_drift, count), np.full(count, 0.9)])
    return _materialize_foot_patch_contacts(
        side="right", states=list(states),
        valid=np.ones(count, dtype=bool), toe_valid=np.ones(count, dtype=bool),
        heel_points=np.tile([0.5, 0.9], (count, 1)),
        toe_points=toe_points,
        foot_sizes=np.full(count, 0.05),
        image_pitch=np.zeros(count), world_pitch=np.zeros(count),
        image_only_toe=np.zeros(count, dtype=bool),
        unresolved_heel_recontact=np.zeros(count, dtype=bool),
        references=[0.0, 0.0], tolerances=[np.deg2rad(8.0)] * 2,
        uncalibrated_toe=uncalibrated, uncalibrated_surface_kind=surface_kind,
        support_contacts=list(support_contacts), observed_toe_grounded=observed_toe_grounded,
        independent_surface_kind=independent_surface_kind,
    )


def test_uncorroborated_grounded_toe_run_is_height_only_not_stationary():
    count = 12
    contacts = _produce(["toe_only"] * count, np.ones(count, dtype=bool))
    assert len(contacts) == 1
    contact = contacts[0]
    assert contact["jointName"] == "right_foot"
    assert contact["contactState"] == "toe_only"
    assert contact["source"] == HEIGHT_ONLY_SOURCE
    # The legitimate height-only presence is preserved, but the world height
    # stays unresolved because the image mask alone cannot resolve a floor.
    assert contact["verticalOnly"] is True
    assert contact["worldHeightResolved"] is False
    assert source_contact_is_ankle_height_only(contact) is True
    # But image compatibility is not promoted to stationarity, world support,
    # a resolved surface, or a toe-only heel state.
    assert contact["contactMotion"] == "unknown"
    assert is_stationary_contact(contact) is False
    assert "surfaceKind" not in contact
    assert is_observed_ground_contact(contact, {}) is False
    evidence = contact["observedGroundEvidence"]
    assert evidence["independentSupport"] is False
    assert evidence["heelState"] == "unresolved"
    assert evidence["soleFlatness"] == "unresolved"
    assert evidence["worldSupport"] == "height_only"
    assert evidence["horizontalMotion"] == "unresolved"


def test_independent_visual_review_corroborates_ground_surface():
    count = 12
    contacts = _produce(
        ["toe_only"] * count, np.ones(count, dtype=bool),
        independent_surface_kind="ground")
    contact = contacts[0]
    assert contact["surfaceKind"] == "ground"
    assert is_observed_ground_contact(contact, {}) is True
    # An independent surface corroborates a resolved world height/pin...
    assert contact.get("worldHeightResolved") is not False
    assert source_contact_is_ankle_height_only(contact) is False
    # ...but it still does not fabricate horizontal stationarity.
    assert contact["contactMotion"] == "unknown"


def test_elevated_surface_is_never_promoted_to_ground():
    count = 12
    contacts = _produce(
        ["toe_only"] * count, np.ones(count, dtype=bool),
        surface_kind="observed_raised_support_surface",
        independent_surface_kind="observed_raised_support_surface")
    contact = contacts[0]
    assert contact["surfaceKind"] == "observed_raised_support_surface"
    assert contact["surfaceKind"] != "ground"
    assert is_observed_ground_contact(
        contact, {"elevatedSupportSurfaces": True}) is False


def test_corroborated_stationary_toe_run_keeps_stationary_ground():
    count = 12
    contacts = _produce(
        ["toe_only"] * count, np.ones(count, dtype=bool), toe_drift=0.0,
        surface_kind="ground")
    contact = contacts[0]
    # Independently stationary toe: the old stationary/ground classification is
    # still legitimate and must not be blanket-deleted.
    assert contact["contactMotion"] == "stationary"
    assert contact["surfaceKind"] == "ground"
    assert is_stationary_contact(contact) is True


def test_non_grounded_or_partial_toe_run_stays_unknown():
    count = 12
    # Toe lifted off the image ground line: no vertical support may be claimed.
    assert _produce(["toe_only"] * count, np.zeros(count, dtype=bool)) == []
    # Only part of the run is observed on the ground line: preserve the unknown
    # part instead of claiming support across it.
    partial = np.zeros(count, dtype=bool)
    partial[:6] = True
    assert _produce(["toe_only"] * count, partial) == []


def test_height_only_contact_maps_fractional_fit_frames_without_anchor():
    native = 6
    native_times = [index / 30.0 for index in range(native)]
    states = ["toe_only"] * native
    # A 60 fps fit clock lands between 30 fps native rows, so frame ownership
    # needs a bracket match rather than an exact timestamp.

    def contact(vertical_only):
        return {
            "jointName": "right_foot", "supportKind": "observed_foot_patch",
            "contactState": "toe_only", "contactMotion": "stationary",
            "verticalOnly": vertical_only, "surfaceKind": "ground",
            "startRatio": 0.0, "endRatio": 1.0,
        }

    def map_runs(vertical_only):
        evidence = {
            "sourceVideoSha256": "a" * 64,
            "footPatchEvidence": {
                "available": True, "sourceTimeBasis": "absolute_source_video",
                "sourceFps": 30.0, "sourceTimesSec": native_times,
                "feet": {"right": {"states": states}},
            },
            "contacts": [contact(vertical_only)],
        }
        payload = {"frames": [{"sourceTimeSec": index / 60.0}
                              for index in range(2 * native - 1)]}
        mapped = _fit_local_timed_support_evidence(payload, evidence)
        result = mapped["contacts"][0]
        return result, contact_frame_bounds(result, 2 * native - 1)

    height_only, _ = map_runs(True)
    # Height-only support owns every in-coverage fit frame, keyed by the
    # observed toe state, not by a horizontal anchor identity.
    assert height_only["_fitFrameRuns"] == [[0, 2 * native - 2]]
    # Control: without the height-only form the same toe state has no anchor
    # group, so only exact-timestamp frames (even fit indices) are owned.
    anchored, _ = map_runs(False)
    assert anchored["_fitFrameRuns"] != [[0, 2 * native - 2]]
    assert anchored["_fitFrameRuns"] == [[index, index] for index in range(0, 2 * native - 1, 2)]
