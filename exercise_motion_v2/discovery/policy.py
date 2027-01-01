"""Every tunable number in discovery, in one place.

L = verified against legacy (source named). P = policy choice, not found in legacy: revisit during parity.
"""
# --- budgets -----------------------------------------------------------------------------------
REQUEST_TIMEOUT_S = 240.0     # L discovery_vision.YouTubeRankingSettings.llama_cpp_request_timeout_seconds
# P wall time with a single GPU owner (--prepare-jobs 1): no shared-GPU wait inside discovery, so 240 s covers
# 2 pools of empirically ranked short demo clips without letting hopeless exercises stall for 17-34 min.
EXERCISE_BUDGET_S = 240.0
CANDIDATE_BUDGET = 12         # bounded discovery pool (2 pools of 6) for faster batch throughput
SEARCH_TIMEOUT_S = 60.0       # L discovery_vision.DEFAULT_YOUTUBE_SEARCH_TIMEOUT_SECONDS
SEARCH_ATTEMPTS = 4           # L orchestration/youtube.YOUTUBE_SEARCH_MAX_ATTEMPTS (listing retries)
WINDOW_ATTEMPTS = 6           # P model reviews per source (6 clears talking/setup intros without stalling)
MIN_DURATION_S = 0.0          # L discovery_vision.min_duration_seconds (Shorts are what the queries ask for)
MAX_DURATION_S = 3600.0       # P
QUERY_RESULTS = 10            # P results per query
MAX_QUERIES = 12              # P

# --- which video to review first ----------------------------------------------------------------
SUITABILITY_POOL = 6          # P candidates downloaded and measured before any review
SUITABILITY_SPAN_S = 30.0     # P most footage measured per video, as windows spread over it (legacy spread scan)

# --- windows and motion (L segment_detection.DetectionSettings) ---------------------------------
WINDOW_S = 4.0
OVERLAP_S = 2.0
FRAMES_PER_WINDOW = 8
END_FRAME_MARGIN_S = 0.1  # seeking to the exact end of a file yields no frame
MAX_FRAME_WIDTH = 640
MOTION_FPS = 2.0
MOTION_THRESHOLD_RATIO = 0.35
MOTION_PADDING_S = 2.0
MOTION_MIN_INTERVAL_S = 1.0
MOTION_MERGE_GAP_S = 2.0
MAX_MOTION_CANDIDATES = 3

# --- pose prefilter (L pose_prefilter) ----------------------------------------------------------
POSE_SAMPLE_FPS = 4.0
MIN_KEYPOINT_CONFIDENCE = 0.35
MIN_BODY_SCALE = 0.18
MIN_SINGLE_PERSON_RATIO = 0.8
MIN_KEYPOINT_COVERAGE = 0.65
MIN_WHOLE_VISIBILITY = 0.60
MIN_JOINT_P10_COVERAGE = 0.58
FULL_BODY_SAFE_RATIO = 0.95        # FULL_BODY_SAFE_SAMPLE_RATIO
MIN_CAMERA_STABILITY = 0.35
MIN_MOTION_STRENGTH = 0.20
MIN_ACTIVE_VISIBILITY = 0.72
MOTION_STRENGTH_FULL_RANGE = 0.35   # body heights of joint travel that scores 1
ACTIVE_JOINT_MIN_RANGE = 0.035      # GENERIC_POSE_OBSERVABLE_MOTION_MIN_RANGE_RATIO
SIGNIFICANT_PERSON_SCALE = 0.09     # P a second person at least this tall counts
# Score weights: L for the first seven, P for the merged active-visibility term (legacy split 0.12+0.09+0.06).
SCORE_WEIGHTS = {"single": 0.13, "coverage": 0.08, "visibility": 0.17, "scale": 0.08, "crop": 0.10,
                 "camera": 0.08, "motion": 0.09, "active": 0.27}

# --- queries (L youtube_queries) ----------------------------------------------------------------
QUERY_TEMPLATES = ("{} demo", "{} exercise library", "{} shorts", "{} #shorts", "{} full rep shorts",
                   "{} exercise demonstration", "{} exercise demo full rep", "{} proper form",
                   "{} three quarter view exercise", "{} side view exercise", "{} single person exercise demo")
ALIAS_TEMPLATES = ("{} exercise demonstration", "{} exercise demo full rep", "{} side view exercise")
QUALIFIERS = ("barbell", "dumbbell", "kettlebell", "cable", "machine", "smith machine",
              "weighted", "loaded", "bodyweight", "body weight")
MODE_SUFFIXES = {
    "stable_hold": ("full body static hold demonstration", "isometric hold side view"),
    "active_travel": ("full body continuous carry demonstration", "continuous travel side view"),
    "distinct_end_state": ("complete transition start to finish", "full body transition demonstration"),
    "alternating_pair": ("both sides continuous demonstration", "left right full sequence"),
    "return_to_start": ("one complete repetition start to finish", "full cycle side view"),
    "representative_cycle": ("one complete repetition start to finish", "full cycle side view"),
}
DEFAULT_SUFFIXES = ("full body continuous demonstration",)
QUERY_MAX_CHARS = 180
