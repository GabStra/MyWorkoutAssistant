"""Source-derived sole-pitch retarget consumer for the native foot.

The native shoe derives its sole frame from the retargeted ``ankle -> foot``
bone (``native_foot_bone_frame``) plus fixed ``heelFromAnkleLocalMeters`` /
``toeFromAnkleLocalMeters`` rest offsets. When the source pose puts that bone
in an over-plantarflexed (toe-down) orientation, the rendered shoe inherits it
even where the source video shows a flat or dorsiflexed sole.

This module owns a generic, source-driven correction: given a per-frame target
sole pitch measured from the source shoe silhouette, it rotates the foot joint
about the shoe's lateral (side) axis so the *native sole bottom* matches the
target, preserving the ankle->foot bone length and the horizontal heading. It
never edits display geometry (foot_geometry / wear_exact_mesh /
SkeletonMotionPreview); it only retargets the producer-owned joint that the
display geometry already consumes.

Temporal continuity is the caller's responsibility: targets are expected to be
smoothed in the source clock so the applied rotation cannot pop. This module
does not classify contact states and never forces a foot flat from a contact
label; the target is the observed silhouette pitch itself.
"""
import copy

import numpy as np

# Sole bottom vertex groups of the native cage: three rings of 8 plus two tips.
# Heel = first ring + rear tip; toe = last ring + front tip.
_HEEL_VERTICES = (0, 1, 2, 3, 4, 5, 6, 7, 24)
_TOE_VERTICES = (16, 17, 18, 19, 20, 21, 22, 23, 25)
_DEFAULT_SIDES = ("left", "right")


def _shoe_vertices(ankle, foot, side_axis, foot_scale, native_side_geometry):
    from exercise_motion_pkg.foot_geometry import shoe_vertices

    return np.asarray(
        shoe_vertices(ankle, foot, np.asarray(side_axis, dtype=float), None,
                      foot_scale, native_geometry=native_side_geometry)
    ).reshape(-1, 3)


def sole_bottom_pitch(vertices):
    """Signed sole pitch (rad) from the lowest heel vertex to the lowest toe vertex.

    Positive is toe-up (heel lower); negative is toe-down (heel higher). This is
    the same physical quantity the reviewed source bottom boundary measures, so a
    target taken from the silhouette can be applied to this metric directly.
    """
    vertices = np.asarray(vertices, dtype=float)
    heel = vertices[list(_HEEL_VERTICES)]
    toe = vertices[list(_TOE_VERTICES)]
    heel_low = heel[int(np.argmin(heel[:, 1]))]
    toe_low = toe[int(np.argmin(toe[:, 1]))]
    delta = toe_low - heel_low
    return float(np.arctan2(delta[1], float(np.hypot(delta[0], delta[2]))))


def heel_bottom_height(vertices, floor=None):
    vertices = np.asarray(vertices, dtype=float)
    value = float(vertices[list(_HEEL_VERTICES), 1].min())
    return value if floor is None else value - float(floor)


def rotate_foot_to_sole_pitch(ankle, foot, side_axis, target_pitch,
                              foot_scale, native_side_geometry, *,
                              max_iterations=40):
    """Rotate ``foot`` about ``ankle`` on ``side_axis`` so the sole bottom matches.

    The rotation is rigid, so the ankle->foot bone length and the lateral axis
    are preserved. The horizontal heading of the bone changes only through the
    pitch rotation in its own sagittal plane. Returns ``(foot, angle, achieved)``.
    """
    ankle = np.asarray(ankle, dtype=float)
    foot = np.asarray(foot, dtype=float)
    axis = np.asarray(side_axis, dtype=float)
    norm = float(np.linalg.norm(axis))
    if not np.isfinite(norm) or norm <= 1e-9:
        raise ValueError("sole pitch requires a non-degenerate side axis")
    axis = axis / norm
    offset = foot - ankle

    def rotated(angle):
        c, s = np.cos(angle), np.sin(angle)
        return ankle + (offset * c + np.cross(axis, offset) * s
                        + axis * float(np.dot(axis, offset)) * (1.0 - c))

    def residual(angle):
        return sole_bottom_pitch(_shoe_vertices(
            ankle, rotated(angle), axis, foot_scale,
            native_side_geometry)) - float(target_pitch)

    # Coarse scan resolves the correct branch; the bottom-vertex identity can
    # switch as the shoe rolls, so a single Newton step is not reliable.
    scan = np.deg2rad(np.arange(-80.0, 80.01, 1.0))
    values = np.array([residual(a) for a in scan])
    best = int(np.argmin(np.abs(values)))
    lo = float(scan[max(best - 1, 0)])
    hi = float(scan[min(best + 1, len(scan) - 1)])
    if not (lo < hi):
        lo, hi = -np.pi, np.pi
    flo, fhi = residual(lo), residual(hi)
    if flo == 0.0:
        angle = lo
    elif fhi == 0.0:
        angle = hi
    elif flo * fhi > 0.0:
        # No bracketed root: return the closest scanned pose, never a wild spin.
        angle = float(scan[best])
    else:
        for _ in range(max_iterations):
            mid = 0.5 * (lo + hi)
            fmid = residual(mid)
            if flo * fmid <= 0.0:
                hi, fhi = mid, fmid
            else:
                lo, flo = mid, fmid
        angle = 0.5 * (lo + hi)
    new_foot = rotated(angle)
    achieved = sole_bottom_pitch(_shoe_vertices(
        ankle, new_foot, axis, foot_scale, native_side_geometry))
    return new_foot, float(angle), float(achieved)


def smoothed_sole_targets(toe_up_degrees, sigma_frames, *, cyclic=True):
    """Smooth retained per-frame sole pitch (degrees) for temporal continuity."""
    from scipy.ndimage import gaussian_filter1d

    values = np.asarray(toe_up_degrees, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError("sole targets require a finite 1-D angle sequence")
    sigma = float(sigma_frames)
    if not np.isfinite(sigma) or sigma < 0.0:
        raise ValueError("sole target smoothing requires a non-negative sigma")
    if sigma == 0.0 or values.size < 3:
        return np.deg2rad(values)
    return np.deg2rad(gaussian_filter1d(values, sigma, mode="wrap" if cyclic else "nearest"))


def apply_source_sole_pitch_targets(payload, targets_by_side, *, sides=_DEFAULT_SIDES,
                                    foot_scale=None, native_geometry=None):
    """Retarget ``*_foot`` joints to source-measured sole pitch targets.

    ``targets_by_side`` maps a side to one target pitch (radians, toe-up
    positive) per frame. Mutates a deep copy: rotates each foot about its ankle
    on the current ``shoeOrientation`` side axis, rewrites ``shoeOrientation``
    forward and ``boneSides`` to stay consistent with the new bone, and returns
    ``(payload, receipt)``. Bone lengths are preserved by construction.
    """
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose

    working = copy.deepcopy(payload)
    names = list(working["jointNames"])
    frames = working["frames"]
    count = len(frames)
    geometry = native_geometry if native_geometry is not None else working["nativeFootGeometry"]
    sides_geometry = geometry["sides"]
    if foot_scale is None:
        reference = np.asarray([[frame["joints"][name] for name in names]
                                for frame in frames[:1]], dtype=float)[0]
        foot_scale = foot_scale_from_pose(reference, names)
    receipt = {"method": "source_sole_pitch_retarget_v1", "sides": {}}
    for side in sides:
        if side not in sides_geometry:
            raise ValueError(f"missing native foot geometry for {side}")
        targets = np.asarray(targets_by_side[side], dtype=float)
        if targets.shape != (count,) or not np.isfinite(targets).all():
            raise ValueError(f"targets for {side} must be a finite per-frame sequence")
        ankle_index = names.index(f"{side}_ankle")
        foot_index = names.index(f"{side}_foot")
        lengths_before = []
        lengths_after = []
        achieved = np.zeros(count)
        angles = np.zeros(count)
        for index, frame in enumerate(frames):
            orientation = frame.get("shoeOrientation") or {}
            side_orientation = orientation.get(side) or {}
            side_axis = np.asarray(side_orientation.get("side", [1.0, 0.0, 0.0]), dtype=float)
            ankle = np.asarray(frame["joints"][f"{side}_ankle"], dtype=float)
            foot = np.asarray(frame["joints"][f"{side}_foot"], dtype=float)
            lengths_before.append(float(np.linalg.norm(foot - ankle)))
            new_foot, angle, pitch = rotate_foot_to_sole_pitch(
                ankle, foot, side_axis, float(targets[index]),
                foot_scale, sides_geometry[side])
            frame["joints"][f"{side}_foot"] = new_foot.tolist()
            lengths_after.append(float(np.linalg.norm(new_foot - ankle)))
            bone = new_foot - ankle
            unit = bone / max(float(np.linalg.norm(bone)), 1e-12)
            if side_orientation:
                side_orientation["forward"] = unit.tolist()
                orientation[side] = side_orientation
                frame["shoeOrientation"] = orientation
            bone_sides = frame.get("boneSides") or {}
            key = f"{side}_ankle->{side}_foot"
            if key in bone_sides:
                # boneSides is the lateral axis consumed by raw previews too.
                # Rotation about this axis leaves it unchanged; writing the
                # forward vector makes the renderer's bone frame degenerate.
                bone_sides[key] = side_axis.tolist()
                frame["boneSides"] = bone_sides
            achieved[index] = pitch
            angles[index] = angle
        residual = achieved - targets
        receipt["sides"][side] = {
            "maxBoneLengthErrorMeters": float(np.max(np.abs(
                np.asarray(lengths_after) - np.asarray(lengths_before)), initial=0.0)),
            "maxRotationStepRadians": float(np.max(np.abs(np.diff(angles)), initial=0.0)),
            "maxAppliedPitchStepRadians": float(np.max(np.abs(np.diff(achieved)), initial=0.0)),
            "maxTargetResidualDegrees": float(np.rad2deg(np.max(np.abs(residual), initial=0.0))),
            "achievedPitchDegrees": np.rad2deg(achieved).tolist(),
        }
    return working, receipt

def _rotate_about(points, angle, axis, pivot):
    """Rotate ``points`` rigidly about ``pivot`` on unit ``axis``."""
    points = np.asarray(points, dtype=float)
    axis = np.asarray(axis, dtype=float)
    norm = float(np.linalg.norm(axis))
    if not np.isfinite(norm) or norm <= 1e-9:
        raise ValueError("contact-pivot rotation requires a non-degenerate axis")
    axis = axis / norm
    pivot = np.asarray(pivot, dtype=float)
    offset = points - pivot
    c, s = np.cos(angle), np.sin(angle)
    return pivot + (offset * c + np.cross(axis, offset) * s
                    + axis * np.sum(offset * axis, axis=-1, keepdims=True) * (1.0 - c))


def _solve_contact_pivot_rotation(vertices, axis, pivot, target_pitch, *,
                                  max_degrees=60.0, max_iterations=40):
    """Rotation angle about ``pivot`` that drives the sole bottom to ``target_pitch``.

    The rigid rotation keeps ``pivot`` fixed, so a pivot taken at the current
    lowest sole vertex keeps the physical ground contact in place while the
    sole orientation changes.  A coarse scan resolves the bottom-vertex branch
    (which can switch as the sole rolls) before a bisection refine.
    """
    vertices = np.asarray(vertices, dtype=float)
    scan = np.deg2rad(np.linspace(-float(max_degrees), float(max_degrees), 241))

    def pitch_at(angle):
        return sole_bottom_pitch(_rotate_about(vertices, angle, axis, pivot))

    values = np.array([pitch_at(angle) for angle in scan])
    best = int(np.argmin(np.abs(values - float(target_pitch))))
    lo = float(scan[max(best - 1, 0)])
    hi = float(scan[min(best + 1, len(scan) - 1)])
    if not (lo < hi):
        return float(scan[best])
    flo = pitch_at(lo) - float(target_pitch)
    fhi = pitch_at(hi) - float(target_pitch)
    if flo == 0.0:
        return lo
    if fhi == 0.0:
        return hi
    if flo * fhi > 0.0:
        return float(scan[best])
    for _ in range(max_iterations):
        mid = 0.5 * (lo + hi)
        fmid = pitch_at(mid) - float(target_pitch)
        if flo * fmid <= 0.0:
            hi, fhi = mid, fmid
        else:
            lo, flo = mid, fmid
    return float(0.5 * (lo + hi))


def apply_grounded_sole_flattening(payload, support_by_side, *, sides=_DEFAULT_SIDES,
                                   foot_scale=None, native_geometry=None,
                                   blend_sigma_frames=2.0, cyclic=None,
                                   max_rotation_degrees=60.0):
    """Flatten a planted foot's sole to horizontal, rotating the leg with it.

    ``support_by_side`` maps a side to a per-frame boolean mask of full-sole
    ground support (production contact evidence such as ``grounded_lowest_surface``).
    On supported frames the native sole bottom is driven to horizontal (pitch 0)
    by a rigid rotation of the whole foot about its *current lowest sole vertex*
    -- the physical ground contact point -- so the contact does not slide.  The
    ankle moves with the rigid foot, so the knee is re-solved by two-bone IK with
    the retained thigh/shin/foot lengths: the leg rotates along with the foot,
    the ankle->foot heading is preserved, and no bone length changes.  Unsupported
    (toe-only / airborne) frames keep their source orientation; the support mask is
    blended across the source clock with one generic Gaussian so the transition
    cannot pop.

    This is a horizontal-ground geometric constraint, not a 2-D slope assignment:
    it uses no silhouette sign, no per-side tuning and no depth guess.  It mutates
    a deep copy and returns ``(payload, receipt)``.
    """
    from exercise_motion_pkg.foot_geometry import foot_scale_from_pose, shoe_vertices
    from exercise_motion_pkg.foot_kinematics import _flat_leg_pose, _source_knee_poles
    from scipy.ndimage import gaussian_filter1d

    working = copy.deepcopy(payload)
    names = list(working["jointNames"])
    frames = working["frames"]
    count = len(frames)
    geometry = native_geometry if native_geometry is not None else working["nativeFootGeometry"]
    sides_geometry = geometry["sides"]
    if cyclic is None:
        cyclic = bool((working.get("loop") or {}).get("enabled"))
    if foot_scale is None:
        reference = np.asarray([[frame["joints"][name] for name in names]
                                for frame in frames[:1]], dtype=float)[0]
        foot_scale = foot_scale_from_pose(reference, names)
    mode = "wrap" if cyclic else "nearest"

    def _weight(mask):
        values = np.asarray(mask, dtype=float)
        if values.shape != (count,):
            raise ValueError("support mask must be one flag per frame")
        sigma = float(blend_sigma_frames)
        if not np.isfinite(sigma) or sigma < 0.0:
            raise ValueError("blend_sigma_frames must be finite and non-negative")
        if sigma == 0.0 or count < 3:
            return values
        return np.clip(gaussian_filter1d(values, sigma, mode=mode), 0.0, 1.0)

    def _vertices(ankle, foot, axis, side):
        return np.asarray(shoe_vertices(
            ankle, foot, axis, None, foot_scale,
            native_geometry=sides_geometry[side])).reshape(-1, 3)

    receipt = {"method": "grounded_sole_flattening_v1", "cyclic": bool(cyclic),
               "blendSigmaFrames": float(blend_sigma_frames), "sides": {}}
    points = np.asarray([[frame["joints"][name] for name in names] for frame in frames], dtype=float)
    for side in sides:
        if side not in sides_geometry:
            raise ValueError(f"missing native foot geometry for {side}")
        weight = _weight(support_by_side[side])
        ankle_index = names.index(f"{side}_ankle")
        foot_index = names.index(f"{side}_foot")
        knee_index = names.index(f"{side}_knee")
        hip_index = names.index(f"{side}_hip")
        hips = points[:, hip_index]
        knees = points[:, knee_index]
        ankles = points[:, ankle_index]
        feet = points[:, foot_index]
        thigh = float(np.median(np.linalg.norm(knees - hips, axis=1)))
        shin = float(np.median(np.linalg.norm(ankles - knees, axis=1)))
        foot_length = float(np.median(np.linalg.norm(feet - ankles, axis=1)))
        if not (thigh > 0.0 and shin > 0.0 and foot_length > 0.0):
            raise ValueError(f"degenerate leg lengths for {side}")

        applied = np.zeros(count)
        seated = np.zeros(count)
        unreachable = []
        lengths_after = np.array(np.linalg.norm(feet - ankles, axis=1), dtype=float)
        for index in range(count):
            frame = frames[index]
            orientation = frame.get("shoeOrientation") or {}
            side_orientation = orientation.get(side) or {}
            axis = np.asarray(side_orientation.get("side", [1.0, 0.0, 0.0]), dtype=float)
            ankle = ankles[index]
            foot = feet[index]
            if weight[index] <= 1e-9:
                continue
            vertices = _vertices(ankle, foot, axis, side)
            current_pitch = sole_bottom_pitch(vertices)
            target = (1.0 - float(weight[index])) * current_pitch
            heel = vertices[list(_HEEL_VERTICES)]
            toe = vertices[list(_TOE_VERTICES)]
            sole = np.vstack([heel, toe])
            pivot = sole[int(np.argmin(sole[:, 1]))].copy()
            pivot_height = float(pivot[1])
            angle = _solve_contact_pivot_rotation(
                vertices, axis, pivot, target, max_degrees=max_rotation_degrees)
            new_ankle = _rotate_about(ankle, angle, axis, pivot)
            new_foot = _rotate_about(foot, angle, axis, pivot)
            residual = float(_vertices(new_ankle, new_foot, axis, side)[:, 1].min()) - pivot_height
            seat = np.array([0.0, residual, 0.0])
            new_ankle = new_ankle - seat
            new_foot = new_foot - seat
            heading = (new_foot - new_ankle) / max(
                float(np.linalg.norm(new_foot - new_ankle)), 1e-12)
            new_knee, resolved_ankle, _, distance = _flat_leg_pose(
                hips[index][None, :], new_foot[None, :], heading[None, :],
                thigh, shin, foot_length,
                knee_poles=_source_knee_poles(
                    hips[index][None, :], knees[index][None, :], ankle[None, :]),
                source_axes=(ankle - hips[index])[None, :])
            new_knee = new_knee[0]
            resolved_ankle = resolved_ankle[0]
            points[index, knee_index] = new_knee
            points[index, ankle_index] = resolved_ankle
            points[index, foot_index] = new_foot
            frame["joints"][f"{side}_knee"] = new_knee.tolist()
            frame["joints"][f"{side}_ankle"] = resolved_ankle.tolist()
            frame["joints"][f"{side}_foot"] = new_foot.tolist()
            direction = new_foot - resolved_ankle
            unit = direction / max(float(np.linalg.norm(direction)), 1e-12)
            if side_orientation:
                side_orientation["forward"] = unit.tolist()
                orientation[side] = side_orientation
                frame["shoeOrientation"] = orientation
            bone_sides = frame.get("boneSides") or {}
            key = f"{side}_ankle->{side}_foot"
            if key in bone_sides:
                bone_sides[key] = unit.tolist()
                frame["boneSides"] = bone_sides
            applied[index] = np.rad2deg(angle)
            seated[index] = residual
            lengths_after[index] = float(np.linalg.norm(new_foot - resolved_ankle))
            if not bool(distance[0] <= thigh + shin + 1e-6):
                unreachable.append(index)
        lengths_before = np.linalg.norm(feet - ankles, axis=1)
        applied_pitch = np.array([
            sole_bottom_pitch(_vertices(
                np.asarray(frames[i]["joints"][f"{side}_ankle"], dtype=float),
                np.asarray(frames[i]["joints"][f"{side}_foot"], dtype=float),
                np.asarray((frames[i].get("shoeOrientation") or {}).get(
                    side, {}).get("side", [1.0, 0.0, 0.0]), dtype=float), side))
            for i in range(count)])
        receipt["sides"][side] = {
            "flattenedFrames": [int(i) for i in np.flatnonzero(weight >= 0.5)],
            "maxRotationDegrees": float(np.max(np.abs(applied), initial=0.0)),
            "maxAppliedPitchStepDegrees": float(np.max(
                np.abs(np.diff(applied_pitch)), initial=0.0)),
            "maxBoneLengthErrorMeters": float(np.max(
                np.abs(lengths_after - lengths_before), initial=0.0)),
            "maxSeatResidualMeters": float(np.max(np.abs(seated), initial=0.0)),
            "unreachableFrames": unreachable,
            "appliedPitchDegrees": applied_pitch.tolist(),
        }
    low, high = points.reshape(-1, 3).min(0), points.reshape(-1, 3).max(0)
    working["bounds"] = {
        "minX": float(low[0]), "maxX": float(high[0]),
        "minY": float(low[1]), "maxY": float(high[1]),
        "minZ": float(low[2]), "maxZ": float(high[2]),
        "center": [float((low[k] + high[k]) / 2) for k in range(3)],
        "size": [float(high[k] - low[k]) for k in range(3)],
    }
    return working, receipt

__all__ = [
    "apply_grounded_sole_flattening",
    "apply_source_sole_pitch_targets",
    "heel_bottom_height",
    "rotate_foot_to_sole_pitch",
    "smoothed_sole_targets",
    "sole_bottom_pitch",
]
