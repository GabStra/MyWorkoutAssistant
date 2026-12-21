# Source discovery, search and review (exercise_motion_v2/discovery)

Scope: exercise name + contract -> search queries -> candidate videos -> motion-ranked, pose-prefiltered windows -> model review -> one accepted `(source, window)` that becomes a `SourceClip`.
Imports: `contracts` + numpy + stdlib only. `edge.py` is the only I/O module; `run.py` is the only module that imports it (composition root). Everything else is pure and takes injected providers (`windows`, `frames`, `ModelClient`, clock).

## Modules
| Module | Owns |
|---|---|
| `policy.py` | every tunable number, each tagged **L** (legacy-verified, source named) or **P** (policy choice) |
| `model.py` | `Budget`, `Source`, `Window`, `Accepted`, `Outcome`, `ModelClient` Protocol, `prefilter` (duration exclusion, ranking, candidate budget) |
| `reply.py` | `extract_json`, `parse_reply` (closed decision set), `reply_schema` |
| `review.py` | `build_prompt`, `review_source` (window loop), `search_sources` (budgeted search, exclusions) |
| `segments.py` | `motion_intervals` (frame-difference scores -> active spans), `tile_windows`, `candidate_windows` |
| `prefilter.py` | `score_window`: single person, keypoint coverage, scale, crop, camera stability, motion/active-joint visibility -> score + blocking issues |
| `queries.py` | `build_queries`, `clean_query`, `stripped_aliases` |
| `contract.py` | critic whitelist (`parse_issues`, `apply_patches`, `critique`), definition trust (`is_trusted_definition`, `readiness`), `query_aliases` |
| `edge.py` | `LlamaCppClient`, yt-dlp search/download, ffmpeg motion scores and review JPEGs, YOLO pose samples, exclusion checkpoint |
| `run.py` | `list_sources`, `discover` |

## Rules
- The model picks one of `accept | next_window | reject` (and the critic replaces whitelisted contract fields from closed enums or bounded text). Windows, times, ranking, durations, scores and identity are computed in code; no number is read from model text.
- Budgets: window attempts per source, per-request timeout (clamped to the time left), exercise time budget, candidate budget; checked before every request. Expiry returns `stop="time_budget_exhausted"` with the exclusions so far.
- Bounded retry: a client error or unparseable reply consumes one window attempt. Listing retries `SEARCH_ATTEMPTS` times; the critic retries once.
- Exclusions are `video_id -> reason` in `Outcome.exclusions`; pass back as `excluded=` (persist with `edge.save_exclusions`) to resume.
- No exercise-specific branches: behaviour varies only through the contract (`completionMode` picks query suffixes and whether motion is required; aliases come from the name and `youtubeQueryAliases`).
- Pose prefilter keypoint boxes are derived from required keypoints (legacy used the detector box). Holds (`stable_hold`) skip the motion and active-joint gates.

## Number provenance (details in `policy.py`)
Legacy-verified: request timeout 240 s, exercise budget 180 s (`DEFAULT_DISCOVERY_TIME_BUDGET_SECONDS`), candidate budget 48, search timeout 60 s, search attempts 4 (`YOUTUBE_SEARCH_MAX_ATTEMPTS`), window 4 s / overlap 2 s / 6 frames / 640 px, motion sampling 2 fps, threshold ratio 0.35, padding 2 s, min interval 1 s, merge gap 2 s, 3 candidates, all pose thresholds and the first seven score weights.
Policy choices (not in legacy): 4 *model* window attempts per source (legacy reviews every window; 4 is the legacy search-retry count), duration range 20-3600 s, 10 results per query, 12 queries, title-overlap ranking, significant-person scale 0.09, the merged active-visibility weight 0.27, model-count-based window thinning (evenly spaced picks), yt-dlp 720p cap, 160x90 gray motion stream (legacy: 640 px blurred cv2). The requested 1200 s exercise budget is not a legacy value; set `Budget(exercise_budget_s=1200)` to use it.

## Legacy mapping (reference only, nothing imported)
| Legacy | v2 |
|---|---|
| `discovery_budget.py`, `candidate_exclusions.py` | `Budget`, `Outcome.exclusions`, checkpoint |
| `discovery_vision.py` prompt/reply/HTTP | `build_prompt`, `parse_reply`, `LlamaCppClient` |
| `youtube_queries.py` | `queries.py` (planner-LLM queries and name rewrite not ported) |
| `discovery_contract.py` (yt-dlp download) | `edge.download` (cookies, rate-limit cooldown, player-client fallbacks not ported) |
| `contract_critic.py` | `contract.py` critic |
| `definition_ingestion.py` | `contract.is_trusted_definition`/`readiness` (workplan/registry file loading and sibling-artifact hash check not ported) |
| `pose_prefilter.py` | `prefilter.py` + `edge.pose_samples` |
| `segment_detection.py` | `segments.py` (motion intervals, windows) |

## Gaps (not ported)
Pose prefilter: duplicate-detection suppression, frame-signature cut detection, target-motion observability from the contract, view-quality scoring, transient-window recovery, YOLO device/model cache management. Segment detection: per-window classification with span clustering/refinement, boundary refinement, support-dominance, comparative selection, detection cache. Review: person-identity/body-surface/definition reviews, consensus, shared-server lifecycle, GPU lock, scheduler yield. Planner-LLM query expansion and exercise-name rewrite. Definition readiness file/registry I/O.
