"""Source-owned whole-body proposals; never acceptance or source observations."""
from copy import deepcopy

import numpy as np

from exercise_motion_pkg.fitting.anatomy.fixed_rig import FixedRig
from exercise_motion_pkg.fitting.contacts.bone_transport import transport_corrected_bone_sides
from exercise_motion_pkg.motion_metrics import refresh_motion_bounds
from exercise_motion_pkg.foot_geometry import shoe_orientation_tracks
from exercise_motion_pkg.heel_contacts import resolved_foot_side_axes
from exercise_motion_pkg.native_material_frames import publish_material_frames


def source_initialized_candidate(candidate):
    """Re-encode source articulation on the candidate's unchanged fixed rig.

    Source and fitted tracks remain distinct. In particular, the proposed pose
    must not become its own temporal reference or change observed contact targets.
    The caller must run the full production fit and immutable validation.
    """
    names = candidate["jointNames"]
    frames = candidate["frames"]
    if not frames or not all("sourceJoints" in frame for frame in frames):
        raise ValueError("whole-body initialization requires sourceJoints")
    reference = np.asarray(
        [[frame["sourceJoints"][name] for name in names] for frame in frames],
        dtype=float)
    if not np.isfinite(reference).all():
        raise ValueError("nonfinite source joints")
    source_rig = FixedRig(reference, names)
    rig = FixedRig(np.asarray(
        [[frame["joints"][name] for name in names] for frame in frames]), names)
    offsets = np.asarray(candidate["fixedRig"]["offsets"], dtype=float)
    if offsets.shape != rig.offsets.shape or not np.isfinite(offsets).all():
        raise ValueError("invalid retained rig offsets")
    rig.offsets[:] = offsets
    coordinates = source_rig.initial.copy()
    points = rig.decode(coordinates)
    proposed = deepcopy(candidate)
    proposed["fixedRig"]["coordinates"] = coordinates.tolist()
    for frame, row in zip(proposed["frames"], points):
        frame["joints"] = {
            name: row[index].tolist() for index, name in enumerate(names)}
    transport_corrected_bone_sides(frames, proposed)
    axes = resolved_foot_side_axes(points, names, proposed["frames"])
    tracks = proposed["fixedRig"].get("contactFootTracks", {})
    for side in ("left", "right"):
        if side in tracks:
            tracks[side]["sideAxes"] = axes[side].tolist()
    orientations = shoe_orientation_tracks(proposed, points)
    for index, frame in enumerate(proposed["frames"]):
        frame["shoeOrientation"] = {
            side: {"forward": values["forward"][index].tolist(),
                   "side": values["side"][index].tolist()}
            for side, values in orientations.items()}
    if "materialFrames" in proposed["fixedRig"]:
        # Full-FK playback owns the shoe frame. Point-only transport above
        # cannot reproduce axial twist from the retained immutable binding.
        # A source seed must not recalibrate that binding or infer symmetry.
        publish_material_frames(proposed, canonicalize_reference=False)
    refresh_motion_bounds(proposed)
    return proposed
