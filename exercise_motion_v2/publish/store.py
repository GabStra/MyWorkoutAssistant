"""The only I/O module of publish: write and re-verify a library directory."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .library import FORMAT, canonical, verify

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
    attachments = {rel: Path(reconstruction_dir) / rel for rel in ATTACHMENTS
                   if reconstruction_dir and (Path(reconstruction_dir) / rel).is_file()}
    if any((out / rel).exists() and rel not in attachments for rel in ATTACHMENTS):
        raise ValueError("unaccounted attachment in output directory")
    files = {"bundle.json": _write(out / "bundle.json", canonical(bundle_doc))}
    for rel, src in attachments.items():
        files[rel] = _write(out / rel, src.read_bytes())
    manifest = out / "manifest.json"
    _write(manifest, json.dumps({"format": bundle_doc["format"], "contractSha256": bundle_doc["contract"]["sha256"],
                                 "files": files}, indent=2, sort_keys=True).encode())
    return manifest


def read_library(out_dir: Path, contract: dict | None = None, *,
                 trusted_evidence: dict[str, str] | None = None) -> dict:
    """Verify library integrity and, if supplied, independent producer evidence digests by member id."""
    out = Path(out_dir)
    manifest = json.loads((out / "manifest.json").read_text())
    files = manifest.get("files") if isinstance(manifest, dict) else None
    expected = {"bundle.json"} | {rel for rel in ATTACHMENTS if (out / rel).exists()}
    if not isinstance(files, dict) or set(files) != expected or manifest.get("format") != FORMAT:
        raise ValueError("invalid library manifest coverage or format")
    for rel, digest in files.items():
        path = out / rel
        if not path.is_file() or not path.resolve().is_relative_to(out.resolve()):
            raise ValueError(f"{rel} is missing or outside the library manifest root")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{rel} does not match the manifest")
        if rel == "bundle.json":
            doc = json.loads(data)
    problems = verify(doc, contract)
    if problems:
        raise ValueError("; ".join(problems))
    if manifest.get("contractSha256") != doc["contract"]["sha256"]:
        raise ValueError("library manifest contract mismatch")
    if trusted_evidence is not None:
        actual = {m["id"]: m["sourceEvidence"]["sourceEvidenceSha256"] for m in doc["segments"]}
        if actual != trusted_evidence:
            raise ValueError("library differs from trusted producer evidence")
    return doc
