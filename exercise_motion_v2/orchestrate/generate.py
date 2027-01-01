"""Opt-in end to end: discover -> download -> cut -> observe -> reconstruct -> ``run`` -> package.

A batch may split the GPU work in two ``phase``s so the model and the card stages never share a card:
"ask" does the frame cuts, detection and every model question, "compute" the rest from the stored answers.

Resumable: ``<out>/generate_state.json`` keeps rejected sources and prepared clips. Videos, cuts,
detector receipts and reconstructions are reused by content identity.

Legacy script dependency: the GVHMR container runs ``gvhmr_inference.py`` / ``gvhmr_pkl_export.py`` from
``--bridge-dir`` (default ``legacy.BRIDGE_PACKAGE``). Nothing from that package is imported.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from .. import resources
from ..contracts import normalize_execution
from . import offload
from ..discovery import movement
from ..discovery.llama_server import LlamaCppClient, default_url, serving
from ..discovery.reply import reply_schema
from ..discovery.model import Budget, ClientError, Window
from ..hold import stable_span
from ..source import measured_complete, MAX_UNMEASURED_S, longest_shot, mirrored_parts, shots, MARGIN_S, load_evidence, load_raw_clip, repetition_span
from .windows import MAX_ALTERNATIVES, alternatives
from .emit import slugify
from .placement import beside_model, first_card_server, model_server
from .legacy import BRIDGE_PACKAGE
from .policy import EXIT_OK, EXIT_REJECTED, EXIT_USAGE

STATE = "generate_state.json"
NO_GOOD_VIDEO = "no good video"
TIMINGS = "timings.json"
REPOSITORY = Path(__file__).resolve().parents[2]
REVIEW_SKIPPED = "visual_review_skipped"
MEASURED_COMPLETENESS = "source_completeness_measured_not_model_reviewed"
THREE_FILE = "three.module.0.169.0.js"
BODY_MODELS = REPOSITORY / "third_party/GVHMR/inputs/checkpoints/body_models"


_BACKENDS = threading.Lock()


def default_three_module() -> Path:
    cache = os.environ.get("EXERCISE_MOTION_WEB_ASSET_CACHE") or REPOSITORY / "build/exercise_motion/web-assets"
    return Path(cache) / THREE_FILE


def missing_assets(three_module: Path, skip_review: bool) -> list[str]:
    """Files a run needs that git does not carry. Without this a run fails only after the fits."""
    missing = [] if BODY_MODELS.is_dir() else [f"body models: {BODY_MODELS}"]
    if not skip_review and not Path(three_module).is_file():
        missing.append(f"review renderer: {three_module} (--three-module)")
    return missing


MOTIONS = ("physics", "kinematic")


def add_motion_argument(parser) -> None:
    parser.add_argument("--motion", choices=MOTIONS, default=MOTIONS[0],
                        help="physics: the simulated movement; kinematic: the previous fitted one")


def add_review_arguments(parser) -> None:
    parser.add_argument("--three-module", type=Path, default=default_three_module(),
                        help=f"{THREE_FILE} used to render the output review")
    parser.add_argument("--accept-no-visual-review", action="store_true",
                        help=f"skip the source and output reviews and record {REVIEW_SKIPPED}")


def _reviewed_interval(output: Path, videos) -> tuple[dict, Path, Path, Window]:
    """(winner, its skeleton, a clip holding the reproduced frames, their interval), bound by content hash.

    A video is either the parent the winner names, or a cut whose sibling frame clock maps it onto that parent.
    """
    winner = json.loads((output / "v2_manifest.json").read_text())["winner"]
    if not winner:
        raise ValueError("run produced no single winner")
    skeleton = output / slugify(winner["exerciseKey"]) / "wear/skeleton.preview.json"
    frames = json.loads(skeleton.read_text())["frames"]
    first, last = frames[0], frames[-1]
    wanted = winner["meta"]["sourceVideoSha256"]
    for video in map(Path, videos):
        if not video.is_file():
            continue
        sha, offset = hashlib.sha256(video.read_bytes()).hexdigest(), 0.0
        if sha != wanted:
            clock = video.with_name(f"{video.stem}.source_frame_clock.json")
            record = json.loads(clock.read_text()) if clock.is_file() else {}
            if record.get("sourceVideoSha256") != wanted or record.get("outputVideoSha256") != sha:
                continue
            exposures = record["frames"]
            if not (exposures[0]["sourceFrameIndex"] <= first["sourceFrameIndex"]
                    and last["sourceFrameIndex"] <= exposures[-1]["sourceFrameIndex"]):
                continue
            offset = exposures[0]["sourceTimeSec"]
        window = Window(first["sourceTimeSec"] - offset, last["sourceTimeSec"] - offset)
        return winner, skeleton, video, window
    raise ValueError("no source video matches the winner")


REVIEW_UNAVAILABLE = "output review unavailable"
OUTPUT_VERDICT = "output review "  # how review_winner words a verdict; unavailability never rejects a window


def save_times(folder: Path, times: dict) -> None:
    """Seconds by stage, beside the exercise's results. Parallel work adds up, so stages can exceed wall time."""
    if folder.is_dir():
        (folder / TIMINGS).write_text(json.dumps(times, indent=2), encoding="utf-8")


def current_review(output: Path, videos, contract: dict) -> bool:
    """Whether the stored output verdict passed on exactly this skeleton, source clip and renders."""
    from .final_review import output_subject, review_is_current
    try:
        _, skeleton, video, window = _reviewed_interval(output, videos)
        views = sorted((output / "review/views").glob("*.png"))
        if not views:
            return False
        subject = output_subject(skeleton, video, window, views, contract)
    except (ClientError, OSError, ValueError, KeyError, TypeError):
        return False
    return review_is_current(output / "review/output_review.json", subject)


def review_winner(output: Path, videos, contract: dict, three_module: Path, llama_url: str,
                  client=None, render=None) -> str:
    """Empty when the winner's render holds a current passing review, else why it does not."""
    from .final_review import vision_client, review_is_current, review_output, save_review
    if current_review(output, videos, contract):
        return ""
    try:
        _, skeleton, video, window = _reviewed_interval(output, videos)
        if render is None:
            from ..render.capture import capture as render
            if not Path(three_module).is_file():
                return f"{REVIEW_UNAVAILABLE}: {three_module} is missing (--three-module)"
        folder = output / "review/views"
        folder.mkdir(parents=True, exist_ok=True)
        for stale in folder.glob("*.png"):
            stale.unlink()
        # eight phases: a loop of two turns is at rest on all four quarters
        render(json.loads(skeleton.read_text()), folder, Path(three_module), 8)
        review = review_output(skeleton, video, window, sorted(folder.glob("*.png")), contract,
                               client or vision_client("output", llama_url))
        record = output / "review/output_review.json"
        save_review(record, review)
    except Exception as exc:  # fail closed: a review that could not run has not passed
        return f"{REVIEW_UNAVAILABLE}: {type(exc).__name__}: {exc}"
    if review_is_current(record, review.subject):
        return ""
    failed = ", ".join(key for key, value in review.criteria.items() if not value)
    return f"output review {review.status}: {failed} {review.reason}".strip()


def record_gap(output: Path, gap: str) -> None:
    """Carry a skipped check into the manifests that launchers and the plan read."""
    for name in ("v2_manifest.json", "selection_manifest.json"):
        path = output / name
        document = json.loads(path.read_text())
        winner = document.get("winner")
        if not winner:
            continue
        winner["knownGaps"] = sorted({*winner.get("knownGaps", []), gap})
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(document, indent=2), encoding="utf-8")
        temporary.replace(path)


def record_path_report(folder: Path) -> None:
    """Put ``path_check``'s findings on the winner in the run manifest. Report only: nothing here may fail a run."""
    try:
        from ..path_check import check_output
        try:
            report = check_output(folder)
        except Exception as exc:
            report = {"error": f"{type(exc).__name__}: {exc}"}
        path = folder / "output" / "v2_manifest.json"
        document = {**json.loads(path.read_text()), "path_report": report}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(document, indent=2), encoding="utf-8")
        temporary.replace(path)
    except Exception as exc:
        print(f"path report not recorded: {type(exc).__name__}: {exc}", file=sys.stderr)


def register_parser(subparsers) -> None:
    parser = subparsers.add_parser("generate", help="discover or take a video, then reconstruct, fit and package")
    parser.add_argument("--exercise-key", required=True)
    parser.add_argument("--name", help="exercise name used for search (default: the key)")
    parser.add_argument("--contract", required=True, type=Path, help="approved return-to-start definition")
    parser.add_argument("--accessory-kind", action="append", default=[], metavar="ID=KIND")
    parser.add_argument("--acting-side", choices=("left", "right", "auto"))
    parser.add_argument("--load-kg", type=float, help="planned weight held (default: assumed and reported)")
    parser.add_argument("--bar-kg", type=float, help="planned empty bar weight")
    parser.add_argument("--video", type=Path, nargs="+",
                        help="use these local videos instead of discovery; several are tried most suitable first")
    parser.add_argument("--start-s", type=float, default=0.0)
    parser.add_argument("--end-s", type=float, default=0.0, help="<= start means the whole video")
    parser.add_argument("--candidates", type=int, default=3, help="accepted sources to reconstruct and rank")
    parser.add_argument("--discovery-budget-s", type=float)
    parser.add_argument("--llama-url", default=default_url())
    parser.add_argument("--pose-model", default="vitpose-h-multi-coco",
                        help="2D joint detector; a YOLO pose file replaces ViTPose-H")
    parser.add_argument("--bridge-dir", type=Path, default=REPOSITORY / BRIDGE_PACKAGE)
    parser.add_argument("--body-model-root", type=Path,
                        default=BODY_MODELS)
    parser.add_argument("--static-camera", action="store_true")
    parser.add_argument("--cycles", type=int, default=2, help="also try the top repetition windows")
    parser.add_argument("--role", default="primary")
    parser.add_argument("--no-package", action="store_true")
    add_review_arguments(parser)
    add_motion_argument(parser)
    parser.add_argument("--prepared-only", action="store_true",
                        help="use only already reconstructed sources (the batch launcher owns the GPU)")
    parser.add_argument("--defer-review", action="store_true",
                        help="stop after the fit; a later call reviews and packages it")
    parser.add_argument("--out-dir", required=True, type=Path)


EXCLUSION_RULES_VERSION = 4


def _is_stale_exclusion(reason: str, exercise_key: str) -> bool:
    """True for exclusions produced by older rules or transient errors that are now retryable."""
    low = (reason or "").lower().strip()
    if low == "source_unavailable: screened out: wrong_view":
        return True
    if low in (
        "source_unavailable: screened out: body_not_in_frame",
        "source_unavailable: screened out: second_person",
        "source_unavailable: screened out: no_person",
    ):
        return True
    if (low.startswith("no_candidate_windows")
            or "which a front view cannot show" in low
            or "which a side view cannot show" in low
            or "seen: cable_handle" in low
            or "has no bench or box; one is used" in low
            or "needs a dumbbell in each hand; seen: dumbbell, 1 dumbbell" in low):
        return True
    if ("ab-wheel" in exercise_key or "ab_wheel" in exercise_key or "core-roller" in exercise_key) \
            and "needs empty hands" in low:
        return True
    if low == "window_attempts_exhausted":
        return True
    return any(tok in low for tok in (
        "transient_review_error", "equipment check unavailable:", "not a bot",
        "too many requests", "http error 429", "rate limit",
    ))


def _load_state(path: Path, identity: dict) -> dict:
    if path.exists():
        state = json.loads(path.read_text())
        if state["identity"] != identity:
            raise ValueError("out-dir holds a different exercise or contract")
        if state.get("excludedVersion", 1) < EXCLUSION_RULES_VERSION:
            exercise_key = str(identity.get("exerciseKey") or path.parent.name).lower()
            exc = state.get("excluded") or {}
            kept = {vid: reason for vid, reason in exc.items() if not _is_stale_exclusion(str(reason), exercise_key)}
            dropped = len(exc) - len(kept)
            state["excluded"] = kept
            state["excludedVersion"] = EXCLUSION_RULES_VERSION
            if dropped:
                print(f"{exercise_key}: cleared {dropped} stale exclusion(s) (rules v{EXCLUSION_RULES_VERSION})",
                      file=sys.stderr)
        return state
    return {"identity": identity, "excluded": {}, "excludedVersion": EXCLUSION_RULES_VERSION,
            "selected": [], "clips": {}, "failures": {}}


def _save_state(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)


def _local_rows(a, contract: dict) -> list[dict]:
    """One row per local video, best screened then most suitable first. Problems are warned about, never dropped."""
    from .. import suitability
    from ..discovery import edge, run
    from ..reconstruct.vitpose import box_model
    detector, measures = edge.PoseDetector(box_model(a.pose_model)), []  # a coarse survey: YOLO is enough
    for video in a.video:
        try:
            measures.append(suitability.survey(video, detector, contract))
        except (ClientError, ImportError, OSError) as exc:
            print(f"warning: {video.name}: suitability not measured: {exc}", file=sys.stderr)
            measures.append(None)
    screen = run.screener(contract)
    screened = [screen(video) for video in a.video]
    rows = []
    for i in sorted(suitability.rank(measures),
                    key=lambda i: (run.screen_order(screened[i]), run.suitability_tier(measures[i]))):
        video, warnings = a.video[i], (measures[i] or {}).get("warnings", [])
        if screened[i] is not None and not screened[i].ok:
            warnings = [*warnings, *screened[i].reasons]
        if warnings:
            print(f"warning: {video.name} may reconstruct poorly: {', '.join(warnings)}", file=sys.stderr)
        sha = hashlib.sha256(video.read_bytes()).hexdigest()
        rows.append({"id": f"local-{sha[:12]}", "video": str(video.resolve()), "start": a.start_s, "end": a.end_s,
                     **({"warnings": warnings} if warnings else {})})
    return rows


def _failed_video_ids(state: dict) -> set[str]:
    """Video IDs whose selected cuts have already failed review/fit/preparation."""
    dead: set[str] = set()
    for bucket in (state.get("failures") or {}, state.get("fitRejected") or {}):
        for key in bucket:
            vid = str(key).split("@", 1)[0]
            if vid:
                dead.add(vid)
    return dead


def _select(a, contract: dict, state: dict, save) -> None:
    """Fill ``state['selected']`` with up to ``--candidates`` live (non-failed) sources, keeping exclusions."""
    from ..discovery.definition import DefinitionError, ensure_motion_view
    from ..discovery.model import ClientError
    try:
        ensure_motion_view(contract, LlamaCppClient(reply_schema(), a.llama_url))
    except (ClientError, DefinitionError) as exc:  # unknown view: sources are judged without it
        print(f"motion view unknown: {exc}", file=sys.stderr)
    if a.video:
        state["selected"] = _local_rows(a, contract)
        return save()
    dead_ids = _failed_video_ids(state)
    taken = {row["id"] for row in state["selected"]}
    live_ids = {row["id"] for row in state["selected"] if row["id"] not in dead_ids and row["id"] not in state["excluded"]}
    if len(live_ids) >= a.candidates:
        return
    # Never re-stop forever on the same 3 failed videos: allow up to 3 fresh rounds (9 videos) per exercise.
    max_selected_total = max(a.candidates * 3, 9)
    if len(taken) >= max_selected_total:
        print(f"{a.exercise_key}: stopping discovery at {len(taken)} unique selected video(s)", file=sys.stderr)
        return
    from ..discovery import edge, run
    client = LlamaCppClient(reply_schema(), a.llama_url)
    budget = Budget(exercise_budget_s=a.discovery_budget_s) if a.discovery_budget_s else Budget()
    sources = run.list_sources(a.name or a.exercise_key, contract)
    screened: dict = {}
    # Cap cumulative exclusions across retries so hopeless exercises fail fast while leaving room to
    # advance past videos whose windows failed review or fit.
    max_total_exclusions = 16
    while len(live_ids) < a.candidates and len(taken) < max_selected_total:
        if len(state["excluded"]) >= max_total_exclusions:
            print(f"{a.exercise_key}: stopping discovery at {len(state['excluded'])} cumulative exclusions",
                  file=sys.stderr)
            save()
            return
        remaining = [s for s in sources if s.video_id not in taken and s.video_id not in dead_ids]
        if not remaining:
            save()
            return
        outcome = run.discover(a.exercise_key, a.name or a.exercise_key, client, a.out_dir / "discovery", contract,
                               budget, excluded=state["excluded"], sources=remaining, screened=screened)
        # A time-out is not a verdict on the source, so only real exclusions persist.
        state["excluded"] = outcome.exclusions
        if outcome.accepted is None:
            save()
            return
        source, window = outcome.accepted.source, outcome.accepted.window
        video = edge.download(source.video_id, a.out_dir / "discovery" / "videos")
        state["selected"].append({"id": source.video_id, "video": str(video), "start": window.start_s,
                                  "end": window.end_s, "reason": outcome.accepted.reason})
        taken.add(source.video_id)
        live_ids.add(source.video_id)
        save()


def _ask_support(a, registration: Path, clip_video: Path, clock: Path) -> dict:
    """The model's foot observation of this clip; needs only its frames, so it runs beside reconstruction."""
    from ..discovery import edge
    from ..discovery.support import observe_support
    video_sha = json.loads(registration.read_text())["sourceVideoSha256"]
    duration = json.loads(clock.read_text())["frames"]
    window = Window(0.0, duration[-1]["sourceTimeSec"] - duration[0]["sourceTimeSec"])
    frames = edge.review_frames(clip_video, window)
    return observe_support(a.llama_url, frames, video_sha)


def _attach_support(asked, registration: Path, raw_path: Path, clock: Path) -> str:
    """Add the observation when it survives the ankle check; otherwise record why not."""
    try:
        document = json.loads(registration.read_text())
        document["support"] = asked.result()
        trial = registration.with_suffix(".support.json")
        trial.write_text(json.dumps(document), encoding="utf-8")
        load_evidence(trial, raw=load_raw_clip(raw_path), clock_path=clock)
        trial.replace(registration)
        return "observed"
    except (ClientError, ValueError) as exc:
        return f"unavailable: {exc}"


def _support_answer(a, registration: Path, clip_video: Path, clock: Path) -> dict:
    """``_ask_support`` in a form the state file can keep until the compute phase."""
    try:
        return {"receipt": _ask_support(a, registration, clip_video, clock)}
    except (ClientError, ValueError) as exc:
        return {"error": str(exc)}


def _stored_support(answer: dict) -> Future:
    future: Future = Future()
    if "receipt" in answer:
        future.set_result(answer["receipt"])
    else:
        future.set_exception(ClientError(answer["error"]))
    return future


def _aspect(video: Path) -> float:
    from ..reconstruct.observe import _probe
    width, height, _, _ = _probe(video)
    return width / height


def _cut_and_detect(a, row: dict) -> tuple[Path, Path, float, Path, bool, Path]:
    """The window's cut and 2D track, narrowed to one repetition: (video, clock, fps, registration,
    measured closing, folder)."""
    from ..reconstruct.observe import cut_window, detect_pose
    from ..resources import timed
    folder = a.out_dir / "candidates-input" / slugify(f"{row['id']}-{row['start']:.3f}")
    with timed("cut"):
        video, clock, fps = cut_window(Path(row["video"]), row["start"], row["end"], folder / f"{folder.name}.mp4")
    with timed("detect"):
        registration = detect_pose(video, clock, folder / "detector_pose.json", model=a.pose_model)
    # One repetition, chosen from the 2D track, before the review and the GPU see the clip.
    contract = json.loads(a.contract.read_text())
    mode = contract.get("completionMode", "return_to_start")
    measured = bool(row.get("measured"))
    if mode in ("return_to_start", "stable_hold", "alternating_pair"):
        frames = json.loads(registration.read_text())["pose"]["frames"]
        aspect = _aspect(video)
        runs = shots(frames, aspect)
        if mode == "stable_hold":
            holds = [stable_span(frames[a:b], aspect) for a, b in runs]
            span = max(filter(None, holds), key=lambda held: held[1] - held[0], default=None)
            if span is None:
                raise ValueError("no still stretch long enough for a hold")
        else:
            mirrored = mirrored_parts(normalize_execution(contract.get("bilateralExecution"), contract))
            alternating = mode == "alternating_pair"
            regions = tuple(contract.get("primaryMovingRegions") or ())
            span = offload.call(repetition_span, frames, aspect, mirrored, alternating=alternating, regions=regions)
            if not alternating:  # a left+right pair is judged by the review and the 3D alternation gate
                measured = measured or offload.call(measured_complete, frames, aspect, span, mirrored, regions)
            if span is None:  # only a short clip can be one unmeasured repetition, never a cut in it
                length = frames[-1]["sourceTimeSec"] - frames[0]["sourceTimeSec"]
                # A searched window is already the finder's repetition of the whole video; the excerpt alone
                # may lack the rest around it. The review still judges it, and a cut in it still rejects it.
                if length > MAX_UNMEASURED_S and not (row.get("searched") and len(runs) == 1):
                    # ``alternatives`` searches the whole video next
                    raise ValueError(f"no repetition found in {length:.0f} s of video")
                span = longest_shot(frames, aspect) if len(runs) > 1 else None
        if span and (len(runs) > 1 or frames[-1]["sourceTimeSec"] - (span[1] - span[0]) > 2 * MARGIN_S):
            start, end = (row["start"] + float(edge) for edge in span)
            folder = folder / "repetition"
            with timed("cut"):
                video, clock, fps = cut_window(Path(row["video"]), start, end, folder / f"{folder.parent.name}.mp4")
            with timed("detect"):
                registration = detect_pose(video, clock, folder / "detector_pose.json", model=a.pose_model)
            row["repetition"] = [round(start, 3), round(end, 3)]
    return video, clock, fps, registration, measured, folder


def _detect_ahead(a, contract: dict, state: dict, save) -> None:
    """Cut and detect what the coming "ask" phase will review, while no model holds the first card.

    ``state['detected']`` names those windows and ``state['more']`` whether there may be others; "ask" leaves
    any other window for the next round. Without known windows (a search still needs the model) neither is set.
    """
    from ..discovery.definition import MOTION_VIEWS
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or {}
    state.pop("detected", None)
    save()
    if state.get("askedRun") != a.run:
        # choosing among local videos needs only the detector, unless the model has to name the view first
        if not a.video or (definition and definition.get("motionView") not in MOTION_VIEWS
                           and contract.get("completionMode") != "stable_hold"):
            return
        _select(a, contract, state, save)
        state["askedRun"] = a.run
    clips, found = [], []
    # after a first rejection the exercise is on the slow path: every further video is detected in this pass
    fallback = bool(state.get("fitRejected")) or any(
        row.get("asked", {}).get("run") == a.run and "rejected" in row["asked"] for row in state["selected"])
    want = MAX_ALTERNATIVES if fallback else 1
    for row in alternatives(a, state, clips, want):
        key = f"{row['id']}@{row['start']}"
        asked = row.get("asked", {}) if row.get("asked", {}).get("run") == a.run else {}
        if key in state.get("fitRejected", {}) or "rejected" in asked:
            continue
        if not (asked or _is_prepared(a, row, state["clips"].get(key))):
            try:
                _cut_and_detect(a, row)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
                if resources.is_out_of_memory(exc):
                    raise
                found.append(key)  # "ask" meets the same failure, records it and goes on
                continue
        found.append(key)
        clips.append(None)
        if not (fallback or row.get("searched")):
            break
    state["detected"], state["more"] = found, bool(clips)
    save()


def _prepare(a, row: dict, entry_base: dict, backends: dict) -> dict | None:
    """One selected source -> a ``run`` clips entry with verified live evidence; None after the "ask" phase."""
    phase = getattr(a, "phase", None)
    from ..reconstruct.edge import GvhmrDocker, SpinePose, reconstruct
    from ..reconstruct.warm import WarmGvhmr
    from .. import cache as shared_cache
    from ..resources import FECO_MIB, run_on_card, timed
    resources.devices(forget=True)  # forget the previous clip's cards
    row.pop("refused", None)
    video, clock, fps, registration, measured, folder = _cut_and_detect(a, row)
    contract = json.loads(a.contract.read_text())
    mode = contract.get("completionMode", "return_to_start")
    if phase == "compute":
        pass  # reviewed, and recorded in the row, by the "ask" phase
    elif a.accept_no_visual_review:
        row["sourceReview"] = "skipped"
    else:  # before reconstruction, so a wrong clip costs no GPU time
        from .final_review import vision_client, review_source, save_review, whole_window
        with timed("source_review"):
            review = review_source(video, whole_window(video), _posture_checked(contract, registration),
                                   vision_client("source", a.llama_url), registration,
                                   measured=measured)
        if measured:
            row["completeness"] = "measured"
        save_review(folder / "source_review.json", review)
        if not review.passed:
            row["sourceReview"] = review.status
            failed = ", ".join(key for key, value in review.criteria.items() if not value)
            # a review that could not run is a processing error, not a verdict on the video
            error = RuntimeError if review.status == "unavailable" else ValueError
            if error is ValueError and failed:
                row["refused"] = f"source review {review.status}: {failed}"  # without the model's free text
            raise error(f"source review {review.status}: {failed} {review.reason}".strip())
        row["sourceReview"] = "passed"
    if phase == "ask":
        row["asked"] = {"run": a.run, "support": _support_answer(a, registration, video, clock)}
        return None
    from ..reconstruct import image_evidence
    from ..reconstruct.feco import measure
    if phase == "compute":
        support = _stored_support(row["asked"]["support"])
    else:
        pool = ThreadPoolExecutor(1)
        support = pool.submit(resources.carried(_ask_support), a, registration, video, clock)
        pool.shutdown(wait=False)
    document = json.loads(registration.read_text())
    with timed("feco"):
        document["feco"] = run_on_card("feco", lambda: _feco_receipt(measure(video, document["pose"])), FECO_MIB)
    if "unavailable" in document["feco"]:
        print(f"FECO unavailable: {document['feco']['unavailable']}", file=sys.stderr)
    with timed("image_evidence"):
        document["imageEvidence"] = image_evidence.build(
            video, document["pose"], shared_cache.root() / "image_evidence" / document["pose"]["sourceVideoSha256"])
    registration.write_text(json.dumps(document), encoding="utf-8")
    key = (str(a.bridge_dir), a.static_camera)
    with _BACKENDS:  # prepared exercises run side by side and share one warm set
        if key not in backends:  # models load once per batch, not once per clip
            close_backends(backends)  # one set of models on the GPU at a time
            backends[key] = WarmGvhmr(GvhmrDocker(a.bridge_dir, static_camera=a.static_camera), a.out_dir / "worker")
        backend = backends[key]
    with timed("reconstruct"):
        result = reconstruct(video, backend, shared_cache.root() / "reconstruction",
                             body_model_root=a.body_model_root, fps=fps,
                             source_frame_clock=json.loads(clock.read_text()), spine=SpinePose())
    raw = load_raw_clip(result.raw_path)
    load_evidence(registration, raw=raw, clock_path=clock)  # fail here, not after the other candidates
    row["devices"] = resources.devices()  # which card produced this evidence; a cached stage names none
    with timed("support"):  # only what is left after reconstruction
        row["support"] = _attach_support(support, registration, result.raw_path, clock)
    entry = {**entry_base, "video_sha": "", "start_s": 0.0, "end_s": 0.0, "fps": fps,
             "raw_motion_path": str(result.raw_path), "registration_path": str(registration),
             "selected_clock_path": str(clock)}
    if mode == "alternating_pair":  # a window with no loop fails here, so the next window is tried
        probe = folder / "loop_probe.json"
        content = json.dumps([entry])
        probe.write_text(content, encoding="utf-8")
        with timed("loop_search"):
            offload.call(_search_loop, probe, content)
    return entry


def _search_loop(probe: Path, content: str) -> None:
    """Raise when the window written to ``probe`` holds no loop; ``content`` identifies the call."""
    from .clips import load_clips
    load_clips(probe)


def _entry_base(a) -> dict:
    base = {"exercise_key": a.exercise_key, "contract_path": str(a.contract.resolve())}
    if a.accessory_kind:
        base["accessory_kinds"] = dict(item.split("=", 1) for item in a.accessory_kind)
    if a.acting_side:
        base["acting_side"] = a.acting_side
    for name in ("load_kg", "bar_kg"):
        if value := getattr(a, name, None):
            base[name] = value
    return base


def _feco_receipt(receipt: dict) -> dict:
    """``measure`` reports failures instead of raising; running out of memory must be retried, not recorded."""
    if "out of memory" in str(receipt.get("unavailable", "")).lower():
        raise RuntimeError(receipt["unavailable"])
    return receipt


def _close_feco(card: int | None = None) -> None:
    from ..reconstruct import feco
    feco.close(card)


resources.on_release("feco", _close_feco)


def close_backends(backends: dict) -> None:
    for backend in backends.values():
        backend.close()
    backends.clear()
    _close_feco()


def _prepare_key(a, row: dict) -> list:
    from ..reconstruct.spinepose import SpinePose
    return [bool(a.static_camera), str(a.pose_model), row["start"], row["end"], SpinePose.export_version]


def fit_rejections(folder: Path) -> int:
    """How many windows of this exercise the fit, gates or output review have turned down in this run."""
    path = folder / STATE
    return len(json.loads(path.read_text()).get("fitRejected", {})) if path.exists() else 0


def fit_failure(output: Path) -> str:
    """Why the fit was turned down: the gate checks its candidates failed and the stages that raised."""
    failed = []
    try:
        candidates = json.loads((output / "selection_manifest.json").read_text())["candidates"]
        failed = sorted({check for row in candidates for check in row.get("failedChecks", [])})
        failed += sorted(set(json.loads((output / "v2_manifest.json").read_text()).get("failures", [])))
    except (OSError, ValueError, KeyError, TypeError):
        pass  # the manifests are only the explanation
    return f"the fit or its gates: {', '.join(failed)}" if failed else "the fit or its gates"


def no_good_video(folder: Path) -> str:
    """The last run's verdict that every candidate was turned down, else empty."""
    path = folder / STATE
    return json.loads(path.read_text()).get("noGoodVideo", "") if path.exists() else ""


def _no_source(path: Path) -> None:
    """Report why nothing is left to fit; processing errors are not a verdict on the videos."""
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = {}
    rejected = {**state.get("failures", {}), **state.get("fitRejected", {})}
    screened = {key: why for key, why in state.get("excluded", {}).items() if why != "duration_out_of_range"}
    errors = any(not why.startswith("ValueError:") for why in state.get("failures", {}).values())
    errors = errors or any("unavailable" in why and "screened out" not in why
                           for why in screened.values())
    verdict = ""
    if not errors and (rejected or screened):
        verdict = f"{NO_GOOD_VIDEO}: none of {len(rejected) or len(screened)} candidate(s) passed; nothing published"
    state["noGoodVideo"] = verdict
    if path.exists():
        _save_state(path, state)
    print(verdict or "no usable source", file=sys.stderr)
    _report_rejections(path)
    if not rejected:
        for key, why in screened.items():
            print(f"  {key}: {why}", file=sys.stderr)


def _report_rejections(path: Path) -> None:
    """Name what was wrong with each window, so a run that ends without a source says why."""
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    for key, reason in {**state.get("failures", {}), **state.get("fitRejected", {})}.items():
        print(f"  {key}: {reason}", file=sys.stderr)


def _reject_windows(a, reason: str, keys: list[str] | None = None) -> None:
    """The windows of ``keys``, or those answering for ``reason``, were turned down: ``prepare`` tries another.

    A failed fit speaks for every window it was given. The output review only saw the winner's render, so it
    speaks for that window alone and the others still get their own verdict.
    """
    state = json.loads((a.out_dir / STATE).read_text())
    if keys is None and reason.startswith(OUTPUT_VERDICT):
        keys = _winner_windows(a.out_dir / "output", state["clips"]) or None  # unidentified: all, so it ends
    if keys is None:
        keys = state.get("fitting", state["clips"])  # not those an earlier run prepared but this one did not try
    rejected = state.setdefault("fitRejected", {})
    for row in state["selected"]:
        key = f"{row['id']}@{row['start']}"
        if key in keys:
            rejected.setdefault(key, reason)
    _save_state(a.out_dir / STATE, state)


def _winner_windows(output: Path, clips: dict) -> list[str]:
    """Keys of the prepared windows whose source frames hold the winner's."""
    try:
        winner = json.loads((output / "v2_manifest.json").read_text())["winner"]
        frames = json.loads((output / slugify(winner["exerciseKey"]) / "wear/skeleton.preview.json")
                            .read_text())["frames"]
        first, last = frames[0]["sourceFrameIndex"], frames[-1]["sourceFrameIndex"]
        found = []
        for key, clip in clips.items():
            clock = json.loads(Path(clip["selected_clock_path"]).read_text())
            exposures = clock["frames"]
            if (clock["sourceVideoSha256"] == winner["meta"]["sourceVideoSha256"]
                    and exposures[0]["sourceFrameIndex"] <= first and last <= exposures[-1]["sourceFrameIndex"]):
                found.append(key)
        return found
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []


def _is_prepared(a, row: dict, clip: dict | None) -> bool:
    return (clip is not None and row.get("preparedFor") == _prepare_key(a, row)
            and (a.accept_no_visual_review or row.get("sourceReview") == "passed")
            and all(Path(clip[name]).is_file()
                    for name in ("raw_motion_path", "registration_path", "selected_clock_path")))


def prepare(a: argparse.Namespace, backends: dict) -> tuple[dict, list[dict]]:
    """Select, observe and reconstruct the sources not prepared yet: all the GPU work of ``generate``.

    Selected sources are tried in order: only the first one not turned down is prepared and fitted.
    Returns (contract, clips entries). ``backends`` stays open so a batch can share the loaded models.
    Raises ``OSError``/``ValueError``/``KeyError`` for a bad contract or out-dir.
    ``a.run`` names the invocation: windows rejected by its fits are skipped, earlier invocations' are retried.
    With ``a.phase`` (and ``a.run``, naming the batch run whose answers are current): "detect" only cuts and
    detects (``_detect_ahead``);
    "ask" sets ``a.waiting`` when a source awaits compute; "compute" sets ``a.pending`` when a further window needs the model first.
    """
    a.out_dir.mkdir(parents=True, exist_ok=True)
    contract = json.loads(a.contract.read_text())
    identity = {"exerciseKey": a.exercise_key, "contractSha256": hashlib.sha256(a.contract.read_bytes()).hexdigest()}
    state = _load_state(a.out_dir / STATE, identity)
    entry_base = _entry_base(a)

    def save():
        _save_state(a.out_dir / STATE, state)

    phase, run = getattr(a, "phase", None), getattr(a, "run", None)
    a.waiting = a.pending = False
    if run and state.get("fitRun") != run:
        state.pop("fitRejected", None)
        state["fitRun"] = run
    if phase == "detect":
        _detect_ahead(a, contract, state, save)
        return contract, []
    ahead = phase == "ask" and "detected" in state  # only those windows; the rest wait for the first card
    if not a.prepared_only and phase != "compute" and not (run and state.get("askedRun") == run):
        try:
            with resources.timed("discovery"):
                _select(a, contract, state, save)
            if run:
                state["askedRun"] = run  # selecting again would drop the windows already searched
        except ClientError as exc:
            print(f"discovery failed: {exc}", file=sys.stderr)
    clips, fitting = [], []
    state.pop("noGoodVideo", None)
    # once a window has been turned down, the next ones are prepared together and then judged in order
    want = MAX_ALTERNATIVES if state.get("fitRejected") and not a.prepared_only else 1
    one_at_a_time = not state.get("fitRejected")  # else the remaining videos are prepared and judged together
    for row in alternatives(a, state, clips, want, search=not ahead):
        key = f"{row['id']}@{row['start']}"
        if key in state.get("fitRejected", {}):
            continue
        if not one_at_a_time:
            row["ordered"] = True  # judged in turn, the first that passes wins
        if _is_prepared(a, row, state["clips"].get(key)):
            clips.append({**state["clips"][key], **entry_base})
            fitting.append(key)
            if one_at_a_time and not row.get("searched"):
                break  # the next source only if this one is turned down
            continue
        if a.prepared_only:
            print(f"candidate {key} is not prepared: {state['failures'].get(key, '')}", file=sys.stderr)
            continue
        asked = row.get("asked", {}) if phase and row.get("asked", {}).get("run") == a.run else None
        if asked and "rejected" in asked:
            continue  # its failure is already recorded
        if phase == "compute" and not asked:
            a.pending = True
            break
        if ahead and key not in state["detected"]:
            a.pending = True
            break
        try:
            entry = _prepare(a, row, dict(entry_base), backends)
            if entry is None:
                a.waiting = True
                clips.append(None)  # stops the window search as a prepared clip would
                if one_at_a_time and not row.get("searched"):
                    save()
                    break
                continue
            state["clips"][key] = entry
            row["preparedFor"] = _prepare_key(a, row)
            state["failures"].pop(key, None)
            clips.append(state["clips"][key])
            fitting.append(key)
            if one_at_a_time and not row.get("searched"):
                save()
                break
        except (ClientError, OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
            if resources.is_out_of_memory(exc):  # says nothing about this video: stop, do not try a worse one
                save()
                raise
            # One bad source must not end the batch; it is retried on the next invocation.
            state["failures"][key] = f"{type(exc).__name__}: {exc}"
            state["clips"].pop(key, None)
            if phase:
                row["asked"] = {"run": a.run, "rejected": state["failures"][key]}
            print(f"candidate {key} failed: {exc}", file=sys.stderr)
        save()
    if ahead and not clips and state["more"]:
        a.pending = True
    state["fitting"] = fitting
    save()
    return contract, [clip for clip in clips if clip]


def command(a: argparse.Namespace) -> int:
    # a plan's child (``prepared_only``) uses the placement its batch made
    placed = not a.prepared_only and first_card_server(a)[0]
    a.placed = placed
    needs_model = not (a.prepared_only and a.defer_review or a.accept_no_visual_review and a.video)
    times = resources.collect_times()
    try:
        # alone, nothing asks while the cards compute, so a placed run needs no second server
        with serving(a.llama_url) if needs_model and not placed else contextlib.nullcontext():
            return _generate(a)
    except ClientError as exc:
        print(f"vision model unavailable: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    except RuntimeError as exc:
        if not resources.is_out_of_memory(exc):
            raise
        print(f"out of GPU memory, no video was judged; run again: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    finally:
        save_times(a.out_dir, times)


def _generate(a: argparse.Namespace) -> int:
    """Prepare and fit; a rejected fit searches another window, unless the batch launcher owns preparation."""
    if not a.prepared_only and not getattr(a, "run", None):
        a.run = f"{os.getpid()}-{time.time_ns()}"
    code = None
    while True:
        outcome, rejected = _attempt(a)
        if outcome is None:
            return code  # no further window: the last rejection stands
        code = outcome
        if not rejected:
            if code == EXIT_OK:
                record_path_report(a.out_dir)
            return code
        _reject_windows(a, rejected)
        if a.prepared_only:
            return code


def _attempt(a: argparse.Namespace) -> tuple[int | None, str]:
    """(exit code, why the fitted windows were rejected). The code is None when nothing was left to fit."""
    retried = fit_rejections(a.out_dir) > 0 and not a.prepared_only
    backends: dict = {}
    try:
        contract, clips = _prepare_in_turns(a, backends) if getattr(a, "placed", False) else prepare(a, backends)
    except (OSError, ValueError, KeyError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE, ""
    finally:
        close_backends(backends)  # release GPU memory before the CPU stages
    if not clips:
        _no_source(a.out_dir / STATE)
        return None if retried else EXIT_REJECTED, ""
    trials = _trials(a.out_dir / STATE, clips)
    # fitting needs no card, so the model is back on the first one for the output review
    with model_server(a) if getattr(a, "placed", False) else contextlib.nullcontext():
        return _in_order(a, contract, trials) if trials else _fit(a, contract, clips)


def _prepare_in_turns(a: argparse.Namespace, backends: dict) -> tuple[dict, list[dict]]:
    """``prepare`` with the model and the card stages taking turns on the first card."""
    try:
        for _ in range(MAX_ALTERNATIVES + 1 + len(a.video or ())):  # one round per further window at most
            close_backends(backends)
            a.phase = "detect"
            prepare(a, backends)
            a.phase = "ask"
            with model_server(a), resources.placed(detector=beside_model()):
                contract, clips = prepare(a, backends)
            close_backends(backends)
            if a.waiting:
                a.phase = "compute"
                contract, clips = prepare(a, backends)
            if not a.pending:
                break
        return contract, clips
    finally:
        a.phase = None


def _trials(path: Path, clips: list[dict]) -> list[tuple[str, dict]]:
    """(window key, clip) in the order tried when several windows await a verdict one by one, else nothing."""
    state = json.loads(path.read_text())
    keys = {entry["registration_path"]: key for key, entry in state["clips"].items()}
    ordered = {f"{row['id']}@{row['start']}" for row in state["selected"] if row.get("searched") or row.get("ordered")}
    trials = [(keys.get(clip["registration_path"]), clip) for clip in clips]
    return trials if len(trials) > 1 and all(key in ordered for key, _ in trials) else []


def _in_order(a, contract: dict, trials: list) -> tuple[int, str]:
    """The verdict of fitting one window at a time, with the fits themselves made side by side first."""
    _run_stages(a, [clip for _, clip in trials])  # fills the stage cache only; its winner is not read
    for n, (key, clip) in enumerate(trials):
        later = [other for other, _ in trials[n + 1:]]
        code, rejected = _fit(a, contract, [clip], later)
        if not rejected:
            if code == EXIT_OK and not a.defer_review:  # accepted: the windows after it were never needed
                _forget(a.out_dir / STATE, later)
            return code, ""
        _reject_windows(a, rejected, [key])
    return code, rejected


def _forget(path: Path, keys: list[str]) -> None:
    state = json.loads(path.read_text())
    position = min((n for n, row in enumerate(state["selected"]) if f"{row['id']}@{row['start']}" in keys),
                   default=None)
    if position is None:
        return
    for row in state["selected"][position:]:  # a later window that failed to prepare goes too
        key = f"{row['id']}@{row['start']}"
        state["clips"].pop(key, None)
        state["failures"].pop(key, None)
    del state["selected"][position:]
    _save_state(path, state)


def _run_stages(a, clips: list[dict], *extra: str) -> int:
    manifest = a.out_dir / "clips.json"
    manifest.write_text(json.dumps(clips, indent=2), encoding="utf-8")
    from .__main__ import main
    return main(["run", "--clips-json", str(manifest), "--cache-dir", str(a.out_dir / "cache"),
                 "--out-dir", str(a.out_dir / "output"), "--cycles", str(a.cycles), "--motion", a.motion, *extra])


MEASURED_CONTRACT = "contract.measured.json"


def _posture_checked(contract: dict, registration: Path) -> dict:
    """``contract`` checked against the start and end posture in the cut's 2D track, before anything costly."""
    pose = json.loads(Path(registration).read_text())["pose"]
    return movement.check_posture(contract, pose["frames"], pose["imageWidth"] / pose["imageHeight"])


def _measured(a, contract: dict, clips: list[dict]) -> tuple[Path, dict, list[dict]]:
    """The contract with the regions the selected cut moves, its file, and ``clips`` pointing at it."""
    pose = json.loads(Path(clips[0]["registration_path"]).read_text())["pose"]
    frames, aspect = pose["frames"], pose["imageWidth"] / pose["imageHeight"]
    updated = contract if contract.get("completionMode") == "stable_hold" else \
        movement.apply(contract, movement.measure(frames, aspect), movement.hand_travel(frames, aspect))
    updated = _posture_checked(updated, clips[0]["registration_path"])
    for note in movement.posture_notes(updated):
        print(note, file=sys.stderr)
    path = a.out_dir / MEASURED_CONTRACT
    path.write_text(json.dumps(updated, indent=2), encoding="utf-8")
    declared, moving = contract.get("primaryMovingRegions"), updated.get("primaryMovingRegions")
    if moving != declared:
        print(f"moving regions measured from the cut: {moving} (definition said {declared})", file=sys.stderr)
    return path, updated, [{**clip, "contract_path": str(path.resolve())} for clip in clips]


def _fit(a, contract: dict, clips: list[dict], unused: list[str] = ()) -> tuple[int, str]:
    """Fit ``clips``, then review and package the winner; ``unused`` windows do not speak for this verdict."""
    path, contract, clips = _measured(a, contract, clips)
    package = [] if a.no_package else ["--package", str(path), "--role", a.role]
    output = a.out_dir / "output"
    if a.accept_no_visual_review:
        code = _run_stages(a, clips, *package, *(["--accept-no-visual-review"] if package else []))
        if code == EXIT_OK:
            record_gap(output, REVIEW_SKIPPED)
        return code, fit_failure(a.out_dir / "output") if code == EXIT_REJECTED else ""
    code = _run_stages(a, clips)
    if code != EXIT_OK or a.defer_review:
        return code, fit_failure(a.out_dir / "output") if code == EXIT_REJECTED else ""
    videos = sorted((a.out_dir / "candidates-input").glob("*/*.mp4"))
    rows = json.loads((a.out_dir / STATE).read_text())["selected"]
    unused = {*unused, *json.loads((a.out_dir / STATE).read_text()).get("fitRejected", {})}
    measured = any(row.get("completeness") == "measured" for row in rows
                   if f"{row['id']}@{row['start']}" not in unused)
    gaps = [MEASURED_COMPLETENESS] if measured else []
    with resources.timed("final_review"):
        reason = review_winner(output, videos, contract, a.three_module, a.llama_url)
    if reason:
        print(reason, file=sys.stderr)
        # a review that could not run says nothing about the window
        return EXIT_REJECTED, "" if reason.startswith(REVIEW_UNAVAILABLE) else reason
    if not package:
        return code, ""
    reviewed = [part for video in videos for part in ("--review-video", str(video))]
    reviewed += [part for gap in gaps for part in ("--known-gap", gap)]
    code = _run_stages(a, clips, *package, *reviewed)  # cached stages; only the packaging is new
    if code == EXIT_OK:
        for gap in gaps:
            record_gap(output, gap)
    if code == EXIT_OK and not current_review(output, videos, contract):
        print("packaged skeleton differs from the reviewed one", file=sys.stderr)
        return EXIT_REJECTED, ""
    return code, ""
