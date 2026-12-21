"""Independent validation. Imports only contracts and numpy; never fit/solver code.

``validate_artifact`` is the native decision: it recomputes what the candidate, its source reference and
its source targets determine, and re-applies policy to bound producer measurements for the rest.
"""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np

from ..contracts import Artifact, Check, DenseSamples, Evidence, Measure, SourceTargets, Verdict
from . import decision, evidence, kinematics, policy

__all__ = ["Artifact", "DenseSamples", "Evidence", "Measure", "SourceTargets", "validate_artifact", "validate_raw_motion"]


def validate_artifact(art: Artifact, ev: Evidence | None = None, *, targets: SourceTargets | None = None,
                      seam: Mapping[str, Any] | None = None) -> Verdict:
    """Native verdict. Without evidence every evidence-dependent gate reports its own ``missing:`` failure.

    ``ev.terminal_gate`` is an optional legacy parity record; when given it adds ``parity:*`` checks.
    """
    ev = ev or Evidence(bound_to=None)
    verdict = decision.terminal_decision(art, ev.measures, ev.dense, targets_in=targets, seam=seam, bound_to=ev.bound_to)
    parity = evidence.legacy_terminal_checks(ev.terminal_gate, cyclic=art.cyclic)
    return Verdict(verdict.checks + tuple(parity), verdict.known_gaps)


def validate_raw_motion(joints: np.ndarray, names: tuple[str, ...], fps: float) -> Verdict:
    """Raw reconstruction screen (no fixed rig, no reference): anatomy proportions only."""
    parents = policy.SMPL_PARENTS if tuple(names) == policy.SMPL_NAMES else None
    if parents is None:
        return Verdict((Check("anatomy_topology_known", False, 0.0, 1.0, kinematics.OWNER),))
    return Verdict((kinematics.anatomy_proportion_check(joints, names, parents),))
