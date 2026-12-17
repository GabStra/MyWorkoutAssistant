package com.gabstra.myworkoutassistant.e2e.fixtures

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import com.gabstra.myworkoutassistant.composables.KeepOn
import com.gabstra.myworkoutassistant.screens.ExercisePreviewFixture

/**
 * Wraps the existing production-screen preview host in the real production [KeepOn].
 *
 * The `enableDimming` argument is read from the real shared view-model gate
 * (`WorkoutViewModel.enableDimming`), never from a fixture constant. The wrapped host is the
 * same one used by the other Wear screen tests, so this exercises the real Wear window with the
 * production set screen and `KeepOn` timer/pointer handler.
 */
@Composable
internal fun WearDimmingRegularSetHost(
    fixture: ExercisePreviewFixture,
    observeDisplay: @Composable () -> Unit,
) {
    val enableDimming by fixture.viewModel.enableDimming
    KeepOn(
        appViewModel = fixture.viewModel,
        keepInteractive = true,
        enableDimming = enableDimming,
    ) {
        observeDisplay()
        WearSetBoundaryExerciseHost(fixture = fixture)
    }
}

/**
 * Wraps the existing deterministic calibration-load screen host in the real production [KeepOn].
 *
 * The gate is the real shared `WorkoutViewModel.enableDimming` value for the
 * `CalibrationLoadSelection` state, not a fixture-owned flag.
 */
@Composable
internal fun WearDimmingCalibrationHost(
    fixture: CalibrationLoadScreenScenario,
    observeDisplay: @Composable () -> Unit,
) {
    val enableDimming by fixture.viewModel.enableDimming
    KeepOn(
        appViewModel = fixture.viewModel,
        keepInteractive = true,
        enableDimming = enableDimming,
    ) {
        observeDisplay()
        CalibrationLoadScreenFixtureContent(fixture = fixture)
    }
}
