package com.gabstra.myworkoutassistant.screens

import androidx.compose.runtime.Composable
import com.gabstra.myworkoutassistant.preview.Watch4Previews

/** Workout heart-rate readout in each tap mode and long-press source, inside the real screen. */
private fun hrScenario(mode: Int, label: String? = null, bpm: Int? = null) = liveEnduranceScenario.copy(
    name = "hr_readout_${mode}_${label}_$bpm",
    showTargetChip = false,
    hrDisplayMode = mode,
    hrSourceLabel = label,
    hrBpm = bpm,
)

@Watch4Previews
@Composable
private fun WorkoutHrBpmPreview() = ExerciseScreenPreviewScenario(hrScenario(0))

@Watch4Previews
@Composable
private fun WorkoutHrPercentPreview() = ExerciseScreenPreviewScenario(hrScenario(1))

@Watch4Previews
@Composable
private fun WorkoutHrSensorSourcePreview() = ExerciseScreenPreviewScenario(hrScenario(2, "Sensor"))

/** A connected strap or band is named by its device, the longest label this readout gets. */
@Watch4Previews
@Composable
private fun WorkoutHrDeviceSourcePreview() =
    ExerciseScreenPreviewScenario(hrScenario(2, "Polar H10 A1B2C3D4"))

@Watch4Previews
@Composable
private fun WorkoutHrNoSignalPreview() = ExerciseScreenPreviewScenario(hrScenario(0, bpm = 0))
