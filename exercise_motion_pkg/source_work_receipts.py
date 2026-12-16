"""Stage receipts for source work: process-safe claims, hash-checked bundles, cut dispositions.

Attempt keys stay provenance only. Work is keyed by what determines its result, published
atomically after verification, and consulted by every caller (staged wave and direct bake).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import socket
import time
from pathlib import Path
from typing import Any, Iterator, Mapping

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


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5 or kernel32.GetLastError() == 5  # access denied: exists
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _claim_is_stale(claim: Path, stale_seconds: float) -> bool:
    try:
        owner = json.loads(claim.read_text(encoding="utf-8"))
        age = time.time() - claim.stat().st_mtime
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # unreadable claim: recover rather than wedge the stage
    if age > stale_seconds:
        return True
    return owner.get("host") == socket.gethostname() and not _pid_alive(int(owner.get("pid", 0)))


@contextlib.contextmanager
def stage_claim(
    claims_dir: Path, key: str, *, stale_seconds: float = 7200.0, poll_seconds: float = 1.0,
) -> Iterator[None]:
    """Exclusive, process-safe ownership of one stage key.

    Waiters block (holding no GPU) until the owner releases; claims whose owner process is
    gone, or that exceed ``stale_seconds`` without release, are recovered. Callers must
    recheck their receipt after acquiring: the previous owner may have published it.
    """
    claim = Path(claims_dir) / f"{key}.claim"
    claim.parent.mkdir(parents=True, exist_ok=True)
    mine = {"pid": os.getpid(), "host": socket.gethostname(), "startedAt": time.time()}
    while True:
        try:
            descriptor = os.open(str(claim), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _claim_is_stale(claim, stale_seconds):
                with contextlib.suppress(OSError):
                    claim.unlink()
                continue
            time.sleep(poll_seconds)
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(mine, handle)
        break
    try:
        yield
    finally:
        with contextlib.suppress(OSError, ValueError):
            if json.loads(claim.read_text(encoding="utf-8")).get("pid") == mine["pid"]:
                claim.unlink()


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
