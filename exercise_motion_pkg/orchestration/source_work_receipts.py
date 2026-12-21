"""Stage receipts for source work: process-safe claims, hash-checked bundles, cut dispositions.

Attempt keys stay provenance only. Work is keyed by what determines its result, published
atomically after verification, and consulted by every caller (staged wave and direct bake).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Mapping

from exercise_motion_pkg.infrastructure.stage_claim import (
    _claim_is_stale as _claim_is_stale,
    _pid_alive as _pid_alive,
    stage_claim as stage_claim,
)


RECEIPT_SCHEMA_VERSION = 1
BUNDLE_MANIFEST = "bundle.json"
DISPOSITION_STATUSES = frozenset({
    "ready", "deterministic_rejection", "evidence_exhausted", "pending_inference_terminal"})


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def digest_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)


def publish_bundle(
    bundle_root: Path, key: str, files: Mapping[str, Path], meta: Mapping[str, Any],
) -> Path | None:
    """Atomically publish hash-checked copies of ``files`` (relative name -> source path).

    The bundle is visible only after every file is copied and re-hashed. An existing valid
    bundle is kept (receipts are immutable); a corrupt one is replaced.
    """
    bundle_root = Path(bundle_root)
    final = bundle_root / key
    if load_bundle(bundle_root, key) is not None:
        return final
    staging = bundle_root / f".staging-{key}-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        entries: dict[str, dict[str, Any]] = {}
        for name, source in files.items():
            source = Path(source)
            if not source.is_file():
                return None
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            expected = sha256_file(source)
            if sha256_file(target) != expected:
                return None
            entries[name] = {"sha256": expected, "bytes": target.stat().st_size}
        _write_json_atomic(staging / BUNDLE_MANIFEST, {
            "schemaVersion": RECEIPT_SCHEMA_VERSION, "key": key, "files": entries,
            "meta": dict(meta), "publishedAt": time.time(),
        })
        if final.exists():
            shutil.rmtree(final, ignore_errors=True)
        os.replace(staging, final)
        return final
    except OSError:
        return None
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def load_bundle(bundle_root: Path, key: str) -> tuple[Path, dict[str, Any]] | None:
    """Return ``(directory, manifest)`` only if every file still matches its recorded hash."""
    directory = Path(bundle_root) / key
    try:
        manifest = json.loads((directory / BUNDLE_MANIFEST).read_text(encoding="utf-8"))
        if manifest.get("schemaVersion") != RECEIPT_SCHEMA_VERSION or manifest.get("key") != key:
            return None
        for name, entry in manifest["files"].items():
            path = directory / name
            if path.stat().st_size != entry["bytes"] or sha256_file(path) != entry["sha256"]:
                return None
        return directory, manifest
    except (OSError, ValueError, KeyError, TypeError):
        return None


def disposition_path(root: Path, cut_key: str) -> Path:
    return Path(root) / f"{cut_key}.json"


def write_disposition(
    root: Path, cut_key: str, *, status: str, reason: str, fingerprint: str,
    detail: Mapping[str, Any] | None = None,
) -> Path:
    """Persist a cut-level decision with the dependency fingerprint it depends on.

    Only stable outcomes exist as statuses. Transient failures, timeouts, interruptions and
    budget stops have no status and therefore cannot be persisted as negative verdicts.
    """
    if status not in DISPOSITION_STATUSES:
        raise ValueError(f"unsupported disposition status: {status}")
    path = disposition_path(root, cut_key)
    _write_json_atomic(path, {
        "schemaVersion": RECEIPT_SCHEMA_VERSION, "cutKey": cut_key, "status": status,
        "reason": reason, "dependencyFingerprint": fingerprint, "detail": dict(detail or {}),
        "recordedAt": time.time(),
    })
    return path


def read_disposition(root: Path, cut_key: str, *, fingerprint: str) -> dict[str, Any] | None:
    """The stored disposition, or ``None`` when absent or when a dependency has changed."""
    try:
        value = json.loads(disposition_path(root, cut_key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or value.get("schemaVersion") != RECEIPT_SCHEMA_VERSION
            or value.get("status") not in DISPOSITION_STATUSES
            or value.get("dependencyFingerprint") != fingerprint):
        return None
    return value
