"""Noise-aware phase signal measurements without shifting the observed clock."""
from __future__ import annotations

import math
import statistics
from typing import Any

from ...contracts.repetition_phase import complete_repetition, major_phase_sequence


def major_repetition_phase_sequence(values: list[float]) -> list[str]:
    return major_phase_sequence(values)


def robust_phase_track_values(values: list[float]) -> list[float]:
    """Suppress isolated pose jitter without shifting the repetition timeline."""
    numeric = [float(value) for value in values]
    # Very short tracks are already sparse evidence; a median filter can erase
    # their sole interior extreme.  Exact-video validation normally has many
    # more samples, where isolated detector jitter can be removed safely.
    if len(numeric) < 7:
        return numeric
    smoothed: list[float] = []
    for index in range(len(numeric)):
        if index == 0:
            # Preserve the actual clip boundary. Replacing it with a local
            # median can hide a completed return that finishes with small
            # tracker drift beyond the initial coordinate.
            smoothed.append(numeric[index])
            continue
        elif index == len(numeric) - 1:
            smoothed.append(numeric[index])
            continue
        else:
            neighborhood = numeric[index - 1 : index + 2]
        smoothed.append(float(statistics.median(neighborhood)))
    raw_phase_sequence = major_repetition_phase_sequence(numeric)
    smoothed_phase_sequence = major_repetition_phase_sequence(smoothed)
    if len(raw_phase_sequence) >= 5 and len(smoothed_phase_sequence) < len(raw_phase_sequence):
        # Repeated alternating excursions are evidence of multiple cycles, not
        # an isolated detector spike. Keep them visible so an overlong cut is
        # rejected instead of being flattened into an apparently clean clip.
        return numeric
    return smoothed


def trim_isolated_endpoint_phase_outliers(values: list[float]) -> list[float]:
    if len(values) < 3:
        return [float(value) for value in values]
    trimmed = [float(value) for value in values]
    if abs(trimmed[0] - trimmed[1]) > max(abs(trimmed[1] - trimmed[2]), 1e-8) * 1.5:
        trimmed[0] = trimmed[1]
    if abs(trimmed[-1] - trimmed[-2]) > max(abs(trimmed[-2] - trimmed[-3]), 1e-8) * 1.5:
        trimmed[-1] = trimmed[-2]
    return trimmed


def phase_track_signal_evidence(values: list[float]) -> dict[str, Any]:
    """Resolve motion against noise measured from the same pose track.

    This deliberately avoids a fixed body-size or exercise-specific amplitude
    floor.  A phase excursion is usable when it separates from the track's
    endpoint variability and from the high-frequency residual removed by the
    deterministic median smoother.
    """
    raw_values = trim_isolated_endpoint_phase_outliers(values)
    smoothed_values = robust_phase_track_values(raw_values)
    if not smoothed_values:
        return {
            "resolved": False,
            "reason": "empty_phase_track",
            "smoothedValues": smoothed_values,
        }

    endpoint_sample_count = max(1, int(round(math.sqrt(len(smoothed_values)) / 2.0)))
    endpoint_values = (
        smoothed_values[:endpoint_sample_count]
        + smoothed_values[-endpoint_sample_count:]
    )
    baseline = float(statistics.median(endpoint_values))
    baseline_deviations = [abs(value - baseline) for value in endpoint_values]
    endpoint_disagreement = float(statistics.median(baseline_deviations))
    # Different endpoint levels are signal, not measurement noise. Estimate
    # within each window separately; this remains a heuristic, not an error bound.
    endpoint_noise = max(
        float(statistics.median(abs(value - statistics.median(window)) for value in window))
        for window in (
            smoothed_values[:endpoint_sample_count],
            smoothed_values[-endpoint_sample_count:],
        )
    )

    residuals = [abs(raw - smooth) for raw, smooth in zip(raw_values, smoothed_values)]
    residual_noise = float(statistics.median(residuals)) if residuals else 0.0
    noise_envelope = endpoint_noise + residual_noise
    turning_excursion = max(abs(value - baseline) for value in smoothed_values)
    resolved = turning_excursion > noise_envelope and turning_excursion > 0.0
    return_admission_resolved = (
        turning_excursion > endpoint_disagreement + residual_noise
        and turning_excursion > 0.0
    )
    if complete_repetition(smoothed_values, exactly_one=False)[0]:
        resolved = resolved and return_admission_resolved
    return {
        "resolved": resolved,
        "reason": "phase_excursion_separates_from_clip_noise" if resolved else "phase_excursion_not_resolved_from_clip_noise",
        "smoothedValues": smoothed_values,
        "endpointSampleCount": endpoint_sample_count,
        "baselineValue": baseline,
        "endpointNoise": endpoint_noise,
        "endpointDisagreement": endpoint_disagreement,
        "positionalUncertaintyBound": None,
        # Preserve the previous admission constraint for returning tracks.
        # Separating noise must not silently admit previously unresolved cycles.
        "returnAdmissionResolved": return_admission_resolved,
        "evidenceScope": "sampled_scalar_track_not_physical_visibility",
        "residualNoise": residual_noise,
        "noiseEnvelope": noise_envelope,
        "turningExcursion": turning_excursion,
        "excursionToNoiseRatio": (
            turning_excursion / noise_envelope
            if noise_envelope > 1e-12
            else None
        ),
    }
