"""Source pose digests and identity of verified in-memory associations."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def _payload_digest(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=float)
    return hashlib.blake2b(encoded.encode("utf-8"), digest_size=16).hexdigest()


class _SourcePhaseAssociationAuthority:
    def __deepcopy__(self, _memo):
        return self


_SOURCE_PHASE_ASSOCIATION_AUTHORITY = _SourcePhaseAssociationAuthority()
_SOURCE_PHASE_ASSOCIATION_KEY = "_verifiedSourcePoseAssociationAuthority"


def _canonical_source_pose_sha256(payload: dict[str, Any]) -> str:
    # Video identity and the in-memory authority token are bound separately.
    # Keep any serialized value (including a forged token) in the digest.
    content = {key: value for key, value in payload.items() if key != "sourceVideoSha256"}
    frames = content.get("frames")
    if isinstance(frames, list):
        content["frames"] = [
            {key: value for key, value in frame.items() if key != _SOURCE_PHASE_ASSOCIATION_KEY}
            if isinstance(frame, dict)
            and frame.get(_SOURCE_PHASE_ASSOCIATION_KEY) is _SOURCE_PHASE_ASSOCIATION_AUTHORITY
            else frame
            for frame in frames
        ]
    encoded = json.dumps(
        content,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
