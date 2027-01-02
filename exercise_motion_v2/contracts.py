"""Canonical Phase 10 data contracts. One definition per concept; stages exchange only these.

Units: metres, seconds, radians. Frames are time-ordered. Arrays are numpy float64.
Identity is content-derived (see ``digest``); no stage may invent a second identity.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict, is_dataclass
from typing import Any, Mapping

import numpy as np


# Standard 24-joint SMPL topology (legacy: smpl_joint_names / fixedRig.parents).
SMPL_NAMES = (
    "pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee", "spine2", "left_ankle",
    "right_ankle", "spine3", "left_foot", "right_foot", "neck", "left_collar", "right_collar", "head",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    "left_hand", "right_hand")
SMPL_PARENTS = (-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19, 20, 21)


PERSON_JUMP_TORSOS = 0.75  # torso-centre step between adjacent frames that means another person or shot
PERSON_STEP_SHARE = 0.5    # ... when the median keypoint moved at least this share of the torso step with it
# physics/gates LOCAL_CONTACT_RANGE_RATIO: how far a planted part may slide, as a share of the pelvis-neck span.
SUPPORT_SLIDE_BODY_RATIO = 0.055


def digest(*parts: Any) -> str:
    """Stable sha256 over JSON-able values, dataclasses and ndarrays."""
    h = hashlib.sha256()
    for p in parts:
        h.update(_canon(p))
    return h.hexdigest()


def _canon(v: Any) -> bytes:
    if isinstance(v, np.ndarray):
        return b"nd" + str(v.shape).encode() + np.ascontiguousarray(v, dtype=np.float64).tobytes()
    if is_dataclass(v):
        return _canon(asdict(v))
    if isinstance(v, dict):
        return b"{" + b",".join(_canon(k) + b":" + _canon(v[k]) for k in sorted(v)) + b"}"
    if isinstance(v, (list, tuple)):
        return b"[" + b",".join(_canon(x) for x in v) + b"]"
    return json.dumps(v, sort_keys=True, default=repr).encode()


# Largest hip-line tilt seen as noise on cached level-hipped exercises was 19.7 degrees; a side plank reads 56.
LEVEL_NOISE_DEG = 20.


def hips_tilted(points, names) -> bool:
    """True when the clip's hip line is tilted by posture (lying on one side), so it must not be levelled."""
    across = points[:, names.index("right_hip")] - points[:, names.index("left_hip")]
    rise = np.abs(across[:, 1]) / np.maximum(np.linalg.norm(across, axis=1), 1e-12)
    return bool(np.median(np.degrees(np.arcsin(np.clip(rise, 0., 1.)))) > LEVEL_NOISE_DEG)


@dataclass(frozen=True)
class Execution:
    """Only explicit technique instructions may override observed asymmetry."""
    arms: str = "unconstrained"
    legs: str = "unconstrained"
    torso: str = "unconstrained"
    stance: str = "unconstrained"
    head: str | None = None

    def __post_init__(self):
        if (self.arms not in ("mirrored", "unconstrained") or self.legs not in ("mirrored", "unconstrained")
                or self.torso not in ("sagittal", "unconstrained")
                or self.stance not in ("stationary_bilateral", "unconstrained")
                or self.head not in (None, "unconstrained")):
            raise ValueError("unsupported bilateral execution policy")


_SINGLE_ARM_TOKENS = ("single-arm", "single arm", "single_arm", "one-arm", "one arm", "one_arm")
_LOCOMOTION_TOKENS = ("carry", "walk", "walking")
_DYNAMIC_FOOT_TOKENS = (
    "split jerk", "lunge", "lateral squat", "side squat", "step-up", "step up",
    "bulgarian", "split squat", "clamshell", "ring dip", "elevated ring row",
    "incline curl", "incline row", "pullover", "single-leg", "single leg", "pistol",
    "rollout", "ab wheel", "scapular protraction",
)
_ASYMMETRIC_LEG_TOKENS = ("split jerk", "lunge", "lateral squat", "side squat", "step-up", "step up", "single-leg", "single leg", "pistol")


def normalize_execution(execution: Mapping[str, Any] | None, contract: Mapping[str, Any] | None = None,
                        exercise_key: str = "") -> dict[str, Any]:
    """Repair contradictory bilateral execution flags from approved contracts in one shared place."""
    exec_cfg = dict(execution or {})
    contract = contract or {}
    label = f"{exercise_key} {contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    if any(tok in label for tok in _SINGLE_ARM_TOKENS) and exec_cfg.get("arms") == "mirrored":
        exec_cfg["arms"] = "unconstrained"
    if any(tok in label for tok in _LOCOMOTION_TOKENS) or any(tok in label for tok in _ASYMMETRIC_LEG_TOKENS):
        if exec_cfg.get("legs") == "mirrored":
            exec_cfg["legs"] = "unconstrained"
        if exec_cfg.get("stance") == "stationary_bilateral":
            exec_cfg["stance"] = "unconstrained"
    if any(tok in label for tok in _DYNAMIC_FOOT_TOKENS) and exec_cfg.get("stance") == "stationary_bilateral":
        exec_cfg["stance"] = "unconstrained"
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or {}
    declared = definition.get("contacts") or ()
    poses = (contract.get("startPoseConstraints") or {}, contract.get("endPoseConstraints") or {})
    if (any(p.get("supportMode") in ("lying", "hanging", "seated") for p in poses)
            and exec_cfg.get("stance") == "stationary_bilateral"
            and not any(c.get("part") == "foot" and c.get("on") == "floor" for c in declared)):
        exec_cfg["stance"] = "unconstrained"
    return exec_cfg


def normalize_hand_relationship(value: str | None, contract: Mapping[str, Any] | None = None,
                                exercise_key: str = "") -> str | None:
    """Prevent single-arm/one-arm exercises from being welded as a two-handed ``rigid_pair``."""
    if value != "rigid_pair":
        return value
    contract = contract or {}
    label = f"{exercise_key} {contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    if any(tok in label for tok in _SINGLE_ARM_TOKENS):
        return "single"
    return value


_HANG_SUPPORT_TOKENS = ("pull-up", "pull up", "chin-up", "chin up", "ring dip", "dead hang", "l-sit")
_PLANK_PUSHUP_TOKENS = ("plank", "push-up", "push up", "rollout")
_UPRIGHT_STANDING_TOKENS = (
    "calf raise", "reverse fly", "chest fly", "side bend", "wrist curl", "wrist extension",
    "bulgarian split squat", "split squat", "front raise", "lateral raise", "overhead press",
    "shrug", "pallof",
)
_HINGE_EXEMPT_TOKENS = (
    "deadlift", "good morning", "bent-over", "bent over", "back extension",
    "kickback", "swing", "hinge", "row",
)


def normalize_pose_constraints(pose: Mapping[str, Any] | None, contract: Mapping[str, Any] | None = None,
                               exercise_key: str = "") -> dict[str, Any]:
    """Repair contradictory ``supportMode`` / ``torsoOrientation`` values in approved contracts."""
    out = dict(pose or {})
    if not out:
        return out
    contract = contract or {}
    label = f"{exercise_key} {contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    sup = out.get("supportMode")
    if any(tok in label for tok in _HANG_SUPPORT_TOKENS) and sup not in ("hanging", "any", None):
        out["supportMode"] = "hanging"
        if out.get("torsoOrientation") == "hinged":
            out["torsoOrientation"] = "upright"
    elif any(tok in label for tok in _PLANK_PUSHUP_TOKENS) and sup in ("standing", "seated"):
        out["supportMode"] = "any"
        out["torsoOrientation"] = "horizontal"
    elif ("kneeling " in label or label.startswith("kneeling")) and sup not in ("kneeling", "any", None):
        out["supportMode"] = "kneeling"
    elif "back extension" in label and sup == "hanging":
        out["supportMode"] = "any"
        out["torsoOrientation"] = "any"
    # Apply torsoOrientation / kneeState rules independently so supportMode fixes do not short-circuit them.
    if ("wrist extension" in label or "wrist curl" in label) and "standing" not in label and out.get("torsoOrientation") == "upright":
        out["torsoOrientation"] = "any"
    if "crunch" in label and out.get("torsoOrientation") == "upright":
        out["torsoOrientation"] = "any"
    if "incline" in label and ("front raise" in label or "rear delt" in label or "reverse fly" in label):
        out["torsoOrientation"] = "any"
        out["kneeState"] = "any"
    if ("straight-arm pulldown" in label or "straight arm pulldown" in label):
        if out.get("torsoOrientation") == "upright":
            out["torsoOrientation"] = "any"
        out["kneeState"] = "any"
    if "scapular retraction" in label and out.get("kneeState") in ("extended", "flexed"):
        out["kneeState"] = "any"
    if "romanian deadlift" in label and out.get("kneeState") in ("extended", "flexed"):
        out["kneeState"] = "any"
    if (out.get("torsoOrientation") == "hinged"
            and any(tok in label for tok in _UPRIGHT_STANDING_TOKENS)
            and not any(tok in label for tok in _HINGE_EXEMPT_TOKENS)):
        out["torsoOrientation"] = "upright"
    return out


def contract_sanity_warnings(contract: Mapping[str, Any]) -> list[str]:
    """Flag contradictory accessory/action combinations before discovery wastes GPU time."""
    warnings: list[str] = []
    mc = contract.get("motionContext") or {}
    accs = [str(a.get("name") or "").lower() for a in (mc.get("requiredAccessories") or [])]
    has_bench = any("bench" in a or "box" in a for a in accs)
    desc = str(contract.get("definingAction") or (mc.get("exerciseDefinition") or {}).get("definingAction") or "").lower()
    if has_bench and ("on your side" in desc or "side-lying" in desc) and ("floor" in desc or "ground" in desc):
        warnings.append("contradictory bench accessory on side-lying floor exercise")
    return warnings


def preflight_contract(contract: Mapping[str, Any], exercise_key: str = "") -> dict[str, Any]:
    """Return a normalized shallow copy enforcing all shared contract invariants."""
    out = dict(contract)
    out["bilateralExecution"] = normalize_execution(contract.get("bilateralExecution"), contract, exercise_key)
    if "handRelationship" in contract:
        out["handRelationship"] = normalize_hand_relationship(contract.get("handRelationship"), contract, exercise_key)
    for key in ("startPoseConstraints", "endPoseConstraints"):
        if contract.get(key):
            out[key] = normalize_pose_constraints(contract.get(key), contract, exercise_key)
    return out


# Lines a definition may declare the body holds throughout: no video can be trusted to show a hip is not bent.
BODY_LINES = ("knees_to_shoulders",)


@dataclass(frozen=True)
class SourceClip:
    """Authoritative input: a retained source window. ``video_sha`` is the byte hash."""
    video_sha: str
    start_s: float
    end_s: float
    fps: float
    exercise_key: str
    registration_sha: str | None = None
    contact_sha: str | None = None
    equipment: tuple[str, ...] = ()
    acting_side: str | None = None
    execution: Execution = Execution()
    clock_sha: str | None = None
    contract_sha: str | None = None
    completion_mode: str = "return_to_start"
    anchor_side: str | None = None
    anchor_level: str | None = None
    held_limbs: tuple[str, ...] = ()  # alternating loop: one side measured, the other mirrored from it
    bar_position: str | None = None  # declared resting place of a barbell on the trunk
    grip: str | None = None          # declared palm direction on a dumbbell
    cable_handle: str | None = None  # declared 'single' handle held in both hands, else a bar or one each
    contacts: tuple = ()             # declared (part, count, on, onBodyPart, role, when) rows; see contacts.py
    ground_contact: str | None = None  # contract groundContactMode; the apps draw no floor for 'none'
    moving_regions: tuple[str, ...] = ()  # contract primaryMovingRegions
    motion_pattern: str | None = None     # contract observableMotionSpec.motionPattern
    load_kg: float | None = None          # planned weight held; None: an assumed default, reported
    bar_kg: float | None = None           # planned empty bar weight
    required_phases: tuple[str, ...] = ()
    required_supports: tuple = ()         # contract (region, side, surface) rows the body must be seen to rest on
    body_line: str | None = None          # declared line the body keeps; one of BODY_LINES

    @property
    def lateral_step(self):
        return "step_lateral" in self.required_phases


@dataclass(frozen=True)
class PoseTrack:
    """Reconstructed 3D joints in a world frame with +y up. Shape (T, J, 3)."""
    times_s: np.ndarray
    joints: np.ndarray
    joint_names: tuple[str, ...]
    confidence: np.ndarray  # (T, J) in [0, 1]
    # Source-video evidence the pose alone cannot reveal: joint name -> (T,) bool "in contact".
    # Owned by the source stage; physics consumes it instead of inferring from geometry.
    observed_contact: dict[str, np.ndarray] | None = None
    execution: Execution = Execution()
    equipment: tuple[str, ...] = ()
    acting_side: str | None = None
    observed_joints: np.ndarray | None = None
    anchor: tuple[str | None, str | None] = (None, None)  # declared cable side and level
    source_repairs: tuple = ()  # source defects detected, repaired or kept
    hold: bool = False               # static hold: the playback is a near-still loop
    bar_position: str | None = None  # declared resting place of a barbell on the trunk
    grip: str | None = None          # declared palm direction on a dumbbell
    hands_apart: float | None = None  # seen metres between hands cupping one head of a shared dumbbell, else None
    cable_handle: str | None = None  # declared 'single' handle held in both hands, else a bar or one each
    resting: tuple = ()              # declared soles to anchor: (joint, "floor" | "surface"), sides from the source
    bench_trunk: tuple = ()          # trunk joints declared bearing on a bench for the whole repetition
    unenforced_contacts: tuple = ()  # declared contacts the movement does not hold; reported, never dropped
    visibility: tuple = ()           # (joint, median detector confidence over the clip): what the camera saw
    straight_legs: tuple = ()        # sides whose knee the camera saw side-on and straight for the whole clip
    unseen_lateral: bool = False     # the camera stood beside the body: left-right is a depth guess
    stepping: tuple[str, ...] = ()   # feet the source shows stepping, with a mask for their planted frames
    gravity_measured: bool = False   # +y is read from the picture, not inferred from the body
    raised_feet: bool = False        # that gravity shows the feet declared on the floor held above it
    body_line: str | None = None     # declared line the body keeps; one of BODY_LINES

    def __post_init__(self):
        t, j, _ = self.joints.shape
        if self.times_s.shape != (t,) or self.confidence.shape != (t, j) or len(self.joint_names) != j:
            raise ValueError("PoseTrack shape mismatch")
        if t > 1 and not np.all(np.diff(self.times_s) > 0):
            raise ValueError("PoseTrack times must increase")


@dataclass(frozen=True)
class Contact:
    """A support constraint: ``joint`` rests on ``surface`` over frames [start, end]."""
    joint: str
    surface: str
    start: int
    end: int
    max_gap_m: float


@dataclass(frozen=True)
class FitResult:
    """Solver output: fitted joints, per-frame rig parameters and solver provenance."""
    joints: np.ndarray
    params: np.ndarray
    contacts: tuple[Contact, ...]
    objective: float
    evaluations: int
    budget: int


@dataclass(frozen=True)
class Check:
    """One independent gate. ``value`` is measured; ``limit`` is the policy bound."""
    name: str
    passed: bool
    value: float
    limit: float
    owner: str

    def __post_init__(self):
        if not isinstance(self.passed, (bool, np.bool_)):
            raise TypeError("gate outcome must be boolean")
        object.__setattr__(self, "passed", bool(self.passed))


@dataclass(frozen=True)
class Verdict:
    checks: tuple[Check, ...]
    known_gaps: tuple[str, ...] = ()
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return all(c.passed for c in self.checks)


@dataclass(frozen=True)
class Candidate:
    clip: SourceClip
    pose: PoseTrack
    fit: FitResult
    verdict: Verdict
    score: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def source_clock(self):
        """Keep decoded parent-video ordinals distinct from inference and local playback frames."""
        times = self.pose.times_s
        first = self.meta.get("sourceStartFrame", round(self.clip.start_s * self.clip.fps))
        local = np.arange(len(times))
        indices = np.asarray(self.meta.get("sourceFrameIndices", first + local))
        seconds = np.asarray(self.meta.get("sourceTimesSec", self.clip.start_s + (times - times[0])))
        inference = np.asarray(self.meta.get("inferenceFrameIndices", local))
        for column in (indices, seconds, inference):
            if column.shape != times.shape or not np.isfinite(column).all() or (np.diff(column) < 0).any():
                raise ValueError("invalid candidate source clock")
        if not all(np.issubdtype(v.dtype, np.integer) for v in (indices, inference)):
            raise ValueError("frame ordinals must be integers")
        return indices, seconds, inference


# --- Evidence inputs: producers (physics, render) fill them, validation judges. ---

@dataclass(frozen=True)
class Artifact:
    """The candidate under judgement: stored joints plus the source-articulation temporal reference."""
    names: tuple[str, ...]
    parents: tuple[int, ...]
    root: int
    fps: float
    cyclic: bool
    joints: np.ndarray      # (T, J, 3) metres, +y up
    reference: np.ndarray   # (T, J, 3) source articulation before repairs
    floor_y: float = 0.0

    @property
    def digest(self) -> str:
        """Identity of the candidate geometry; every piece of evidence must be bound to it."""
        return digest(self.joints, self.fps, self.cyclic, list(self.names))


@dataclass(frozen=True)
class Measure:
    """A bounded scalar measured by another stage (contact error, support residual, ...). Passes iff value <= limit."""
    name: str
    value: float
    limit: float
    owner: str


@dataclass(frozen=True)
class DenseSamples:
    """The candidate sampled by the production playback sampler on a sub-frame grid.

    ``margins`` are producer-owned families (contact, support, equipment...) where margin >= 0 is feasible.
    """
    offset: float                      # in sample steps; 0.0 nominal, 0.5 shifted holdout
    subdivisions: int
    cyclic: bool
    joints: np.ndarray                 # (N, J, 3)
    margins: Mapping[str, np.ndarray] = field(default_factory=dict)


@dataclass(frozen=True)
class Evidence:
    """Everything validation accepts besides the artifact. ``bound_to`` must equal ``Artifact.digest``."""
    bound_to: str | None
    measures: tuple[Measure, ...] = ()
    dense: tuple[DenseSamples, ...] = ()
    terminal_gate: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class SourceTargets:
    """Source-derived targets the fit was asked to honour; validation judges the candidate against them."""
    target: np.ndarray                          # (T, J, 3) trajectory fit target (positional range, root travel)
    hold_weights: np.ndarray                    # (T-1, J, 1) settling weights: 1 where the source holds still
    settling_basis: np.ndarray | None = None    # (T, J, 3) pose whose settling speed sets the limit; None -> Artifact.reference


@dataclass(frozen=True)
class LegChain:
    """Closed-chain leg constraint as plain arrays: the ankle must stay on the sphere of radius
    ``contact_radius`` around ``target`` and on the two-bone reach shell around ``hip``."""
    side: str
    hip: np.ndarray               # (T, 3) hip joint
    target: np.ndarray            # (T, 3) where the shoe contact point must be (on the floor plane)
    contact_radius: np.ndarray    # (T,) rigid ankle -> shoe contact point distance
    thigh_m: float
    shin_m: float
    active: np.ndarray            # (T,) bool: the constraint applies (foot in contact)


@dataclass(frozen=True)
class SupportPlan:
    """Support geometry produced by physics for the fit stage (surfaces, offsets, chains, contacts)."""
    floor_y: float
    contacts: tuple[Contact, ...]
    rest_pitch_rad: Mapping[str, float]                    # side -> calibrated rest pitch (absent = uncalibrated)
    joint_height_above_sole_m: Mapping[str, np.ndarray]    # joint -> (T,) height of the joint over its shoe sole
    chains: tuple[LegChain, ...] = ()
