"""A weight vest as worn on the drawn torso."""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from .torso import _skeleton, _upper_rings, body_dimensions, stable_axes

VEST_HALF_M, VEST_OFF_M = .008, .006  # panel half thickness and its gap to the drawn torso surface


def vest_objects(points, names, shift):
    """A weight vest lying on the drawn torso: front and back panels in facets that follow the chest rings, a band
    round the waist and two straps over the shoulders. Every piece moves with the trunk segment it covers."""
    dims = body_dimensions(points, names)
    body = _skeleton(points, names, dims, stable_axes(points, names))
    rings = _upper_rings(body, dims)
    low = rings["waist"] * .7 + rings["chest"] * .3
    levels = [low, rings["back"], rings["upper_chest"]]
    core = np.mean([ring.mean(1) for ring in levels], 0)[:, None]
    box = lambda h: dict(shape="box", role="weight", start=(-h).tolist(), end=h.tolist(), radius=0.0)

    def piece(x, y, centre, half):
        x = x / np.linalg.norm(x, axis=1, keepdims=True)
        y = y - x * np.sum(x * y, axis=1, keepdims=True)
        y /= np.linalg.norm(y, axis=1, keepdims=True)
        turns = Rotation.from_matrix(np.stack((x, y, np.cross(x, y)), axis=-1)).as_quat()
        poses = [dict(translation=c.tolist(), quaternionXYZW=q.tolist()) for c, q in zip(centre + shift, turns)]
        return dict(kind="RACK", worn=True, contacts={}, poses=poses, parts=[box(half)])

    def panel(lower, upper, i, j):
        quad = np.stack([lower[:, i], lower[:, j], upper[:, j], upper[:, i]], 1)
        x = (quad[:, 1] - quad[:, 0]) + (quad[:, 2] - quad[:, 3])
        y = (quad[:, 3] - quad[:, 0]) + (quad[:, 2] - quad[:, 1])
        centre = quad.mean(1)
        normal = np.cross(x, y)
        normal /= np.linalg.norm(normal, axis=1, keepdims=True)
        normal *= np.sign(np.sum(normal * (centre - core[:, 0]), axis=1, keepdims=True))
        half = np.array([np.median(np.linalg.norm(x, axis=1)) / 4 + .004,
                         np.median(np.linalg.norm(y, axis=1)) / 4 + .004, VEST_HALF_M])
        return piece(x, y, centre + normal * (VEST_HALF_M + VEST_OFF_M), half)

    facets = ((0, 1), (1, 2), (2, 3), (4, 5), (5, 6), (6, 7))  # ring corners 0-3 lie on the chest, 4-7 on the back
    objects = [panel(lower, upper, *facet) for lower, upper in zip(levels, levels[1:]) for facet in facets]
    waist = low + (levels[1] - low) * .4
    objects += [panel(low, waist, *side) for side in ((3, 4), (7, 0))]
    top, traps = rings["upper_chest"], rings["traps"]
    for front, back in (((0, 1), (7, 6)), ((3, 2), (4, 5))):
        path = [(ring[:, a] + ring[:, b]) / 2 for ring, (a, b) in
                ((top, front), (traps, front), (traps, back), (top, back))]
        for start, stop in zip(path, path[1:]):
            along = stop - start
            across = body["sh_axes"][0]
            centre = (start + stop) / 2
            out = centre - core[:, 0]
            out /= np.linalg.norm(out, axis=1, keepdims=True)
            half = np.array([.022, np.median(np.linalg.norm(along, axis=1)) / 2 + .01, VEST_HALF_M])
            objects.append(piece(across, along, centre + out * VEST_OFF_M, half))
    return objects
