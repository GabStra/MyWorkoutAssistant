"""Shared bilateral FECO predictions for source review and physical fitting."""
from exercise_motion_pkg.infrastructure.feco_runtime import (
    REGION_SIZES,
    CHECKPOINT,
    SEGMENTS,
    RUNNER,
    LOCAL_HOME,
    _SOCKET_HEADER,
    _worker_socket_path,
    _feco_rpc,
    _ensure_feco_warm_worker,
    stop_feco_warm_worker,
    configured_home,
    require_feco_runtime,
)
from exercise_motion_pkg.caching.feco_evidence import (
    _digest,
    _validate,
    dense_review_evidence,
)
from exercise_motion_pkg.source_validation.feco_timing import regional_review_time
