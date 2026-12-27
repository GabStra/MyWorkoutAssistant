package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.HapticsViewModel
import com.gabstra.myworkoutassistant.notifications.isAppInForeground
import com.gabstra.myworkoutassistant.notifications.showTimerCompletedNotification
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import java.time.LocalDateTime

@Composable
fun ExerciseDetail(
    modifier: Modifier = Modifier,
    updatedState: WorkoutState.Set, // Assuming SetState is the type holding set
    viewModel: WorkoutViewModel,
    hapticsViewModel: HapticsViewModel,
    onEditModeDisabled: () -> Unit,
    onEditModeEnabled: () -> Unit,
    onTimerDisabled: () -> Unit,
    onTimerEnabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable: @Composable (onLongClick: () -> Unit) -> Unit,
    targetRepRange: String? = null,
    heartRateChart: @Composable () -> Unit = {},

    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    var isValueEditorVisible by remember(updatedState.set.id) { mutableStateOf(false) }
    val handleEditModeEnabled = {
        isValueEditorVisible = true
        onEditModeEnabled()
    }
    val handleEditModeDisabled = {
        isValueEditorVisible = false
        onEditModeDisabled()
    }
    // Hoisted: the timer-end callbacks below are not composable contexts.
    val timerFinishedTitle = stringResource(R.string.loc_set_timer_finished)
    val setFinishedTitle = stringResource(R.string.loc_set_finished)
    val timeForNextSetMessage = stringResource(R.string.workout_time_for_next_set)

    // Timer-end and running-completion entry point. Only the final set registers the
    // session-keyed completion push before advancing; non-final sets keep their existing
    // persistence and notification path. RunningSetScreen already persisted its non-final
    // set before invoking onComplete, so it must not write again here.
    fun advanceAfterSetPersistence(persistNonFinal: Boolean) {
        if (viewModel.isNextStateCompleted()) {
            viewModel.pushAndStoreWorkoutData(isDone = true, context = context)
            viewModel.goToNextState()
            viewModel.lightScreenUp()
        } else if (persistNonFinal) {
            viewModel.pushAndStoreWorkoutData(false, context) {
                viewModel.goToNextState()
                viewModel.lightScreenUp()
            }
        } else {
            viewModel.goToNextState()
            viewModel.lightScreenUp()
        }
    }

    when (updatedState.set) {
        is WeightSet -> {
            LaunchedEffect(updatedState) {
                if (updatedState.startTime == null) {
                    updatedState.startTime = LocalDateTime.now()
                }
            }

            Column(modifier = modifier.fillMaxSize()) {
                WeightSetScreen(
                    viewModel = viewModel,
                    hapticsViewModel = hapticsViewModel,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    state = updatedState,
                    forceStopEditMode = false,
                    onEditModeDisabled = handleEditModeDisabled,
                    onEditModeEnabled = handleEditModeEnabled,
                    extraInfo = extraInfo,
                    exerciseTitleComposable = {
                        exerciseTitleComposable {
                            hapticsViewModel.doGentleVibration()
                        }
                    },
                    targetRepRange = targetRepRange,
                    customComponentWrapper = customComponentWrapper
                )

                heartRateChart()

                ExerciseDoneButton(
                    visible = !isValueEditorVisible,
                    hapticsViewModel = hapticsViewModel,
                    viewModel = viewModel,
                )
            }
        }

        is BodyWeightSet -> {
            LaunchedEffect(updatedState) {
                if (updatedState.startTime == null) {
                    updatedState.startTime = LocalDateTime.now()
                }
            }

            Column(modifier = modifier.fillMaxSize()) {
                BodyWeightSetScreen(
                    viewModel = viewModel,
                    hapticsViewModel = hapticsViewModel,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth(),
                    state = updatedState,
                    forceStopEditMode = false,
                    onEditModeDisabled = handleEditModeDisabled,
                    onEditModeEnabled = handleEditModeEnabled,
                    extraInfo = extraInfo,
                    exerciseTitleComposable = { exerciseTitleComposable {} },
                    targetRepRange = targetRepRange,
                    customComponentWrapper = customComponentWrapper
                )

                heartRateChart()

                ExerciseDoneButton(
                    visible = !isValueEditorVisible,
                    hapticsViewModel = hapticsViewModel,
                    viewModel = viewModel,
                )
            }
        }

        is TimedDurationSet -> {
            TimedDurationSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = modifier,
                state = updatedState,
                onTimerEnd = {
                    if (!isAppInForeground()) {
                        showTimerCompletedNotification(
                            context = context,
                            title = timerFinishedTitle,
                            message = timeForNextSetMessage,
                        )
                    }
                    viewModel.storeSetData()
                    advanceAfterSetPersistence(persistNonFinal = true)
                },
                onTimerDisabled = onTimerDisabled,
                onTimerEnabled = onTimerEnabled,
                extraInfo = extraInfo,
                exerciseTitleComposable = { exerciseTitleComposable {} },
                heartRateChart = heartRateChart,
                customComponentWrapper = customComponentWrapper
            )
        }

        is WeightedEffortSet -> EnduranceSetScreen(
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            modifier = modifier,
            state = updatedState,
            onTimerEnd = {
                if (!isAppInForeground()) {
                    showTimerCompletedNotification(
                        context = context,
                        title = setFinishedTitle,
                        message = timeForNextSetMessage,
                    )
                }
                viewModel.storeSetData()
                advanceAfterSetPersistence(persistNonFinal = true)
            },
            onTimerDisabled = onTimerDisabled,
            onTimerEnabled = onTimerEnabled,
            extraInfo = extraInfo,
            exerciseTitleComposable = { exerciseTitleComposable {} },
            customComponentWrapper = customComponentWrapper,
        )

        is RunningSet -> {
            val prescription = viewModel.exercisesById[updatedState.exerciseId]?.runningPrescription
            if (prescription != null) {
                LaunchedEffect(updatedState) {
                    if (updatedState.startTime == null) updatedState.startTime = LocalDateTime.now()
                }
                RunningSetScreen(
                    viewModel = viewModel,
                    hapticsViewModel = hapticsViewModel,
                    modifier = modifier,
                    state = updatedState,
                    prescription = prescription,
                    onComplete = { advanceAfterSetPersistence(persistNonFinal = false) },
                    exerciseTitle = { exerciseTitleComposable {} },
                )
            } else {
                // No goal to run against: keep the recorded skip.
                RunningUnavailableScreen(
                    modifier = modifier,
                    exerciseTitle = { exerciseTitleComposable {} },
                    onSkip = { viewModel.skipCurrentExercise(context) { viewModel.lightScreenUp() } },
                )
            }
        }

        is EnduranceSet -> if (viewModel.exercisesById[updatedState.exerciseId]?.runningPrescription != null) {
            RunningSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = modifier,
                state = updatedState,
                prescription = viewModel.exercisesById[updatedState.exerciseId]!!.runningPrescription!!,
                onComplete = { advanceAfterSetPersistence(persistNonFinal = false) },
                exerciseTitle = { exerciseTitleComposable {} },
            )
        } else EnduranceSetScreen(
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            modifier = modifier,
            state = updatedState,
            onTimerEnd = {
                if (!isAppInForeground()) {
                    showTimerCompletedNotification(
                        context = context,
                        title = timerFinishedTitle,
                        message = timeForNextSetMessage,
                    )
                }
                viewModel.storeSetData()
                advanceAfterSetPersistence(persistNonFinal = true)
            },
            onTimerDisabled = onTimerDisabled,
            onTimerEnabled = onTimerEnabled,
            extraInfo = extraInfo,
            exerciseTitleComposable = { exerciseTitleComposable {} },
            heartRateChart = heartRateChart,
            customComponentWrapper = customComponentWrapper
        )

        is RestSet -> throw IllegalStateException("Rest set should not be here")
    }
}

@Composable
private fun ExerciseDoneButton(
    visible: Boolean,
    hapticsViewModel: HapticsViewModel,
    viewModel: WorkoutViewModel,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center,
    ) {
        AppPrimaryButton(
            modifier = Modifier.fillMaxWidth().alpha(if (visible) 1f else 0f),
            minHeight = WorkoutActionHeight,
            textAlign = TextAlign.Center,
            text = stringResource(R.string.loc_done),
            enabled = visible,
            onClick = {
                hapticsViewModel.doGentleVibration()
                viewModel.openCustomDialog()
                viewModel.lightScreenUp()
            },
        )
    }
}

