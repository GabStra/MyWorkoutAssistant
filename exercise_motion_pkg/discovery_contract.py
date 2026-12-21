"""Exercise definitions, motion contract fields and source video preparation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from exercise_motion_pkg.ffmpeg_utils import ffmpeg_location_for_ytdlp
from exercise_motion_pkg.target_motion import (
    normalize_observable_motion_regions, normalize_observable_motion_spec,
)
from exercise_motion_pkg.youtube_sanitization import sanitize_downloaded_video
from functools import lru_cache
from pathlib import Path
from typing import Any


EXERCISE_MOTION_CONTRACT_TEXT_LIMIT = 1400
YOUTUBE_REMOTE_COMPONENTS = ("ejs:github",)
YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS: tuple[str | None, ...] = (
    "android_vr",
    "web_embedded",
    "tv",
    None,
)
LOW_RES_VIDEO_ONLY_FORMAT = (
    "bestvideo[height<=360][ext=mp4][protocol^=http][vcodec!=none]/"
    "bestvideo[height<=360][ext=mp4][protocol^=https][vcodec!=none]/"
    "bestvideo[height<=360][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=360][vcodec!=none]/"
    "bestvideo[height<=480][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=480][vcodec!=none]/"
    "worst[height<=480][ext=mp4][vcodec!=none]/"
    "worst[height<=480][vcodec!=none]/"
    "worst[ext=mp4][vcodec!=none]/"
    "worst[vcodec!=none]/worst"
)
LOW_RES_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=360][ext=mp4][vcodec!=none]/"
    "best[height<=480][ext=mp4][vcodec!=none]/"
    "worst[height<=480][ext=mp4][vcodec!=none]/"
    "worst[ext=mp4][vcodec!=none]/"
    "worst[vcodec!=none]/worst"
)
RECONSTRUCTION_VIDEO_FORMAT = (
    "bestvideo[height<=480][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=480][vcodec!=none]/"
    "bestvideo[height<=720][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=720][vcodec!=none]/"
    "bestvideo[ext=mp4][vcodec!=none]/bestvideo[vcodec!=none]/best"
)
RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=480][ext=mp4][vcodec!=none]/"
    "best[height<=480][vcodec!=none]/"
    "best[height<=720][ext=mp4][vcodec!=none]/"
    "best[ext=mp4][vcodec!=none]/best[vcodec!=none]/best"
)
HIGH_RES_RECONSTRUCTION_VIDEO_FORMAT = (
    "bestvideo[height<=720][ext=mp4][vcodec!=none]/"
    "bestvideo[height<=720][vcodec!=none]/"
    "bestvideo[ext=mp4][vcodec!=none]/bestvideo[vcodec!=none]/best"
)
HIGH_RES_RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT = (
    "best[height<=720][ext=mp4][vcodec!=none]/"
    "best[height<=720][vcodec!=none]/"
    "best[ext=mp4][vcodec!=none]/best[vcodec!=none]/best"
)
YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS = 60 * 60
YOUTUBE_RATE_LIMIT_MARKER_ENV = "MWA_YOUTUBE_RATE_LIMIT_MARKER_PATH"


def youtube_rate_limit_marker_path() -> Path:
    configured = os.environ.get(YOUTUBE_RATE_LIMIT_MARKER_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(tempfile.gettempdir()) / "myworkoutassistant-youtube-rate-limit.json"


def record_youtube_rate_limit(*, message: str) -> None:
    marker_path = youtube_rate_limit_marker_path()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "detectedAtEpochSeconds": time.time(),
        "message": truncate_text(message, 400),
    }
    temporary_path = marker_path.with_name(
        f"{marker_path.name}.{os.getpid()}.{time.time_ns()}.tmp"
    )
    temporary_path.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temporary_path, marker_path)


def raise_if_youtube_rate_limit_cooldown_active() -> None:
    marker_path = youtube_rate_limit_marker_path()
    try:
        payload = json.loads(marker_path.read_text(encoding="utf-8"))
        detected_at = float(payload["detectedAtEpochSeconds"])
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return
    elapsed_seconds = max(0.0, time.time() - detected_at)
    if elapsed_seconds >= YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS:
        marker_path.unlink(missing_ok=True)
        return
    remaining_seconds = max(1, int(YOUTUBE_RATE_LIMIT_COOLDOWN_SECONDS - elapsed_seconds))
    raise RuntimeError(
        "YouTube requests are paused by the shared rate-limit circuit breaker "
        f"for approximately {remaining_seconds} more second(s)."
    )


def youtube_failure_is_rate_limited(message: str) -> bool:
    normalized = str(message).casefold()
    return any(
        marker in normalized
        for marker in (
            "rate-limited by youtube",
            "rate limited by youtube",
            "too many requests",
            "http error 429",
            "shared rate-limit circuit breaker",
        )
    )


def youtube_cookie_failure_allows_anonymous_retry(message: str) -> bool:
    normalized = str(message).casefold()
    return any(
        marker in normalized
        for marker in (
            "cookies are no longer valid",
            "cookies have expired",
            "invalid cookies",
            "cookie authentication failed",
            "account cookies are no longer valid",
            "http error 403",
        )
    ) or youtube_failure_is_rate_limited(message)


def youtube_failure_is_forbidden(message: str) -> bool:
    return "http error 403" in str(message).casefold()


@lru_cache(maxsize=1)
def _youtube_ipv4_fallback() -> bool:
    """Avoid exhausting the search deadline on unreachable AAAA records."""
    import socket
    try:
        addresses = socket.getaddrinfo("www.youtube.com", 443, type=socket.SOCK_STREAM)
        first = {}
        for family, _, _, _, address in addresses:
            first.setdefault(family, address)
        if socket.AF_INET6 not in first or socket.AF_INET not in first:
            return False
        for family in (socket.AF_INET6, socket.AF_INET):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    probe.settimeout(1.0)
                    probe.connect(first[family])
                return family == socket.AF_INET
            except OSError:
                continue
    except OSError:
        pass
    return False


def download_youtube(
    url: str,
    output_dir: Path,
    cookies_path: Path | None = None,
    *,
    prefer_high_resolution: bool = False,
) -> Path:
    raise_if_youtube_rate_limit_cooldown_active()
    resolved_cookies_path: Path | None = None
    if cookies_path is not None:
        resolved_cookies_path = cookies_path.expanduser().resolve()
        if not resolved_cookies_path.exists():
            raise FileNotFoundError(f"YouTube cookies file not found: {resolved_cookies_path}")
    try:
        from yt_dlp import YoutubeDL  # type: ignore
        from yt_dlp.utils import DownloadError  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "yt-dlp is required for YouTube downloads. Install with: pip install .[motion]"
        ) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    use_cookies = resolved_cookies_path is not None
    use_progressive_format = False
    for attempt_index, player_client in enumerate(YOUTUBE_FULL_DOWNLOAD_CLIENT_ATTEMPTS, start=1):
        while True:
            remove_incomplete_youtube_downloads(output_dir)
            attempt_cookies = isolated_youtube_cookie_copy(
                resolved_cookies_path if use_cookies else None,
                output_dir=output_dir,
                attempt_index=attempt_index,
            )
            options = build_youtube_download_options(
                outtmpl=str(output_dir / "source.%(ext)s"),
                quiet=False,
                noprogress=False,
                retries=1,
                preview=False,
                cookies_path=attempt_cookies,
                format_selector=(
                    (
                        HIGH_RES_RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT
                        if prefer_high_resolution
                        else RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT
                    )
                    if use_progressive_format
                    else (
                        HIGH_RES_RECONSTRUCTION_VIDEO_FORMAT
                        if prefer_high_resolution
                        else RECONSTRUCTION_VIDEO_FORMAT
                    )
                ),
            )
            if _youtube_ipv4_fallback():
                options["source_address"] = "0.0.0.0"
            extractor_args = youtube_player_client_extractor_args(player_client)
            if extractor_args is not None:
                options["extractor_args"] = extractor_args
            attempt_label = player_client or "automatic"
            auth_label = "cookies" if attempt_cookies is not None else "anonymous"
            print(
                f"[youtube] full download attempt {attempt_index}: "
                f"client={attempt_label}, auth={auth_label}",
                flush=True,
            )
            try:
                try:
                    with YoutubeDL(options) as ydl:
                        info = ydl.extract_info(url, download=True)
                        downloaded = Path(ydl.prepare_filename(info))
                    resolved_download = find_completed_youtube_download(downloaded)
                    if resolved_download is not None:
                        return sanitize_downloaded_video(resolved_download)
                    failures.append(
                        f"client={attempt_label}, auth={auth_label}: "
                        "download completed without an output file"
                    )
                except DownloadError as exc:
                    failure_message = str(exc)
                    failures.append(
                        f"client={attempt_label}, auth={auth_label}: "
                        f"{truncate_text(failure_message, 300)}"
                    )
                    if attempt_cookies is not None and youtube_cookie_failure_allows_anonymous_retry(
                        failure_message
                    ):
                        use_cookies = False
                        print(
                            "[youtube] cookie-authenticated download failed; retrying public access "
                            "without cookies",
                            flush=True,
                        )
                        continue
                    if (
                        attempt_cookies is None
                        and not use_progressive_format
                        and youtube_failure_is_forbidden(failure_message)
                    ):
                        use_progressive_format = True
                        print(
                            "[youtube] video-only download was forbidden; retrying a progressive "
                            "public stream",
                            flush=True,
                        )
                        continue
                    if youtube_failure_is_rate_limited(failure_message):
                        record_youtube_rate_limit(message=failure_message)
                        raise RuntimeError(
                            "YouTube download stopped because the current session is rate-limited; "
                            "retrying alternate player clients would only extend the cooldown."
                        ) from exc
                    print(
                        f"[youtube] full download attempt {attempt_index} failed; "
                        "re-extracting with another client",
                        flush=True,
                    )
            finally:
                if attempt_cookies is not None:
                    attempt_cookies.unlink(missing_ok=True)
            break
    raise RuntimeError(
        "YouTube full download failed after fresh client fallbacks: " + " | ".join(failures)
    )


def isolated_youtube_cookie_copy(
    cookies_path: Path | None,
    *,
    output_dir: Path,
    attempt_index: int,
) -> Path | None:
    if cookies_path is None:
        return None
    isolated_path = output_dir / f".youtube-cookies-attempt-{attempt_index}.txt"
    shutil.copy2(cookies_path, isolated_path)
    return isolated_path


def remove_incomplete_youtube_downloads(output_dir: Path) -> None:
    for candidate in output_dir.glob("source.*"):
        if candidate.is_file():
            candidate.unlink(missing_ok=True)


def find_completed_youtube_download(downloaded: Path) -> Path | None:
    if downloaded.exists() and downloaded.stat().st_size > 0:
        return downloaded
    for extension in (".mp4", ".mkv", ".webm", ".mov"):
        candidate = Path(os.path.splitext(str(downloaded))[0] + extension)
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return None


def youtube_player_client_extractor_args(player_client: str | None) -> dict[str, Any] | None:
    if not player_client:
        return None
    return {"youtube": {"player_client": [player_client]}}


def youtube_node_runtime() -> str | None:
    # yt-dlp enables Deno by default, but needs explicit Node selection.
    return None if shutil.which("deno") else shutil.which("node")


def build_youtube_download_options(
    *,
    outtmpl: str,
    quiet: bool,
    noprogress: bool,
    retries: int,
    cookies_path: Path | None = None,
    preview: bool = False,
    format_selector: str | None = None,
) -> dict[str, Any]:
    ffmpeg_location = ffmpeg_location_for_ytdlp()
    ffmpeg_available = ffmpeg_location is not None
    remote_components = list(YOUTUBE_REMOTE_COMPONENTS)
    if preview:
        if ffmpeg_available:
            options = {
                "format": format_selector or LOW_RES_VIDEO_ONLY_FORMAT,
                "outtmpl": outtmpl,
                "quiet": quiet,
                "noprogress": noprogress,
                "noplaylist": True,
                "retries": retries,
                "remote_components": remote_components,
            }
        else:
            options = {
                "format": LOW_RES_PROGRESSIVE_VIDEO_FORMAT,
                "outtmpl": outtmpl,
                "quiet": quiet,
                "noprogress": noprogress,
                "noplaylist": True,
                "retries": retries,
                "remote_components": remote_components,
            }
    elif ffmpeg_available:
        options = {
            "format": format_selector or RECONSTRUCTION_VIDEO_FORMAT,
            "outtmpl": outtmpl,
            "quiet": quiet,
            "noprogress": noprogress,
            "noplaylist": True,
            "retries": retries,
            "merge_output_format": "mp4",
            "remote_components": remote_components,
        }
    else:
        options = {
            "format": RECONSTRUCTION_PROGRESSIVE_VIDEO_FORMAT,
            "outtmpl": outtmpl,
            "quiet": quiet,
            "noprogress": noprogress,
            "noplaylist": True,
            "retries": retries,
            "remote_components": remote_components,
        }
    if cookies_path is not None:
        options["cookiefile"] = str(cookies_path)
    if ffmpeg_location is not None:
        options["ffmpeg_location"] = ffmpeg_location
    if node_path := youtube_node_runtime():
        options["js_runtimes"] = {"node": {"path": node_path}}
    return options


@dataclass(frozen=True)
class ExerciseEntry:
    exercise_id: str
    name: str
    slug: str
    source_name: str | None = None
    equipment_qualified_name: str | None = None
    name_rewrite_reason: str | None = None
    motion_context: dict[str, Any] = field(default_factory=dict)

    @property
    def name_was_rewritten(self) -> bool:
        return bool(self.name_rewrite_reason)


REST_COMPONENT_TYPES = {"rest", "recovery", "break"}
NON_MOTION_EXERCISE_TYPES = {"countdown"}
EQUIPMENT_COLLECTION_KEYS = {
    "equipment",
    "equipments",
    "availableequipment",
    "availableequipments",
    "equipmentlist",
    "accessoryequipment",
    "accessoryequipments",
    "accessories",
}
EQUIPMENT_PREFIX_BY_TYPE = {
    "barbell": "Barbell",
    "olympicbarbell": "Barbell",
    "ezbar": "EZ Bar",
    "ezcurlbar": "EZ Bar",
    "dumbbell": "Dumbbell",
    "dumbbells": "Dumbbell",
    "kettlebell": "Kettlebell",
    "kettlebells": "Kettlebell",
    "cable": "Cable",
    "cables": "Cable",
    "plateloadedcable": "Cable",
    "machine": "Machine",
    "smithmachine": "Smith Machine",
    "trapbar": "Trap Bar",
    "hexbar": "Trap Bar",
    "resistanceband": "Band",
    "resistancebands": "Band",
    "band": "Band",
    "bands": "Band",
    "weightvest": "Weighted",
    "weightedvest": "Weighted",
}
BODYWEIGHT_EQUIPMENT_NAMES = {
    "bodyweight",
    "body weight",
    "none",
    "no equipment",
    "unloaded",
}


def load_workout_plan_exercises(
    plan_path: Path,
    *,
    include_disabled: bool = False,
    equipment_path: Path | None = None,
) -> list[ExerciseEntry]:
    payload = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    equipment_payload = (
        json.loads(equipment_path.read_text(encoding="utf-8-sig"))
        if equipment_path is not None
        else None
    )
    return extract_workout_plan_exercises(
        payload,
        include_disabled=include_disabled,
        equipment_payload=equipment_payload,
    )


def extract_workout_plan_exercises(
    payload: Any,
    *,
    include_disabled: bool = False,
    equipment_payload: Any | None = None,
) -> list[ExerciseEntry]:
    from workout_generator_pkg.exercise_variants import resolve_exercise_variants
    payload = resolve_exercise_variants(payload)
    store = payload.get("WorkoutStore", payload) if isinstance(payload, dict) else {}
    definitions_by_id: dict[str, dict[str, Any]] = {}
    for definition in store.get("exerciseDefinitions", []) if isinstance(store, dict) else []:
        if isinstance(definition, dict) and definition.get("id"):
            identifier = str(definition["id"])
            if identifier in definitions_by_id:
                raise ValueError(f"Duplicate exercise definition id: {identifier}")
            definitions_by_id[identifier] = definition
    equipment_by_id = extract_equipment_lookup(payload)
    if equipment_payload is not None:
        equipment_by_id.update(extract_equipment_lookup(equipment_payload, include_root_records=True))
    raw_entries: list[tuple[str | None, str, str, bool, dict[str, Any]]] = []

    def motion_context(node: dict[str, Any]) -> dict[str, Any]:
        existing_context = node.get("motionContext")
        context = dict(existing_context) if isinstance(existing_context, dict) else {}
        equipment_id = extract_exercise_equipment_id(node)
        primary = equipment_by_id.get(equipment_id) if equipment_id else None
        accessory_ids = [
            str(value).strip()
            for value in node.get("requiredAccessoryEquipmentIds") or []
            if str(value).strip()
        ]

        def equipment_summary(record: dict[str, Any] | None) -> dict[str, Any] | None:
            if not isinstance(record, dict):
                return None
            summary = {
                key: record.get(key)
                for key in ("id", "type", "name", "capabilities")
                if record.get(key) is not None
            }
            return summary or None

        derived_context = {
            "exerciseType": node.get("exerciseType"),
            "exerciseCategory": node.get("exerciseCategory"),
            "equipmentId": equipment_id,
            "requiredAccessoryEquipmentIds": accessory_ids,
            "bodyWeightPercentage": node.get("bodyWeightPercentage"),
            "muscleGroups": list(node.get("muscleGroups") or []),
            "secondaryMuscleGroups": list(node.get("secondaryMuscleGroups") or []),
            "primaryEquipment": equipment_summary(primary),
            "requiredAccessories": [
                summary
                for accessory_id in accessory_ids
                if (summary := equipment_summary(equipment_by_id.get(accessory_id))) is not None
            ],
        }
        for equipment_key in ("primaryEquipment", "requiredAccessories"):
            derived_value = derived_context[equipment_key]
            existing_value = context.get(equipment_key)
            if equipment_key == "primaryEquipment":
                if isinstance(derived_value, dict):
                    existing_record = existing_value if isinstance(existing_value, dict) else {}
                    context[equipment_key] = {**existing_record, **derived_value}
            elif isinstance(derived_value, list):
                existing_records = existing_value if isinstance(existing_value, list) else []
                merged_records: list[dict[str, Any]] = []
                used_existing: set[int] = set()
                for derived_record in derived_value:
                    derived_id = str(derived_record.get("id") or "").strip()
                    match_index = next((
                        index for index, existing_record in enumerate(existing_records)
                        if isinstance(existing_record, dict)
                        and index not in used_existing
                        and derived_id
                        and str(existing_record.get("id") or "").strip() == derived_id
                    ), None)
                    existing_record = (
                        existing_records[match_index]
                        if match_index is not None and isinstance(existing_records[match_index], dict)
                        else {}
                    )
                    if match_index is not None:
                        used_existing.add(match_index)
                    merged_records.append({**existing_record, **derived_record})
                merged_records.extend(
                    record for index, record in enumerate(existing_records)
                    if index not in used_existing and isinstance(record, dict)
                )
                context[equipment_key] = merged_records
        for key, value in derived_context.items():
            if key in {"primaryEquipment", "requiredAccessories"}:
                continue
            if value not in (None, [], {}) and key not in context:
                context[key] = value
        return {key: value for key, value in context.items() if value not in (None, [], {})}

    def is_disabled(node: dict[str, Any]) -> bool:
        if include_disabled:
            return False
        if node.get("disabled") is True:
            return True
        if node.get("isDisabled") is True:
            return True
        if node.get("enabled") is False:
            return True
        if node.get("isEnabled") is False:
            return True
        return False

    def is_rest(node: dict[str, Any], *, is_library_definition: bool = False) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or node.get("exerciseType")
            or ""
        ).strip().lower()
        name = str(node.get("exerciseName") or node.get("name") or "").strip().lower()
        exercise_type = str(node.get("exerciseType") or "").strip().lower()
        return (
            component_type in REST_COMPONENT_TYPES
            or name in REST_COMPONENT_TYPES
            or (not is_library_definition and exercise_type in NON_MOTION_EXERCISE_TYPES)
        )

    def is_group_container(node: dict[str, Any]) -> bool:
        component_type = str(
            node.get("type")
            or node.get("componentType")
            or node.get("kind")
            or ""
        ).strip().lower()
        if component_type in {"superset", "circuit", "group", "round"}:
            return True
        return any(
            isinstance(node.get(key), list)
            for key in ("workoutComponents", "components", "children", "items", "supersetExercises")
        ) and "exerciseName" not in node and "exercise" not in node

    def visit(node: Any, *, is_library_definition: bool = False) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child, is_library_definition=is_library_definition)
            return
        if not isinstance(node, dict):
            return
        if is_disabled(node) or is_rest(node, is_library_definition=is_library_definition):
            return

        if node.get("exerciseDefinitionId") is not None:
            identifier = str(node["exerciseDefinitionId"])
            definition = definitions_by_id.get(identifier)
            if definition is None:
                raise ValueError(f"Exercise references missing definition: {identifier}")
            # An occurrence can change its prescription, not silently redefine the movement.
            for key in ("exerciseType", "equipmentId", "bodyWeightPercentage", "requiredAccessoryEquipmentIds"):
                if key in node and node[key] != definition.get(key):
                    raise ValueError(f"Exercise {identifier} overrides {key}; use a distinct exercise definition")
            for key, value in (node.get("motionContext") or {}).items():
                base_context = definition.get("motionContext") or {}
                if key in base_context and base_context[key] != value:
                    raise ValueError(f"Conflicting motion context for exercise definition: {identifier}")
            node = {**node, **definition, "motionContext": {
                **(definition.get("motionContext") or {}), **(node.get("motionContext") or {}),
            }}
            if is_rest(node):
                return
            is_library_definition = True

        name = None if is_group_container(node) else extract_exercise_name(node)
        if name:
            source_name = extract_source_exercise_name(node) or name
            equipment_qualified_name = (
                extract_equipment_qualified_exercise_name(node)
                or equipment_qualified_exercise_name(
                    name,
                    extract_exercise_equipment_name(node, equipment_by_id),
                )
            )
            raw_entries.append(
                (
                    extract_exercise_id(node),
                    source_name,
                    equipment_qualified_name,
                    is_library_definition,
                    motion_context(node),
                )
            )

        for key in (
            "workoutComponents",
            "components",
            "children",
            "items",
            "supersetExercises",
            "exercises",
            "exerciseComponents",
        ):
            if key in node:
                visit(node[key])

    if isinstance(payload, dict) and isinstance(payload.get("WorkoutStore"), dict):
        visit(payload["WorkoutStore"].get("workouts", []))
    elif isinstance(payload, dict) and isinstance(payload.get("workouts"), list):
        visit(payload["workouts"])
    elif isinstance(payload, dict) and isinstance(payload.get("exercises"), list):
        visit(payload["exercises"])
    elif isinstance(payload, dict) and isinstance(payload.get("exerciseDefinitions"), list):
        visit(payload["exerciseDefinitions"], is_library_definition=True)
    else:
        visit(payload)

    entries: list[ExerciseEntry] = []
    seen: set[str] = set()
    definition_contexts: dict[str, tuple[str, dict[str, Any]]] = {}
    for source_id, source_name, equipment_qualified_name, is_library_definition, context in raw_entries:
        name = equipment_qualified_name
        normalized = normalize_exercise_name(name)
        dedupe_key = (
            f"id:{str(source_id).strip().lower()}"
            if is_library_definition and source_id
            else f"name:{normalized}"
        )
        if is_library_definition and source_id:
            identity = (name, context)
            if source_id in definition_contexts and definition_contexts[source_id] != identity:
                raise ValueError(f"Conflicting motion context for exercise definition: {source_id}")
            definition_contexts[source_id] = identity
        if not normalized or dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        entries.append(
            ExerciseEntry(
                exercise_id=source_id or f"EXERCISE_{len(entries)}",
                name=name.strip(),
                slug=slugify(name),
                source_name=source_name.strip(),
                equipment_qualified_name=equipment_qualified_name.strip(),
                name_rewrite_reason=None,
                motion_context=context,
            )
        )
    return entries


def extract_equipment_lookup(payload: Any, *, include_root_records: bool = False) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}

    def add_equipment_record(record: Any) -> None:
        if not isinstance(record, dict):
            return
        equipment_id = extract_equipment_record_id(record)
        if equipment_id is None:
            return
        lookup[equipment_id] = record

    def add_root_equipment_records(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                add_equipment_record(child)
            return
        if not isinstance(node, dict):
            return
        add_equipment_record(node)
        for key, child in node.items():
            if isinstance(child, dict):
                record = child
                if extract_equipment_record_id(record) is None:
                    record = {"id": str(key), **record}
                add_equipment_record(record)
            elif isinstance(child, list):
                for item in child:
                    add_equipment_record(item)

    def visit_container(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                visit_container(child)
            return
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            normalized_key = re.sub(r"[^a-z0-9]+", "", str(key).lower())
            if normalized_key in EQUIPMENT_COLLECTION_KEYS:
                if isinstance(value, dict):
                    add_equipment_record(value)
                    for child_key, child in value.items():
                        if isinstance(child, dict) and extract_equipment_record_id(child) is None:
                            child = {"id": str(child_key), **child}
                        add_equipment_record(child)
                elif isinstance(value, list):
                    for child in value:
                        add_equipment_record(child)
        for key in ("WorkoutStore", "workoutStore", "store", "data", "plan", "metadata"):
            if key in node:
                visit_container(node[key])

    if include_root_records:
        add_root_equipment_records(payload)
    visit_container(payload)
    return lookup


def extract_equipment_record_id(record: dict[str, Any]) -> str | None:
    for key in ("id", "equipmentId", "equipment_id", "uuid"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def extract_exercise_equipment_name(
    node: dict[str, Any],
    equipment_by_id: dict[str, dict[str, Any]],
) -> str | None:
    for key in ("equipmentName", "equipment_name", "equipmentDisplayName", "primaryEquipmentName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    equipment = node.get("equipment")
    if isinstance(equipment, dict):
        equipment_label = extract_equipment_record_search_label(equipment)
        if equipment_label:
            return equipment_label
    equipment_id = extract_exercise_equipment_id(node)
    if equipment_id is not None:
        equipment_record = equipment_by_id.get(equipment_id)
        if equipment_record is not None:
            equipment_label = extract_equipment_record_search_label(equipment_record)
            if equipment_label:
                return equipment_label
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_equipment_name(exercise, equipment_by_id)
    return None


def extract_exercise_equipment_id(node: dict[str, Any]) -> str | None:
    for key in ("equipmentId", "equipment_id", "primaryEquipmentId"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_equipment_id(exercise)
    return None


def extract_equipment_record_search_label(record: dict[str, Any]) -> str | None:
    for key in ("type", "equipmentType", "kind"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            label = normalize_equipment_type_search_prefix(value)
            if label:
                return label
    for key in ("name", "label", "displayName"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            label = normalize_equipment_search_prefix(value)
            if label:
                return label
    return None


def normalize_equipment_type_search_prefix(equipment_type: str | None) -> str | None:
    if equipment_type is None:
        return None
    cleaned = re.sub(r"[_-]+", " ", str(equipment_type)).strip()
    if not cleaned:
        return None
    normalized = normalize_exercise_name(cleaned)
    compact = re.sub(r"[^a-z0-9]+", "", cleaned.lower())
    if normalized in BODYWEIGHT_EQUIPMENT_NAMES or compact in {"bodyweight", "none", "noequipment"}:
        return None
    return EQUIPMENT_PREFIX_BY_TYPE.get(compact) or EQUIPMENT_PREFIX_BY_TYPE.get(normalized.replace(" ", ""))


def equipment_qualified_exercise_name(name: str, equipment_name: str | None) -> str:
    exercise_name = name.strip()
    equipment_prefix = normalize_equipment_search_prefix(equipment_name)
    if not exercise_name or not equipment_prefix:
        return exercise_name
    exercise_normalized = normalize_exercise_name(exercise_name)
    exercise_terms = set(exercise_normalized.split())
    if any(
        exercise_normalized.startswith(f"{prefix} ")
        or exercise_normalized == prefix
        or prefix in exercise_terms
        for prefix in equipment_prefix_normalized_variants(equipment_prefix)
    ):
        return exercise_name
    return f"{equipment_prefix} {exercise_name}"


def normalize_equipment_search_prefix(equipment_name: str | None) -> str | None:
    if equipment_name is None:
        return None
    cleaned = re.sub(r"[_-]+", " ", str(equipment_name)).strip()
    if not cleaned:
        return None
    normalized = normalize_exercise_name(cleaned)
    compact = re.sub(r"[^a-z0-9]+", "", cleaned.lower())
    if normalized in BODYWEIGHT_EQUIPMENT_NAMES or compact in {"bodyweight", "none", "noequipment"}:
        return None
    mapped = EQUIPMENT_PREFIX_BY_TYPE.get(compact)
    if mapped:
        return mapped
    mapped = EQUIPMENT_PREFIX_BY_TYPE.get(normalized.replace(" ", ""))
    if mapped:
        return mapped
    return " ".join(part.capitalize() for part in normalized.split())


def equipment_prefix_normalized_variants(equipment_prefix: str) -> set[str]:
    normalized = normalize_exercise_name(equipment_prefix)
    variants = {normalized}
    if normalized.endswith("s"):
        variants.add(normalized[:-1])
    else:
        variants.add(f"{normalized}s")
    if normalized == "dumbbell":
        variants.add("db")
    if normalized == "barbell":
        variants.add("bb")
    if normalized == "weighted":
        variants.update({"weight vest", "weighted vest", "weightvest"})
    return {variant for variant in variants if variant}


def extract_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("exerciseName", "name", "title"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_name(exercise)
    return None


def extract_source_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("sourceExerciseName", "originalExerciseName", "planExerciseName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_source_exercise_name(exercise)
    return None


def extract_equipment_qualified_exercise_name(node: dict[str, Any]) -> str | None:
    for key in ("equipmentQualifiedExerciseName", "qualifiedExerciseName"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_equipment_qualified_exercise_name(exercise)
    return None


def extract_exercise_id(node: dict[str, Any]) -> str | None:
    for key in ("exerciseId", "id", "uuid"):
        value = node.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    exercise = node.get("exercise")
    if isinstance(exercise, dict):
        return extract_exercise_id(exercise)
    return None


def normalize_exercise_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "exercise"


def truncate_text(value: str, limit: int) -> str | None:
    text = re.sub(r"\s+", " ", value).strip()
    if not text:
        return None
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def normalize_bilateral_execution(value: Any) -> dict[str, str]:
    """Validate canonical technique intent, independent of observed source symmetry."""
    allowed = {"arms": {"mirrored", "unconstrained"}, "legs": {"mirrored", "unconstrained"},
               "torso": {"sagittal", "unconstrained"},
               "stance": {"stationary_bilateral", "unconstrained"}}
    if (not isinstance(value, dict) or any(
            group not in allowed or not isinstance(mode, str) or mode not in allowed[group]
            for group, mode in value.items())):
        raise ValueError(
            "bilateralExecution requires mirrored/unconstrained arms or legs, "
            "sagittal/unconstrained torso, or stationary_bilateral/unconstrained stance")
    return dict(value)


def normalize_demonstration_members(value: Any) -> dict[str, Any]:
    """Validate definition-owned member intent; this is intent, not evidence."""
    if not isinstance(value, dict) or set(value) != {"members", "semantics"}:
        raise ValueError("demonstrationMembers requires members and semantics")
    semantics = value.get("semantics")
    members = value.get("members")
    if semantics != "performer_relative":
        raise ValueError("demonstration member semantics must be performer_relative")
    if not isinstance(members, list) or not members:
        raise ValueError("demonstration members must be nonempty")
    normalized = []
    seen = set()
    for member in members:
        if not isinstance(member, dict) or set(member) - {"id", "role", "playback", "startingHip"}:
            raise ValueError("demonstration member fields are invalid")
        identifier, role, playback = (member.get(key) for key in ("id", "role", "playback"))
        if (not isinstance(identifier, str) or not identifier.strip() or identifier in seen
                or role not in {"primary", "left", "right", "alternating", "other"}
                or playback not in {"loop", "once", "hold"}):
            raise ValueError("demonstration member identity, role or playback is invalid")
        starting_hip = member.get("startingHip")
        if starting_hip is not None and starting_hip not in {"left", "right"}:
            raise ValueError("startingHip must be performer-relative left or right")
        seen.add(identifier)
        normalized.append({"id": identifier, "role": role, "playback": playback,
                           **({"startingHip": starting_hip} if starting_hip else {})})
    return {"semantics": semantics, "members": normalized}


_BODY_SUPPORT_CENTER_REGIONS = {"pelvis", "upper_back", "head"}
_BODY_SUPPORT_SIDES = {"left", "right", "both", "either", "center"}
_BODY_SUPPORT_CONTACT_MODES = {"stationary", "sliding", "rolling"}
_BODY_SUPPORT_REGION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_BODY_SUPPORT_SURFACES = {
    "any", "external_anchor", "fixed_bar", "floor", "bench", "seat", "wall",
    "other", "ground", "raised_surface", "moving_implement",
}


def normalize_body_support_requirements(value: Any) -> dict[str, list[dict[str, str]]] | None:
    """Validate definition-owned support contacts without interpreting prose."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"required", "prohibited"}:
        return None
    normalized: dict[str, list[dict[str, str]]] = {"required": [], "prohibited": []}
    for disposition in normalized:
        entries = value.get(disposition, [])
        if not isinstance(entries, list):
            return None
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - {"region", "side", "surface", "contactMode"}:
                return None
            raw_region_value = entry.get("region")
            if not isinstance(raw_region_value, str):
                return None
            raw_region = raw_region_value.strip().casefold().replace(" ", "_")
            region = {"feet": "foot", "hands": "hand", "ankles": "ankle", "knees": "knee"}.get(raw_region, raw_region)
            if not _BODY_SUPPORT_REGION_PATTERN.fullmatch(region):
                return None
            side = str(entry.get("side") or "").strip().casefold()
            if not side:
                side = "center" if region in {"pelvis", "upper_back", "head"} else (
                    "both" if raw_region in {"feet", "hands", "ankles", "knees"} else "either"
                )
            surface_value = entry.get("surface")
            surface = str(surface_value or "any").strip().casefold().replace(" ", "_")
            if (side not in _BODY_SUPPORT_SIDES or surface not in _BODY_SUPPORT_SURFACES):
                return None
            if (region in {"ankle", "foot", "knee", "hand", *_BODY_SUPPORT_CENTER_REGIONS}
                    and ((region in _BODY_SUPPORT_CENTER_REGIONS) != (side == "center"))):
                return None
            item = {"region": region, "side": side}
            if surface != "any":
                item["surface"] = surface
            if "contactMode" in entry:
                contact_mode = entry["contactMode"]
                if not isinstance(contact_mode, str):
                    return None
                contact_mode = contact_mode.strip().casefold()
                if contact_mode not in _BODY_SUPPORT_CONTACT_MODES:
                    return None
                item["contactMode"] = contact_mode
            normalized[disposition].append(item)
    return normalized


def exercise_motion_context_action_definition(context: Any) -> dict[str, Any] | None:
    """Read only an explicitly structured target definition supplied with the exercise."""
    if not isinstance(context, dict):
        return None
    definition = context.get("exerciseDefinition")
    if not isinstance(definition, dict):
        return None
    defining_action = explicit_contract_text_value(definition.get("definingAction"))
    completion_mode = normalize_exercise_completion_mode(definition.get("completionMode"))
    if not defining_action or completion_mode is None:
        return None
    result: dict[str, Any] = {
        "definingAction": complete_contract_description(defining_action, 512),
        "completionMode": completion_mode,
        "actionDefinitionStatus": "defined",
    }
    result["variantQualifiers"] = cleaned_contract_string_list(
        definition.get("variantQualifiers"), limit=6, item_limit=120,
    )
    if "demonstrationMembers" in definition:
        try:
            result["demonstrationMembers"] = normalize_demonstration_members(
                definition["demonstrationMembers"])
        except ValueError:
            return None
        result["demonstrationMembersAuthority"] = "structured_definition"
    if "bodySupportRequirements" in definition:
        requirements = normalize_body_support_requirements(definition["bodySupportRequirements"])
        if requirements is None:
            raise ValueError("exercise definition bodySupportRequirements is invalid")
        result["bodySupportRequirements"] = requirements
    if "bilateralExecution" in definition:
        try:
            result["bilateralExecution"] = normalize_bilateral_execution(definition["bilateralExecution"])
        except ValueError:
            return None
        result["bilateralExecutionAuthority"] = "structured_definition"
    required_phases = normalize_required_phase_labels(definition.get("requiredPhases"))
    if required_phases:
        result["requiredPhases"] = required_phases
        result["requiredPhasesAuthority"] = "structured_definition"
    return result


def _project_reviewed_action(contract):
    """Apply the same definition precedence to newly generated and cached proposals."""
    from .contract_authority import shared_dumbbell_hold
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition") or {}
    if shared_dumbbell_hold(context):
        contract.update(handRelationship="rigid_pair", implementSupportMode="hands_only")
    if (definition.get("completionMode") == "alternating_pair"
            and not definition.get("requiredPhases")
            and contract.get("requiredPhasesAuthority") == "contract_proposal"):
        contract.pop("requiredPhases", None)
        contract.pop("movementTopology", None)
        contract["requiredPhasesAuthority"] = "unresolved"


def exercise_motion_action_definition_review_reason(contract: dict[str, Any] | None) -> str | None:
    """Return a review reason when a known discrete target lacks trusted action semantics."""
    if not isinstance(contract, dict):
        return None
    completion_mode = normalize_exercise_completion_mode(contract.get("completionMode"))
    if completion_mode not in {"return_to_start", "distinct_end_state", "alternating_pair"}:
        return None
    trusted = exercise_motion_action_definition_is_trusted(contract)
    action = explicit_contract_text_value(contract.get("definingAction"))
    phases = normalize_required_phase_labels(contract.get("requiredPhases"))
    status = str(contract.get("actionDefinitionStatus") or "").strip().casefold()
    complete = bool(action or phases) and status != "uncertain"
    if (
        normalize_exercise_movement_type(contract.get("movementType")) == "transition_sequence"
        and len(phases) < 2
    ):
        return "target_action_phase_graph_unresolved"
    return None if trusted and complete else "target_action_definition_unresolved"


def exercise_motion_action_definition_is_trusted(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    return bool(
        contract.get("actionDefinitionAuthority") in {"structured_definition", "trusted"}
        or str(contract.get("authority") or "").casefold() == "explicit"
        or str(contract.get("source") or "").casefold()
        in {"exercise_definition", "user", "manual", "library"}
    )


def exercise_motion_contract_uses_candidate_evidence(contract: dict[str, Any]) -> bool:
    """Recognize legacy video-derived contracts at every contract admission boundary."""
    return (
        contract.get("source") in {"support_mode_correction", "source_observed_completion_boundary"}
        or "supportModeCorrection" in contract
        or "completionBoundaryCorrection" in contract
    )


def normalize_exercise_movement_type(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "rep": "repetition",
        "reps": "repetition",
        "single_rep": "repetition",
        "full_rep": "repetition",
        "cycle": "cyclic",
        "full_cycle": "cyclic",
        "static_hold": "hold",
        "isometric": "hold",
        "loaded_carry": "carry",
        "transition": "transition_sequence",
        "transition_sequence": "transition_sequence",
        "sequence": "transition_sequence",
    }
    text = aliases.get(text, text)
    return text if text in {"repetition", "cyclic", "hold", "carry", "transition_sequence", "unknown"} else None


def normalize_exercise_completion_mode(value: Any) -> str | None:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().casefold()).strip("_")
    aliases = {
        "return": "return_to_start",
        "returns_to_start": "return_to_start",
        "full_return": "return_to_start",
        "loop": "return_to_start",
        "loopable": "return_to_start",
        "one_way": "distinct_end_state",
        "one_way_transition": "distinct_end_state",
        "distinct_finish": "distinct_end_state",
        "end_state": "distinct_end_state",
        "hold": "stable_hold",
        "static_hold": "stable_hold",
        "isometric": "stable_hold",
        "carry": "active_travel",
        "travel": "active_travel",
        "locomotion": "active_travel",
        "cycle": "representative_cycle",
        "cyclic": "representative_cycle",
        "representative_rep": "representative_cycle",
        "alternating": "alternating_pair",
        "left_right_pair": "alternating_pair",
    }
    text = aliases.get(text, text)
    allowed = {
        "return_to_start",
        "distinct_end_state",
        "stable_hold",
        "active_travel",
        "representative_cycle",
        "alternating_pair",
    }
    return text if text in allowed else None


EXERCISE_POSE_CONSTRAINT_VALUES = {
    "supportMode": {"standing", "seated", "lying", "kneeling", "hanging", "any"},
    "handHeight": {"above_head", "shoulder_chest", "hip", "below_hips", "any"},
    "torsoOrientation": {"upright", "hinged", "horizontal", "any"},
    "kneeState": {"extended", "flexed", "deep_flexion", "any"},
    "stance": {"narrow", "shoulder_width", "wide", "split", "any"},
}


def first_contract_value(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key not in payload:
            continue
        value = payload.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        return value
    return None


def synthesize_exercise_motion_advisory_text(payload: dict[str, Any]) -> str:
    valid_start = cleaned_contract_string(
        first_contract_value(payload, "validStartState", "requiredStartPosture", "startState", "source"),
        220,
    )
    valid_end = cleaned_contract_string(
        first_contract_value(payload, "validEndState", "requiredEndPosture", "endState", "finishState"),
        220,
    )
    required_phases = cleaned_contract_string_list(
        first_contract_value(payload, "requiredPhases", "phases", "completePhases"),
        limit=6,
        item_limit=180,
    )
    boundary_rule = cleaned_contract_string(first_contract_value(payload, "boundaryRule", "boundary"), 260)
    excluded = cleaned_contract_string_list(
        first_contract_value(payload, "excludedSetupOrCleanup", "excludedSetupCleanup", "rejectSetupCleanup"),
        limit=8,
        item_limit=120,
    )
    wrong_variants = cleaned_contract_string_list(
        first_contract_value(payload, "commonWrongVariants", "wrongVariants", "rejectIf"),
        limit=8,
        item_limit=120,
    )
    notes = cleaned_contract_string_list(
        first_contract_value(payload, "reviewNotes", "notes"),
        limit=4,
        item_limit=160,
    )

    lines: list[str] = []
    if valid_start:
        lines.append(f"Source: {valid_start}")
    complete_parts = list(required_phases)
    if valid_end:
        complete_parts.append(f"finish/end state: {valid_end}")
    if complete_parts:
        lines.append(f"Complete: {'; '.join(complete_parts)}")
    if boundary_rule:
        lines.append(f"Boundary: {boundary_rule}")
    elif excluded:
        lines.append(f"Boundary: Exclude {'; '.join(excluded)} before or after the exercise action.")
    reject_parts = [*wrong_variants, *excluded]
    if reject_parts:
        lines.append(f"Reject: {'; '.join(reject_parts)}")
    if notes:
        lines.append(f"Notes: {'; '.join(notes)}")
    return cleaned_contract_advisory_text("\n".join(lines))


EXERCISE_MOTION_CONTRACT_POLICY_VERSION = 39


def canonicalize_exercise_motion_context(context: dict[str, Any] | None) -> dict[str, Any] | None:
    """Normalize approval timestamps for semantic identities without changing receipt hashes."""
    if not isinstance(context, dict):
        return context
    result = deepcopy(context)
    definition = result.get("exerciseDefinition")
    review = definition.get("review") if isinstance(definition, dict) else None
    approved_at = review.get("approvedAtUtc") if isinstance(review, dict) else None
    if isinstance(approved_at, str):
        try:
            parsed = datetime.fromisoformat(approved_at.replace("Z", "+00:00"))
            if parsed.utcoffset() is not None:
                review["approvedAtUtc"] = parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    return result


EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS = (
    "contractPolicyVersion",
    "contractScope",
    "motionContext",
    "movementType",
    "groundContactMode",
    "completionMode",
    "requiresReturnToStart",
    "definingAction",
    "variantQualifiers",
    "bilateralExecution",
    "bilateralExecutionAuthority",
    "validStartState",
    "validEndState",
    "startPoseConstraints",
    "endPoseConstraints",
    "requiredPhases",
    "actionDefinitionStatus",
    "actionDefinitionAuthority",
    "primaryMovingRegions",
    "referenceRegions",
    "mustBeVisibleRegions",
    "handRelationship",
    "implementSupportMode",
    "bodySupportRequirements",
    "allowedExerciseTransitions",
    "excludedSetupOrCleanup",
    "boundaryRule",
    "commonWrongVariants",
    "reviewNotes",
    "observableMotionSpec",
    "movementTopology",
)


def cleaned_contract_string(value: Any, limit: int) -> str:
    text = readable_contract_value(value).strip()
    return truncate_text(text, limit) or ""


def explicit_contract_text_value(value: Any) -> str | None:
    """Read prose only from a string or an explicitly named label/description."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("label", "description"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text
    return None


def readable_contract_value(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for key, nested_value in value.items():
            nested_text = readable_contract_value(nested_value).strip()
            if not nested_text:
                continue
            label = re.sub(r"(?<!^)(?=[A-Z])", " ", str(key)).replace("_", " ").strip()
            parts.append(f"{label}: {nested_text}")
        return ", ".join(parts)
    if isinstance(value, (list, tuple)):
        return "; ".join(
            text for item in value if (text := readable_contract_value(item).strip())
        )
    return str(value or "").replace("_", " ")


def cleaned_contract_advisory_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    fence_match = re.match(
        r"^```(?:text|markdown|md)?\s*(.*?)\s*```$",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if fence_match:
        text = fence_match.group(1).strip()
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<\|/?(?:channel|message|constrain|end)\|?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:channel|message|constrain|end)\|>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:analysis|thought|final)\s*<channel\|>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"^\s*(?:analysis|thought|final)\b[:\s-]*", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    lines = [line.strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line).strip()
    if not text:
        return ""
    if len(text) <= EXERCISE_MOTION_CONTRACT_TEXT_LIMIT:
        return text
    return text[: EXERCISE_MOTION_CONTRACT_TEXT_LIMIT - 1].rstrip() + "..."


def cleaned_contract_string_list(value: Any, *, limit: int, item_limit: int) -> list[str]:
    if isinstance(value, str):
        raw_items: Iterable[Any] = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = cleaned_contract_string(item, item_limit)
        key = text.casefold()
        if text and key not in seen:
            cleaned.append(text)
            seen.add(key)
        if len(cleaned) >= limit:
            break
    return cleaned


def complete_contract_description(value: Any, limit: int) -> str:
    """Reject excessive prose instead of silently deleting movement evidence."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        raise ValueError(f"Movement description is too long (maximum {limit} characters).")
    return text


def normalize_required_phase_labels(value: Any) -> list[str]:
    """Recover concise phase labels from common small-model schema leakage."""
    normalized: list[str] = []
    raw_phases = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    for item in raw_phases[:8]:
        raw_phase = explicit_contract_text_value(item)
        if raw_phase is None:
            continue
        raw_phase = complete_contract_description(raw_phase, 512)
        phase = raw_phase.strip()
        description_match = re.search(
            r"(?:^|\b)description\s*:\s*(.+)$", phase, flags=re.IGNORECASE
        )
        if description_match:
            phase = description_match.group(1).strip()
        phase = re.sub(
            r"^(?:phase\s*)?(?:name|label)\s*:\s*", "", phase, flags=re.IGNORECASE
        ).strip()
        phase = phase.rstrip(".\u2026 ")
        if not phase or "..." in phase or "\u2026" in phase:
            continue
        if phase.casefold() not in {item.casefold() for item in normalized}:
            normalized.append(phase)
    return normalized


GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES = (
    "a stable exercise posture immediately before one complete repetition",
    "move away from the start posture through the exercise action",
    "reach a clear turning point",
    "return through the exercise action to the start posture",
)
ANATOMICALLY_INVALID_CONTRACT_PHRASES = (
    "standing on hands",
    "standing on knees",
)


def exercise_motion_contract_identity_issues(
    contract: dict[str, Any], *, exercise: ExerciseEntry | None = None
) -> list[str]:
    """Reject explicit identity conflicts, without guessing missing movement requirements."""
    name = (exercise.name if exercise is not None else str(contract.get("exerciseName") or "")).casefold()
    start = str(contract.get("validStartState") or "").casefold()
    constraints = contract.get("startPoseConstraints")
    support = str(constraints.get("supportMode") or "") if isinstance(constraints, dict) else ""
    posture_terms = {"standing", "kneeling", "seated", "lying", "hanging"}
    named_postures = {term for term in posture_terms if re.search(rf"\b{term}\b", name)}
    issues = []
    # Names describing transitions (e.g. kneeling to standing) do not prescribe
    # one fixed support state. End postures can also legitimately differ.
    if len(named_postures) == 1:
        expected = next(iter(named_postures))
        explicit_start = {term for term in posture_terms if re.match(rf"^{term}\b", start)}
        if (support in posture_terms and support != expected) or explicit_start - {expected}:
            issues.append(f"exercise identity requires {expected} start support but contract describes {support or start}")
    equipment_terms = {"barbell", "dumbbell", "kettlebell"}
    named_equipment = {term for term in equipment_terms if re.search(rf"\b{term}s?\b", name)}
    context = exercise.motion_context if exercise is not None else contract.get("motionContext")
    primary_equipment = context.get("primaryEquipment") if isinstance(context, dict) else None
    if isinstance(primary_equipment, dict):
        equipment_text = " ".join(
            str(primary_equipment.get(key) or "") for key in ("name", "type")
        ).casefold()
        named_equipment.update(
            term for term in equipment_terms if re.search(rf"\b{term}s?\b", equipment_text)
        )
    # Only diagnose an explicitly different implement, never infer non-use from
    # an omitted word or treat accessories as interchangeable with the implement.
    state_text = " ".join([start, str(contract.get("validEndState") or ""), *map(str, contract.get("requiredPhases") or [])]).casefold()
    # A receiving stance distinguishes jerk variants regardless of implement.
    # Do not apply this to unspecified jerks or to exercises that name a split.
    if re.search(r"\b(?:push|power|squat) jerk\b", name) and not re.search(r"\bsplit\b", name):
        if re.search(r"\b(?:in(?:to)? a split|split stance|split catch)\b", state_text):
            issues.append("exercise variant requires a non-split receiving stance, but contract requires a split catch; preserve the named jerk variant")
    described_equipment = {term for term in equipment_terms if re.search(rf"\b{term}s?\b", state_text)}
    if len(named_equipment) == 1 and described_equipment and not named_equipment & described_equipment:
        issues.append(f"exercise identity requires {next(iter(named_equipment))} but contract describes {', '.join(sorted(described_equipment))}")
    return issues


def exercise_motion_contract_quality_issues(
    contract: dict[str, Any] | None, *, exercise: ExerciseEntry | None = None
) -> list[str]:
    if not isinstance(contract, dict):
        return []
    topology = contract.get("movementTopology")
    topology_text = json.dumps(topology, ensure_ascii=False) if isinstance(topology, dict) else ""
    contract_text = " ".join(
        (
            str(contract.get("advisoryText") or ""),
            str(contract.get("validStartState") or ""),
            str(contract.get("validEndState") or ""),
            topology_text,
        )
    ).casefold()
    topology_start_state = topology.get("startState") if isinstance(topology, dict) else None
    topology_end_state = topology.get("endState") if isinstance(topology, dict) else None
    posture_state_texts = [
        str(contract.get("validStartState") or "").casefold(),
        str(contract.get("validEndState") or "").casefold(),
        str(topology_start_state.get("label") or "").casefold()
        if isinstance(topology_start_state, dict)
        else "",
        str(topology_end_state.get("label") or "").casefold()
        if isinstance(topology_end_state, dict)
        else "",
    ]
    posture_text = " ".join(posture_state_texts)
    issues = exercise_motion_contract_identity_issues(contract, exercise=exercise)
    if (contract.get("contractScope") == "definition_only"
            or contract.get("actionDefinitionAuthority") == "structured_definition"):
        if (contract.get("bilateralExecutionAuthority") != "structured_definition"
                or not isinstance(contract.get("bilateralExecution"), dict)):
            issues.append("model execution intent needs an explicit reviewed bilateralExecution")
        else:
            try:
                normalize_bilateral_execution(contract["bilateralExecution"])
            except ValueError:
                issues.append("model execution intent contains invalid bilateralExecution modes")
    if contract.get("implementSupportMode") == "hands_only" and contract.get("handRelationship") in {
        "independent", "single", "none",
    }:
        issues.append("hands_only implement support requires rigid_pair hand relationship")
    target_name = exercise.name if exercise is not None else str(contract.get("exerciseName") or "")
    single_dumbbell_target = normalize_exercise_name(target_name).startswith("single dumbbell ")
    if single_dumbbell_target and re.search(
        r"\b(?:two|2)\s+dumbbells?\b|\bdumbbells?\s+in\s+(?:each|both)\s+hands\b|"
        r"\bone\s+dumbbell\s+in\s+each\s+hand\b|\b(?:each|both)\s+hands?\s+(?:holds?|holding)\s+(?:a|one)\s+dumbbell\b",
        contract_text,
    ):
        issues.append("Single Dumbbell contract describes more than one implement")
    from .contract_authority import shared_dumbbell_hold
    shared_hold = shared_dumbbell_hold(
        (exercise.motion_context if exercise is not None and exercise.motion_context else None)
        or (contract.get("motionContext") if isinstance(contract, dict) else None)
    )
    if shared_hold and contract.get("handRelationship") != "rigid_pair":
        issues.append("Reviewed two-handed dumbbell hold requires rigid_pair")
    if single_dumbbell_target and not shared_hold and (
        re.search(
            r"\b(?:two[ -]handed|both hands?|each hand)\b.{0,60}\b(?:grip|hold|use|move|press|row|curl|raise|extend|pull)\b.{0,40}\bdumbbell\b|"
            r"\b(?:grip|hold|use|move|press|row|curl|raise|extend|pull)\b.{0,40}\bdumbbell\b.{0,60}\b(?:with|in)\s+(?:both|two)\s+hands\b|"
            r"\bbilateral\b.{0,60}\bdumbbell\b|\bboth arms?\b.{0,60}\bdumbbell\b",
            contract_text,
        )
        or str(contract.get("handRelationship") or "").casefold() in {"rigid_pair", "independent"}
    ):
        issues.append("Single Dumbbell contract requires more than one working arm")
    if exercise_motion_contract_uses_candidate_evidence(contract):
        issues.append("candidate observations cannot define the requested exercise contract")
    issues += [
        f"anatomically invalid support phrase: {phrase}"
        for phrase in ANATOMICALLY_INVALID_CONTRACT_PHRASES
        if phrase in contract_text
    ]
    if all(
        re.search(pattern, posture_text)
        for pattern in (
            r"support\s*mode\s*:",
            r"hand\s*height\s*:",
            r"torso\s*orientation\s*:",
            r"knee\s*state\s*:",
        )
    ):
        issues.append("valid posture state repeats schema field labels instead of describing anatomy")
    if any(
        "supported by hands on floor" in state_text and "torso upright" in state_text
        for state_text in posture_state_texts
    ):
        issues.append("floor hand support contradicts an upright torso posture")
    if any(
        re.search(r"\bstanding\b", state_text)
        and re.search(r"\bkneel(?:ing|s|ed)?\b", state_text)
        for state_text in posture_state_texts
    ):
        issues.append("posture is described as both standing and kneeling")
    if "hinge at the hips" in contract_text and re.search(
        r"straight line.{0,80}(?:shoulders?.{0,40}(?:hips?.{0,40})?knees?|knees?.{0,40}(?:hips?.{0,40})?shoulders?)",
        contract_text,
    ):
        issues.append("hip hinge contradicts a straight shoulder-to-knee body line")
    completion_mode = normalize_exercise_completion_mode(contract.get("completionMode"))
    if completion_mode == "return_to_start":
        start_constraints = contract.get("startPoseConstraints")
        end_constraints = contract.get("endPoseConstraints")
        if (isinstance(start_constraints, dict) and isinstance(end_constraints, dict)
                and any(
                    start_constraints.get(key) != end_constraints.get(key)
                    for key in EXERCISE_POSE_CONSTRAINT_VALUES
                )):
            issues.append("return_to_start endpoint pose constraints disagree")
    phase_labels = cleaned_contract_string_list(
        contract.get("requiredPhases"),
        limit=8,
        item_limit=512,
    )
    phase_text = " ".join(phase_labels).casefold()
    if any(
        re.search(r"(?:^|\b)(?:phase\s*name|description)\s*:", phase.casefold())
        or "..." in phase
        or "…" in phase
        for phase in phase_labels
    ):
        issues.append("required phase contains schema labels or truncated text")
    if (
        normalize_exercise_movement_type(contract.get("movementType")) == "transition_sequence"
        and len(phase_labels) < 2
    ):
        issues.append("transition sequence requires an ordered phase graph")
    if completion_mode == "distinct_end_state":
        start_state = normalize_exercise_name(str(contract.get("validStartState") or ""))
        end_state = normalize_exercise_name(str(contract.get("validEndState") or ""))
        if start_state and start_state == end_state:
            issues.append("distinct_end_state contract has identical start and end states")
        if re.search(r"\b(return|returns|returned|back)\b.{0,60}\b(start|starting|initial)\b", phase_text):
            issues.append("distinct_end_state contract includes a return-to-start phase")
    return issues


def exercise_motion_contract_has_specific_topology(contract: dict[str, Any] | None) -> bool:
    if not isinstance(contract, dict):
        return False
    if contract.get("contractScope") == "definition_only":
        return False
    if int(contract.get("contractPolicyVersion") or 0) < EXERCISE_MOTION_CONTRACT_POLICY_VERSION:
        return False
    if contract.get("contractSimplification") == "generic_observable_return_cycle":
        return False
    if exercise_motion_contract_quality_issues(contract):
        return False
    for key in ("startPoseConstraints", "endPoseConstraints"):
        constraints = contract.get(key)
        if not isinstance(constraints, dict):
            return False
        if set(constraints) != set(EXERCISE_POSE_CONSTRAINT_VALUES):
            return False
        if any(
            str(constraints.get(field) or "") not in allowed
            for field, allowed in EXERCISE_POSE_CONSTRAINT_VALUES.items()
        ):
            return False
    topology = contract.get("movementTopology")
    if not isinstance(topology, dict):
        return False
    start_state = topology.get("startState")
    end_state = topology.get("endState")
    phases = topology.get("phases")
    if not isinstance(start_state, dict) or not isinstance(end_state, dict) or not isinstance(phases, list):
        return False
    labels = [
        str(start_state.get("label") or "").strip(),
        *[
            str(phase.get("label") or "").strip()
            for phase in phases
            if isinstance(phase, dict)
        ],
        str(end_state.get("label") or "").strip(),
    ]
    if len(labels) < 3 or any(not label for label in labels):
        return False
    normalized_labels = "\n".join(labels).casefold()
    if any(
        phrase in normalized_labels
        for phrase in GENERIC_EXERCISE_MOTION_CONTRACT_PHRASES
    ):
        return False
    movement_type = str(contract.get("movementType") or "").strip()
    if movement_type == "hold":
        return True
    observable_spec = normalize_observable_motion_spec(contract.get("observableMotionSpec"))
    if observable_spec is None or not observable_spec.get("primaryMovingRegions"):
        return False
    return not (
        observable_spec.get("primaryAxis") == "any"
        and observable_spec.get("motionPattern") == "other"
        and not observable_spec.get("referenceRegions")
    )


def exercise_motion_contract_is_usable(
    contract: dict[str, Any] | None, *, exercise: ExerciseEntry | None = None
) -> bool:
    return (
        isinstance(contract, dict)
        and contract.get("status") == "generated"
        and bool(cleaned_contract_advisory_text(contract.get("advisoryText")))
        and not exercise_motion_contract_quality_issues(contract, exercise=exercise)
        and (
            # Full exercise contracts include movement topology fields.
            exercise_motion_contract_has_specific_topology(contract)
            or (
                contract.get("contractScope") == "definition_only"
                and contract.get("contractPolicyVersion") == EXERCISE_MOTION_CONTRACT_POLICY_VERSION
                and normalize_exercise_movement_type(contract.get("movementType")) not in {None, "unknown"}
                and normalize_exercise_completion_mode(contract.get("completionMode")) is not None
                and isinstance(contract.get("observableMotionSpec"), dict)
                and bool(contract["observableMotionSpec"].get("primaryMovingRegions"))
            )
            # For some prefetch/caching flows (e.g. unit tests), we accept
            # minimal contracts that still carry query aliases.
            or (
                contract.get("contractScope") != "definition_only"
                and bool(contract.get("youtubeQueryAliases"))
            )
        )
    )


def exercise_motion_contract_for_prompt(contract: dict[str, Any] | None) -> dict[str, Any] | None:
    if isinstance(contract, dict) and exercise_motion_contract_uses_candidate_evidence(contract):
        return None
    if not isinstance(contract, dict):
        return None
    projected = dict(contract)
    _project_reviewed_action(projected)
    if projected != contract:
        projected["advisoryText"] = synthesize_exercise_motion_advisory_text(projected)
    contract = projected
    advisory_text = cleaned_contract_advisory_text(contract.get("advisoryText"))
    if not advisory_text:
        return None
    prompt_contract: dict[str, Any] = {
        "exerciseName": contract.get("exerciseName"),
        "advisoryText": advisory_text,
    }
    for key in EXERCISE_MOTION_CONTRACT_PROMPT_FIELD_KEYS:
        value = contract.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and not value:
            continue
        prompt_contract[key] = value
    support_requirements = normalize_body_support_requirements(
        contract.get("bodySupportRequirements")
    )
    support_regions = []
    if support_requirements is not None:
        support_visibility_regions = {
            "ankle": "feet",
            "foot": "feet",
            "hand": "hands",
            "head": "head",
            "knee": "knees",
            "pelvis": "hips",
            "upper_back": "torso",
        }
        support_regions = [
            support_visibility_regions[item["region"]]
            for disposition in ("required", "prohibited")
            for item in support_requirements[disposition]
        ]
    reference_regions = prompt_contract.get("referenceRegions")
    raw_visible_regions = prompt_contract.get("mustBeVisibleRegions")
    existing_visible_regions = (
        raw_visible_regions if isinstance(raw_visible_regions, list)
        else [raw_visible_regions] if isinstance(raw_visible_regions, str)
        else []
    )
    visible_regions = normalize_observable_motion_regions(
        [*support_regions, *(reference_regions if isinstance(reference_regions, list) else []),
         *existing_visible_regions], limit=8,
    )
    if visible_regions:
        prompt_contract["mustBeVisibleRegions"] = visible_regions
        observable_spec = prompt_contract.get("observableMotionSpec")
        if isinstance(observable_spec, dict):
            prompt_contract["observableMotionSpec"] = {
                **observable_spec,
                "mustBeVisibleRegions": visible_regions,
            }
    return prompt_contract


def exercise_motion_contract_prompt_sha256(contract: dict[str, Any] | None) -> str:
    """Hash the normalized contract identity used by source-selection clearance."""
    prompt_contract = exercise_motion_contract_for_prompt(contract)
    encoded = json.dumps(
        prompt_contract,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def exercise_motion_contract_prompt_identity_matches(
    left: dict[str, Any] | None,
    right: dict[str, Any] | None,
) -> bool:
    """Compare semantic prompt identities while ignoring generated source labels.

    The persisted prompt hash remains byte/structure-sensitive for receipt verification;
    this comparison omits approval receipt metadata and one-sided derived accessory
    enrichment, retaining approval state and every compiled motion requirement.
    """
    left_prompt = exercise_motion_contract_for_prompt(left)
    right_prompt = exercise_motion_contract_for_prompt(right)
    if left_prompt is None or right_prompt is None:
        return left_prompt == right_prompt

    provenance_sources = {
        "llm",
        "reused_candidate_contract",
        "bake_and_rank_llm",
        "migrated_definition_contract",
        "exercise_definition",
        "deterministic_fallback",
        "segment_detection_fallback",
        "baseline_fallback_after_deterministic_planning_failure",
    }

    def canonicalize(
        contract: dict[str, Any],
        prompt: dict[str, Any],
    ) -> dict[str, Any]:
        result = deepcopy(prompt)
        # Match the source prompt's projection; technique targets belong to fitting.
        result.pop("bilateralExecution", None)
        result.pop("bilateralExecutionAuthority", None)
        context = result.get("motionContext")
        if isinstance(context, dict) and isinstance(context.get("exerciseDefinition"), dict):
            context["exerciseDefinition"].pop("bilateralExecution", None)
            review = context["exerciseDefinition"].get("review")
            if isinstance(review, dict):
                # Approval state is admission authority; receipt metadata is not motion.
                for key in ("approvedAtUtc", "reviewArtifactSha256", "proposalContractSha256"):
                    review.pop(key, None)
        result["motionContext"] = canonicalize_exercise_motion_context(
            result.get("motionContext")
        )
        source = str(contract.get("source") or "").strip().casefold()
        advisory = result.get("advisoryText")
        if source in provenance_sources and isinstance(advisory, str):
            source_label = readable_contract_value(source).strip().casefold()
            first_line, separator, remainder = advisory.partition("\n")
            header = first_line.partition(":")
            if (
                separator
                and header[0].strip().casefold() == "source"
                and header[2].strip().casefold() == source_label
            ):
                result["advisoryText"] = remainder
        return result

    left_identity = canonicalize(left or {}, left_prompt)
    right_identity = canonicalize(right or {}, right_prompt)
    left_accessories = (left_identity.get("motionContext") or {}).get("requiredAccessories")
    right_accessories = (right_identity.get("motionContext") or {}).get("requiredAccessories")
    if isinstance(left_accessories, list) and isinstance(right_accessories, list):
        for left_item, right_item in zip(left_accessories, right_accessories):
            if (isinstance(left_item, dict) and isinstance(right_item, dict)
                    and left_item.get("id") and left_item.get("id") == right_item.get("id")
                    and left_item.get("type") == right_item.get("type")
                    and (("capabilities" in left_item) != ("capabilities" in right_item))):
                # Missing derived details may be enriched. Two explicit capability
                # sets remain authoritative, and all compiled requirements compare below.
                enriched = left_item if "capabilities" in left_item else right_item
                if isinstance(enriched.get("capabilities"), list):
                    enriched.pop("capabilities")
    return left_identity == right_identity
