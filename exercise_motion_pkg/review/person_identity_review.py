"""Conservative, opt-in visual adjudication of secondary person detections.

The detector exports exact evidence without running a second GPU model. A host
review can then be consumed by the same production entry. No track interpolation:
an exemption covers only the exact sampled detections shown to the reviewer.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from exercise_motion_pkg.source_validation.person_identity import (
    REVIEW_DIRECTORY_ENV,
    CAPTURE_DIRECTORY_ENV,
    POLICY_VERSION,
    MAX_REVIEW_DETECTIONS,
    PROMPT,
    digest_file,
    digest_json,
    write_json,
    is_certain_dummy,
    is_certain_human,
    render_target,
    apply_source_identity_review,
)


def review_manifest(manifest_path: Path, *, caption_images: Any, runtime_model: str) -> dict:
    """One bounded call per four exact targets plus a real-person control."""
    from exercise_motion_pkg.segment_detection import extract_json_object

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest["bindingSha256"] != digest_json(manifest["binding"])
            or manifest["promptSha256"] != digest_json(PROMPT)):
        raise ValueError("Identity evidence binding/policy mismatch")
    targets = manifest["targets"]
    if not 1 <= len(targets) <= MAX_REVIEW_DETECTIONS:
        raise ValueError("Identity review exceeds bounded budget")

    def classify(entries: list[dict]) -> dict:
        paths = [manifest_path.parent / row["image"] for row in entries]
        if any(digest_file(path) != row["imageSha256"] for path, row in zip(paths, entries)):
            raise ValueError("Identity evidence image changed")
        raw = caption_images(frame_paths=paths, prompt=PROMPT, max_tokens=384,
                             request_timeout_seconds=180, disable_reasoning=True,
                             temperature=0, top_p=1, top_k=0)
        try:
            decision = extract_json_object(raw)
        except (ValueError, TypeError):
            decision = {"identity": "unknown", "uncertain": True}
        return {"decision": decision, "raw": raw}

    control = classify([manifest["humanControl"]])
    receipt = {"manifestSha256": digest_json(manifest), "runtimeModel": runtime_model,
               "humanControl": control["decision"], "humanControlRaw": control["raw"], "batches": []}
    if is_certain_human(control["decision"]):
        for start in range(0, len(targets), 4):
            batch = classify(targets[start:start + 4])
            batch["targetIndices"] = list(range(start, min(start + 4, len(targets))))
            receipt["batches"].append(batch)
            write_json(manifest_path.parent / "review-progress.json", receipt)
    write_json(manifest_path.parent / "review.json", receipt)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--model", required=True, help="Exact expected /v1/models model ID")
    args = parser.parse_args()
    import httpx
    from exercise_motion_pkg.gpu_lock import gpu_stage_lock
    from exercise_motion_pkg.segment_detection import LlamaCppVisionClient

    with gpu_stage_lock(stage="source_person_identity_review"):
        response = httpx.get(args.base_url.rstrip("/") + "/v1/models", timeout=10)
        response.raise_for_status()
        if args.model not in [row.get("id") for row in response.json().get("data", [])]:
            raise RuntimeError("Requested vision model is not served")
        client = LlamaCppVisionClient(args.base_url, args.model, request_timeout_seconds=180,
                                     max_recovery_retries=0)
        result = review_manifest(args.manifest, caption_images=client.caption_images,
                                 runtime_model=args.model)
    print(json.dumps(result, indent=2))



def _run_as_script():
    main()


if __name__ == "__main__":
    _run_as_script()
