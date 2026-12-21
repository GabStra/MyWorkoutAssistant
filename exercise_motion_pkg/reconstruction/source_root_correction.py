"""Source-supported lateral root correction at the production bake boundary.

The controlled-motion fit can absorb monocular lateral root ambiguity into a
large body-lateral translation even when the retained source does not move that
way.  The shared sequence stabilizer already low-passes the root, but it filters
every skeletal feature at once; the joint projection then distorts planted
ankles and articulation, so it fails closed and leaves the sway in place.

This stage corrects only the body-lateral component of the root when the
candidate exceeds the source pelvis-lateral excursion by a material margin and
the source observes a stationary support foot.  It preserves the support foot,
keeps the free leg's articulation, and lets stance width emerge from the
source-conditioned root.  No exercise names, fixed sides, frozen stance or
constant lateral coordinate are used.
"""
from __future__ import annotations

import copy
import math

import numpy as np

STRATEGY = "source_supported_lateral_root_correction_v1"
MIN_FRAMES = 7
# A correction is warranted only when the fit's lateral root excursion is both
# materially larger than the source's and large in body-relative terms.
MIN_EXCESS_BODY_RATIO = .015
MIN_RANGE_RATIO = 1.5
# One side covering at least half the clip is the observed support side; short
# source-contact gaps are sampling holes, not releases.
CONTINUOUS_SUPPORT_COVERAGE = .5
MIRROR_TOLERANCE_METERS = 1e-4
BONE_TOLERANCE_METERS = 1e-6
RIG_TOLERANCE_METERS = 3e-3
DENSE_TOLERANCE_METERS = 2e-2


def _lateral_axis(joints):
    axis = np.asarray(joints["left_hip"], dtype=float) - np.asarray(joints["right_hip"], dtype=float)
    length = float(np.linalg.norm(axis))
    return axis / max(length, 1e-12)


def _support_masks(payload, contact_frames):
    """Per-side stationary support frames owned by source contact evidence."""
    from exercise_motion_pkg.contact_exposures import contact_frame_bounds, is_stationary_contact
    from exercise_motion_pkg.support_contacts import motion_support_contacts, motion_space_support_evidence

    evidence = motion_space_support_evidence(payload)
    masks = {"left": np.zeros(contact_frames, dtype=bool),
             "right": np.zeros(contact_frames, dtype=bool)}
    for contact in motion_support_contacts(evidence):
        name = str(contact.get("jointName") or "")
        side = name.split("_", 1)[0]
        if side not in masks or not name.endswith(("_foot", "_ankle")):
            continue
        if not is_stationary_contact(contact):
            continue
        start, end = contact_frame_bounds(contact, contact_frames)
        if end >= start:
            masks[side][start:end + 1] = True
    for side, mask in masks.items():
        if float(mask.mean()) >= CONTINUOUS_SUPPORT_COVERAGE:
            mask[:] = True
    return masks


def _mirror_residual(points, names, sides=("knee", "ankle", "foot")):
    index = {name: i for i, name in enumerate(names)}
    worst = 0.0
    for frame in points:
        axis = _lateral_axis({name: frame[index[name]] for name in
                              ("left_hip", "right_hip")})
        middle = .5 * (frame[index["left_hip"]] + frame[index["right_hip"]])
        reflect = np.eye(3) - 2. * np.outer(axis, axis)
        for part in sides:
            mirrored = middle + reflect @ (frame[index["right_" + part]] - middle)
            worst = max(worst, float(np.linalg.norm(mirrored - frame[index["left_" + part]])))
    return worst


def _bone_length_error(before, after, names, parents):
    index = {name: i for i, name in enumerate(names)}
    if isinstance(parents, dict):
        pairs = [(index.get(parent), index.get(child)) for child, parent in parents.items()]
    else:
        pairs = [(parent, child) for child, parent in enumerate(parents)]
    worst = 0.0
    for parent, child in pairs:
        if parent is None or child is None or parent < 0 or child < 0:
            continue
        l0 = np.linalg.norm(before[:, child] - before[:, parent], axis=-1)
        l1 = np.linalg.norm(after[:, child] - after[:, parent], axis=-1)
        worst = max(worst, float(np.max(np.abs(l1 - l0), initial=0.0)))
    return worst


def apply_source_supported_lateral_root_correction(payload):
    """Return ``(payload_or_corrected, report)`` with a source-supported root.

    Applies only when a stationary source support foot exists and the fit's
    body-lateral pelvis excursion materially exceeds the source pelvis track.
    Any validation failure returns the original payload unchanged.
    """
    report = {"stage": "source_supported_lateral_root_correction", "applied": False,
              "strategy": STRATEGY}
    frames = payload.get("frames") or []
    names = list(payload.get("jointNames") or [])
    if len(frames) < MIN_FRAMES or not names:
        report["reason"] = "insufficient_frames"
        return payload, report
    if not isinstance(payload.get("fixedRig"), dict):
        report["reason"] = "fixed_rig_unavailable"
        return payload, report
    fps = float(payload.get("fps") or 0.)
    if not math.isfinite(fps) or fps <= 0.:
        report["reason"] = "invalid_sampling_rate"
        return payload, report
    required = ("pelvis", "left_hip", "right_hip", "left_knee", "right_knee",
                "left_ankle", "right_ankle", "left_foot", "right_foot")
    if not all(name in names for name in required):
        report["reason"] = "required_joints_unavailable"
        return payload, report
    if not all(all(name in (frame.get("sourceJoints") or {}) for name in required)
               for frame in frames):
        report["reason"] = "source_joints_unavailable"
        return payload, report

    from exercise_motion_pkg.fitting.anatomy.knee_position import _two_bone_knee
    from exercise_motion_pkg.loop_seam import seam_errors
    from exercise_motion_pkg.anatomy_constraints import body_scale
    from exercise_motion_pkg.fitting.contacts.sequence_features import denoise_features
    from exercise_motion_pkg.fitting.contacts.rig_reencoding import (
        _fixed_rig_reproduction_error, _resync_fixed_rig_with_corrected_frames,
    )
    from exercise_motion_pkg.fitting.contacts.stationarity_measurements import source_confirmed_support_stationarity_metrics
    from exercise_motion_pkg.source_motion_cleanup import _changed_bone_names, _dense_rig_reproduction_error

    index = {name: i for i, name in enumerate(names)}
    before = np.asarray([[frame["joints"][name] for name in names] for frame in frames],
                        dtype=float)
    source = np.asarray([[frame["sourceJoints"][name] for name in names] for frame in frames],
                        dtype=float)
    fit_lateral = np.asarray([float(np.dot(before[i, index["pelvis"]],
                                           _lateral_axis(frames[i]["joints"])))
                              for i in range(len(frames))])
    source_lateral = np.asarray([float(np.dot(source[i, index["pelvis"]],
                                              _lateral_axis(frames[i]["sourceJoints"])))
                                 for i in range(len(frames))])
    source_lateral, denoise = denoise_features(source_lateral[:, None], fps)
    source_lateral = source_lateral[:, 0]
    fit_range = float(fit_lateral.max() - fit_lateral.min())
    source_range = float(source_lateral.max() - source_lateral.min())
    scale = body_scale(before, names)
    excess = fit_range - source_range
    report.update({"fitRangeMeters": fit_range, "sourceRangeMeters": source_range,
                   "excessMeters": excess, "bodyScaleMeters": scale,
                   "sourceDenoise": denoise})
    if (excess <= MIN_EXCESS_BODY_RATIO * scale
            or fit_range <= MIN_RANGE_RATIO * max(source_range, 1e-6)):
        report["reason"] = "source_lateral_root_already_consistent"
        return payload, report

    masks = _support_masks(payload, len(frames))
    report["plantedFramesBySide"] = {side: int(mask.sum()) for side, mask in masks.items()}
    if not any(mask.any() for mask in masks.values()):
        report["reason"] = "no_stationary_source_support"
        return payload, report

    delta = fit_lateral.mean() + (source_lateral - source_lateral.mean()) - fit_lateral
    if float(np.max(np.abs(delta), initial=0.0)) < 1e-6:
        report["reason"] = "no_lateral_correction"
        return payload, report
    report["correctionRangeMeters"] = float(delta.max() - delta.min())

    corrected = before.copy()
    for i in range(len(frames)):
        corrected[i] += delta[i] * _lateral_axis(frames[i]["joints"])

    leg_lengths = {}
    for side in ("left", "right"):
        upper = float(np.median(np.linalg.norm(
            before[:, index[side + "_knee"]] - before[:, index[side + "_hip"]], axis=1)))
        lower = float(np.median(np.linalg.norm(
            before[:, index[side + "_ankle"]] - before[:, index[side + "_knee"]], axis=1)))
        if upper + lower <= 0.:
            report["reason"] = "leg_length_unavailable"
            return payload, report
        leg_lengths[side] = (upper, lower)

    for i in range(len(frames)):
        for side in ("left", "right"):
            if not masks[side][i]:
                continue
            upper, lower = leg_lengths[side]
            max_leg = upper + lower
            hip = corrected[i, index[side + "_hip"]]
            ankle = before[i, index[side + "_ankle"]]
            foot = before[i, index[side + "_foot"]]
            target = min(float(np.linalg.norm(ankle - hip)), max_leg - 1e-6)
            pole = before[i, index[side + "_knee"]] + (
                corrected[i, index[side + "_hip"]] - before[i, index[side + "_hip"]])
            corrected[i, index[side + "_knee"]] = _two_bone_knee(
                hip, ankle, pole, foot, target, upper, lower)
            corrected[i, index[side + "_ankle"]] = ankle
            corrected[i, index[side + "_foot"]] = foot

    execution = payload.get("canonicalExecution") or {}
    original_mirror = _mirror_residual(before, names)
    mirror_free_leg = (execution.get("legs") == "mirrored"
                       and original_mirror <= MIRROR_TOLERANCE_METERS)
    if mirror_free_leg:
        for i in range(len(frames)):
            planted = [side for side in ("left", "right") if masks[side][i]]
            if len(planted) != 1:
                continue
            planted_side = planted[0]
            free_side = "right" if planted_side == "left" else "left"
            axis = _lateral_axis(frames[i]["joints"])
            middle = .5 * (corrected[i, index["left_hip"]] + corrected[i, index["right_hip"]])
            reflect = np.eye(3) - 2. * np.outer(axis, axis)
            for part in ("knee", "ankle", "foot"):
                corrected[i, index[free_side + "_" + part]] = (
                    middle + reflect @ (corrected[i, index[planted_side + "_" + part]] - middle))
    report["mirroredFreeLeg"] = bool(mirror_free_leg)
    report["originalLegMirrorResidualMeters"] = original_mirror

    parents = (payload.get("fixedRig") or {}).get("parents") or {}
    bone_error = _bone_length_error(before, corrected, names, parents)
    report["maxBoneLengthErrorMeters"] = bone_error
    if bone_error > BONE_TOLERANCE_METERS:
        report["reason"] = "bone_length_regression"
        return payload, report

    candidate = copy.deepcopy(payload)
    for i, frame in enumerate(candidate["frames"]):
        for j, name in enumerate(names):
            frame["joints"][name] = corrected[i, j].tolist()

    changed = sorted(_changed_bone_names(payload, candidate, names))
    report["reencodedBones"] = changed
    if not changed:
        report["reason"] = "no_changed_bones"
        return payload, report
    try:
        consistent = _resync_fixed_rig_with_corrected_frames(
            candidate, candidate["frames"], None, force_reencode=True,
            reencode_bones=set(changed))
        residual = _fixed_rig_reproduction_error(candidate, candidate["frames"])
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        report["reason"] = "fixed_rig_resync_failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        return payload, report
    report["fixedRigResynced"] = bool(consistent)
    report["fixedRigReproductionErrorMeters"] = float(residual)
    if not consistent or not math.isfinite(residual) or residual > RIG_TOLERANCE_METERS:
        report["reason"] = "fixed_rig_resync_invalid"
        return payload, report

    dense = _dense_rig_reproduction_error(candidate)
    report["densePlaybackErrorMeters"] = float(dense)
    if not math.isfinite(dense) or dense > DENSE_TOLERANCE_METERS:
        report["reason"] = "dense_playback_invalid"
        return payload, report

    support = source_confirmed_support_stationarity_metrics(candidate, None)
    report["supportStationarity"] = {"passed": bool(support.get("passed")),
                                     "rejectionReasons": support.get("rejectionReasons")}
    if not support.get("passed"):
        report["reason"] = "support_stationarity_regression"
        return payload, report

    if mirror_free_leg:
        mirror_after = _mirror_residual(corrected, names)
        report["correctedLegMirrorResidualMeters"] = mirror_after
        if mirror_after > MIRROR_TOLERANCE_METERS:
            report["reason"] = "canonical_leg_mirror_regression"
            return payload, report

    # Keep material side proof (shoeOrientation) untouched; only the rig FK is
    # re-derived.  The seam proxy is a ranking signal, not the rendered gate.
    seam_step, seam_excess, _ = seam_errors(corrected)
    report["seamProxy"] = {
        "stepExcessMeters": float(np.max(seam_excess)),
        "positionJumpMeters": float(np.max(np.linalg.norm(seam_step, axis=-1))),
    }
    report["applied"] = True
    report["reason"] = "source_supported_root_applied"
    candidate["sourceSupportedLateralRootCorrection"] = copy.deepcopy(report)
    return candidate, report
