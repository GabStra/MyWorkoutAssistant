"""Contact list for the fit stage: floor and pad supports as ``contracts.Contact`` rows.

Floor rows come from the contact decision (source-observed when available). Pad rows cover each
support joint over the frames where the measured gap is within the physical limit; ``max_gap_m``
is the measured worst positive gap in the run, so a lifted pad is visible to the solver.
"""
from __future__ import annotations

import numpy as np

from exercise_motion_v2.contracts import Contact

from .ground import FootClearance, floor_contacts, runs
from .support import PENETRATION_LIMIT_M, Pad, PadGaps


def pad_contacts(pads: list[Pad], gaps: tuple[PadGaps, ...]) -> tuple[Contact, ...]:
    rows = []
    for pad, gap in zip(pads, gaps, strict=True):
        supported = np.abs(gap.gap_m) <= PENETRATION_LIMIT_M
        for start, end in runs(supported):
            worst = float(max(gap.gap_m[start:end + 1].max(), 0.0))
            rows.extend(Contact(joint, pad.surface, start, end, worst) for joint in pad.support_joints)
    return tuple(rows)


def contact_list(feet: list[FootClearance], pads: list[Pad], gaps: tuple[PadGaps, ...]) -> tuple[Contact, ...]:
    """All supports, ordered floor first, then pads."""
    return floor_contacts(feet) + pad_contacts(pads, gaps)
