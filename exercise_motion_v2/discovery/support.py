"""Ask the vision model for one structured support observation. Code verifies it against the detector tracks."""
from __future__ import annotations

from typing import Sequence

from exercise_motion_v2.discovery.llama_server import cached_chat
from exercise_motion_v2.discovery.model import ClientError
from exercise_motion_v2.discovery.reply import extract_json

CHOICES = {
    "Foot": ("stationary_full_sole", "partial", "moving", "airborne", "not_visible"),
    "FootSurface": ("ground", "bench", "platform", "other", "not_visible"),
    "FootSurfaceMotion": ("stationary", "moving", "not_visible"),
    "FootContactContinuity": ("continuous", "intermittent", "not_visible"),
}
ON_GROUND = ("on_ground", "off_ground", "not_visible")
CONTINUITY = CHOICES["FootContactContinuity"]
# Knees and hands feed source.support_tilt; receipts written before these keys simply claim no such contact.
BODY_CHOICES = {"Knee": ON_GROUND, "KneeContactContinuity": CONTINUITY,
                "Hand": ON_GROUND, "HandContactContinuity": CONTINUITY}
KEYS = {side + suffix: values for side in ("left", "right")
        for suffix, values in {**CHOICES, **BODY_CHOICES}.items()}
PROMPT = ("These frames are in time order from one exercise repetition. For the person's own left and right foot, "
          "report only what is visible: how the sole rests, on which surface, whether that surface moves and "
          "whether contact is unbroken across all frames. Also report whether each knee and each hand rests on the "
          "ground (a hand holding a weight or handle that is off the floor is off_ground) and whether that contact is "
          "unbroken. 'Visible' means the shoe or knee can be seen in the picture; you never need to see the underside "
          "of a sole. A shoe standing flat on the floor in every frame is stationary_full_sole, on ground, stationary "
          "and continuous. Answer 'not_visible' only when the part is hidden or outside the picture.")


def observe_support(base_url: str, images: Sequence[bytes], video_sha: str, timeout_s: float = 240.0) -> dict:
    """Support receipt in the source stage's format. Raises ``ClientError`` on a missing or off-list answer."""
    schema = {"type": "object", "additionalProperties": False, "required": list(KEYS),
              "properties": {key: {"type": "string", "enum": list(values)} for key, values in KEYS.items()}}
    answer = extract_json(cached_chat(base_url, PROMPT, images, timeout_s, schema, "support"))
    if not isinstance(answer, dict) or any(answer.get(key) not in values for key, values in KEYS.items()):
        raise ClientError("support answer is incomplete or off-list")
    return {"sourceVideoSha256": video_sha, "status": "observed", "unresolvedClaims": [],
            "observation": {key: answer[key] for key in KEYS}}
