"""Opt-in ``generate-plan``: run ``generate`` for every exercise of a workout plan, then package the results.

With two cards and no server already running, the GPU work goes in phases so that the model and the card stages
take turns on the fast card: detection of the known windows, then all source and support questions, then (server
stopped) FECO and reconstruction while the CPU fits, then the output reviews. A second server of the same model
stays on the second card where memory allows: it only answers while the first is stopped, so each fit is reviewed
as it ends; without it, reviews wait for the last phase.
An exercise whose accepted window fails to reconstruct, or whose fit or output review is rejected, goes round again
with its next source, then with other windows (the same cap as for rejected sources).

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
import copy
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

from ..discovery.llama_server import default_url, serving
from ..discovery.definition import slug as definition_slug
from ..discovery.model import ClientError
from .. import resources
from ..implements import accessory_kind, equipment_kinds, primary_kind
from .emit import slugify
from .placement import beside_model, first_card_server, model_server, peer_server
from . import generate, offload, report
from .contracts_draft import draft_missing
from .generate import add_review_arguments, current_review
from .policy import EXIT_INTERRUPTED, EXIT_OK, EXIT_REJECTED, EXIT_USAGE
from .windows import MAX_ALTERNATIVES

STATUS, PACKAGE = "plan_status.json", "workout_plan_with_movements.json"
MOVEMENT_FORMAT, COMPRESSION = "wear_skeleton_json_v1", "gzip+base64"
REPOSITORY = Path(__file__).resolve().parents[2]
_RUNNING: set[subprocess.Popen] = set()
_STOPPING = threading.Event()


def register_parser(subparsers) -> None:
    parser = subparsers.add_parser("generate-plan", help="generate and package every exercise of a workout plan")
    parser.add_argument("--plan", required=True, type=Path, help="workout plan with exerciseDefinitions")
    parser.add_argument("--contracts-dir", type=Path,
                        help="approved contract JSON files; exercises without one are drafted and approved here")
    parser.add_argument("--video-map", type=Path,
                        help='JSON {exercise name: path | [paths] | {"video", "start", "end", "staticCamera"}}')
    parser.add_argument("--discover", action="store_true", help="search and download for exercises without a video")
    parser.add_argument("--candidates", type=int, help="accepted sources to reconstruct and rank per exercise")
    parser.add_argument("--accessory-map", type=Path, help="JSON {accessory id: geometry kind}")
    parser.add_argument("--acting-side-map", type=Path, help="JSON {exercise name: left|right}")
    parser.add_argument("--only", action="append", default=[], help="limit to these exercise names, ids or slugs")
    parser.add_argument("--timeout-s", type=float, default=3600.0, help="per exercise; the process group is killed")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--prepare-jobs", type=int, default=resources.batch_jobs()[0],
                        help="exercises prepared side by side; they share the GPU card and the vision server")
    parser.add_argument("--jobs", type=int, default=resources.batch_jobs()[1],
                        help="exercises fitting on the CPU at once")
    add_review_arguments(parser)
    parser.add_argument("--llama-url", default=default_url())
    parser.add_argument("--replace-movements", action="store_true", help="overwrite existing movement references")
    parser.add_argument("--report-dir", type=Path, help="write the workout_motion_generation progress files here")
    parser.add_argument("--run-id", default="", help="runId of the progress files")
    parser.add_argument("--incremental-package", type=Path, help="package rewritten after each completed exercise")
    parser.add_argument("--retained-only", action="store_true", help="generate nothing; package what already passed")
    parser.add_argument("--auto-variants", action="store_true",
                        help="automatically infer motionVariant specs for remaining incomplete exercises from completed bases")
    parser.add_argument("--out-dir", required=True, type=Path)


def selected_definitions(plan: dict, only: list[str]) -> list[dict]:
    """The plan's exercise definitions, limited to ``only`` (names, ids or slugs). Unknown entries are errors."""
    definitions = plan["exerciseDefinitions"]
    names = [d["name"] for d in definitions]
    if len(set(map(slugify, names))) != len(names):
        raise ValueError("exercise definition names must use distinct output slugs")
    if not only:
        chosen = definitions
    else:
        keys = {d["id"]: {d["id"], d["name"], definition_slug(d["name"])} for d in definitions}
        unknown = set(only) - set().union(*keys.values()) if keys else set(only)
        if unknown:
            raise ValueError(f"not in the plan: {', '.join(sorted(unknown))}")
        chosen = [d for d in definitions if keys[d["id"]] & set(only)]
    # Run base/core movements before declared motionVariant exercises so variants derive topologically.
    return sorted(chosen, key=lambda d: 1 if isinstance(d.get("motionVariant"), dict) else 0)


def _read(path: Path | None) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig")) if path else {}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_contracts(directory: Path) -> dict[str, tuple[bytes, dict]]:
    """Exercise name -> (canonical bytes, contract). Two different contracts for one name is an error."""
    found: dict[str, tuple[bytes, dict]] = {}
    for path in sorted(directory.glob("*.json")):
        doc = _read(path)
        if isinstance(doc, dict) and doc.get("status") == "pending_review":
            continue  # the review document ``definition draft`` writes beside its approved contract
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
    """Geometry kind per generic accessory. Known names are derived; the rest must be mapped."""
    kinds, missing = {}, []
    for item in contract["motionContext"].get("requiredAccessories", []):
        if item.get("type") != "ACCESSORY":
            continue
        kind = mapping.get(item["id"]) or accessory_kind(item.get("name"))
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
    kinds = ([primary_kind(primary)] if primary else []) + [
        accessories.get(x["id"], x["type"]) for x in contract["motionContext"].get("requiredAccessories", [])]
    try:
        equipment_kinds(kinds)
    except ValueError:
        return "unsupported", "equipment " + ", ".join(kinds), []
    arguments = [f"--accessory-kind={key}={value}" for key, value in accessories.items()]
    from ..contracts import normalize_hand_relationship
    if "DUMBBELL" in kinds and normalize_hand_relationship(contract.get("handRelationship"), contract) != "rigid_pair":
        side = maps["side"].get(name) or "auto"
        if side not in ("left", "right", "auto"):
            return "needs_input", "acting side", []
        arguments.append(f"--acting-side={side}")
    source = maps["video"].get(name)
    if source:
        row = {"video": source} if isinstance(source, (str, list)) else source
        videos = [Path(v) for v in (row["video"] if isinstance(row["video"], list) else [row["video"]])]
        if missing := [v for v in videos if not v.is_file()]:
            return "needs_input", f"missing video {missing[0]}", []
        arguments += ["--video", *(str(v.resolve()) for v in videos), "--start-s", str(row.get("start", 0)),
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
        return {"status": "failed", "reason": generate.no_good_video(folder) or f"generate exited {code}"}
    if not skeleton.is_file():
        return {"status": "failed", "reason": "no accepted skeleton"}
    if not skip_review:
        videos = sorted((folder / "candidates-input").glob("*/*.mp4"))
        measured = folder / generate.MEASURED_CONTRACT  # what the review judged
        if not current_review(folder / "output", videos, _read(measured) if measured.is_file() else contract):
            return {"status": "failed", "reason": "no current passing output review"}
    manifest = _read(folder / "output" / "v2_manifest.json")
    winner = manifest.get("winner") or {}
    return {"status": "completed", "reason": "", "skeleton": str(skeleton),
            "visualReview": "skipped" if skip_review else "passed",
            "skeletonSha256": _sha(skeleton.read_bytes()), "knownGaps": winner.get("knownGaps", [])}


def _still_complete(row: dict, identity: str, skip_review: bool) -> bool:
    path = Path(row.get("skeleton", ""))
    if (row.get("status") == "completed" and str(row.get("source") or "").startswith("derived:")
            and path.is_file() and _sha(path.read_bytes()) == row.get("skeletonSha256")):
        return True
    return (row.get("status") == "completed" and row.get("identity") == identity and path.is_file()
            and (skip_review or row.get("visualReview") == "passed")
            and _sha(path.read_bytes()) == row.get("skeletonSha256"))


def _apply_variants(plan: dict, rows: dict, a) -> int:
    """Derive any incomplete exercise declaring ``motionVariant`` whose completed base(s) exist."""
    from . import variants

    def load_base(base_id: str) -> tuple[dict, str]:
        row = rows.get(base_id) or {}
        if row.get("status") != "completed":
            raise KeyError(base_id)
        raw = Path(row["skeleton"]).read_bytes()
        return json.loads(raw), variants.sha256_bytes(raw)

    static_cache: dict[str, bool] = {}

    def is_static_base(base_id: str) -> bool:
        if base_id not in static_cache:
            try:
                pay, _ = load_base(base_id)
                static_cache[base_id] = variants.motion_span_m(pay) < 0.05
            except (KeyError, OSError, ValueError):
                static_cache[base_id] = False
        return static_cache[base_id]

    derived_total = 0
    while True:
        made = 0
        completed_defs = [
            d for d in (plan.get("exerciseDefinitions") or [])
            if (rows.get(d["id"]) or {}).get("status") == "completed"
        ]
        for definition in plan.get("exerciseDefinitions") or []:
            eid = definition["id"]
            cur = rows.get(eid) or {}
            if cur.get("status") == "completed":
                continue
            spec = definition.get("motionVariant")
            if not isinstance(spec, dict) and getattr(a, "auto_variants", False):
                spec = variants.infer_motion_variant(definition, completed_defs, is_static_base=is_static_base)
            if not isinstance(spec, dict):
                continue
            try:
                payload, metrics = variants.derive_variant(spec, load_base)
            except (KeyError, OSError, ValueError):
                continue
            slug = generate.slugify(definition["name"])
            dest = a.out_dir / slug / "output" / slug / "wear" / "skeleton.preview.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            raw = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
            dest.write_bytes(raw)
            prov = payload["provenance"]
            receipt = variants.build_variant_receipt(
                prov["kind"], prov["baseIds"], prov["baseSha256s"], dest, raw, metrics
            )
            rows[eid] = {**cur, "name": definition["name"], **receipt}
            made += 1
            derived_total += 1
            print(f"{definition['name']}: derived ({prov['kind']})", flush=True)
        if not made:
            break
    if derived_total:
        _write(a.out_dir / STATUS, rows)
    return derived_total


def _arguments(definition: dict, data: bytes, arguments: list[str], a) -> list[str]:
    """The ``generate`` command line of one exercise; the lane and its CPU process share it."""
    key = slugify(definition["name"])
    folder = a.out_dir / key
    folder.mkdir(parents=True, exist_ok=True)
    contract = folder / "contract.json"
    contract.write_bytes(data)
    return ["generate", "--exercise-key", key, "--name", definition["name"], "--contract", str(contract), *arguments,
            *(["--candidates", str(a.candidates)] if getattr(a, "candidates", None) else []),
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


def prepare_exercise(line: list[str], backends: dict, flags: dict | None = None) -> str:
    """Run the GPU part here. Empty when done, else why; the CPU process then uses whatever was prepared.

    ``flags`` holds the phase going in and receives ``waiting``/``pending`` coming out."""
    parser = argparse.ArgumentParser()
    generate.register_parser(parser.add_subparsers())
    ns = parser.parse_args(line)
    vars(ns).update(flags or {})
    try:
        with (ns.out_dir / "generate.log").open("a") as log, _logging_to(log):
            generate.prepare(ns, backends)
    except Exception as exc:  # one exercise must not end the batch
        return f"preparation failed: {type(exc).__name__}: {exc}"
    finally:
        if flags is not None:
            flags.update(waiting=getattr(ns, "waiting", False), pending=getattr(ns, "pending", False))
    return ""


def _child(definition: dict, line: list[str], a, *flags: str) -> int | None:
    folder = a.out_dir / slugify(definition["name"])
    (folder / generate.TIMINGS).unlink(missing_ok=True)  # a killed process must not leave an earlier one's
    command = [sys.executable, "-m", "exercise_motion_v2.orchestrate", *line, "--prepared-only", *flags]
    # Most exercises have fewer candidates than that, so shares overlap rather than leave cores idle.
    workers = os.environ.get("MWA_MOTION_WORKERS") or str(max(4, (os.cpu_count() or 2) // max(1, a.jobs)))
    # One thread per fit process: library thread pools on top of the workers would outnumber the cores.
    threads = {name: "1" for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")}
    return run_bounded(command, folder / "generate.log", a.timeout_s,
                       {**threads, **os.environ, "MWA_MOTION_WORKERS": workers})


def run_exercise(definition: dict, data: bytes, line: list[str], a) -> dict:
    key = slugify(definition["name"])
    folder = a.out_dir / key
    code = _child(definition, line, a)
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
        ref = {"movementId": f"exercise-motion:{definition_id}", "contentHash": _sha(data),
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
    """(workers, items) sharing one reconstruction model set; discovery workers overlap downloads and LLM calls."""
    groups: dict[tuple, list] = {}
    for item in queue:
        groups.setdefault(("--static-camera" in item[2], "--video" not in item[2]), []).append(item)
    return [(max(1, jobs), items) for (_, _), items in sorted(groups.items())]


def planned_loads(plan: dict) -> dict[str, list[str]]:
    """``generate`` load arguments per definition id, from its first weighted set and that equipment's bar."""
    bars = {e.get("id"): e.get("barWeight") for e in plan.get("equipments") or ()}
    loads: dict[str, list[str]] = {}

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            key, sets = node.get("exerciseDefinitionId"), node.get("sets")
            if key and key not in loads and isinstance(sets, list):
                weight = next((s["weight"] for s in sets if isinstance(s, dict) and s.get("weight")), None)
                if weight:
                    bar = bars.get(node.get("equipmentId"))
                    loads[key] = [f"--load-kg={weight}", *([f"--bar-kg={bar}"] if bar else [])]
            for value in node.values():
                walk(value)

    walk(plan)
    return loads


def _run_all(definitions: list[dict], contracts: dict, maps: dict, rows: dict, a, phased: bool = False,
             progress=lambda: None, running: str = "") -> None:
    queue = []
    for definition in definitions:
        key = definition["id"]
        data, contract = contracts.get(definition["name"], (b"", None))
        status, reason, arguments = preflight(definition, contract, a, maps)
        if contract is None:
            reason = maps.get("draft_errors", {}).get(key, reason)
        if status == "ready":
            arguments += maps.get("load", {}).get(key, [])
        identity = _sha(data + json.dumps(arguments).encode())
        previous = rows.get(key, {})
        if status == "ready" and _still_complete(previous, identity, a.accept_no_visual_review):
            previous["reused"] = True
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
    run = f"{os.getpid()}-{time.time_ns()}"
    lines: dict[str, list[str]] = {}
    spent: dict[str, dict] = {}
    problems: dict[str, str] = {}

    def update(key: str, values: dict) -> None:
        with lock:
            rows[key].update(values)
            _write(a.out_dir / STATUS, rows)
            progress()

    def add_times(key: str, times: dict) -> None:
        total = spent.setdefault(key, {})
        for name, value in times.items():
            total[name] = value if name.endswith("_card") else round(total.get(name, 0.0) + value, 3)

    retry: list = []
    refused: dict[str, int] = {}  # rejected windows of each exercise when its round began

    def report(definition, outcome) -> None:
        key = definition["id"]
        if outcome["status"] == "failed":
            folder = a.out_dir / slugify(definition["name"])
            if generate.fit_rejections(folder) > refused.get(key, 0):  # only ever a new window: this terminates
                refused[key] = generate.fit_rejections(folder)
                retry.append(key)
                return
            outcome["reason"] = generate.no_good_video(folder) or outcome["reason"]
        if problems.get(key) and outcome["status"] != "completed":
            outcome["reason"] = f"{outcome['reason']}; {problems[key]}"
        generate.save_times(a.out_dir / slugify(definition["name"]), spent.get(key, {}))
        update(key, {**outcome, "timings": spent.get(key, {})})
        print(f"{definition['name']}: {outcome['status']} {outcome['reason']}", flush=True)

    def add_child_times(definition) -> None:
        path = a.out_dir / slugify(definition["name"]) / generate.TIMINGS
        if path.is_file():
            add_times(definition["id"], _read(path))

    def finish(definition, data):
        started = time.monotonic()
        try:
            outcome = run_exercise(definition, data, lines[definition["id"]], a)
        except Exception as exc:
            outcome = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        add_child_times(definition)
        add_times(definition["id"], {"fit_review_package": time.monotonic() - started})
        report(definition, outcome)

    def fit(definition, data) -> bool:
        """The CPU stages alone; True when an accepted fit now awaits the review phase."""
        started = time.monotonic()
        try:
            code = _child(definition, lines[definition["id"]], a, "--defer-review")
            reason = "" if code == EXIT_OK else f"generate exited {code}"
        except Exception as exc:
            code, reason = EXIT_REJECTED, f"{type(exc).__name__}: {exc}"
        add_child_times(definition)
        add_times(definition["id"], {"fit": time.monotonic() - started})
        if code == EXIT_OK:
            return True
        status = "timeout" if code is None else "failed"
        report(definition, {"status": status, "reason": f"killed after {a.timeout_s:.0f} s" if code is None else reason})
        return False

    _write(a.out_dir / STATUS, rows)
    progress()
    backends: dict = {}
    _STOPPING.clear()
    pool = concurrent.futures.ThreadPoolExecutor(max(1, a.jobs))
    reviews = concurrent.futures.ThreadPoolExecutor(max(1, min(8, a.jobs)))
    pending: list = []
    fits: dict = {}
    overlap = False  # a peer server can review while the cards compute

    def review(item) -> None:
        pending.append(reviews.submit(finish, item[0], item[1]))

    def fit_item(item) -> bool:
        """Whether this fit still awaits its review phase."""
        if not fit(item[0], item[1]):
            return False
        if overlap:
            review(item)
        return not overlap

    starved: set = set()  # exercises whose preparation ran out of GPU memory

    def submit_fit(item) -> None:
        if item[0]["id"] in starved:
            return
        fits[pool.submit(fit_item, item)] = item

    def prepare(item, phase) -> dict:
        definition, data, arguments = item
        key = definition["id"]
        flags = {"phase": phase, "run": run} if phase else {"run": run}
        if _STOPPING.is_set():
            return flags
        times = resources.collect_times()
        starved.discard(key)
        update(key, {"status": "running"})
        lines[key] = _arguments(definition, data, arguments, a)
        with resources.timed("prepare"), resources.working_on(key):
            problems[key] = prepare_exercise(lines[key], backends, flags)
        add_times(key, times)
        if phase == "detect":
            return flags  # whatever failed, "ask" meets it again and reports it
        if resources.is_out_of_memory(RuntimeError(problems[key])):
            # fitting what an earlier run prepared could deliver a worse video
            starved.add(key)
            update(key, {"status": "failed", "reason": problems[key], "timings": spent.get(key, {})})
            print(f"{definition['name']}: failed {problems[key]}", flush=True)
            return {**flags, "waiting": False, "pending": False}
        if phase is None:
            pending.append(pool.submit(finish, definition, data))
        elif phase == "compute" and not flags.get("pending"):
            submit_fit(item)
        return flags

    def prepare_all(items: list, phase=None) -> list:
        """(item, flags) of every item, prepared side by side."""
        done = []
        for workers, group in _preparation_groups(items, a.prepare_jobs):
            preparing = concurrent.futures.ThreadPoolExecutor(workers)
            try:
                futures = [(item, preparing.submit(prepare, item, phase)) for item in group]
                done += [(item, future.result()) for item, future in futures]
            except BaseException:
                _STOPPING.set()
                preparing.shutdown(wait=True, cancel_futures=True)  # running GPU jobs end before models close
                raise
            preparing.shutdown()
            generate.close_backends(backends)  # the next group may need differently configured models
        return done

    def again() -> list:
        """The queued items whose windows were just rejected."""
        items = [item for item in queue if item[0]["id"] in retry]
        retry.clear()
        pending.clear()
        fits.clear()
        return items

    def in_phases(items: list) -> None:
        nonlocal overlap
        if not items:
            return
        generate.close_backends(backends)
        with peer_server(a, running) as overlap:
            waiting = items
            # One round per further window at most (given videos are among the arguments): no endless cycling.
            for _ in range(MAX_ALTERNATIVES + 1 + max(len(item[2]) for item in items)):
                if not waiting:
                    break
                generate.close_backends(backends)
                prepare_all(waiting, "detect")  # on the first card, before the model takes it
                generate.close_backends(backends)
                # What only a search with the model finds is detected on the second card, which it leaves free.
                with model_server(a), resources.placed(detector=beside_model()):
                    asked = prepare_all(waiting, "ask")
                for item, flags in asked:
                    if not (flags.get("waiting") or flags.get("pending")):  # nothing to compute or detect
                        submit_fit(item)
                ready = [item for item, flags in asked if flags.get("waiting")]
                resources.expect([item[0]["id"] for item in ready], ("feco", "gvhmr"))
                computed = prepare_all(ready, "compute")
                waiting = [item for item, flags in asked if flags.get("pending") and not flags.get("waiting")]
                waiting += [item for item, flags in computed if flags.get("pending")]
            for item in waiting:  # rounds used up; the CPU process reports why
                submit_fit(item)
            if not fits:
                return
            generate.close_backends(backends)
            with model_server(a):
                for future in concurrent.futures.as_completed(list(fits)):
                    if future.result():
                        review(fits[future])
                for future in list(pending):
                    future.result()

    def side_by_side(items: list) -> None:
        prepare_all(items)
        for future in pending:
            future.result()

    stderr, sys.stderr = sys.stderr, _PerThread(sys.stderr)
    try:
        items = queue
        while items:
            (in_phases if phased else side_by_side)(items)
            items = again()
    except BaseException:
        _STOPPING.set()
        pool.shutdown(wait=False, cancel_futures=True)
        reviews.shutdown(wait=False, cancel_futures=True)
        for process in list(_RUNNING):
            _kill(process)
        raise
    finally:
        sys.stderr = stderr
        generate.close_backends(backends)
        pool.shutdown()
        reviews.shutdown()


def _deliverable(definitions: list[dict], rows: dict, a) -> dict:
    """Status rows that may be attached: a row left over from an opted-out run is not once reviews are required."""
    return {d["id"]: rows[d["id"]] for d in definitions
            if d["id"] in rows and (a.accept_no_visual_review or rows[d["id"]].get("visualReview") == "passed")}


def command(a: argparse.Namespace) -> int:
    a.out_dir.mkdir(parents=True, exist_ok=True)
    try:
        plan = _read(a.plan)
        definitions = selected_definitions(plan, a.only)
        contracts = load_contracts(a.contracts_dir) if a.contracts_dir else {}
        maps = {"video": _read(a.video_map), "accessory": _read(a.accessory_map), "side": _read(a.acting_side_map),
                "load": planned_loads(plan)}
        rows = _read(a.out_dir / STATUS) if (a.out_dir / STATUS).exists() else {}
        lock = (a.out_dir / "plan.lock").open("w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        a.out_dir, a.three_module = a.out_dir.resolve(), a.three_module.resolve()
        for name in ("report_dir", "incremental_package"):
            if getattr(a, name):
                setattr(a, name, getattr(a, name).resolve())
        missing = [] if a.retained_only else generate.missing_assets(a.three_module, a.accept_no_visual_review)
        if missing:
            raise ValueError("missing before any work started: " + "; ".join(missing))
        os.chdir(REPOSITORY)  # the lane resolves relative model paths as the CPU processes do
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    def progress(outcome: str = "running") -> None:
        if a.report_dir:
            report.write(a.report_dir, a.run_id, outcome, report.entries(definitions, rows, a.out_dir))
        if a.incremental_package:
            enriched, _ = attach_movements(copy.deepcopy(plan), _deliverable(definitions, rows, a),
                                           a.replace_movements)
            a.incremental_package.parent.mkdir(parents=True, exist_ok=True)
            _write(a.incremental_package, enriched)

    with lock:
        try:
            _write(a.out_dir / STATUS, rows)  # the per-exercise fallback reads it, even when nothing runs
            if not a.retained_only:
                # One server for the whole batch; a fully resumed plan starts none it does not need.
                # A phased batch starts and stops its server itself, on the reconstruction card, so the model and
                # the card stages take turns there.
                phased, running = first_card_server(a)
                with offload.workers(), contextlib.nullcontext() if phased else serving(a.llama_url):
                    drafting = phased and any(d["name"] not in contracts for d in definitions)
                    # one server on the first card drafts every exercise, side by side
                    with model_server(a) if drafting else contextlib.nullcontext():
                        maps["draft_errors"] = draft_missing(plan, definitions, contracts, a)
                    _run_all(definitions, contracts, maps, rows, a, phased, progress, running)
            _apply_variants(plan, rows, a)
        except KeyboardInterrupt:
            progress("stopped")
            return EXIT_INTERRUPTED
        except (ClientError, OSError, ValueError, KeyError, RuntimeError) as exc:
            print(exc, file=sys.stderr)
            progress("failed")
            return EXIT_REJECTED
        selected = {d["id"]: rows[d["id"]] for d in definitions if d["id"] in rows}
        counts: dict[str, int] = {}
        for row in selected.values():
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        print(f"{len(definitions)} exercises: {counts}")
        progress("completed")
        enriched, attached = attach_movements(plan, _deliverable(definitions, rows, a), a.replace_movements)
        _write(a.out_dir / PACKAGE, enriched)
        print(f"wrote {a.out_dir / PACKAGE} with {len(attached)} movements")
    return EXIT_OK if counts.get("completed", 0) == len(definitions) else EXIT_REJECTED
