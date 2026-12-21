"""Gates over producer evidence: digest binding, measured gates, and the terminal-gate record.

Measuring code for the measured gates lives in other stages; a gate here never trusts a verdict it cannot
bind: evidence must carry ``bound_to`` equal to the candidate digest, and policy is re-applied to the values.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..contracts import Artifact, Check, Measure
from . import policy

OWNER = "validate.evidence"


def binding_check(bound_to: str | None, candidate_digest: str) -> Check:
    return Check("bound:evidence", bound_to == candidate_digest, 0.0, 0.0, OWNER)


def measure_checks(measures: Sequence[Measure], *, cyclic: bool) -> list[Check]:
    """One check per producer-measured gate: value <= limit. A required gate with no measure fails.

    ``loopSeam`` is required only for cyclic candidates. A measure whose owner starts with
    ``not_applicable:`` is the producer declaring the gate inapplicable; it passes and the owner string
    keeps the declaration visible in the verdict.
    """
    by_name = {m.name: m for m in measures}
    checks = []
    for name in policy.MEASURED_GATES:
        m = by_name.get(name)
        if m is None and name == "loopSeam" and not cyclic:
            continue
        if m is None:
            checks.append(Check(f"missing:{name}", False, 0.0, 1.0, OWNER))
        elif m.owner.startswith(policy.NOT_APPLICABLE):
            checks.append(Check(f"measure:{name}", True, 0.0, 0.0, m.owner))
        else:
            checks.append(Check(f"measure:{name}", bool(m.value <= m.limit), float(m.value), float(m.limit), m.owner))
    return checks


def recorded_physical_checks(checks: Mapping[str, Any]) -> list[Check]:
    """Parity path: the legacy fit report's 26 recorded booleans, all required true."""
    return [Check(f"recorded:{n}", checks.get(n) is True, 0.0, 0.0, "fit-report") for n in policy.PHYSICAL_CHECK_NAMES]


def _all_passed(checks: Sequence[Check], prefixes: tuple[str, ...]) -> bool:
    return all(c.passed for c in checks if c.name.startswith(prefixes))


def terminal_gate_from_checks(art: Artifact, checks: Sequence[Check], seam: Mapping[str, Any] | None) -> dict[str, Any]:
    """The terminal-gate record (legacy section names) derived from a native verdict's checks.

    The decision is the checks; this only re-shapes them for consumers that expect the legacy sections.
    ``seam`` is render.sampler.seam_metrics; its tolerated step is listed under ``knownGaps``, never dropped.
    """
    from .terminal import seam_known_gaps
    failed = [c.name for c in checks if not c.passed]
    support = _all_passed(checks, ("measure:bodySupport", "measure:supportAlignment", "missing:bodySupport",
                                   "missing:supportAlignment"))
    stationarity = _all_passed(checks, ("measure:sourceSupportAuthority", "measure:sourceSupportTrajectory",
                                        "missing:sourceSupportAuthority", "missing:sourceSupportTrajectory"))
    cyclic_ok = _all_passed(checks, ("terminal:loop_endpoint", "missing:seam", "measure:loopSeam", "missing:loopSeam"))
    return {
        "passed": not failed, "rejectionReasons": failed,
        "artifactClassGate": {"passed": _all_passed(checks, ("terminal:well_formed", "bound:evidence"))},
        "kinematics": {"passed": _all_passed(checks, ("terminal:angle_step", "terminal:bone_stretch", "terminal:distal_step")),
                       "severeArtifact": not _all_passed(checks, ("terminal:angle_step", "terminal:bone_stretch",
                                                                  "terminal:distal_step", "anatomy", "jerk"))},
        "supportGeometry": {"passed": support},
        "sourceSupportStationarity": {"required": True, "passed": stationarity},
        "loopBridge": {"playbackSeam": {"seamContinuous": cyclic_ok if art.cyclic else True}},
        "knownGaps": list(seam_known_gaps(art, seam)),
    }


def legacy_terminal_checks(gate: Mapping[str, Any] | None, *, cyclic: bool) -> list[Check]:
    """Optional parity path: judge a recorded legacy terminal gate by the same sections. Never part of the native decision."""
    if gate is None:
        return []

    def ok(key: str) -> bool:
        return (gate.get(key) or {}).get("passed") is True

    seam = ((gate.get("loopBridge") or {}).get("playbackSeam") or {}).get("seamContinuous") is True
    stationarity = gate.get("sourceSupportStationarity") or {}
    checks = [
        Check("parity:terminal:passed", gate.get("passed") is True and not gate.get("rejectionReasons"), 0.0, 0.0, OWNER),
        Check("parity:terminal:artifact_class", ok("artifactClassGate"), 0.0, 0.0, OWNER),
        Check("parity:terminal:kinematics", ok("kinematics") and not (gate.get("kinematics") or {}).get("severeArtifact"), 0.0, 0.0, OWNER),
        Check("parity:terminal:support_geometry", ok("supportGeometry"), 0.0, 0.0, OWNER),
        Check("parity:terminal:source_support", stationarity.get("passed") is True or stationarity.get("required") is False, 0.0, 0.0, OWNER),
    ]
    return checks + ([Check("parity:terminal:loop_seam", seam, 0.0, 0.0, OWNER)] if cyclic else [])
