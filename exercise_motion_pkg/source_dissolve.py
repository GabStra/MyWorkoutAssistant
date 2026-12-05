"""Streaming evidence for spatially distributed cross-dissolves."""

from collections import deque

import cv2
import numpy as np
from scenedetect.detector import SceneDetector


class DissolveDetector(SceneDetector):
    """Track persistent fixed-pixel contrast changes rather than cut spikes.

    An opacity ramp changes the same edges in the same direction over
    successive exposures, even while the two subjects move independently.
    Require agreement in multiple spatial tiles so a moving limb alone
    cannot trigger the detector. This is not a general continuity proof.
    """

    def __init__(self, frame_rate: float):
        super().__init__()
        self._lag = max(1, round(frame_rate * 0.133))
        self._frames = deque(maxlen=2 * self._lag + 1)
        self._run = None
        self.intervals: list[dict[str, float | str]] = []

    def process_frame(self, timecode, frame_img):
        image = cv2.resize(frame_img, (192, 108), interpolation=cv2.INTER_AREA).astype(np.float32)
        contrast = image - cv2.GaussianBlur(image, (0, 0), 2)
        self._frames.append((float(timecode.seconds), contrast))
        if len(self._frames) != self._frames.maxlen:
            return []
        left, earlier = self._frames[0]
        center, middle = self._frames[self._lag]
        right, later = self._frames[-1]
        first, second = (_tile_deltas(delta) for delta in (middle - earlier, later - middle))
        first_rms = np.sqrt(np.mean(first**2, axis=1))
        second_rms = np.sqrt(np.mean(second**2, axis=1))
        energy = first_rms * second_rms
        cosine = np.mean(first * second, axis=1) / np.maximum(energy, 1e-6)
        supported = np.count_nonzero((first_rms > 1.5) & (second_rms > 1.5) & (cosine > 0.65)) >= 3
        if supported:
            if self._run is None:
                self._run = (left, center, center, right)
            else:
                self._run = (*self._run[:2], center, right)
        elif self._run is not None and center - self._run[2] > 0.10:
            self._finish_run()
        return []

    def post_process(self, timecode):
        self._finish_run()
        return []

    def _finish_run(self):
        run, self._run = self._run, None
        if run is None:
            return
        left, first, last, right = run
        if last - first < 0.16:
            return
        observation = {
            "kind": "inferred_dissolve",
            # The weak leading/trailing blend need not meet the core test.
            # Reserve context outside the first/last supporting triplets.
            "startSeconds": round(max(0.0, left - 0.36), 6),
            "endSeconds": round(right + 0.36, 6),
            "firstSupportedSeconds": round(first, 6),
            "lastSupportedSeconds": round(last, 6),
        }
        self.intervals.append(observation)


def _tile_deltas(delta):
    tiles = delta.reshape(3, 36, 4, 48, 3).transpose(0, 2, 1, 3, 4).reshape(12, -1)
    return tiles - tiles.mean(axis=1, keepdims=True)
