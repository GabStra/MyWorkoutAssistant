"""The native terminal decision: one Verdict from the candidate, its evidence and its targets."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..contracts import Artifact, Check, DenseSamples, Measure, SourceTargets, Verdict
from . import dense, evidence, kinematics, policy, targets, temporal, terminal


def artifact_checks(art: Artifact) -> list[Check]:
    """Gates computable from the candidate and its source-articulation reference alone."""
    return [
        kinematics.anatomy_proportion_check(art.joints, art.names, art.parents),
        kinematics.fixed_rig_check(art.joints, art.parents),
        kinematics.jerk_check(art.joints, art.reference, art.fps),
        kinematics.shake_check(art.joints, art.reference, art.fps),
        kinematics.root_continuity_check(art.joints, art.names, art.root, art.fps),
        kinematics.source_articulation_check(art.joints, art.reference, art.names),
        kinematics.knee_envelope_check(art.joints, art.reference, art.names),
        temporal.relative_shake_check(art),
        temporal.body_rotation_check(art),
    ]


def known_gaps(art: Artifact, seam: Mapping[str, Any] | None) -> tuple[str, ...]:
    """Visible-by-design limitations. They never turn a check green."""
    if not art.cyclic:
        return ()
    wraps = tuple(f"loop_seam_step:{art.names[j]}:{wrap * 1000:.2f}mm_vs_largest_in_cycle_{largest * 1000:.2f}mm"
                  for j, wrap, largest in kinematics.loop_seam_gaps(art.joints))
    return wraps + terminal.seam_known_gaps(art, seam)


def terminal_decision(art: Artifact, measures: Sequence[Measure], dense_samples: Sequence[DenseSamples],
                      gaps: Sequence[str] = (), *, targets_in: SourceTargets | None = None,
                      seam: Mapping[str, Any] | None = None, bound_to: str | None = None) -> Verdict:
    """Accept only when every required gate has evidence and passes; each missing input names its own failure."""
    by_offset = {d.offset: d for d in dense_samples}
    checks = [evidence.binding_check(bound_to, art.digest)]
    checks += artifact_checks(art)
    checks += targets.target_checks(art, targets_in)
    checks += evidence.measure_checks(measures, cyclic=art.cyclic)
    for offset in policy.DENSE_SAMPLE_OFFSETS:
        checks += dense.dense_checks(by_offset.get(offset), art, offset)
    checks += terminal.terminal_kinematic_checks(art) + terminal.seam_checks(art, seam)
    return Verdict(tuple(checks), tuple(gaps) + known_gaps(art, seam))
