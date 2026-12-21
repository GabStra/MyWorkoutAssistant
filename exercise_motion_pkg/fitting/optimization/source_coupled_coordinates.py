"""Reduced source-owner corrections compiled through production world coordinates.

This chart does not infer a grip, support, or admission. Source outgoing rotations
are shared by all incoming children, including both chest/collar branches.
"""
import numpy as np
from scipy.spatial.transform import Rotation

from exercise_motion_pkg.coupled_trajectory_initialization import FullBodyWorldCoordinates


def periodic_source_basis(count, *, local_modes=()):
    """Stored-key controls for one cycle, plus optional compact circular modes.

    Each local mode is a (center key, half width in keys) pair. Production
    playback, not this chart, interpolates the corrected stored keys.
    """
    if type(count) is not int or count < 3:
        raise ValueError("periodic source basis requires at least three stored keys")
    keys = np.arange(count, dtype=float)
    phase = keys * (2 * np.pi / count)
    columns = [np.ones(count), np.sin(phase), np.cos(phase)]
    for center, width in local_modes:
        if not (np.isfinite(center) and 0 <= center < count
                and np.isfinite(width) and 0 < width <= count / 2):
            raise ValueError("invalid periodic local mode")
        distance = np.abs((keys - center + count / 2) % count - count / 2)
        column = .5 * (1 + np.cos(np.pi * np.minimum(distance / width, 1.)))
        proposed = np.column_stack((*columns, column))
        if np.linalg.matrix_rank(proposed) > len(columns):
            columns.append(column)
    return np.column_stack(columns)


class SourceCoupledCoordinates:
    """Source-local SO(3) increments with an explicit temporal correction basis.

    ``source_owners`` names outgoing source joints (not incoming playback slots).
    Root orientation and translation are optional separate controls. Untouched
    local leg articulation is retained, but root changes still move feet: callers
    must enforce actual sampled contacts. Basis rows retain every source exposure;
    this is a parameter reduction, never resampling or time warping.
    """

    def __init__(self, problem, value, *, source_owners, basis, root_motion=False):
        self.chart = FullBodyWorldCoordinates(problem, value)
        self.problem = problem
        self.basis = np.asarray(basis, dtype=float).copy()
        if (self.basis.ndim != 2 or self.basis.shape[0] != problem.count
                or not 0 < self.basis.shape[1] <= problem.count
                or not np.isfinite(self.basis).all()
                or np.linalg.matrix_rank(self.basis) != self.basis.shape[1]):
            raise ValueError("basis must be finite, full column rank, one row per source key")
        if type(root_motion) is not bool:
            raise ValueError("root_motion must be a bool")
        self.root_motion = root_motion
        names, parents = problem.rig.names, problem.rig.parents
        owners = list(source_owners)
        if len(set(owners)) != len(owners) or not owners:
            raise ValueError("source owners must be nonempty and unique")
        self.groups = []
        for name in owners:
            if name not in names or names.index(name) == problem.rig.root:
                raise ValueError("source owner must be a known non-root joint")
            group = [j for j, parent in enumerate(parents) if parent == names.index(name)]
            if not group or any(j not in self.chart.columns for j in group):
                raise ValueError("source owner requires all incoming children to be active")
            # A source bridge has identical local rotations on sibling edges.
            # Reject arbitrary inferred rigs rather than silently coupling them.
            reference = self.chart.q[:, problem.rig.slots[group[0]]:
                                     problem.rig.slots[group[0]]+3]
            reference = Rotation.from_rotvec(reference).as_matrix()
            for joint in group[1:]:
                slot = problem.rig.slots[joint]
                actual = Rotation.from_rotvec(self.chart.q[:, slot:slot+3]).as_matrix()
                if not np.allclose(reference, actual, atol=1e-10, rtol=0.):
                    raise ValueError("incoming siblings are not source-consistent")
            self.groups.append(tuple(group))
        self.channels = 3*len(self.groups) + (6 if root_motion else 0)
        self.initial = np.zeros((self.basis.shape[1], self.channels))

    def expand(self, coefficients):
        """Return existing owner variables; leave contact/object tail untouched."""
        coefficients = np.asarray(coefficients, dtype=float)
        if coefficients.shape != self.initial.shape or not np.isfinite(coefficients).all():
            raise ValueError("expected finite reduced source coefficients")
        if not np.any(coefficients):
            return self.chart.value.copy()
        p = self.problem
        corrections = self.basis @ coefficients
        local = {}
        for joint in p.rig.active:
            slot = p.rig.slots[joint]
            local[joint] = Rotation.from_rotvec(self.chart.q[:, slot:slot+3]).as_matrix()
        cursor = 0
        if self.root_motion:
            local[p.rig.root] = local[p.rig.root] @ Rotation.from_rotvec(
                corrections[:, 3:6]).as_matrix()
            cursor = 6
        for group in self.groups:
            delta = Rotation.from_rotvec(corrections[:, cursor:cursor+3]).as_matrix()
            for joint in group:
                local[joint] = local[joint] @ delta
            cursor += 3
        controls = np.r_[self.chart.initial.ravel(), self.chart.tail]
        samples = controls[:p.pose_size].reshape(p.count, p.width)
        if self.root_motion:
            samples[:, :3] += corrections[:, :3]
        world = {}
        for joint in p.rig.order:
            parent = p.rig.parents[joint]
            parent_world = np.eye(3) if parent < 0 else world[parent]
            world[joint] = parent_world @ local[joint] if joint in local else parent_world
            if joint in self.chart.columns:
                delta = world[joint] @ np.swapaxes(self.chart.world[joint], -1, -2)
                samples[:, self.chart.columns[joint]] = Rotation.from_matrix(delta).as_rotvec()
        return self.chart.expand(controls)
