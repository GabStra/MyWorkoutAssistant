"""Equipment relationships, independent of exercise-name exceptions."""
import copy

import numpy as np

from .contract_authority import contract_field_authority


HAND_RELATIONSHIPS = {'rigid_pair', 'independent', 'single', 'none', 'unknown'}


def grasp_object_surface_preflight(shared):
    """Reject interior wrist proxies masquerading as solid surface contacts.

    Distance to a capsule is 1-Lipschitz. An attachment ball of radius epsilon
    about a target deeper than epsilon inside any capsule is entirely inside
    that solid, regardless of body pose, object rotation, or contact triangle.
    This proves an obstruction, not feasibility when the obstruction is absent.
    """
    capsules = shared_object_solid_primitives(shared)
    tolerance = float(shared["attachmentToleranceMeters"])
    if not np.isfinite(tolerance) or tolerance < 0:
        raise ValueError("invalid attachment tolerance")
    contacts = {}
    overlap_allowed = shared.get("inferredGrasp", {}).get("contactMeshOverlapAllowed") is True
    for name, value in shared["localContacts"].items():
        point = np.asarray(value, float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("invalid object contact")
        gaps = []
        for capsule in capsules:
            start, end = (np.asarray(capsule[key], float) for key in ("start", "end"))
            axis = end-start
            square = np.dot(axis, axis)
            amount = np.clip(np.dot(point-start, axis)/square, 0, 1) if square > 0 else 0
            gaps.append(float(np.linalg.norm(point-start-amount*axis)
                              - capsule["radiusMeters"]))
        clearance = min(gaps)
        contacts[name] = {
            "minimumCapsuleClearanceMeters": clearance,
            "unavoidablePenetrationLowerBoundMeters": max(0., -clearance-tolerance),
            # Numerical equality, not relaxed collision/contact tolerance.
            "onSolidBoundary": abs(clearance) <= 1e-10,
            "authorizedContactOverlap": (overlap_allowed and clearance <= 1e-10
                and name in shared["inferredGrasp"].get("contacts", {})),
        }
    return {
        "objectContactsOnSurface": bool(contacts) and all(
            item["onSolidBoundary"] for item in contacts.values()),
        "provenInfeasible": any(
            item["unavoidablePenetrationLowerBoundMeters"] > 0
            and not item["authorizedContactOverlap"] for item in contacts.values()),
        "objectContactsCompatible": bool(contacts) and all(
            item["onSolidBoundary"] or item["authorizedContactOverlap"]
            for item in contacts.values()),
        "contacts": contacts, "geometryProvenance": "inferred",
        "feasibilityEstablished": False, "measuredFingerContacts": False,
    }


def _unit_vector_rate(vector, rate):
    length = np.linalg.norm(vector, axis=-1, keepdims=True)
    unit = vector / length
    return (rate - unit * np.sum(unit * rate, axis=-1, keepdims=True)) / length


def _transverse_rate(vector, rate, axis, axis_rate):
    return (rate - axis_rate * np.dot(axis, vector)
            - axis * (np.dot(axis_rate, vector) + np.dot(axis, rate)))


def inferred_hand_lateral(joints, side, *, joint_rates=None):
    """Unmeasured material gauge from the arm bend plane; never a camera axis."""
    from .render_geometry import geometry_dependency_value
    names = [f"{side}_{joint}" for joint in ("shoulder", "elbow", "wrist", "hand")]
    inputs = ([joints[name] for name in names],
              None if joint_rates is None else [joint_rates[name] for name in names])
    return geometry_dependency_value(
        "inferred_hand_lateral", inputs,
        lambda: _inferred_hand_lateral(joints, side, joint_rates=joint_rates))


def _inferred_hand_lateral(joints, side, *, joint_rates=None):
    shoulder, elbow, wrist, hand = (
        np.asarray(joints[f"{side}_{joint}"], float)
        for joint in ("shoulder", "elbow", "wrist", "hand"))
    direction = hand - wrist
    lateral = np.cross(elbow - shoulder, wrist - elbow)
    if not all(v.shape == (3,) and np.isfinite(v).all()
               for v in (shoulder, elbow, wrist, hand)):
        raise ValueError("invalid inferred hand kinematics")
    length = np.linalg.norm(direction)
    if length <= .0001:
        raise ValueError("degenerate inferred hand direction")
    direction /= length
    if joint_rates is not None:
        shoulder_rate, elbow_rate, wrist_rate, hand_rate = (
            joint_rates[f"{side}_{joint}"] for joint in ("shoulder", "elbow", "wrist", "hand"))
        direction_rate = _unit_vector_rate(hand - wrist, hand_rate - wrist_rate)
        lateral_rate = (np.cross(elbow_rate - shoulder_rate, wrist - elbow)
                        + np.cross(elbow - shoulder, wrist_rate - elbow_rate))
        lateral_rate = _transverse_rate(lateral, lateral_rate, direction, direction_rate)
    lateral -= direction * np.dot(direction, lateral)
    if np.linalg.norm(lateral) <= .0001:
        raise ValueError("unresolved inferred hand bend plane")
    unit = lateral / np.linalg.norm(lateral)
    return unit if joint_rates is None else (unit, _unit_vector_rate(lateral, lateral_rate))


def infer_fixed_grasp_contacts(payload, contact_sides):
    """Fit one material triangle/barycentric contact per hand across all keys.

    The retained object targets provide an inferred initialization, not observed
    finger positions. Exhausting the finite triangle set and its simplex
    boundaries avoids per-frame topology changes or a nearest-vertex proxy.
    No pose, camera, clock, object geometry or uncertainty is changed.
    """
    from .rig_playback import _native_sampling_rig, sample_rig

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


def bind_inferred_grasp(payload, contacts, *, orientation_uncertainty_radians,
                        contact_uncertainty_meters, contact_mesh_overlap_allowed=False):
    """Bind explicit triangle/barycentric hypotheses to immutable source identity.

    Contacts are selected hypotheses, not detected finger contacts. Dimensions
    are fixed to the production clip's first pose and cannot be solver offsets.
    No observation confidence, support, or source pose is modified.
    """
    result = copy.deepcopy(payload)
    if type(contact_mesh_overlap_allowed) is not bool:
        raise ValueError("contact mesh overlap permission must be explicit boolean")
    shared = result["equipmentConstraints"]["sharedObject"]
    shared_object_solid_primitives(shared)
    binding = result["sourceObjectBinding"]
    keys = ("sourceVideoSha256", "candidateSha256", "clockSha256")
    if any(not isinstance(binding.get(k), str) or len(binding[k]) != 64
           or any(c not in "0123456789abcdef" for c in binding[k]) for k in keys):
        raise ValueError("invalid grasp source identity")
    uncertainties = np.asarray(
        [orientation_uncertainty_radians, contact_uncertainty_meters], float)
    if (not np.isfinite(uncertainties).all() or uncertainties[1] < 0
            or not 0 < uncertainties[0] <= np.pi):
        raise ValueError("explicit bounded inferred grasp uncertainty required")
    first = result["frames"][0]["joints"]
    dimensions = {}
    for side in ("left", "right"):
        dimensions[side] = {
            "handLength": float(np.linalg.norm(
                np.asarray(first[f"{side}_hand"]) - first[f"{side}_wrist"])),
            "forearmLength": float(np.linalg.norm(
                np.asarray(first[f"{side}_wrist"]) - first[f"{side}_elbow"]))}
    shared["inferredGrasp"] = {
        "version": 1, "provenance": "inferred", "measuredFingerContacts": False,
        "orientationModel": "arm_bend_plane_v1",
        "orientationUncertaintyRadians": float(uncertainties[0]),
        "contactUncertaintyMeters": float(uncertainties[1]),
        "contactMeshOverlapAllowed": contact_mesh_overlap_allowed,
        "sourceBinding": {k: binding[k] for k in keys},
        "sourceClock": [[f["sourceFrameIndex"], f["sourceTimeSec"]]
                        for f in result["frames"]],
        "dimensions": dimensions, "contacts": copy.deepcopy(contacts)}
    # Exercise the actual consumer before returning an executable representation.
    grasp_contact_points(result, np.asarray([list(first.values())]), list(first))
    return result


def grasp_contact_points(payload, points, names, *, return_surfaces=False, point_rates=None,
                         shoulder_width_rate=0.):
    """Sample fixed material triangle contacts on the production hand cage."""
    shared = payload["equipmentConstraints"]["sharedObject"]
    grasp = shared["inferredGrasp"]
    if "hypothesisSchemaVersion" in shared:
        from .shared_object_hypothesis import validate_hypothesis_binding
        validate_hypothesis_binding(shared, payload.get("sourceObjectBinding"))
    if (grasp.get("version") != 1 or grasp.get("provenance") != "inferred"
            or grasp.get("measuredFingerContacts") is not False
            or grasp.get("orientationModel") != "arm_bend_plane_v1"
            or grasp.get("sourceBinding") != payload.get("sourceObjectBinding")
            or grasp.get("sourceClock") != [[f["sourceFrameIndex"], f["sourceTimeSec"]]
                                           for f in payload["frames"]]):
        raise ValueError("inferred grasp source identity/clock/model mismatch")
    clock = np.asarray(grasp["sourceClock"], float)
    if (clock.shape != (len(payload["frames"]), 2) or not np.isfinite(clock).all()
            or np.any(np.diff(clock[:, 0]) <= 0) or np.any(np.diff(clock[:, 1]) <= 0)):
        raise ValueError("invalid inferred grasp source clock")
    uncertainty = np.asarray([grasp["orientationUncertaintyRadians"],
                              grasp["contactUncertaintyMeters"]], float)
    if (not np.isfinite(uncertainty).all() or not 0 < uncertainty[0] <= np.pi
            or uncertainty[1] < 0):
        raise ValueError("invalid inferred grasp uncertainty")
    contacts = grasp["contacts"]
    if (set(contacts) != set(shared["localContacts"])
            or len(contacts) != 2
            or {contact.get("side") for contact in contacts.values()} != {"left", "right"}):
        raise ValueError("grasp topology differs from object contacts")
    first = payload["frames"][0]["joints"]
    width = np.linalg.norm(np.asarray(first["left_shoulder"]) - first["right_shoulder"])
    displayed = displayed_equipment_joints(points, names, width, point_rates=point_rates,
                                           shoulder_width_rate=shoulder_width_rate)
    rates = {}
    if point_rates is not None:
        displayed, displayed_rates = displayed
    output = {}
    surfaces = {}
    for name, contact in contacts.items():
        side = contact["side"]
        if side not in ("left", "right"):
            raise ValueError("invalid grasp hand")
        dimension = grasp["dimensions"][side]
        # A caller cannot shrink the cage to evade collision.
        for key, a, b in (("handLength", "hand", "wrist"),
                          ("forearmLength", "wrist", "elbow")):
            expected = np.linalg.norm(np.asarray(first[f"{side}_{a}"]) - first[f"{side}_{b}"])
            if not np.isclose(dimension[key], expected, atol=1e-9, rtol=0):
                raise ValueError("grasp dimensions differ from production clip")
        weights = np.asarray(contact["barycentric"], float)
        triangle = contact["triangle"]
        if (weights.shape != (3,) or not np.isfinite(weights).all()
                or np.any(weights < 0)
                or not np.isclose(weights.sum(), 1., atol=1e-12, rtol=0.)
                or type(triangle) is not int):
            raise ValueError("invalid fixed barycentric grasp contact")
        values = []
        rates[name] = []
        surfaces[name] = []
        for i, row in enumerate(displayed):
            joints = dict(zip(names, row))
            wrist, hand = joints[f"{side}_wrist"], joints[f"{side}_hand"]
            material_rates = None
            if point_rates is None:
                lateral = inferred_hand_lateral(joints, side)
            else:
                joint_rates = dict(zip(names, displayed_rates[i]))
                lateral, lateral_rate = inferred_hand_lateral(joints, side, joint_rates=joint_rates)
                material_rates = (joint_rates[f"{side}_wrist"], joint_rates[f"{side}_hand"],
                                  lateral_rate)
            surface = production_hand_surface(
                wrist, hand, lateral, material_rates=material_rates,
                hand_length=dimension["handLength"],
                forearm_length=dimension["forearmLength"])
            if not 0 <= triangle < len(surface["triangles"]):
                raise ValueError("invalid fixed grasp triangle")
            face = surface["triangles"][triangle]
            values.append(weights @ surface["vertices"][face])
            if point_rates is not None:
                rates[name].append(weights @ surface["vertexRates"][face])
            surfaces[name].append(surface)
        output[name] = np.asarray(values)
        rates[name] = np.asarray(rates[name])
    if point_rates is not None:
        return (output, rates, surfaces) if return_surfaces else (output, rates)
    return (output, surfaces) if return_surfaces else output


def sampled_nonhand_object_clearance(payload, points, names, cursors, *, wrap=False,
                                     escape_directions_out=None, exact_distances=False):
    """Signed surface clearance at playback samples, with no grasp exemptions.

    Swept analysis needs exact distances: the broad-phase switch preserves
    the sign but need not preserve continuity of the returned magnitude.
    """
    from .body_surface_geometry import body_surface_primitive_meshes, playback_arm_surface_binding

    shared = payload["equipmentConstraints"]["sharedObject"]
    first = payload["frames"][0]["joints"]
    binding = {
        "nativeFootGeometry": payload.get("nativeFootGeometry"),
        "shoulderWidth": float(np.linalg.norm(
            np.asarray(first["left_shoulder"]) - first["right_shoulder"])),
    }
    if {"left_hip", "right_hip", "neck", "pelvis"} <= set(names):
        binding.update(playback_arm_surface_binding(
            payload["frames"], points, names, cursors, wrap=wrap))
    meshes = body_surface_primitive_meshes(points, names, binding=binding)
    hand_ids = {f"wearSegment:{side}_wrist->{side}_hand" for side in ("left", "right")}
    floor = payload.get("renderFloorY")
    margins = {}
    for index, capsule in enumerate(shared_object_solid_primitives(shared)):
        axes = sample_shared_object_points(
            shared, cursors, {"start": capsule["start"], "end": capsule["end"]}, wrap=wrap)
        start, end = axes["start"], axes["end"]
        radius = capsule["radiusMeters"]
        if floor is not None:
            margins[f"objectFloor:{index}"] = np.minimum(start[:, 1], end[:, 1]) - radius - floor
        clearance = np.full(len(points), np.inf)
        low, high = np.minimum(start, end), np.maximum(start, end)
        for mesh_id, mesh in meshes.items():
            if mesh_id in hand_ids:
                continue
            vertices = mesh["vertices"]
            gap = np.maximum(0., np.maximum(low - vertices.max(axis=1),
                                            vertices.min(axis=1) - high))
            lower_bound = np.linalg.norm(gap, axis=1)
            # Use exact distances near the object, a conservative broad-phase
            # bound elsewhere. Neither test excuses wrists or forearms.
            close = np.ones(len(points), dtype=bool) if exact_distances else lower_bound <= 2 * radius
            if np.any(close):
                triangles = vertices[close][:, mesh["triangles"]]
                lower_bound[close] = triangle_capsule_axis_distances(
                    triangles, start[close][:, None], end[close][:, None]).min(axis=1)
                if escape_directions_out is not None:
                    intersecting = lower_bound[close] < radius
                    if intersecting.any():
                        indices = np.flatnonzero(close)[intersecting]
                        escape = escape_directions_out.setdefault(
                            (index, mesh_id), np.zeros_like(start))
                        escape[indices] = _capsule_mesh_escape_directions(
                            vertices[indices], triangles[intersecting],
                            start[indices], end[indices], radius)
            clearance = np.minimum(clearance, lower_bound - radius)
        if not np.isfinite(clearance).all():
            raise ValueError("non-hand clearance requires production body surfaces")
        margins[f"objectNonHandSurface:{index}"] = clearance
    return margins


def _capsule_mesh_escape_directions(vertices, triangles, start, end, radius):
    """Translation proposals for overlapping capsules, not clearance evidence.

    An unsigned segment/triangle distance is flat until the axis leaves the
    mesh. Face normals provide candidate separating planes with a nonzero
    displacement even on that plateau. Use the whole mesh support interval,
    not just the pierced triangle, to avoid moving into an opposite face.
    """
    normals = np.cross(triangles[:, :, 1] - triangles[:, :, 0],
                       triangles[:, :, 2] - triangles[:, :, 0])
    lengths = np.linalg.norm(normals, axis=-1)
    normals /= np.maximum(lengths[..., None], 1e-12)
    axes = np.concatenate((normals, -normals), axis=1)
    support = np.einsum("fvi,fai->fva", vertices, axes).max(axis=1)
    capsule_min = np.minimum(np.einsum("fi,fai->fa", start, axes),
                             np.einsum("fi,fai->fa", end, axes)) - radius
    distance = np.maximum(0., support - capsule_min)
    distance[np.tile(lengths <= 1e-12, (1, 2))] = np.inf
    selected = distance.argmin(axis=1)
    frames = np.arange(len(vertices))
    travel = distance[frames, selected]
    return axes[frames, selected] * np.where(np.isfinite(travel), travel, 0.)[:, None]


def sampled_grasp_collision(payload, points, names, cursors, *, wrap=False,
                            include_authorized_witnesses=True, dense_margins_out=None):
    """Conservative surface witnesses, explicitly not a continuous certificate.

    Solver probes only need unpermitted witnesses. Playback and reporting must
    retain the default so authorized overlap remains visible in the evidence.
    """
    _, surfaces = grasp_contact_points(payload, points, names, return_surfaces=True)
    return _sampled_grasp_collision_from_surfaces(
        payload, points, names, cursors, surfaces, wrap=wrap,
        include_authorized_witnesses=include_authorized_witnesses,
        dense_margins_out=dense_margins_out)


def _sampled_grasp_collision_from_surfaces(
        payload, points, names, cursors, surfaces, *, wrap,
        include_authorized_witnesses, dense_margins_out):
    """Consume cages constructed in the same payload and sample scope."""
    shared = payload["equipmentConstraints"]["sharedObject"]
    maximum = 0.
    checks = 0
    contained = 0
    blocking_maximum = 0.
    locations = []
    nonexempt_pairs = 0
    for primitive_index, primitive in enumerate(shared_object_solid_primitives(shared)):
        pairs = [(name, track, contact_capsule_overlap_allowed(shared, name, primitive))
                 for name, track in surfaces.items()]
        if not include_authorized_witnesses:
            pairs = [pair for pair in pairs if not pair[2]]
        if not pairs:
            continue
        axes = sample_shared_object_points(
            shared, cursors, {"start": primitive["start"], "end": primitive["end"]},
            wrap=wrap)
        for name, track, allowed in pairs:
            triangles = np.asarray([s["vertices"][s["triangles"]] for s in track])
            distance = triangle_capsule_axis_distances(
                triangles, axes["start"][:, None, :], axes["end"][:, None, :])
            penetration = max(0., primitive["radiusMeters"] - float(distance.min()))
            maximum = max(maximum, penetration)
            inside = convex_surface_contains(
                np.asarray([s["vertices"] for s in track]), track[0]["triangles"],
                np.stack((axes["start"], axes["end"]), axis=1))
            contained += int(np.any(inside, axis=1).sum())
            if np.any(inside):
                # Surface distance alone misses a capsule wholly inside a hand.
                # An interior axis endpoint is an overlap witness even when no
                # triangle meets the capsule boundary.
                maximum = max(maximum, primitive["radiusMeters"])
                penetration = max(penetration, primitive["radiusMeters"])
            if not allowed:
                nonexempt_pairs += 1
                blocking_maximum = max(blocking_maximum, penetration)
                if dense_margins_out is not None:
                    clearance = distance.min(axis=1) - primitive["radiusMeters"]
                    clearance[np.any(inside, axis=1)] = -primitive["radiusMeters"]
                    dense_margins_out[f"graspClearance:{primitive_index}:{name}"] = clearance
            if penetration > 0:
                sample, triangle = np.unravel_index(np.argmin(distance), distance.shape)
                locations.append(dict(
                    contact=name, primitiveIndex=primitive_index,
                    sampleIndex=int(sample), triangleIndex=int(triangle),
                    cursor=float(cursors[sample]), penetrationMeters=penetration,
                    authorizedContactOverlap=allowed))
            checks += distance.size
    # When all pairs are explicitly exempt there is no nonpenetration
    # obligation to certify at the grasp. This is not a collision-free claim.
    scoped_clear = nonexempt_pairs == 0
    nonhand = (sampled_nonhand_object_clearance(payload, points, names, cursors, wrap=wrap)
               if shared["solidGeometry"].get("requiresNonHandClearance") is True else {})
    if dense_margins_out is not None:
        dense_margins_out.update(nonhand)
    minimum_nonhand = min((float(row.min()) for row in nonhand.values()), default=None)
    nonhand_passed = None if minimum_nonhand is None else minimum_nonhand >= 0.
    return {
        "passed": scoped_clear and nonhand_passed is not False,
        "status": ("non_hand_penetration_witness" if nonhand_passed is False else
                   "authorized_contact_overlap" if scoped_clear else
                   "penetration_witness" if blocking_maximum > 0 else "unresolved"),
        "maximumSurfacePenetrationMeters": float(maximum), "surfaceChecks": checks,
        "maximumUnpermittedPenetrationMeters": float(blocking_maximum),
        "penetrationLocations": locations,
        "containmentEstablished": True, "containedAxisSampleCount": contained,
        "continuousTimeEstablished": scoped_clear,
        "continuousTimeScope": "non_exempt_hand_object_pairs_only",
        "nonexemptPairCount": nonexempt_pairs,
        "completeNonpenetrationEstablished": False,
        "minimumSampledNonHandSurfaceClearanceMeters": minimum_nonhand,
        "sampledNonHandSurfaceClearancePassed": nonhand_passed,
        "nonHandContinuousTimeEstablished": False,
        "nonHandContainmentEstablished": False,
        "requiresVisibleGraspReview": True,
        "geometryProvenance": "inferred", "measuredFingerContacts": False,
        "reason": ("solid intersects a sampled non-hand surface or the floor"
                   if nonhand_passed is False else
                   "all hand/object pairs explicitly exempt from nonpenetration"
                   if scoped_clear else
                   "closed convex containment checked at samples; non-exempt continuous time remains unresolved")}


def contact_capsule_overlap_allowed(shared, name, primitive):
    """Permission binds this hand to this implement, not an arbitrary obstacle.

    Heads and shaft are one implement: a guessed primitive decomposition must
    not silently narrow the user's hand/object overlap permission. Attachment
    error and visible-grasp review remain separate requirements.
    """
    grasp = shared.get("inferredGrasp", {})
    if grasp.get("contactMeshOverlapAllowed") is not True:
        return False
    if name not in grasp.get("contacts", {}) or name not in shared["localContacts"]:
        return False
    return any(
        primitive["radiusMeters"] == item["radiusMeters"]
        and all(np.array_equal(primitive[key], item[key]) for key in ("start", "end"))
        for item in shared_object_solid_primitives(shared))


def convex_surface_contains(vertices, triangles, points):
    """Closed convex production cages only; never silently replace by a hull.

    Validate the actual indexed surface, including edge incidence and convexity.
    Winding is normalized using an interior centroid because the renderer's
    face fans need not share winding. Open/nonconvex/degenerate cages fail
    closed rather than obtaining an unsupported containment classification.
    The leading dimensions are sampled poses; points has an extra query axis.
    """
    vertices, points = (np.asarray(value, float) for value in (vertices, points))
    triangles = np.asarray(triangles)
    if (vertices.ndim < 2 or vertices.shape[-1] != 3 or vertices.shape[-2] < 4
            or points.shape[:-2] != vertices.shape[:-2] or points.shape[-1] != 3
            or triangles.ndim != 2 or triangles.shape[1] != 3
            or not np.issubdtype(triangles.dtype, np.integer)
            or not triangles.size or triangles.min() < 0
            or triangles.max() >= vertices.shape[-2]
            or not np.isfinite(vertices).all() or not np.isfinite(points).all()):
        raise ValueError("invalid closed convex surface")
    edges = np.sort(np.concatenate(
        [triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1)
    _, incidence = np.unique(edges, axis=0, return_counts=True)
    if np.any(incidence != 2) or len(np.unique(triangles)) != vertices.shape[-2]:
        raise ValueError("containment requires a closed indexed surface")
    faces = vertices[..., triangles, :]
    a, b, c = np.moveaxis(faces, -2, 0)
    normals = np.cross(b-a, c-a)
    lengths = np.linalg.norm(normals, axis=-1)
    if np.any(lengths == 0):
        raise ValueError("degenerate containment face")
    normals /= lengths[..., None]
    center = vertices.mean(axis=-2)
    toward_center = np.sum((center[..., None, :]-a)*normals, axis=-1)
    # Numerical tolerance only, not a physical clearance or observed bound.
    tolerance = 1e-10 * np.maximum(1., np.ptp(vertices, axis=-2).max(axis=-1))
    if np.any(abs(toward_center) <= tolerance[..., None]):
        raise ValueError("containment surface has no strict interior")
    normals *= np.where(toward_center > 0, -1., 1.)[..., None]
    vertex_sides = np.einsum(
        "...fvi,...fi->...fv", vertices[..., None, :, :]-a[..., :, None, :], normals)
    if np.any(vertex_sides > tolerance[..., None, None]):
        raise ValueError("containment surface is not convex")
    sides = np.einsum(
        "...fqi,...fi->...fq", points[..., None, :, :]-a[..., :, None, :], normals)
    return np.all(sides <= tolerance[..., None, None], axis=-2)


def equipment_attachment_points(payload, points, names):
    """One attachment boundary for solver and independently sampled playback."""
    shared = payload["equipmentConstraints"]["sharedObject"]
    if "inferredGrasp" in shared:
        return grasp_contact_points(payload, points, names)
    return {name: points[:, names.index(name)] for name in shared["localContacts"]}


def production_hand_surface(wrist, hand, lateral, *, hand_length, forearm_length,
                            material_rates=None):
    """Actual wearSegment hand cage, in displayed coordinates, not wrist proxies.

    The caller owns the source-bound dimensions and sampled material lateral.
    No fallback axis or anatomical measurement is invented here. Vertex and
    triangle order match the production face fan, including the rounded tip.
    """
    from .render_geometry import geometry_dependency_value
    return geometry_dependency_value(
        "production_hand_surface",
        (wrist, hand, lateral, hand_length, forearm_length, material_rates),
        lambda: _production_hand_surface(
            wrist, hand, lateral, hand_length=hand_length,
            forearm_length=forearm_length, material_rates=material_rates))


def _production_hand_surface(wrist, hand, lateral, *, hand_length, forearm_length,
                             material_rates=None):
    wrist, hand, lateral = (np.asarray(v, float) for v in (wrist, hand, lateral))
    if any(v.shape != (3,) or not np.isfinite(v).all() for v in (wrist, hand, lateral)):
        raise ValueError("invalid hand surface frame")
    if any(isinstance(v, bool) or not np.isfinite(v) or v <= 0
           for v in (hand_length, forearm_length)):
        raise ValueError("invalid hand surface dimensions")
    delta = hand - wrist
    length = np.linalg.norm(delta)
    if length <= .0001:
        raise ValueError("degenerate hand segment")
    direction = delta / length
    if material_rates is not None:
        wrist_rate, hand_rate, lateral_rate = material_rates
        direction_rate = _unit_vector_rate(delta, hand_rate - wrist_rate)
        lateral_rate = _transverse_rate(lateral, lateral_rate, direction, direction_rate)
    lateral = lateral - direction * np.dot(lateral, direction)
    if np.linalg.norm(lateral) <= .0001:
        raise ValueError("degenerate hand material lateral")
    if material_rates is not None:
        lateral_rate = _unit_vector_rate(lateral, lateral_rate)
    lateral /= np.linalg.norm(lateral)
    depth = np.cross(lateral, direction)
    start_width = max(forearm_length * .17 * .90, hand_length * .42)
    end_width = max(start_width * 1.10, hand_length * .50) * .65
    start = wrist + direction * min(start_width * .08, length * .15)
    middle = start + (hand - start) * .58
    widths = (start_width, end_width, max(start_width, end_width) * 1.12)
    def cage(centers, lateral_axis, depth_axis, tip):
        vertices = []
        signs = np.array([[1, 1], [-1, 1], [-1, -1], [1, -1]], float)
        for center, width in zip(centers, widths):
            corners = (center + signs[:, :1] * lateral_axis * width * .5
                       + signs[:, 1:] * depth_axis * width * .36)
            for i in range(4):
                vertices.extend((corners[i] * .7 + corners[(i+3) % 4] * .3,
                                 corners[i] * .7 + corners[(i+1) % 4] * .3))
        return np.asarray([*vertices, tip])

    vertices = cage((start, hand, middle), lateral, depth, hand + direction * end_width * .25)
    faces = []
    for lower, upper in ((0, 16), (16, 8)):
        for i in range(8):
            j = (i+1) % 8
            faces.append([lower+i, upper+i, upper+j, lower+j])
    faces.extend([0, i, i+1] for i in range(1, 7))
    reverse = list(range(15, 7, -1))
    faces.extend([24, reverse[i], reverse[(i+1) % 8]] for i in range(8))
    triangles = [[face[0], face[i], face[i+1]]
                 for face in faces for i in range(1, len(face)-1)]
    result = {"vertices": vertices, "triangles": np.asarray(triangles, int),
              "provenance": "inferred_render_surface", "measuredFingerContacts": False}
    if material_rates is not None:
        depth_rate = np.cross(lateral_rate, direction) + np.cross(lateral, direction_rate)
        start_rate = (wrist_rate + direction_rate * min(start_width * .08, length * .15))
        if length * .15 <= start_width * .08:
            start_rate += direction * .15 * np.dot(direction, hand_rate - wrist_rate)
        middle_rate = start_rate + (hand_rate - start_rate) * .58
        result["vertexRates"] = cage(
            (start_rate, hand_rate, middle_rate), lateral_rate, depth_rate,
            hand_rate + direction_rate * end_width * .25)
    return result


def triangle_capsule_axis_distance(triangle, start, end):
    """Distance to a finite axis, including face piercing and edge interiors."""
    triangle, start, end = (np.asarray(v, float) for v in (triangle, start, end))
    if (triangle.shape != (3, 3) or start.shape != (3,) or end.shape != (3,)
            or not all(np.isfinite(v).all() for v in (triangle, start, end))):
        raise ValueError("invalid triangle/capsule coordinates")
    a, b, c = triangle
    normal = np.cross(b-a, c-a)
    norm2 = np.dot(normal, normal)
    if norm2 == 0:
        raise ValueError("degenerate collision triangle")

    def inside(point):
        return all(np.dot(np.cross(y-x, point-x), normal) >= 0
                   for x, y in ((a, b), (b, c), (c, a)))

    def point_segment(point, x, y):
        axis = y-x
        square = np.dot(axis, axis)
        t = np.clip(np.dot(point-x, axis)/square, 0, 1) if square > 0 else 0
        return np.linalg.norm(point-x-t*axis)

    distances = []
    for point in (start, end):
        signed = np.dot(point-a, normal)
        projected = point-normal*(signed/norm2)
        if inside(projected):
            distances.append(abs(signed)/np.sqrt(norm2))
        distances.extend(point_segment(point, x, y) for x, y in ((a, b), (b, c), (c, a)))
    axis = end-start
    denominator = np.dot(axis, normal)
    if denominator != 0:
        t = np.dot(a-start, normal)/denominator
        if 0 <= t <= 1 and inside(start+t*axis):
            return 0.
    for x, y in ((a, b), (b, c), (c, a)):
        distances.extend((point_segment(x, start, end), point_segment(y, start, end)))
        edge = y-x
        aa, bb, ab = np.dot(axis, axis), np.dot(edge, edge), np.dot(axis, edge)
        determinant = aa*bb-ab*ab
        if determinant > 0:
            offset = start-x
            ad, bd = np.dot(axis, offset), np.dot(edge, offset)
            t, u = (ab*bd-bb*ad)/determinant, (aa*bd-ab*ad)/determinant
            if 0 <= t <= 1 and 0 <= u <= 1:
                distances.append(np.linalg.norm(offset+t*axis-u*edge))
    return float(min(distances))


def triangle_capsule_axis_distances(triangles, start, end):
    """Batched counterpart of the independent scalar distance kernel."""
    triangles = np.asarray(triangles, float)
    if triangles.shape[-2:] != (3, 3):
        raise ValueError("invalid collision triangles")
    a, b, c = np.moveaxis(triangles, -2, 0)
    start, end = (np.broadcast_to(np.asarray(v, float), a.shape) for v in (start, end))
    if not all(np.isfinite(v).all() for v in (triangles, start, end)):
        raise ValueError("invalid collision coordinates")
    def dot(x, y):
        return np.einsum("...i,...i->...", x, y)

    normal = np.cross(b-a, c-a)
    norm2 = dot(normal, normal)
    if np.any(norm2 == 0):
        raise ValueError("degenerate collision triangle")
    edges = ((a, b), (b, c), (c, a))

    def inside(point):
        return np.logical_and.reduce([
            dot(np.cross(y-x, point-x), normal) >= 0 for x, y in edges])

    def point_segment(point, x, y):
        axis = y-x
        square = dot(axis, axis)
        amount = np.divide(dot(point-x, axis), square,
                           out=np.zeros_like(square), where=square > 0)
        return np.linalg.norm(point-x-np.clip(amount, 0, 1)[..., None]*axis, axis=-1)

    distances = [point_segment(vertex, start, end) for vertex in (a, b, c)]
    norm = np.sqrt(norm2)
    for point in (start, end):
        signed = dot(point-a, normal)
        projected = point-normal*(signed/norm2)[..., None]
        distances.append(np.where(inside(projected), abs(signed)/norm, np.inf))
        distances.extend(point_segment(point, x, y) for x, y in edges)
    axis = end-start
    denominator = dot(axis, normal)
    amount = np.divide(dot(a-start, normal), denominator,
                       out=np.zeros_like(denominator), where=denominator != 0)
    pierced = ((denominator != 0) & (amount >= 0) & (amount <= 1)
               & inside(start+amount[..., None]*axis))
    distances.append(np.where(pierced, 0., np.inf))
    aa = dot(axis, axis)
    for x, y in edges:
        edge, offset = y-x, start-x
        bb, ab = dot(edge, edge), dot(axis, edge)
        determinant = aa*bb-ab*ab
        ad, bd = dot(axis, offset), dot(edge, offset)
        t = np.divide(ab*bd-bb*ad, determinant,
                      out=np.zeros_like(determinant), where=determinant > 0)
        u = np.divide(aa*bd-ab*ad, determinant,
                      out=np.zeros_like(determinant), where=determinant > 0)
        valid = (determinant > 0) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        distances.append(np.where(valid, np.linalg.norm(
            offset+t[..., None]*axis-u[..., None]*edge, axis=-1), np.inf))
    return np.minimum.reduce(distances)


def conditional_two_contact_poses(local_contacts, world_contacts, reference_quaternions):
    """Eliminate translation and swing, retaining the supplied axial-roll gauge.

    Two points determine an axis, not twist. The shortest swing from each
    reference orientation is therefore a conditional estimate, not measured
    object orientation. Unequal distances retain their unavoidable residual;
    no scaling, anatomical change, or synthetic calibration occurs.
    """
    from scipy.spatial.transform import Rotation

    local = np.asarray(local_contacts, float)
    world = np.asarray(world_contacts, float)
    quaternions = np.asarray(reference_quaternions, float)
    if (local.shape != (2, 3) or world.ndim != 3 or world.shape[1:] != (2, 3)
            or not len(world) or quaternions.shape != (len(world), 4)
            or not all(np.isfinite(x).all() for x in (local, world, quaternions))
            or not np.allclose(np.linalg.norm(quaternions, axis=1), 1.,
                               atol=1e-6, rtol=0.)):
        raise ValueError("finite two-contact geometry and unit reference quaternions required")
    local_axis = local[1] - local[0]
    local_length = np.linalg.norm(local_axis)
    world_axis = world[:, 1] - world[:, 0]
    lengths = np.linalg.norm(world_axis, axis=1)
    if local_length <= 1e-10 or np.any(lengths <= 1e-10):
        raise ValueError("degenerate contact axis")
    reference = Rotation.from_quat(quaternions)
    before = reference.apply(np.broadcast_to(local_axis/local_length,
                                             (len(world), 3)).copy())
    after = world_axis / lengths[:, None]
    cross = np.cross(before, after)
    cosine = np.clip(np.sum(before*after, axis=1), -1., 1.)
    # At antipodal alignment shortest swing has no unique roll gauge. Do not
    # silently choose a world axis and introduce a rendered orientation flip.
    if np.any(cosine <= -1. + 1e-12):
        raise ValueError("antipodal contact axis requires an explicit twist gauge")
    swing = Rotation.from_quat(np.c_[cross, 1. + cosine])
    rotation = swing * reference
    translation = world.mean(axis=1) - rotation.apply(
        np.broadcast_to(local.mean(axis=0), (len(world), 3)).copy())
    fitted = np.stack([rotation.apply(np.broadcast_to(p, translation.shape).copy())
                       + translation for p in local], axis=1)
    return {
        "translations": translation,
        "quaternionsXYZW": rotation.as_quat(),
        "contactResiduals": fitted-world,
        "spacingResiduals": lengths-local_length,
        "twistObserved": False,
        "admitted": False,
    }


def constant_target_obstruction(samples, tolerance):
    """Eliminate one constant target from sampled absolute-error constraints.

    Diagnostic only: a nonempty interval does not establish motion feasibility.
    No input authority or tolerance is changed. The minimax residual is a lower
    bound even if a caller additionally restricts the target's allowed range.
    Empty/nonfinite observations fail closed rather than imply feasibility.
    """
    values = np.asarray(samples, dtype=float)
    if (values.ndim != 1 or not values.size or not np.isfinite(values).all()
            or isinstance(tolerance, (bool, np.bool_))
            or not np.isscalar(tolerance) or not np.isfinite(tolerance)
            or tolerance < 0):
        raise ValueError("finite nonempty scalar samples and nonnegative tolerance required")
    low_index, high_index = int(np.argmin(values)), int(np.argmax(values))
    low, high = float(values[low_index]), float(values[high_index])
    lower, upper = high - float(tolerance), low + float(tolerance)
    return {
        "sampleCount": int(values.size),
        "minimumSampleIndex": low_index, "maximumSampleIndex": high_index,
        "minimum": low, "maximum": high,
        "targetLower": lower, "targetUpper": upper,
        "intervalEmpty": bool(lower > upper),
        "minimumWorstAbsoluteError": (high - low) / 2,
        "unavoidableWorstDeficit": max(0., (high - low) / 2 - float(tolerance)),
        "admitted": False,
    }


def normalized_equipment_relationships(contract):
    """Resolve only explicit equipment facts and structural field dependencies."""
    context = contract.get('motionContext')
    primary = context.get('primaryEquipment') if isinstance(context, dict) else None
    kind = str(primary.get('type') or '').upper() if isinstance(primary, dict) else ''
    required = contract.get('requiredEquipment')
    required = [required] if isinstance(required, str) else required
    required = required if isinstance(required, (list, tuple, set)) else []
    required_kinds = {
        str(value).strip().upper()
        for value in required or []
        if isinstance(value, str) and str(value).strip()
    }
    relationship = contract.get('handRelationship')
    support_mode = contract.get('implementSupportMode')
    updates = {}
    # Equipment count and explicitly named acting-arm count outrank model guesses.
    if kind in {'DUMBBELLS', 'KETTLEBELLS'} or required_kinds.intersection(
        {'DUMBBELLS', 'KETTLEBELLS'}
    ):
        relationship = 'independent'
        updates['handRelationship'] = relationship
        updates['implementSupportMode'] = 'none'
    elif kind in {'DUMBBELL', 'KETTLEBELL'}:
        authority = contract_field_authority(str(contract.get('exerciseName') or ''), {},
                                             motion_context=contract.get("motionContext"))
        if authority.get('actingArmCount', {}).get('value') == 2:
            relationship = 'rigid_pair'
            updates.update(handRelationship=relationship, implementSupportMode='hands_only')
        elif authority.get('actingArmCount', {}).get('value') == 1:
            relationship = 'single'
            updates['handRelationship'] = relationship
            updates['implementSupportMode'] = 'none'
    if support_mode == 'hands_only' and relationship in {'independent', 'single', 'none'}:
        updates['implementSupportMode'] = 'none'
    return updates


def declared_hand_relationship(contract):
    contract = contract if isinstance(contract, dict) else {}
    relationship = normalized_equipment_relationships(contract).get('handRelationship', contract.get('handRelationship'))
    if isinstance(relationship, str) and relationship in HAND_RELATIONSHIPS and relationship != 'unknown':
        return relationship
    context = contract.get('motionContext') or {}
    primary = context.get('primaryEquipment') or {}
    kind = str(primary.get('type') or '').upper()
    if kind in {'DUMBBELLS', 'KETTLEBELLS'}:
        # Separate implements do not imply symmetric hand trajectories.
        return 'independent'
    return 'unknown'


def contract_requires_single_object_two_hand_grasp(contract):
    """Whether an explicit contract makes one held object part of acceptance.

    This is deliberately based on contract structure, not an exercise name and
    not merely ``rigid_pair``: a pair of hands can be constrained without a
    shared implement.  A singular primary implement plus a hands-only,
    rigid-pair contract is the explicit one-object/two-hand declaration.
    """
    contract = contract if isinstance(contract, dict) else {}
    context = contract.get("motionContext")
    primary = context.get("primaryEquipment") if isinstance(context, dict) else None
    kind = str(primary.get("type") or "").strip().upper() if isinstance(primary, dict) else ""
    return bool(
        kind in {"BARBELL", "DUMBBELL", "KETTLEBELL", "MEDICINE_BALL"}
        and declared_hand_relationship(contract) == "rigid_pair"
        and str(contract.get("implementSupportMode") or "").casefold() == "hands_only"
    )


def validate_contract_shared_object(payload, constraint, *, frame_count=None):
    """Validate a shared object when supplied; inferred equipment isn't a prop."""
    shared = constraint.get("sharedObject")
    if shared is None:
        return
    if not isinstance(shared, dict):
        raise ValueError("sharedObject must be an object")
    pair = constraint.get("endpointPair")
    if (constraint.get("handRelationship") != "rigid_pair"
            or constraint.get("available") is not True
            or not isinstance(pair, (list, tuple)) or len(pair) != 2
            or set(pair) != {"left_hand", "right_hand"}):
        raise ValueError("explicit two-hand implement contract requires named hand endpoints")
    if set(shared.get("localContacts", {})) != set(pair):
        raise ValueError("shared object requires both named material grip contacts")
    shared_object_solid_primitives(shared)
    grasp = shared.get("inferredGrasp")
    if not isinstance(grasp, dict) or set(grasp.get("contacts", {})) != set(pair):
        raise ValueError("shared object requires both named material grip contacts")
    binding = payload.get("sourceObjectBinding")
    keys = ("sourceVideoSha256", "candidateSha256", "clockSha256")
    if (not isinstance(binding, dict)
            or any(not isinstance(binding.get(key), str) or len(binding[key]) != 64
                   or any(char not in "0123456789abcdef" for char in binding[key])
                   for key in keys)
            or grasp.get("sourceBinding") != binding):
        raise ValueError("shared object requires a valid source binding")
    if "hypothesisSchemaVersion" in shared:
        from .shared_object_hypothesis import validate_hypothesis_binding
        validate_hypothesis_binding(shared, binding)
    frames = payload.get("frames")
    expected_count = frame_count if frame_count is not None else (
        len(frames) if isinstance(frames, list) else None)
    if (not isinstance(frames, list) or not frames or expected_count != len(frames)
            or not isinstance(shared.get("poses"), list)
            or len(shared["poses"]) != expected_count):
        raise ValueError("shared object pose clock differs from candidate playback clock")
    fps = payload.get("fps")
    times = np.asarray([frame.get("timeSec") for frame in frames], dtype=float)
    if (isinstance(fps, bool) or not isinstance(fps, (float, int))
            or not np.isfinite(fps) or fps <= 0
            or not np.isfinite(times).all()
            or not np.allclose(times, np.arange(expected_count) / float(fps),
                               atol=1e-8, rtol=0.)):
        raise ValueError("candidate playback clock is invalid for shared object poses")


def _body_supported_rigid_bar_eligible(payload):
    """True when contract structure declares a body-supported single rigid bar
    with bilateral symmetric legs/torso and no explicit independent/single hand rule."""
    contract = payload.get('exerciseMotionContract')
    if not isinstance(contract, dict):
        return False
    if str(contract.get('implementSupportMode') or '').casefold() != 'body_supported':
        return False
    relationship = declared_hand_relationship(contract)
    if relationship in {'independent', 'single'}:
        return False
    context = contract.get('motionContext') if isinstance(contract.get('motionContext'), dict) else {}
    primary = context.get('primaryEquipment') if isinstance(context.get('primaryEquipment'), dict) else {}
    kind = str(primary.get('type') or '').strip().upper()
    if kind not in {'BARBELL', 'EZ_BAR', 'TRAP_BAR'}:
        return False
    execution = payload.get('canonicalExecution') or contract.get('bilateralExecution') or {}
    return (
        execution.get('legs') == 'mirrored'
        and execution.get('torso') in {'sagittal', 'support_aligned'}
        and execution.get('arms') != 'unconstrained'
    )


def infer_body_supported_rigid_bar_grip(payload, points, names):
    """Infer rigid two-hand bar spacing when source pose confirms a stable grip.

    This never overrides an explicit independent/single contract or mutates the
    sealed exercise contract; it requires both a structural body-supported
    single-bar contract and consistent inter-hand spacing in the source pose.
    """
    if not _body_supported_rigid_bar_eligible(payload):
        return None
    pair = (['left_hand', 'right_hand']
            if all(n in names for n in ('left_hand', 'right_hand'))
            else ['left_wrist', 'right_wrist'])
    if not all(n in names for n in pair):
        return None
    arr = np.asarray(points, dtype=float)
    if arr.ndim != 3 or len(arr) < 3:
        return None
    spacing = np.linalg.norm(arr[:, names.index(pair[0])] - arr[:, names.index(pair[1])], axis=-1)
    measured = spacing[np.isfinite(spacing) & (spacing > .001)]
    if len(measured) < 3:
        return None
    median = float(np.median(measured))
    if median < .20:
        return None
    p95_dev = float(np.percentile(np.abs(measured - median), 95))
    if p95_dev > max(.08, .15 * median):
        return None
    return {
        'handRelationship': 'rigid_pair',
        'available': True,
        'endpointPair': pair,
        'distanceMeters': median,
        'distanceSource': 'body_supported_rigid_bar_evidence',
        'sourceSpacingP95DeviationMeters': p95_dev,
        'toleranceMeters': max(.005, .02 * median),
    }


def calibrated_grip_constraint(payload, points, names):
    supplied = payload.get('equipmentConstraints') or {}
    if 'sharedObject' in supplied:
        if supplied.get('handRelationship') != 'rigid_pair' or supplied.get('available') is not True:
            raise ValueError('shared object requires a supplied rigid-pair calibration; do not infer it from hand spacing')
    if supplied.get('handRelationship') != 'rigid_pair':
        if supplied.get('handRelationship') in (None, 'none', 'unknown'):
            inferred = infer_body_supported_rigid_bar_grip(payload, points, names)
            if inferred is not None:
                return inferred
        return {'handRelationship': supplied.get('handRelationship', 'none')}
    if supplied.get('available') is True:
        # A calibration is already bound to particular endpoints and evidence.
        # Re-estimating it changes the physical constraint at a consumer boundary.
        pair = supplied.get('endpointPair')
        distance = supplied.get('distanceMeters')
        tolerance = supplied.get('toleranceMeters')
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                or not all(isinstance(name, str) and name in names for name in pair)
                or pair[0] == pair[1]
                or isinstance(distance, bool) or not isinstance(distance, (int, float))
                or not np.isfinite(distance) or distance <= .001
                or isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
                or not np.isfinite(tolerance) or tolerance < 0.):
            raise ValueError("available rigid-pair calibration requires valid endpoints, distance and tolerance")
        return copy.deepcopy(supplied)
    pair = ['left_hand', 'right_hand'] if all(n in names for n in ('left_hand', 'right_hand')) else ['left_wrist', 'right_wrist']
    if not all(n in names for n in pair):
        return {'handRelationship': 'rigid_pair', 'available': False}
    spacing = np.linalg.norm(points[:, names.index(pair[0])]-points[:, names.index(pair[1])], axis=-1)
    measured = spacing[np.isfinite(spacing) & (spacing > .001)]
    distance = supplied.get('distanceMeters')
    explicit = isinstance(distance, (int, float)) and np.isfinite(distance) and distance > .001
    if not explicit:
        distance = float(np.median(measured)) if len(measured) else None
    return {'handRelationship': 'rigid_pair', 'available': distance is not None,
            'endpointPair': pair, 'distanceMeters': distance,
            'distanceSource': 'explicit' if explicit else 'robust_reconstruction_estimate',
            'toleranceMeters': max(.005, .02*distance) if distance is not None else .005}


def grip_residual(points, names, constraint):
    if constraint.get('handRelationship') != 'rigid_pair' or not constraint.get('available'):
        return np.empty((len(points), 0))
    left, right = [names.index(n) for n in constraint['endpointPair']]
    spacing = np.linalg.norm(points[:, left]-points[:, right], axis=-1)
    return (spacing-float(constraint['distanceMeters']))[:, None]


def displayed_equipment_joints(points, names, shoulder_width, *, point_rates=None,
                               shoulder_width_rate=0.):
    """Production mesh's decorative arm translation, without mutating the rig.

    shoulder_width is the clip-bound first valid pose width, not a per-sample
    scale. Degenerate shoulders cannot establish a geometry frame.
    """
    points = np.asarray(points, dtype=float)
    span = points[:, names.index('left_shoulder')] - points[:, names.index('right_shoulder')]
    length = np.linalg.norm(span, axis=1)
    if (not np.isfinite(points).all() or not np.isfinite(shoulder_width)
            or shoulder_width <= 0 or np.any(length <= 1e-12)):
        raise ValueError('unresolved display shoulder frame')
    offset = span / length[:, None] * shoulder_width * .075
    displayed = points.copy()
    if point_rates is not None:
        rates = np.asarray(point_rates, dtype=float).copy()
        span_rate = rates[:, names.index('left_shoulder')] - rates[:, names.index('right_shoulder')]
        offset_rate = .075 * (_unit_vector_rate(span, span_rate) * shoulder_width
                              + span / length[:, None] * shoulder_width_rate)
    for side, sign in (('left', 1), ('right', -1)):
        for joint in ('shoulder', 'elbow', 'wrist', 'hand'):
            name = f'{side}_{joint}'
            if name in names:
                displayed[:, names.index(name)] += sign * offset
                if point_rates is not None:
                    rates[:, names.index(name)] += sign * offset_rate
    return displayed if point_rates is None else (displayed, rates)


def shared_object_solid_primitives(shared_object):
    """Explicit inferred capsule union; never manufacture dimensions at read time."""
    geometry = shared_object['solidGeometry']
    if (not isinstance(geometry, dict)
            or geometry.get('version') != 1 or geometry.get('provenance') != 'inferred'
            or not isinstance(geometry.get('inferenceBasis'), str)
            or not geometry['inferenceBasis'].strip()):
        raise ValueError('invalid inferred solid provenance')
    primitives = geometry.get('capsules')
    if not isinstance(primitives, list) or not primitives:
        raise ValueError('inferred solid requires capsule primitives')
    for primitive in primitives:
        endpoints = np.asarray([primitive['start'], primitive['end']], dtype=float)
        radius = primitive['radiusMeters']
        if (endpoints.shape != (2, 3) or not np.isfinite(endpoints).all()
                or isinstance(radius, bool) or not isinstance(radius, (float, int))
                or not np.isfinite(radius) or radius <= 0):
            raise ValueError('invalid inferred solid capsule')
    return primitives


def scale_shared_object_geometry(shared_object, scale):
    """Scale inferred contacts and their solid together about the contact centroid.

    This is a geometry parameterization, not source calibration. Pose, source
    evidence and physical acceptance tolerances must not scale with the object.
    No solid is invented for legacy endpoint-only hypotheses.
    """
    from copy import deepcopy

    if (isinstance(scale, bool) or not np.isscalar(scale)
            or not np.isfinite(scale) or scale <= 0):
        raise ValueError('object scale must be finite and positive')
    if shared_object.get('geometryProvenance') != 'inferred':
        raise ValueError('only inferred object geometry may be scaled')
    contacts = shared_object['localContacts']
    local = np.asarray(list(contacts.values()), dtype=float)
    if local.ndim != 2 or local.shape[1] != 3 or len(local) < 2 or not np.isfinite(local).all():
        raise ValueError('invalid inferred object contacts')
    primitives = (shared_object_solid_primitives(shared_object)
                  if 'solidGeometry' in shared_object else None)
    result = deepcopy(shared_object)
    center = local.mean(axis=0)

    def transform(point):
        return (center + scale * (np.asarray(point, dtype=float) - center)).tolist()

    result['localContacts'] = {name: transform(point) for name, point in contacts.items()}
    if primitives is not None:
        for source, target in zip(primitives, result['solidGeometry']['capsules']):
            target['start'] = transform(source['start'])
            target['end'] = transform(source['end'])
            target['radiusMeters'] = float(scale * source['radiusMeters'])
    return result


def sample_shared_object_points(shared_object, cursors, local_points, *, wrap=False,
                                with_velocity=False):
    """Sample declared object-local contacts, never derive an object from hands.

    Poses are rig-world translations and xyzw quaternions on the rig's frame
    clock. Geometry is a declared inference, not a metric source observation.
    The caller must retain source observations separately, including unknowns.
    """
    from scipy.spatial.transform import Rotation

    if shared_object.get('geometryProvenance') != 'inferred':
        raise ValueError('shared object geometry must be explicitly inferred')
    if not isinstance(shared_object.get('inferenceBasis'), str) or not shared_object['inferenceBasis'].strip():
        raise ValueError('shared object requires an inference basis')
    poses = shared_object['poses']
    translations = np.asarray([pose['translation'] for pose in poses], dtype=float)
    quaternions = np.asarray([pose['quaternionXYZW'] for pose in poses], dtype=float)
    contacts = local_points
    if not isinstance(contacts, dict):
        raise ValueError('shared object local contacts must be a mapping')
    local = np.asarray(list(contacts.values()), dtype=float)
    count = len(poses)
    if (count < 2 or translations.shape != (count, 3)
            or quaternions.shape != (count, 4)
            or not isinstance(contacts, dict) or len(contacts) < 2
            or local.shape != (len(contacts), 3)
            or not all(isinstance(name, str) and name for name in contacts)
            or not all(np.isfinite(value).all() for value in (translations, quaternions, local))
            or not np.allclose(np.linalg.norm(quaternions, axis=1), 1., atol=1e-6, rtol=0.)):
        raise ValueError('invalid shared object poses or local contacts')
    cursors = np.asarray(cursors, dtype=float)
    if cursors.ndim != 1 or not np.isfinite(cursors).all():
        raise ValueError('invalid shared object sample clock')
    if 'materialPhaseTrack' in shared_object:
        from .material_phase_playback import sample_phase_track
        sampled = sample_phase_track(shared_object['materialPhaseTrack'], cursors,
                                     wrap=wrap, count=count, width=7,
                                     with_velocity=with_velocity)
        if with_velocity:
            sampled, velocity = sampled
        rotation = Rotation.from_quat(sampled[:, 3:])
        return _moving_object_points(contacts, local, rotation, sampled[:, :3],
                                     velocity if with_velocity else None)
    if wrap:
        cursors = cursors % count
        translations = np.concatenate((translations, translations[:1]))
        quaternions = np.concatenate((quaternions, quaternions[:1]))
    elif np.any((cursors < 0.) | (cursors > count - 1)):
        raise ValueError('shared object sample outside pose clock')
    first = np.floor(cursors).astype(int)
    if with_velocity and not wrap:
        # At the final key use the left derivative of the last real interval.
        first = np.minimum(first, max(0, count - 2))
    last = np.minimum(first + 1, len(translations) - 1)
    fraction = (cursors - first)[:, None]
    position = translations[first] * (1. - fraction) + translations[last] * fraction
    # Match Three.js pairwise quaternion slerp, including the sign choice at
    # an exact half-turn. Rotation/Slerp canonicalization can choose the other
    # equally short arc at the loop seam.
    qa = quaternions[first]
    qb = quaternions[last].copy()
    dot = np.sum(qa * qb, axis=1)
    qb[dot < 0] *= -1
    cosine = np.clip(np.abs(dot), 0., 1.)
    angle = np.arccos(cosine)
    sine = np.sin(angle)
    resolved = qa * (1. - fraction) + qb * fraction
    curved = sine > np.sqrt(np.finfo(float).eps)
    t = fraction[curved]
    resolved[curved] = (
        qa[curved] * np.sin((1. - t) * angle[curved, None])
        + qb[curved] * np.sin(t * angle[curved, None])) / sine[curved, None]
    rotation = Rotation.from_quat(resolved)
    velocity = None
    if with_velocity:
        from .material_phase_playback import _quat_spatial_velocity
        quaternion_rate = qb - qa
        angle_column = angle[curved, None]
        quaternion_rate[curved] = angle_column * (
            qb[curved] * np.cos(t * angle_column)
            - qa[curved] * np.cos((1. - t) * angle_column)) / sine[curved, None]
        omega = _quat_spatial_velocity(
            rotation.as_quat(), quaternion_rate / np.linalg.norm(resolved, axis=1, keepdims=True))
        velocity = np.column_stack((translations[last] - translations[first], omega))
    return _moving_object_points(contacts, local, rotation, position, velocity)


def _moving_object_points(names, local, rotation, position, velocity):
    offsets = {name: rotation.apply(np.broadcast_to(point, position.shape).copy())
               for name, point in zip(names, local)}
    points = {name: offset + position for name, offset in offsets.items()}
    if velocity is None:
        return points
    return points, {name: velocity[:, :3] + np.cross(velocity[:, 3:], offset)
                    for name, offset in offsets.items()}


def sample_shared_object_contacts(shared_object, cursors, *, wrap=False, with_velocity=False):
    return sample_shared_object_points(
        shared_object, cursors, shared_object['localContacts'], wrap=wrap,
        with_velocity=with_velocity)


def validate_grip_keyframes(payload, points, names, constraint):
    """Validate fit knots against the same material contract as playback."""
    if 'sharedObject' not in constraint:
        return validate_grip(points, names, constraint, payload=payload, frame_count=len(points))
    if len(points) != len(payload['frames']) or not len(points):
        raise ValueError('grip keyframe clock differs from candidate')
    first = dict(zip(names, points[0].tolist()))
    candidate = {
        **payload,
        'equipmentConstraints': constraint,
        'frames': [{**payload['frames'][0], 'joints': first}, *payload['frames'][1:]],
    }
    return validate_grip(
        points, names, constraint,
        cursors=np.arange(len(points), dtype=float), frame_count=len(points),
        source_binding=payload.get('sourceObjectBinding'), payload=candidate,
        display_shoulder_width=float(np.linalg.norm(
            points[0, names.index('left_shoulder')] -
            points[0, names.index('right_shoulder')])),
    )


def validate_grip(points, names, constraint, *, cursors=None, wrap=False, frame_count=None,
                  source_binding=None, display_shoulder_width=None, payload=None,
                  dense_margins_out=None):
    contract_failure = None
    try:
        validate_contract_shared_object(
            payload or {}, constraint, frame_count=frame_count)
    except (ValueError, KeyError, TypeError, IndexError) as failure:
        contract_failure = str(failure)
    required = constraint.get('handRelationship') == 'rigid_pair'
    residual = grip_residual(points, names, constraint)
    error = float(np.max(abs(residual), initial=0.))
    passed = not required or (constraint.get('available', False) and error <= constraint['toleranceMeters'])
    result = {'required': required, 'passed': bool(passed), 'maximumSpacingErrorMeters': error,
              'constraint': constraint}
    if contract_failure is not None:
        result['passed'] = False
        result['attachment'] = {'passed': False, 'reason': contract_failure}
    if dense_margins_out is not None and required and constraint.get('available', False):
        dense_margins_out['gripSpacing'] = constraint['toleranceMeters'] - abs(residual[:, 0])
    if 'sharedObject' in constraint:
        # Spacing alone cannot prove attachment: a rigid pair can drift away
        # from its implement without changing the inter-hand distance.
        result['required'] = True
        try:
            if cursors is None:
                raise ValueError('shared object requires actual playback sample cursors')
            shared = constraint['sharedObject']
            uncertainty = None
            if 'hypothesisSchemaVersion' in shared:
                from .shared_object_hypothesis import (
                    hypothesis_uncertainty_report, validate_hypothesis_binding,
                )
                if shared['hypothesisSchemaVersion'] != 1:
                    raise ValueError('unsupported shared object hypothesis schema')
                validate_hypothesis_binding(shared, source_binding)
                uncertainty = hypothesis_uncertainty_report(shared)
            if not required or set(shared['localContacts']) != set(constraint['endpointPair']):
                raise ValueError('shared object contacts must match the declared rigid pair')
            if frame_count is not None and len(shared['poses']) != frame_count:
                raise ValueError('shared object pose clock differs from rig frame count')
            tolerance = shared['attachmentToleranceMeters']
            if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
                    or not np.isfinite(tolerance) or tolerance < 0.):
                raise ValueError('invalid declared attachment tolerance')
            targets = sample_shared_object_contacts(shared, cursors, wrap=wrap)
            if any(name not in names for name in targets):
                raise ValueError('shared object contact endpoint missing from rig')
            if len(cursors) != len(points):
                raise ValueError('shared object sample clock differs from rig samples')
            anchors = {name: points[:, names.index(name)] for name in targets}
            if "inferredGrasp" in shared:
                if payload is None:
                    raise ValueError("surface grasp requires complete source-bound payload")
                anchors = equipment_attachment_points(payload, points, names)
                left, right = constraint["endpointPair"]
                residual = np.linalg.norm(
                    anchors[left] - anchors[right], axis=1) - constraint["distanceMeters"]
                error = float(np.max(abs(residual)))
                passed = error <= constraint["toleranceMeters"]
                result["maximumSpacingErrorMeters"] = error
                if dense_margins_out is not None:
                    dense_margins_out['gripSpacing'] = constraint['toleranceMeters'] - abs(residual)
            attachment_errors = {
                name: np.linalg.norm(anchors[name] - target, axis=1)
                for name, target in targets.items()}
            attachment_error = max(float(errors.max()) for errors in attachment_errors.values())
            if dense_margins_out is not None:
                for name, errors in attachment_errors.items():
                    dense_margins_out[f'gripAttachment:{name}'] = tolerance - errors
            result['attachment'] = {
                'passed': attachment_error <= tolerance,
                'maximumErrorMeters': attachment_error,
                'geometryProvenance': shared['geometryProvenance'],
                'sourceAdmissionEstablished': False,
            }
            if uncertainty is not None:
                result['attachment']['sourceEvidence'] = uncertainty
            if 'solidGeometry' in shared:
                primitives = shared_object_solid_primitives(shared)
                if display_shoulder_width is None:
                    raise ValueError('solid contact requires production display geometry frame')
                displayed = displayed_equipment_joints(points, names, display_shoulder_width)
                display_error = max(
                    float(np.max(np.linalg.norm(displayed[:, names.index(name)] - target, axis=1)))
                    for name, target in targets.items())
                # Rig wrist proxies are not palm/finger surface contacts. Even
                # zero center error cannot prove a grasp or nonpenetration.
                result['solidContact'] = {
                    'passed': False,
                    'status': 'unresolved',
                    'reason': 'wrist proxies do not establish hand surface contact or nonpenetration',
                    'geometryProvenance': 'inferred',
                    'capsuleCount': len(primitives),
                    'maximumDisplayedAnchorErrorMeters': display_error,
                    'measuredFingerContacts': False,
                }
                if "inferredGrasp" in shared:
                    result["solidContact"].update(sampled_grasp_collision(
                        payload, points, names, cursors, wrap=wrap,
                        dense_margins_out=dense_margins_out))
                    result["solidContact"]["surfaceAttachmentSampled"] = True
        except (ValueError, KeyError, TypeError, IndexError) as failure:
            result['attachment'] = {'passed': False, 'reason': str(failure)}
        result['passed'] = bool(passed and result['attachment']['passed']
                                and result.get('solidContact', {'passed': True})['passed'])
    if 'scene' in constraint:
        from .equipment_scene import SceneRows
        try:
            grid = SceneRows(constraint['scene'], names,
                             np.arange(len(points)) if cursors is None else cursors,
                             frame_count or len(points), wrap)
            result['scene'] = grid.validate(
                points, dense_margins_out, (payload or {}).get('renderFloorY'),
                display_shoulder_width=display_shoulder_width,
                native_geometry=(payload or {}).get('nativeFootGeometry'))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            result['scene'] = {'passed': False, 'reason': str(error)}
        result['required'] = True
        result['passed'] = result['passed'] and result['scene']['passed']
    return result
