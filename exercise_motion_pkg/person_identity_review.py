"""Conservative, opt-in visual adjudication of secondary person detections.

The detector exports exact evidence without running a second GPU model. A host
review can then be consumed by the same production entry. No track interpolation:
an exemption covers only the exact sampled detections shown to the reviewer.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
from typing import Any

REVIEW_DIRECTORY_ENV = "MWA_POSE_IDENTITY_REVIEW_DIR"
CAPTURE_DIRECTORY_ENV = "MWA_POSE_IDENTITY_CAPTURE_DIR"
POLICY_VERSION = 1
MAX_REVIEW_DETECTIONS = 32
PROMPT = """Inspect ONLY the red-boxed target in EVERY image. Each image includes
the source frame and an enlarged target crop. Classify the targets collectively
as human, manufactured_dummy, or unknown. A stationary person, partial person,
occluded person, reflection, protective clothing, or low pose confidence is NOT
evidence of a dummy. Only choose manufactured_dummy if EVERY target is visibly
an inanimate training mannequin with positive manufactured-body evidence AND
a visible nonhuman construction feature (stand/pedestal, molded joint/seam,
or explicitly artificial incomplete anatomy). If any target could be human,
choose human or unknown. Do not classify the unboxed exercising person.
Return JSON only:
{"identity":"human|manufactured_dummy|unknown","uncertain":true,
"allTargetsReviewed":true,"manufacturedBodyVisible":false,
"nonhumanConstructionVisible":false,"evidence":"brief visible evidence"}
Set uncertain=false only when the target identity is unambiguous in every image.
"""


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest_json(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def is_certain_dummy(decision: Any) -> bool:
    return bool(
        isinstance(decision, dict)
        and decision.get("identity") == "manufactured_dummy"
        and decision.get("uncertain") is False
        and decision.get("allTargetsReviewed") is True
        and decision.get("manufacturedBodyVisible") is True
        and decision.get("nonhumanConstructionVisible") is True
        and isinstance(decision.get("evidence"), str)
        and decision["evidence"].strip()
    )


def is_certain_human(decision: Any) -> bool:
    return bool(isinstance(decision, dict) and decision.get("identity") == "human"
                and decision.get("uncertain") is False
                and decision.get("allTargetsReviewed") is True)


def render_target(frame: Any, bbox: list[float], path: Path) -> None:
    import cv2
    import numpy as np

    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bbox
    left, top = max(0, int(x1) - 12), max(0, int(y1) - 12)
    right, bottom = min(width, int(x2) + 13), min(height, int(y2) + 13)
    annotated = frame.copy()
    cv2.rectangle(annotated, (int(x1), int(y1)), (int(x2), int(y2)), (0, 0, 255), 2)
    crop = annotated[top:bottom, left:right]
    if not crop.size:
        raise ValueError("Empty person identity crop")
    crop = cv2.resize(crop, (max(1, round(crop.shape[1] * height / crop.shape[0])), height))
    combined = np.concatenate((annotated, crop), axis=1)
    if not cv2.imwrite(str(path), combined):
        raise OSError(f"Could not write person identity evidence: {path}")


def apply_source_identity_review(*, video_path: Path, model_path: Path,
                                samples: list[Any], metadata: Any) -> tuple[list[Any], dict]:
    """Keep raw detections unless an exact, complete visual receipt permits removal."""
    from .pose_prefilter import select_dominant_detection

    directory = os.environ.get(REVIEW_DIRECTORY_ENV)
    capture_directory = os.environ.get(CAPTURE_DIRECTORY_ENV)
    audit: dict[str, Any] = {"policyVersion": POLICY_VERSION, "excludedDetectionCount": 0}
    review_requested = directory and any(len(sample.detections) > 1 for sample in samples)
    if not capture_directory and not review_requested:
        audit["status"] = "not_requested"
        return samples, audit
    binding = {
        "policyVersion": POLICY_VERSION, "sourceSha256": digest_file(video_path),
        "modelSha256": digest_file(Path(model_path)), "fps": metadata.fps,
        "samples": [{"timeSeconds": s.time_seconds,
                     "detections": [asdict(d) for d in s.detections]} for s in samples],
    }
    key = digest_json(binding)
    if capture_directory:
        capture_output = Path(capture_directory) / key
        capture_output.mkdir(parents=True, exist_ok=True)
        # Capture before either the review budget or the caller's count gate.
        write_json(capture_output / "raw-detections.json", {"binding": binding, "bindingSha256": key})
        audit["rawCapturePath"] = str(capture_output / "raw-detections.json")
    if not review_requested:
        audit["status"] = "not_requested"
        return samples, audit
    output = Path(directory) / key
    output.mkdir(parents=True, exist_ok=True)
    targets = []
    control = None
    for sample_index, sample in enumerate(samples):
        if len(sample.detections) < 2:
            continue
        dominant = select_dominant_detection(sample, metadata=metadata)
        for detection_index, detection in enumerate(sample.detections):
            entry = {"sampleIndex": sample_index, "detectionIndex": detection_index,
                     "frameIndex": round(sample.time_seconds * metadata.fps),
                     "bbox": list(detection.bbox)}
            if detection is dominant:
                if control is None:
                    control = entry
            else:
                targets.append(entry)
    audit.update({"bindingSha256": key, "directory": str(output), "rawSamples": binding["samples"]})
    if len(targets) > MAX_REVIEW_DETECTIONS or control is None:
        audit["status"] = "review_limit_or_missing_control"
        return samples, audit
    import cv2
    capture = cv2.VideoCapture(str(video_path))
    try:
        for index, entry in enumerate([*targets, control]):
            path = output / f"target-{index:03d}.png"
            capture.set(cv2.CAP_PROP_POS_FRAMES, entry["frameIndex"])
            ok, frame = capture.read()
            if not ok:
                raise ValueError("Could not decode exact person identity frame")
            render_target(frame, entry["bbox"], path)
            entry.update({"image": path.name, "imageSha256": digest_file(path)})
    finally:
        capture.release()
    manifest = {"binding": binding, "bindingSha256": key, "targets": targets,
                "humanControl": control, "promptSha256": digest_json(PROMPT)}
    manifest_path = output / "manifest.json"
    write_json(manifest_path, manifest)
    audit["manifest"] = str(manifest_path)
    receipt_path = output / "review.json"
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        audit["status"] = "awaiting_visual_review"
        return samples, audit
    # Bind evidence images, exact detections, source bytes, prompt and all decisions.
    if (receipt.get("manifestSha256") != digest_json(manifest)
            or not is_certain_human(receipt.get("humanControl"))
            or not receipt.get("runtimeModel")
            or not isinstance(receipt.get("batches"), list)):
        audit["status"] = "invalid_review"
        return samples, audit
    allowed = set()
    seen = set()
    for batch in receipt["batches"]:
        indices = batch.get("targetIndices") if isinstance(batch, dict) else None
        if (not isinstance(indices, list) or not indices or
                any(type(i) is not int or i < 0 or i >= len(targets) or i in seen for i in indices)
                or len(set(indices)) != len(indices)):
            audit["status"] = "invalid_review"
            return samples, audit
        seen.update(indices)
        if is_certain_dummy(batch.get("decision")):
            allowed.update((targets[i]["sampleIndex"], targets[i]["detectionIndex"]) for i in indices)
    if seen != set(range(len(targets))):
        audit["status"] = "incomplete_review"
        return samples, audit
    filtered = [replace(sample, detections=[d for j, d in enumerate(sample.detections)
                                            if (i, j) not in allowed])
                for i, sample in enumerate(samples)]
    audit.update({"status": "reviewed", "excludedDetectionCount": len(allowed), "receipt": receipt})
    return filtered, audit


def review_manifest(manifest_path: Path, *, caption_images: Any, runtime_model: str) -> dict:
    """One bounded call per four exact targets plus a real-person control."""
    from .segment_detection import extract_json_object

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
    from .gpu_lock import gpu_stage_lock
    from .segment_detection import LlamaCppVisionClient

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


if __name__ == "__main__":
    main()
