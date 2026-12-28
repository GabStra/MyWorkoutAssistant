"""Validation thresholds and rig topology. One owner for every limit; values are copied, never loosened.

Each constant names the legacy location it was taken from so a reviewer can diff the policy.
"""
from __future__ import annotations

from ..contracts import SMPL_NAMES, SMPL_PARENTS, SUPPORT_SLIDE_BODY_RATIO

# controlled_motion.py:24164-24170 (acceptance limits are relative to the temporal reference).
JERK_REFERENCE_FACTOR, JERK_ABSOLUTE_SLACK = 1.05, 1e-7
# RMS third difference below this is invisible (micrometre noise on a held pose). Scales with the frame step cubed.
JERK_FLOOR_AT_30HZ = 1e-5
SHAKE_REFERENCE_FACTOR, SHAKE_FLOOR_AT_30HZ = 1.2, 0.003
# motion_placement.py:231 root continuity, as a fraction of body scale.
ROOT_CONTINUITY_BODY_RATIO = 0.05
# playback_references.py:13 fixed-rig bone length consistency.
RIG_CONSISTENCY_METERS = 1e-9
# anatomy_constraints.py:247-270.
DEGENERATE_BONE_METERS = 0.001
BILATERAL_PROPORTION_TOLERANCE = 0.05
SEGMENT_PROPORTIONS = (  # (child, base, low, high): len(child bone) / len(base bone)
    ("elbow", "knee", 0.4, 1.2), ("wrist", "elbow", 0.55, 1.25),
    ("ankle", "knee", 0.65, 1.4), ("foot", "ankle", 0.15, 0.65))
# Dense playback admission (verify.py / qa.py): 16 subdivisions on nominal and half-step clocks.
DENSE_SUBDIVISIONS = 16
DENSE_SAMPLE_OFFSETS = (0.0, 0.5)
DENSE_NEGATIVE_MARGIN = -1e-8
FLOOR_LIMIT_METERS = 0.002  # contracts/kinematic_policy.py PLAYBACK_FLOOR_LIMIT_METERS
SOURCE_ARTICULATION_MAX_DEGREES = 20.0  # controlled_motion.py sourceArticulation gate
# A declared straight body line departs no further than any articulation may depart from its source. Simulated
# bodies give a few degrees where the hips meet the floor.
BODY_LINE_MAX_DEGREES = SOURCE_ARTICULATION_MAX_DEGREES

PHYSICAL_CHECK_NAMES = (
    "anatomy", "contacts", "heightOnlyContacts", "sourceArticulation", "sourceKneeEnvelope",
    "trajectoryFit", "rootTravel", "jointRange", "jointShake", "settling", "jerk", "fixedRig",
    "relativeJointShake", "bodyRotation", "rootContinuity", "sourceFootPatchClock",
    "sourceFootContactArticulation", "equipment", "bodySupport", "supportAlignment",
    "sourceSupportAuthority", "sourceSupportTrajectory", "motionDiscontinuity", "groundTrajectory",
    "playback", "loopSeam")

# The 26 physical gates (controlledMotionFit.checks). Six are recomputed from the candidate arrays;
# the rest are bounded measurements supplied by physics/fit (see validate.md).
ARTIFACT_GATES = ("anatomy", "fixedRig", "jerk", "jointShake", "rootContinuity", "sourceArticulation",
                  "sourceKneeEnvelope", "relativeJointShake", "bodyRotation")   # computable from the candidate and its reference alone
TARGET_GATES = ("jointRange", "rootTravel", "settling")  # computable given contracts.SourceTargets
# renderPayload is the render stage's export-integrity measure; required in addition to the 26.
MEASURED_GATES = tuple(n for n in PHYSICAL_CHECK_NAMES if n not in ARTIFACT_GATES + TARGET_GATES) + ("renderPayload",)


# bake_and_rank.py:7447 materialized_weighted_selection_score.
SELECTION_WEIGHTS = (("identity", 0.35), ("phaseCompleteness", 0.20), ("sourceOutputFidelity", 0.20),
                     ("readability", 0.15), ("kinematicPlausibility", 0.10))
WARNING_PENALTY_EACH, WARNING_PENALTY_CAP = 0.05, 0.20


# Source knee envelope (contracts/articulation_limits.py) and target gates (fit_constraints.py:66-68,
# controlled_motion.py:24170 and :31858).
KNEE_ENVELOPE_TOLERANCE_DEGREES, KNEE_MAX_EXCESS_DEGREES = 1.0, 5.0
RANGE_PRESERVED_RATIO, RANGE_MOVING_BODY_RATIO = 0.85, 0.1
ROOT_TRAVEL_PRESERVED_RATIO, ROOT_TRAVEL_TOLERANCE_METERS, ROOT_TRAVEL_SMALL_BODY_RATIO = 0.9, 0.001, 0.05
SETTLING_REFERENCE_FACTOR, SETTLING_FLOOR = 1.1, 0.003

# Terminal kinematic plausibility (kinematic_plausibility_metrics thresholds seen in retained gates).
ANGLE_STEP_MAX_DEGREES = 25.0
BONE_LENGTH_VARIATION_RATIO, BONE_LENGTH_VARIATION_BODY_RATIO = 0.18, 0.06
DISTAL_STEP_RATIO, DISTAL_STEP_BODY_RATIO = 3.0, 0.03
# A large step is a defect only if it also departs from the mean of its neighbouring steps by this fraction of
# body height at 30 Hz (motion_metrics.py track_discontinuity_metrics velocity residual).
DISTAL_STEP_CHANGE_BODY_RATIO = 0.01
MIN_FRAMES = 2
# A measure whose owner starts with this prefix is a producer's declaration that the gate does not apply.
NOT_APPLICABLE = "not_applicable:"

# Loop bridge (legacy loopBridgeQualityMetrics thresholds, retained gates): endpoint distance as a body-height
# ratio is severe above .15; a seam step above 2.5x the median in-clip step AND .03 of body height is a visible
# known gap (legacy tolerates it on the retained lateral winner; it is never hidden).
SEAM_ENDPOINT_SEVERE_BODY_RATIO = 0.15
SEAM_STEP_RATIO, SEAM_STEP_BODY_RATIO = 2.5, 0.03
SEAM_HITCH_VISIBLE_M = 0.005  # a restart step change this far past the sharpest in-cycle one is reported

# Articulations compared with the source (anatomy_constraints.py ARTICULATIONS): (joint, parent, child),
# angle measured at the joint. Hip is measured against the neck, as in legacy.
ARTICULATIONS = tuple(
    (f"{side}_{joint}", parent.format(s=side), child.format(s=side))
    for side in ("left", "right")
    for joint, parent, child in (("hip", "neck", "{s}_knee"), ("knee", "{s}_hip", "{s}_ankle"),
                                 ("ankle", "{s}_knee", "{s}_foot"), ("shoulder", "{s}_hip", "{s}_elbow"),
                                 ("elbow", "{s}_shoulder", "{s}_wrist")))
