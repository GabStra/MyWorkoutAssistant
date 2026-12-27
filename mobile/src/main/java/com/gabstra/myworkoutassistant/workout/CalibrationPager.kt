package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState

/** Puts the workout controls one swipe away from a calibration or RIR screen, as on the watch. */
@Composable
fun CalibrationPager(
    setState: WorkoutState.Set,
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    onLeaveWorkout: () -> Unit,
    content: @Composable () -> Unit,
) {
    val pagerState = rememberPagerState(initialPage = 1, pageCount = { 2 })
    val controlsLabel = stringResource(R.string.loc_workout_controls)
    val calibrationLabel = stringResource(R.string.loc_ctx_counter_calibration)
    CustomHorizontalPager(
        modifier = Modifier.fillMaxSize(),
        pagerState = pagerState,
        pageLabel = { index -> if (index == 0) controlsLabel else calibrationLabel },
    ) { page ->
        if (page == 0) {
            PageButtons(setState, viewModel, hapticsViewModel, onLeaveWorkout = onLeaveWorkout)
        } else {
            content()
        }
    }
}
