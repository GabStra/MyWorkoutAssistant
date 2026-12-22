"""Opt-in ``generate-plan``: run ``generate`` for every exercise of a workout plan, then package the results.

The launcher is the only GPU user: up to ``--prepare-jobs`` exercises are prepared side by side (frame cuts,
decoding and vision reviews overlap; detection, FECO and reconstruction take turns on the card, with one warm
model set), while up to ``--jobs`` already prepared exercises fit, review and package on the CPU, each in its own
process group so one failure or hang never ends the batch. ``plan_status.json`` records every outcome with its
stage wall times and drives resume. The package keeps the
app's wire format (``movementRef`` + ``exerciseMovements``) and only attaches runs that succeeded.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import contextlib
import fcntl
import gzip
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..discovery.llama_server import serving
from ..discovery.model import ClientError
from .. import resources
from ..implements import equipment_kinds
from .emit import slugify
from . import generate
from .generate import add_review_arguments, current_review
from .policy import EXIT_INTERRUPTED, EXIT_OK, EXIT_REJECTED, EXIT_USAGE

STATUS, PACKAGE = "plan_status.json", "workout_plan_with_movements.json"
MOVEMENT_FORMAT, COMPRESSION = "wear_skeleton_json_v1", "gzip+base64"
REPOSITORY = Path(__file__).resolve().parents[2]
_RUNNING: set[subprocess.Popen] = set()
_STOPPING = threading.Event()


def register_parser(subparsers) -> None:
    parser = subparsers.add_parser("generate-plan", help="generate and package every exercise of a workout plan")
    parser.add_argument("--plan", required=True, type=Path, help="workout plan with exerciseDefinitions")
    parser.add_argument("--contracts-dir", required=True, type=Path, help="approved contract JSON files")
    parser.add_argument("--video-map", type=Path,
                        help='JSON {exercise name: path | {"video", "start", "end", "staticCamera"}}')
    parser.add_argument("--discover", action="store_true", help="search and download for exercises without a video")
    parser.add_argument("--accessory-map", type=Path, help="JSON {accessory id: geometry kind}")
    parser.add_argument("--acting-side-map", type=Path, help="JSON {exercise name: left|right}")
    parser.add_argument("--only", action="append", default=[], help="limit to these exercise names")
    parser.add_argument("--timeout-s", type=float, default=3600.0, help="per exercise; the process group is killed")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--prepare-jobs", type=int, default=max(1, min(3, (os.cpu_count() or 4) // 8)),
                        help="exercises prepared side by side; they share the GPU card and the vision server")
    parser.add_argument("--jobs", type=int, default=max(1, min(4, (os.cpu_count() or 4) // 7)),
                        help="exercises fitting on the CPU at once")
    add_review_arguments(parser)
    parser.add_argument("--llama-url", default="http://127.0.0.1:8090")
    parser.add_argument("--replace-movements", action="store_true", help="overwrite existing movement references")
    parser.add_argument("--out-dir", required=True, type=Path)


def _read(path: Path | None) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig")) if path else {}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_contracts(directory: Path) -> dict[str, tuple[bytes, dict]]:
    """Exercise name -> (canonical bytes, contract). Two different contracts for one name is an error."""
    found: dict[str, tuple[bytes, dict]] = {}
    for path in sorted(directory.glob("*.json")):
        doc = _read(path)
        contract = doc.get("contract", doc) if isinstance(doc, dict) else None
        if not isinstance(contract, dict) or "motionContext" not in contract:
            continue
        data = json.dumps(contract, sort_keys=True).encode()
        name = contract["exerciseName"]
        if found.get(name, (data, None))[0] != data:
            raise ValueError(f"conflicting contracts for {name}")
        found[name] = (data, contract)
    return found


def _accessories(contract: dict, mapping: dict) -> tuple[dict[str, str], list[str]]:
    """Geometry kind per generic accessory. Only an accessory named a bench is derived; the rest must be mapped."""
    kinds, missing = {}, []
    for item in contract["motionContext"].get("requiredAccessories", []):
        if item.get("type") != "ACCESSORY":
            continue
        label = str(item.get("name", "")).lower()
        kind = mapping.get(item["id"]) or next(
            (kind for word, kind in (("bench", "BENCH"), ("rack", "RACK"), ("ring", "RINGS")) if word in label), None)
        if kind:
            kinds[item["id"]] = kind
        else:
            missing.append(f"{item.get('name')} ({item['id']})")
    return kinds, missing


def preflight(definition: dict, contract: dict | None, a, maps: dict) -> tuple[str, str, list[str]]:
    """(status, reason, generate arguments). Anything v2 cannot honour is reported before spending GPU time."""
    name = definition["name"]
    if contract is None:
        return "blocked", "no approved contract", []
    if contract.get("completionMode") not in ("return_to_start", "alternating_pair", "stable_hold"):
        return "unsupported", f"completion mode {contract.get('completionMode')}", []
    planned = (definition.get("motionContext") or {}).get("exerciseDefinition") or {}
    approved = contract["motionContext"]["exerciseDefinition"]
    if planned and planned.get("definingAction") != approved.get("definingAction"):
        return "blocked", "contract differs from the plan's definition", []
    accessories, missing = _accessories(contract, maps["accessory"])
    if missing:
        return "needs_input", "accessory geometry: " + ", ".join(missing), []
    primary = contract["motionContext"].get("primaryEquipment")
    kinds = ([primary["type"]] if primary else []) + [
        accessories.get(x["id"], x["type"]) for x in contract["motionContext"].get("requiredAccessories", [])]
    try:
        equipment_kinds(kinds)
    except ValueError:
        return "unsupported", "equipment " + ", ".join(kinds), []
    arguments = [f"--accessory-kind={key}={value}" for key, value in accessories.items()]
    if "DUMBBELL" in kinds:
        side = maps["side"].get(name)
        if side not in ("left", "right"):
            return "needs_input", "acting side", []
        arguments.append(f"--acting-side={side}")
    source = maps["video"].get(name)
    if source:
        row = {"video": source} if isinstance(source, str) else source
        video = Path(row["video"])
        if not video.is_file():
            return "needs_input", f"missing video {video}", []
        arguments += ["--video", str(video.resolve()), "--start-s", str(row.get("start", 0)),
                      "--end-s", str(row.get("end", 0))]
        if row.get("staticCamera"):
            arguments.append("--static-camera")
    elif not a.discover:
        return "needs_input", "no video; pass --video-map or --discover", []
    return "ready", "", arguments


def run_bounded(command: list[str], log: Path, timeout_s: float, env: dict | None = None) -> int | None:
    """Exit code, or None after killing the whole process group on timeout."""
    with log.open("ab") as stream:
        process = subprocess.Popen(command, cwd=REPOSITORY, stdout=stream, stderr=subprocess.STDOUT,
                                   start_new_session=True, env=env)
        _RUNNING.add(process)
        try:
            if _STOPPING.is_set():
                return None
            return process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return None
        finally:
            if process.poll() is None:
                _kill(process)
            _RUNNING.discard(process)


def _kill(process: subprocess.Popen) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
            process.wait(timeout=15)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


def _outcome(folder: Path, key: str, code: int, contract: dict, skip_review: bool) -> dict:
    skeleton = folder / "output" / slugify(key) / "wear" / "skeleton.preview.json"
    if code != EXIT_OK:
        return {"status": "failed", "reason": f"generate exited {code}"}
    if not skeleton.is_file():
        return {"status": "failed", "reason": "no accepted skeleton"}
    if not skip_review:
        videos = sorted((folder / "candidates-input").glob("*/*.mp4"))
        if not current_review(folder / "output", videos, contract):
            return {"status": "failed", "reason": "no current passing output review"}
    manifest = _read(folder / "output" / "v2_manifest.json")
    winner = manifest.get("winner") or {}
    return {"status": "completed", "reason": "", "skeleton": str(skeleton),
            "visualReview": "skipped" if skip_review else "passed",
            "skeletonSha256": _sha(skeleton.read_bytes()), "knownGaps": winner.get("knownGaps", [])}


def _still_complete(row: dict, identity: str, skip_review: bool) -> bool:
    path = Path(row.get("skeleton", ""))
    return (row.get("status") == "completed" and row.get("identity") == identity and path.is_file()
            and (skip_review or row.get("visualReview") == "passed")
            and _sha(path.read_bytes()) == row.get("skeletonSha256"))


def _arguments(definition: dict, data: bytes, arguments: list[str], a) -> list[str]:
    """The ``generate`` command line of one exercise; the lane and its CPU process share it."""
    key = slugify(definition["name"])
    folder = a.out_dir / key
    folder.mkdir(parents=True, exist_ok=True)
    contract = folder / "contract.json"
    contract.write_bytes(data)
    return ["generate", "--exercise-key", key, "--name", definition["name"], "--contract", str(contract), *arguments,
            "--out-dir", str(folder), "--llama-url", a.llama_url, "--three-module", str(a.three_module),
            *(["--accept-no-visual-review"] if a.accept_no_visual_review else [])]


class _PerThread:
    """``sys.stderr`` that writes to the log chosen by the calling thread (``redirect_stderr`` is process-wide)."""

    def __init__(self, default):
        self.default, self.local = default, threading.local()

    def write(self, text):
        return getattr(self.local, "stream", self.default).write(text)

    def flush(self):
        getattr(self.local, "stream", self.default).flush()

    def __getattr__(self, name):
        return getattr(self.default, name)


@contextlib.contextmanager
def _logging_to(log):
    if isinstance(sys.stderr, _PerThread):
        sys.stderr.local.stream = log
        try:
            yield
        finally:
            del sys.stderr.local.stream
    else:
        with contextlib.redirect_stderr(log):
            yield


def prepare_exercise(line: list[str], backends: dict) -> str:
    """Run the GPU part here. Empty when done, else why; the CPU process then uses whatever was prepared."""
    parser = argparse.ArgumentParser()
    generate.register_parser(parser.add_subparsers())
    ns = parser.parse_args(line)
    try:
        with (ns.out_dir / "generate.log").open("a") as log, _logging_to(log):
            generate.prepare(ns, backends)
    except Exception as exc:  # one exercise must not end the batch
        return f"preparation failed: {type(exc).__name__}: {exc}"
    return ""


def run_exercise(definition: dict, data: bytes, line: list[str], a) -> dict:
    key = slugify(definition["name"])
    folder = a.out_dir / key
    command = [sys.executable, "-m", "exercise_motion_v2.orchestrate", *line, "--prepared-only"]
    workers = os.environ.get("MWA_MOTION_WORKERS") or str(max(1, (os.cpu_count() or 2) // max(1, a.jobs)))
    code = run_bounded(command, folder / "generate.log", a.timeout_s, {**os.environ, "MWA_MOTION_WORKERS": workers})
    if code is None:
        return {"status": "timeout", "reason": f"killed after {a.timeout_s:.0f} s"}
    return _outcome(folder, key, code, json.loads(data), a.accept_no_visual_review)


def attach_movements(plan: dict, rows: dict[str, dict], replace_existing: bool) -> tuple[dict, list[str]]:
    """Return the enriched plan and the definition ids attached. Skeleton bytes are re-verified."""
    backups = {(b["movementRef"]["movementId"], b["movementRef"]["contentHash"]): b
               for b in plan.get("exerciseMovements") or []}
    refs = {}
    for definition_id, row in rows.items():
        if row.get("status") != "completed":
            continue
        data = Path(row["skeleton"]).read_bytes()
        if _sha(data) != row["skeletonSha256"]:
            raise ValueError(f"skeleton changed since it was accepted: {row['skeleton']}")
        ref = {"movementId": f"generated:{definition_id}", "contentHash": _sha(data),
               "format": MOVEMENT_FORMAT, "version": 1}
        refs[definition_id] = ref
        backups[(ref["movementId"], ref["contentHash"])] = {
            "movementRef": ref, "compression": COMPRESSION,
            "compressedJsonBase64": base64.b64encode(gzip.compress(data, mtime=0)).decode("ascii")}
    attached: set[str] = set()

    def walk(node, is_definition=False):
        if isinstance(node, list):
            for item in node:
                walk(item, is_definition)
        elif isinstance(node, dict):
            key = node.get("id") if is_definition else node.get("exerciseDefinitionId")
            if key in refs and (replace_existing or not node.get("movementRef")):
                node["movementRef"] = refs[key]
                attached.add(key)
            for name, value in node.items():
                if name != "exerciseMovements":
                    walk(value, name == "exerciseDefinitions")

    walk(plan)
    used = set()

    def collect(node):
        if isinstance(node, list):
            for item in node:
                collect(item)
        elif isinstance(node, dict):
            ref = node.get("movementRef")
            if isinstance(ref, dict):
                used.add((ref.get("movementId"), ref.get("contentHash")))
            for name, value in node.items():
                if name != "exerciseMovements":
                    collect(value)

    collect(plan)
    plan["exerciseMovements"] = [backup for key, backup in backups.items() if key in used]
    return plan, sorted(attached)


def _write(path: Path, document: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _preparation_groups(queue: list, jobs: int) -> list[tuple[int, list]]:
    """(workers, items) sharing one reconstruction model set; discovery loads its own detector, so runs alone."""
    groups: dict[tuple, list] = {}
    for item in queue:
        groups.setdefault(("--static-camera" in item[2], "--video" not in item[2]), []).append(item)
    return [(1 if discovering else max(1, jobs), items) for (_, discovering), items in sorted(groups.items())]


def _run_all(definitions: list[dict], contracts: dict, maps: dict, rows: dict, a) -> None:
    queue = []
    for definition in definitions:
        key = definition["id"]
        data, contract = contracts.get(definition["name"], (b"", None))
        status, reason, arguments = preflight(definition, contract, a, maps)
        identity = _sha(data + json.dumps(arguments).encode())
        previous = rows.get(key, {})
        if status == "ready" and _still_complete(previous, identity, a.accept_no_visual_review):
            continue
        same_failure = previous.get("identity") == identity and previous.get("status") in ("failed", "timeout")
        if status == "ready" and same_failure and not a.retry_failed:
            continue
        rows[key] = {"name": definition["name"], "identity": identity, "status": status, "reason": reason}
        if status == "ready":
            rows[key]["status"] = "queued"
            queue.append((definition, data, arguments))
        else:
            print(f"{definition['name']}: {status} {reason}", flush=True)
    lock = threading.Lock()

    def update(key: str, values: dict) -> None:
        with lock:
            rows[key].update(values)
            _write(a.out_dir / STATUS, rows)

    def finish(definition, data, line, problem, times):
        started = time.monotonic()
        try:
            outcome = run_exercise(definition, data, line, a)
        except Exception as exc:
            outcome = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        if problem and outcome["status"] != "completed":
            outcome["reason"] = f"{outcome['reason']}; {problem}"
        outcome["timings"] = {**times, "fit_review_package": round(time.monotonic() - started, 3)}
        update(definition["id"], outcome)
        print(f"{definition['name']}: {outcome['status']} {outcome['reason']}", flush=True)

    _write(a.out_dir / STATUS, rows)
    backends: dict = {}
    _STOPPING.clear()
    pool = concurrent.futures.ThreadPoolExecutor(max(1, a.jobs))
    pending: list = []

    def prepare(definition, data, arguments):
        if _STOPPING.is_set():
            return
        times = resources.collect_times()
        update(definition["id"], {"status": "running"})
        line = _arguments(definition, data, arguments, a)
        with resources.timed("prepare"):
            problem = prepare_exercise(line, backends)
        pending.append(pool.submit(finish, definition, data, line, problem, dict(times)))

    stderr, sys.stderr = sys.stderr, _PerThread(sys.stderr)
    preparing = None
    try:
        for workers, group in _preparation_groups(queue, a.prepare_jobs):
            preparing = concurrent.futures.ThreadPoolExecutor(workers)
            for future in [preparing.submit(prepare, *item) for item in group]:
                future.result()
            preparing.shutdown()
            generate.close_backends(backends)  # the next group may need differently configured models
        for future in pending:
            future.result()
    except BaseException:
        _STOPPING.set()
        if preparing:
            preparing.shutdown(wait=True, cancel_futures=True)  # running GPU jobs end before models close
        pool.shutdown(wait=False, cancel_futures=True)
        for process in list(_RUNNING):
            _kill(process)
        raise
    finally:
        sys.stderr = stderr
        generate.close_backends(backends)
        pool.shutdown()


def command(a: argparse.Namespace) -> int:
    a.out_dir.mkdir(parents=True, exist_ok=True)
    try:
        plan = _read(a.plan)
        definitions = [d for d in plan["exerciseDefinitions"] if not a.only or d["name"] in a.only]
        unknown = set(a.only) - {d["name"] for d in definitions}
        if unknown:
            raise ValueError(f"not in the plan: {', '.join(sorted(unknown))}")
        contracts = load_contracts(a.contracts_dir)
        maps = {"video": _read(a.video_map), "accessory": _read(a.accessory_map), "side": _read(a.acting_side_map)}
        rows = _read(a.out_dir / STATUS) if (a.out_dir / STATUS).exists() else {}
        lock = (a.out_dir / "plan.lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        a.out_dir, a.three_module = a.out_dir.resolve(), a.three_module.resolve()
        os.chdir(REPOSITORY)  # the lane resolves relative model paths as the CPU processes do
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    with lock:
        try:
            # One server for the whole batch; a fully resumed plan starts none it does not need.
            with serving(a.llama_url):
                _run_all(definitions, contracts, maps, rows, a)
        except KeyboardInterrupt:
            return EXIT_INTERRUPTED
        except (ClientError, OSError, ValueError, KeyError, RuntimeError) as exc:
            print(exc, file=sys.stderr)
            return EXIT_REJECTED
        selected = {d["id"]: rows[d["id"]] for d in definitions if d["id"] in rows}
        counts: dict[str, int] = {}
        for row in selected.values():
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        print(f"{len(definitions)} exercises: {counts}")
        # A row left over from an opted-out run is not attached once reviews are required again.
        if not a.accept_no_visual_review:
            selected = {k: v for k, v in selected.items() if v.get("visualReview") == "passed"}
        enriched, attached = attach_movements(plan, selected, a.replace_movements)
        _write(a.out_dir / PACKAGE, enriched)
        print(f"wrote {a.out_dir / PACKAGE} with {len(attached)} movements")
    return EXIT_OK if counts.get("completed", 0) == len(definitions) else EXIT_REJECTED
