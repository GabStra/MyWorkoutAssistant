"""The source video as a second tracker saw it, for ``validate.score``.

At the package root because it joins the ``source`` and ``validate`` stages, which may not import each other.
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np

from .source.build import clean_track
from .source.evidence import _mapped_pose
from .source.registration import assign_sides
from .validate.source_agreement import Observation


def independent_observation(raw, camera, detector_path: str | Path, clock_path: str | Path,
                            yaw: np.ndarray) -> Observation:
    """``detector_path`` (a ``detect_pose`` output of another model) seen by the registration ``camera``.

    ``raw`` is the clip's ``load_raw_clip``; ``yaw`` the heading rotation the exported figure was turned by.
    """
    raw = replace(raw, track=clean_track(raw.track)[0])     # sides are told apart as source/build.py does
    record = json.loads(Path(detector_path).read_text())["pose"]
    pose = assign_sides(raw, _mapped_pose(raw, record, json.loads(Path(clock_path).read_text())), camera)
    return Observation(pose.times_s, pose.joints, pose.confidence, tuple(pose.names), camera.matrix @ yaw.T,
                       tuple(camera.transform[:2]), camera.swap_bilateral)
