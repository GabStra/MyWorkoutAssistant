"""The only I/O module of publish: write and re-verify a library directory."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .library import canonical, verify

ATTACHMENTS = ("raw/motion.raw.json", "cleaned/ground.metadata.json")  # external formats kept byte-for-byte


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return hashlib.sha256(data).hexdigest()


def write_library(out_dir: Path, bundle_doc: dict, *, reconstruction_dir: Path | None = None,
                  contract: dict | None = None) -> Path:
    """``bundle.json`` + ``manifest.json`` (+ verbatim motion.raw.json / ground.metadata.json). Returns the manifest."""
    problems = verify(bundle_doc, contract)
    if problems:
        raise ValueError("; ".join(problems))
    out = Path(out_dir)
    files = {"bundle.json": _write(out / "bundle.json", canonical(bundle_doc))}
    for rel in ATTACHMENTS if reconstruction_dir else ():
        src = Path(reconstruction_dir) / rel
        if src.exists():
            files[rel] = _write(out / rel, src.read_bytes())
    manifest = out / "manifest.json"
    _write(manifest, json.dumps({"format": bundle_doc["format"], "contractSha256": bundle_doc["contract"]["sha256"],
                                 "files": files}, indent=2, sort_keys=True).encode())
    return manifest


def read_library(out_dir: Path, contract: dict | None = None) -> dict:
    """Load a library, re-hash every file against the manifest, verify the bundle."""
    out = Path(out_dir)
    manifest = json.loads((out / "manifest.json").read_text())
    for rel, digest in manifest["files"].items():
        if hashlib.sha256((out / rel).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{rel} does not match the manifest")
    doc = json.loads((out / "bundle.json").read_text())
    problems = verify(doc, contract)
    if problems:
        raise ValueError("; ".join(problems))
    return doc
