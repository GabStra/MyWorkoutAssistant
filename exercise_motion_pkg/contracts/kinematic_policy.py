"""Shared kinematic acceptance policy used by repair and validation."""

DISTAL_STEP_SPIKE_RATIO = 3.0
DISTAL_STEP_BODY_RATIO = 0.03


# Distinct limits for playback, observed support and fit proposals.
PLAYBACK_FLOOR_LIMIT_METERS = .002
SUPPORT_TOLERANCE_METERS = .005
ANATOMY_FIT_MARGIN = .0001
