"""Candidate identity, retryable failures and persisted discovery exclusions."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from ..discovery_vision import YouTubeCandidate


def youtube_video_id_from_url(url: str | None) -> str | None:
    if url is None:
        return None
    parsed = urlparse(str(url).strip())
    query_ids = parse_qs(parsed.query).get("v")
    if query_ids and str(query_ids[0]).strip():
        return str(query_ids[0]).strip()
    if parsed.netloc.endswith("youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
        if candidate:
            return candidate
    return None


def youtube_candidate_exclusion_keys_from_values(
    *,
    video_id: Any = None,
    url: Any = None,
) -> set[str]:
    keys: set[str] = set()
    video_id_text = str(video_id or "").strip()
    if video_id_text:
        keys.add(f"video:{video_id_text}")
    url_text = str(url or "").strip()
    if url_text:
        keys.add(f"url:{url_text}")
        url_video_id = youtube_video_id_from_url(url_text)
        if url_video_id:
            keys.add(f"video:{url_video_id}")
    return keys


def youtube_candidate_exclusion_keys(candidate: YouTubeCandidate) -> set[str]:
    return youtube_candidate_exclusion_keys_from_values(
        video_id=candidate.video_id,
        url=candidate.url,
    )


def youtube_candidate_is_excluded(candidate: YouTubeCandidate, excluded_keys: set[str]) -> bool:
    return bool(excluded_keys.intersection(youtube_candidate_exclusion_keys(candidate)))


def youtube_candidate_exclusion_debug_payload(
    candidate: YouTubeCandidate,
    excluded_keys: set[str],
) -> dict[str, Any]:
    matched_keys = sorted(excluded_keys.intersection(youtube_candidate_exclusion_keys(candidate)))
    return {
        "videoId": candidate.video_id,
        "url": candidate.url,
        "title": candidate.title,
        "channel": candidate.channel,
        "durationSeconds": candidate.duration_seconds,
        "matchedExclusionKeys": matched_keys,
        "skipReason": "previously_processed_candidate",
    }


RETRYABLE_CANDIDATE_FAILURE_TEXT_MARKERS = (
    "pose_prefilter_failed",
    "pose_prefilter_review_incomplete",
    "youtube_rate_limited",
    "preview download failed",
    "download failed",
    "sign in to confirm",
    "not a bot",
    "use --cookies",
    "use --cookies-from-browser",
    "yt-dlp timed out",
    "timed out",
    "timeout",
    "http error 429",
    "too many requests",
)


def youtube_candidate_payload_contains_text_marker(value: Any, markers: tuple[str, ...]) -> bool:
    if isinstance(value, str):
        text = value.casefold()
        return any(marker in text for marker in markers)
    if isinstance(value, dict):
        return any(
            youtube_candidate_payload_contains_text_marker(item, markers)
            for item in value.values()
        )
    if isinstance(value, list):
        return any(
            youtube_candidate_payload_contains_text_marker(item, markers)
            for item in value
        )
    return False


def youtube_candidate_payload_has_retryable_failure(node: dict[str, Any]) -> bool:
    return youtube_candidate_payload_contains_text_marker(
        node,
        RETRYABLE_CANDIDATE_FAILURE_TEXT_MARKERS,
    )


def youtube_candidate_payload_identity_keys(node: dict[str, Any]) -> set[str]:
    return youtube_candidate_exclusion_keys_from_values(
        video_id=node.get("videoId") or node.get("video_id"),
        url=node.get("url"),
    )


def youtube_candidate_payload_should_contribute_exclusion(node: dict[str, Any]) -> bool:
    if str(node.get("skipReason") or "").strip().casefold() == "previously_processed_candidate":
        return False
    if youtube_candidate_payload_has_retryable_failure(node):
        return False
    return bool(youtube_candidate_payload_identity_keys(node))


def collect_youtube_candidate_exclusion_keys_from_payload(payload: Any) -> set[str]:
    keys: set[str] = set()

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            identity_keys = youtube_candidate_payload_identity_keys(node)
            if identity_keys and youtube_candidate_payload_should_contribute_exclusion(node):
                keys.update(identity_keys)
                return
            if identity_keys:
                return
            for key, value in node.items():
                if key == "debugCandidates":
                    continue
                visit(value)
            return
        if isinstance(node, list):
            for item in node:
                visit(item)

    visit(payload)
    return keys


def load_youtube_candidate_exclusion_keys(
    *,
    candidates_json_paths: Iterable[Path] = (),
    video_ids: Iterable[str] = (),
    urls: Iterable[str] = (),
) -> tuple[str, ...]:
    keys: set[str] = set()
    for video_id in video_ids:
        keys.update(youtube_candidate_exclusion_keys_from_values(video_id=video_id))
    for url in urls:
        keys.update(youtube_candidate_exclusion_keys_from_values(url=url))
    for path in candidates_json_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        keys.update(collect_youtube_candidate_exclusion_keys_from_payload(payload))
    return tuple(sorted(keys))
