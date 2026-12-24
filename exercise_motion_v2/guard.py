"""Report what each correction made worse and whether the fault it targets got better. Nothing is undone.

The measures are read from joint positions and the detector, never from what a step reports about itself:
the miss to the tracked 2D points joint by joint (so one limb's harm is not averaged away), limb jerk,
stalls, dips below the body's own floor and the travel of planted feet. Each tolerance is tracking noise:
a position counts as worse only past the few centimetres by which detectors disagree on one joint, a jerk
only past what the detector's own frame-to-frame noise on this clip would add. A step that only moves depth
leaves the image measures where they were; its record says so, and it rests on its fault measure alone.
"""
from __future__ import annotations

import numpy as np

from .validate.intent import MOVING_ENDS, stalls
from .validate.policy import FLOOR_LIMIT_METERS
from .validate.source_agreement import MIN_COVERAGE
from .source.contact import contact_masks, path_travel, still_feet
from .source.projection import mirrored_name, observe, recentered, to_camera
from .source.refine import AGREEMENT_FLOOR_M
from .source.repair_record import Repair
from .source.skeleton import ALIGNMENT_JOINTS, index_of

SIDES = ("left", "right")
SEEN_JOINTS = tuple(f"{side}_{part}" for side in SIDES
                    for part in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"))
MOVING_JOINTS = tuple(f"{side}_{part}" for side in SIDES
                      for part in ("elbow", "wrist", "knee", "ankle", "foot")) + ("head",)


def jerk_m(points: np.ndarray, ids) -> float:
    """RMS third difference in metres over ``ids``."""
    if len(points) < 4:
        return 0.0
    return float(np.sqrt(np.mean(np.sum(np.diff(points[:, ids], n=3, axis=0) ** 2, axis=-1))))


class Judge:
    """Fixed for one clip: the same camera, observations and tolerances judge every step's input and output."""

    def __init__(self, track, source_time_s, fps: float, pose=None, camera=None, contacts=()):
        self.names, self.fps, self.times = list(track.joint_names), fps, source_time_s
        self.idx = index_of(self.names)
        self.pose, self.camera = None, None
        self.noise: dict[str, float] = {}
        self.planted = {name: mask for name, mask in
                        contact_masks(contacts, track.joint_names, len(track.times_s)).items() if mask.sum() > 1}
        if pose is None or camera is None:
            return
        self.pose = pose
        self.camera = recentered(camera, to_camera(track.joints, camera), track.joint_names, pose,
                                 source_time_s, ALIGNMENT_JOINTS)
        scale = float(np.hypot(*camera.transform[:2]))
        for joint in SEEN_JOINTS:
            name = mirrored_name(joint, camera.swap_bilateral)
            if joint not in self.idx or name not in pose.names:
                continue
            k = pose.names.index(name)
            xy, seen = pose.joints[:, k], pose.confidence[:, k] > 0
            second = np.linalg.norm(np.diff(xy, n=2, axis=0), axis=-1)
            second = second[seen[2:] & seen[1:-1] & seen[:-2] & np.isfinite(second)]
            if len(second):
                # white noise of s per axis: the median 2D second difference is 1.1774 * sqrt(6) * s
                self.noise[joint] = float(np.sqrt(2) * np.median(second) / (1.1774 * np.sqrt(6)) / scale)
        self.planted.update(still_feet(pose, self.camera, self.names, track.joints, source_time_s))

    def image(self, points: np.ndarray) -> dict[str, float]:
        """Confidence-weighted RMS miss to the detector per joint, metres in the image plane."""
        if self.camera is None:
            return {}
        joints = [j for j in self.noise]
        ids = [self.idx[j] for j in joints]
        xy, weight = observe(self.pose, self.camera, self.names, ids, self.times)
        square = np.sum((to_camera(points, self.camera)[:, ids, :2] - xy) ** 2, axis=-1)
        total = weight.sum(axis=0)
        return {joint: float(np.sqrt(np.sum(weight[:, m] * square[:, m]) / total[m]))
                for m, joint in enumerate(joints) if total[m] >= MIN_COVERAGE * len(points)}

    def measure(self, points: np.ndarray) -> dict[str, tuple[float, float]]:
        """{measure: (value, tolerance)}; lower is better for every measure."""
        jitter = max(float(np.median(list(self.noise.values()))) if self.noise else 0.0, FLOOR_LIMIT_METERS)
        noise = np.sqrt(10.0) * jitter   # what white image noise does to a third difference
        out = {f"image:{joint}": (value, max(self.noise[joint], AGREEMENT_FLOOR_M))
               for joint, value in self.image(points).items()}
        for joint in MOVING_JOINTS:
            if joint in self.idx:
                out[f"jerk:{joint}"] = (jerk_m(points, [self.idx[joint]]), noise)
        halted = stalls(points, self.names, self.fps)
        for joint in MOVING_ENDS:
            if joint in self.idx:
                out[f"stalls:{joint}"] = (float(len(halted.get(joint, ()))), 0.0)
        feet = [self.idx[f"{s}_foot"] for s in SIDES if f"{s}_foot" in self.idx]
        if feet:
            floor = float(np.median(points[:, feet, 1].min(axis=1)))
            for joint in MOVING_JOINTS:
                if joint in self.idx:
                    dip = np.maximum(floor - points[:, self.idx[joint], 1], 0.0)
                    out[f"below_floor:{joint}"] = (float(np.percentile(dip, 98)), AGREEMENT_FLOOR_M)
        for name, mask in self.planted.items():
            out[f"drift:{name}"] = (path_travel(points[mask, self.idx[name]][:, [0, 2]]), AGREEMENT_FLOOR_M)
        return out

    def judge(self, step: str, before: np.ndarray, after: np.ndarray, fault) -> tuple[np.ndarray, Repair | None]:
        """(``after``, record). ``fault(points)`` is the size of the defect the step targets; lower is better.

        The step is always applied. The record's kind is ``step_worse`` when something measured got worse or
        the targeted fault did not improve; the record is None when the step changed nothing.
        """
        if np.array_equal(before, after):
            return after, None
        old, new = self.measure(before), self.measure(after)
        was, now = float(fault(before)), float(fault(after))
        worse = {key: (value, new[key][0], tolerance) for key, (value, tolerance) in old.items()
                 if key in new and new[key][0] > value + tolerance}
        ok = not worse and now < was - 1e-9
        reasons = []
        if worse:
            reasons.append("worse: " + _listed(worse))
        elif not ok:
            reasons.append("its target fault did not improve")
        images = [k for k in old if k.startswith("image:") and k in new]
        if images:
            mean = [1000 * np.mean([m[k][0] for k in images]) for m in (old, new)]
            seen = max(abs(new[k][0] - old[k][0]) / old[k][1] for k in images)
            reasons.append(f"mean image miss {mean[0]:.1f}->{mean[1]:.1f} mm"
                           + ("; depth only, the image cannot confirm it" if seen < .1 else ""))
        else:
            reasons.append("no image evidence")
        return after, Repair("step" if ok else "step_worse", step, was, now, True, "; ".join(reasons))


def _listed(worse) -> str:
    return ", ".join(f"{key} {a:.4g}->{b:.4g} (tolerance {t:.2g})" for key, (a, b, t) in worse.items())
