"""Keep enough storage for checkpoints before starting expensive motion work."""
from pathlib import Path
import errno
import shutil
import json
import os
import tempfile
import time
from typing import Any


INSUFFICIENT_STORAGE_EXIT_CODE = 75
DEFAULT_STORAGE_RESERVE_BYTES = 2 * 1024**3


class InsufficientStorageError(OSError):
    pass


def is_storage_failure(error: Exception) -> bool:
    return isinstance(error, InsufficientStorageError) or (
        isinstance(error, OSError) and error.errno == errno.ENOSPC)


def require_storage_reserve(path: Path, *, reserve_bytes: int = DEFAULT_STORAGE_RESERVE_BYTES) -> None:
    existing = path.expanduser().resolve()
    # Windows disk-space queries can reject long checkpoint file paths.
    while not existing.is_dir():
        parent = existing.parent
        if parent == existing:
            raise FileNotFoundError(errno.ENOENT, "No directory available for storage check", str(existing))
        existing = parent
    free = shutil.disk_usage(existing).free
    if free < reserve_bytes:
        raise InsufficientStorageError(
            f"Motion processing stopped before exhausting storage: {free / 1024**3:.2f} GiB free, "
            f"{reserve_bytes / 1024**3:.2f} GiB required at {existing}. "
            "Free space and resume the saved checkpoints.")


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Commit persistent pipeline state by replace, never by truncating in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)
