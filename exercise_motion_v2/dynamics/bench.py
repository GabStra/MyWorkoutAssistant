"""Can the rendered bench stand freely under the simulated pad reactions?"""
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from .statics import cone, MU


def floor_contacts(objects, floor_y, shift):
    """Endpoints of horizontal bars that actually reach the floor, back in the simulation frame."""
    points = []
    for obj in objects:
        if obj["kind"] != "BENCH":
            continue
        pose, = obj["poses"]
        rotation = Rotation.from_quat(pose["quaternionXYZW"])
        for part in obj["parts"]:
            if part["shape"] != "cylinder":
                continue
            ends = rotation.apply([part["start"], part["end"]]) + pose["translation"] - shift
            if np.allclose(ends[:, 1] - part["radius"], floor_y, atol=1e-6, rtol=0):
                points.extend(ends[:, [0, 2]])
    return np.asarray(points)


def spread_feet(objects, floor_y, shift, loads):
    """Splay a bench's legs along its pad axis if the moving load reaches beyond the inset feet.

    Only floor junctions move. The pad, upper mounts and all simulated contacts stay fixed.
    The final footprint must independently pass the full force and moment checks.
    """
    benches = [obj for obj in objects if obj["kind"] == "BENCH"]
    if len(benches) != 1 or loads is None:
        return
    bench, = benches
    if bench.get("surfaceId") not in ("block", "seat", "backrest", None):
        return
    pose, = bench["poses"]
    rotation = Rotation.from_quat(pose["quaternionXYZW"])
    along = rotation.apply([1., 0., 0.])
    if abs(along[1]) > 1e-6:  # no stretching a tilted frame off the floor
        return
    center = np.asarray(pose["translation"]) - shift
    loaded = loads[loads[:, 1] > 0]
    if not len(loaded):
        return
    cop = loaded[:, [5, 3]] * [1., -1.] / loaded[:, 1, None]
    feet = floor_contacts(benches, floor_y, shift)
    if not len(feet):
        return
    cop_along = (cop - center[[0, 2]]) @ along[[0, 2]]
    feet_along = (feet - center[[0, 2]]) @ along[[0, 2]]
    need = float(np.max(np.abs(cop_along)))
    have = float(np.max(np.abs(feet_along)))
    if need < have:
        return
    pad_half = max((abs(p["end"][0]) for p in bench["parts"] if p.get("role") == "pad"), default=have)
    target_half = max(pad_half, need + 0.05)  # 5 cm margin beyond observed CoP, still checked by stability()
    for part in bench["parts"]:
        if part["shape"] != "cylinder":
            continue
        for key in ("start", "end"):
            point = part[key]
            if abs((rotation.apply(point) + center)[1] - part["radius"] - floor_y) < 1e-6:
                point[0] = float(np.copysign(target_half, point[0]))


def stability(feet, loads):
    """A rigid frame with no assumed ballast. Each ground contact can push but cannot pull.

    At unit normal force, all achievable force/moment pairs form the convex hull of the
    friction cone rays at the floor bars' endpoints. This includes yaw and shear at height.
    """
    if len(feet) < 3 or np.linalg.matrix_rank(feet - feet.mean(axis=0)) < 2:
        raise ValueError("bench has no two-dimensional footprint")
    if loads is None or not np.isfinite(loads).all() or not np.any(loads[:, 1] > 0):
        raise ValueError("bench has no measured load")
    # Ignore genuinely unloaded instants only. Any tensile or purely horizontal load fails.
    rows = loads[np.any(loads != 0, axis=1)]
    if np.any(rows[:, 1] <= 0):
        raise ValueError("bench requires anchoring")
    normalized = rows / rows[:, 1, None]
    cop = normalized[:, [5, 3]] * [1., -1.]
    edges = ConvexHull(feet).equations
    margin = -np.max(cop @ edges[:, :2].T + edges[:, 2])
    rays = cone(np.array([0., 1., 0.]))
    rays /= rays[:, 1, None]
    extremes = np.vstack([np.column_stack((rays, np.cross([x, 0., z], rays))) for x, z in feet])
    dimensions = [0, 2, 3, 4, 5]  # remove the constant unit vertical component
    facets = ConvexHull(extremes[:, dimensions]).equations
    residual = np.max(normalized[:, dimensions] @ facets[:, :-1].T + facets[:, -1])
    return dict(bench_tip_margin_m=float(margin), bench_wrench_residual=float(residual),
                bench_peak_load_N=float(rows[:, 1].max()), bench_samples=len(loads), bench_friction_mu=float(MU))
