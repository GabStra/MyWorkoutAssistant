package com.gabstra.myworkoutassistant.e2e.fixtures

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavController
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.composables.LocalTopOverlayController
import com.gabstra.myworkoutassistant.composables.rememberTopOverlayController
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.ExercisePreviewFixture
import com.gabstra.myworkoutassistant.screens.ExerciseScreen

/**
 * Test host that renders the production [ExerciseScreen] on the real Wear round window.
 *
 * It mirrors the in-app preview host (theme + overlay controller + `ExerciseScreen`) so the
 * boundary-value checks exercise the same pager, page padding, circular mask and set detail
 * composables users see. Unlike the old direct `WeightSetScreen` harness it does not override
 * [androidx.compose.ui.platform.LocalDensity], so layout is measured with the emulator's actual
 * density and window size.
 *
 * The caller builds and seeds the fixture before composition, which keeps the rendered value
 * deterministic without mutating state from inside a composition side effect.
 */
@Composable
internal fun WearSetBoundaryExerciseHost(
    fixture: ExercisePreviewFixture,
    modifier: Modifier = Modifier,
) {
    MyWorkoutAssistantTheme {
        val context = LocalContext.current
        val navController = remember(context) { NavController(context) }
        val hapticsViewModel = remember(context) {
            HapticsViewModel(context, HapticsHelper(context))
        }
        val topOverlayController = rememberTopOverlayController()

        DisposableEffect(fixture.viewModel) {
            onDispose { fixture.viewModel.workoutTimerService.unregisterAll() }
        }

        CompositionLocalProvider(LocalTopOverlayController provides topOverlayController) {
            Box(
                modifier = modifier
                    .fillMaxSize()
                    .background(MaterialTheme.colorScheme.background)
            ) {
                ExerciseScreen(
                    viewModel = fixture.viewModel,
                    hapticsViewModel = hapticsViewModel,
                    state = fixture.state,
                    hearthRateChart = { _ -> },
                    navController = navController,
                )
            }
        }
    }
}
