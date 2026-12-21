"""Infer fixed hand contacts from native rig samples and shared object targets."""
import numpy as np

from exercise_motion_pkg.equipment_constraints import (
    bind_inferred_grasp, grasp_contact_points, sample_shared_object_contacts,
)


def infer_fixed_grasp_contacts(payload, contact_sides):
    """Fit one material triangle/barycentric contact per hand across all keys.

    The retained object targets provide an inferred initialization, not observed
    finger positions. Exhausting the finite triangle set and its simplex
    boundaries avoids per-frame topology changes or a nearest-vertex proxy.
    No pose, camera, clock, object geometry or uncertainty is changed.
    """
    from exercise_motion_pkg.rig_sampling import _native_sampling_rig, sample_rig

    names = payload["jointNames"]
    cursors = np.arange(len(payload["frames"]), dtype=float)
    points = sample_rig(_native_sampling_rig(payload), cursors, wrap=True)
    targets = sample_shared_object_contacts(
        payload["equipmentConstraints"]["sharedObject"], cursors, wrap=True)
    if set(contact_sides) != set(targets) or set(contact_sides.values()) != {"left", "right"}:
        raise ValueError("two explicit bound hand sides required")
    probe = bind_inferred_grasp(payload, {
        name: dict(side=side, triangle=0, barycentric=[1., 0., 0.])
        for name, side in contact_sides.items()},
        orientation_uncertainty_radians=np.pi, contact_uncertainty_meters=0.)
    _, surfaces = grasp_contact_points(probe, points, names, return_surfaces=True)
    contacts, evidence = {}, {}
    for name, track in surfaces.items():
        triangles = np.asarray([s["vertices"][s["triangles"]] for s in track])
        best = None
        for index in range(triangles.shape[1]):
            vertices = triangles[:, index]
            design = np.stack((vertices[:, 1]-vertices[:, 0],
                               vertices[:, 2]-vertices[:, 0]), axis=-1).reshape(-1, 2)
            delta = (targets[name]-vertices[:, 0]).ravel()
            uv = np.linalg.lstsq(design, delta, rcond=None)[0]
            choices = []
            if np.all(uv >= 0) and uv.sum() <= 1:
                choices.append(np.r_[1-uv.sum(), uv])
            for a, b in ((0, 1), (1, 2), (2, 0)):
                edge = (vertices[:, b]-vertices[:, a]).ravel()
                square = np.dot(edge, edge)
                amount = (np.clip(np.dot((targets[name]-vertices[:, a]).ravel(), edge)
                                  / square, 0, 1) if square > 0 else 0.)
                weights = np.zeros(3)
                weights[a], weights[b] = 1-amount, amount
                choices.append(weights)
            for weights in choices:
                errors = np.linalg.norm(
                    np.einsum("fvi,v->fi", vertices, weights)-targets[name], axis=1)
                score = float(np.mean(errors**2))
                if best is None or score < best[0]:
                    best = score, index, weights, float(errors.max())
        score, index, weights, maximum = best
        contacts[name] = dict(side=contact_sides[name], triangle=index,
                              barycentric=weights.tolist())
        evidence[name] = dict(rmsTargetErrorMeters=float(np.sqrt(score)),
                              maximumTargetErrorMeters=maximum)
    return contacts, dict(
        provenance="inferred", measuredFingerContacts=False,
        topology="one_fixed_material_triangle_per_hand", targetResiduals=evidence,
        feasibilityEstablished=False)
