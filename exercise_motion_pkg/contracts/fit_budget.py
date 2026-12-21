"""Candidate wall-clock limits shared by fitting and orchestration."""

# Default covers multi-cycle observed fits for longer clips without unbounded waits.
DEFAULT_CANDIDATE_FIT_BUDGET_SECONDS = 360.

# Candidate-session fits below this remaining window cannot converge (measured
# converge times: ~113s for an easy clip, 160-360s budgets for typical ones),
# so starting one only burns wall time and labels the variant with a garbage
# fit. The wave pipeline imports this shared minimum.
MIN_USEFUL_FIT_SECONDS = 30.
# Retained-interval validation took ~80s on a failed cyclic repair; reserve
# headroom for that validation before allowing a minimum useful solve window.
RETAINED_INTERVAL_VALIDATION_RESERVE_SECONDS = 90.


def retained_interval_minimum_budget_seconds():
    """Single definition of the retained-interval route's budget floor."""
    return RETAINED_INTERVAL_VALIDATION_RESERVE_SECONDS + MIN_USEFUL_FIT_SECONDS


def fit_time_budget(payload, timeout_seconds=None):
    """Safety-cap wall clock only. Accept/stall/conflict should finish earlier."""
    if timeout_seconds is not None:
        return float(timeout_seconds)
    frames = len(payload.get('frames') or [])
    # One bounded bump so multi-cycle observed fits can finish without per-exercise overrides.
    return max(180., min(360., 2.5 * frames))
