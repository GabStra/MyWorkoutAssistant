"""Solve a target knee position using the original bend plane."""
import numpy as np


def _two_bone_knee(hip, ankle, knee, foot, target, upper, lower):
    thigh = knee - hip
    axis = (ankle - hip) / max(float(np.linalg.norm(ankle - hip)), 1e-12)
    along = (upper ** 2 - lower ** 2 + target ** 2) / (2. * target)
    height = np.sqrt(max(upper ** 2 - along ** 2, 0.))
    pole = thigh - axis * np.dot(thigh, axis)
    magnitude = float(np.linalg.norm(pole))
    if magnitude < 1e-9:
        toe = foot - ankle
        pole = toe - axis * np.dot(toe, axis)
        magnitude = float(np.linalg.norm(pole))
        if magnitude < 1e-9:
            pole = np.cross(axis, np.eye(3)[np.argmin(np.abs(axis))])
            magnitude = max(float(np.linalg.norm(pole)), 1e-12)
    return hip + along * axis + height * (pole / magnitude)
