"""Plain-argument support input produced by physics; fit never computes support itself."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from exercise_motion_v2.contracts import Contact


@dataclass(frozen=True)
class Support:
    """``contacts`` None -> derive from ``PoseTrack.observed_contact``. ``surfaces`` maps surface name to
    height (m, +y up). ``clearance`` maps a contact joint name to its extra rest height above the surface
    (e.g. foot-joint to sole offset)."""
    contacts: tuple[Contact, ...] | None = None
    surfaces: dict[str, float] = field(default_factory=lambda: {"floor": 0.0})
    clearance: dict[str, float | np.ndarray] = field(default_factory=dict)
