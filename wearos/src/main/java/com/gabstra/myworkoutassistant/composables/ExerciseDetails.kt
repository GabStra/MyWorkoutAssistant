package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.MyApplication
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.showTimerCompletedNotification
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.time.LocalDateTime

@Composable
fun ExerciseDetail(
    updatedState: WorkoutState.Set, // Assuming SetState is the type holding set
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    onEditModeDisabled: () -> Unit,
    onEditModeEnabled: () -> Unit,
    onTimerDisabled: () -> Unit,
    onTimerEnabled: () -> Unit,
    showPlateauWarning: Boolean = true,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable: @Composable () -> Unit,
    targetRepRange: String? = null,
    previewRunTracker: com.gabstra.myworkoutassistant.services.RunningTrackingState? = null,
    reserveCueSpace: Boolean = false,
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val setTimerFinishedTitle = stringResource(R.string.components_notif_set_timer_finished)
    val runFinishedTitle = stringResource(R.string.components_notif_run_finished)
    val nextSetMessage = stringResource(R.string.notif_time_for_next_set)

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

            WeightSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = Modifier.fillMaxSize(),
                state = updatedState,
                forceStopEditMode = false,
                onEditModeDisabled = onEditModeDisabled,
                onEditModeEnabled = onEditModeEnabled,
                showPlateauWarning = showPlateauWarning,
                extraInfo = extraInfo,
                exerciseTitleComposable = exerciseTitleComposable,
                targetRepRange = targetRepRange,
                reserveCueSpace = reserveCueSpace,
                customComponentWrapper = customComponentWrapper
            )

        }

        is BodyWeightSet -> {
            LaunchedEffect(updatedState) {
                if (updatedState.startTime == null) {
                    updatedState.startTime = LocalDateTime.now()
                }
            }

            BodyWeightSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = Modifier.fillMaxSize(),
                state = updatedState,
                forceStopEditMode = false,
                onEditModeDisabled = onEditModeDisabled,
                onEditModeEnabled = onEditModeEnabled,
                extraInfo = extraInfo,
                exerciseTitleComposable = exerciseTitleComposable,
                targetRepRange = targetRepRange,
                reserveCueSpace = reserveCueSpace,
                customComponentWrapper = customComponentWrapper
            )
        }

        is TimedDurationSet -> {
            TimedDurationSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = Modifier.fillMaxSize(),
                state = updatedState,
                onTimerEnd = {
                    if (!MyApplication.isAppInForeground()) {
                        showTimerCompletedNotification(
                            context = context,
                            workoutGlobalId = viewModel.selectedWorkout.value.globalId,
                            title = setTimerFinishedTitle,
                            message = nextSetMessage
                        )
                    }
                    viewModel.storeSetData()
                    advanceAfterSetPersistence(persistNonFinal = true)
                },
                onTimerDisabled = onTimerDisabled,
                onTimerEnabled = onTimerEnabled,
                extraInfo = extraInfo,
                exerciseTitleComposable = exerciseTitleComposable,
                customComponentWrapper = customComponentWrapper
            )
        }

        is EnduranceSet -> {
            val runningPrescription = viewModel.exercisesById[updatedState.exerciseId]?.runningPrescription
            if (runningPrescription != null) {
                RunningSetScreen(
                    viewModel = viewModel,
                    hapticsViewModel = hapticsViewModel,
                    modifier = Modifier.fillMaxSize(),
                    state = updatedState,
                    prescription = runningPrescription,
                    onComplete = {
                        advanceAfterSetPersistence(persistNonFinal = false)
                    },
                    exerciseTitleComposable = exerciseTitleComposable,
                    customComponentWrapper = customComponentWrapper,
                    previewState = previewRunTracker?.let { RunningSetScreenPreviewState(it) },
                    reserveCueSpace = reserveCueSpace,
                )
            } else EnduranceSetScreen(
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            modifier = Modifier.fillMaxSize(),
            state = updatedState,
            onTimerEnd = {
                if (!MyApplication.isAppInForeground()) {
                    showTimerCompletedNotification(
                        context = context,
                        workoutGlobalId = viewModel.selectedWorkout.value.globalId,
                        title = setTimerFinishedTitle,
                        message = nextSetMessage
                    )
                }
                viewModel.storeSetData()
                advanceAfterSetPersistence(persistNonFinal = true)
            },
            onTimerDisabled = onTimerDisabled,
            onTimerEnabled = onTimerEnabled,
            extraInfo = extraInfo,
            exerciseTitleComposable = exerciseTitleComposable,
            customComponentWrapper = customComponentWrapper
        )
        }

        is WeightedEffortSet -> EnduranceSetScreen(
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            modifier = Modifier.fillMaxSize(),
            state = updatedState,
            onTimerEnd = {
                if (!MyApplication.isAppInForeground()) {
                    showTimerCompletedNotification(
                        context = context,
                        workoutGlobalId = viewModel.selectedWorkout.value.globalId,
                        title = setTimerFinishedTitle,
                        message = nextSetMessage
                    )
                }
                viewModel.storeSetData()
                advanceAfterSetPersistence(persistNonFinal = true)
            },
            onTimerDisabled = onTimerDisabled,
            onTimerEnabled = onTimerEnabled,
            extraInfo = extraInfo,
            exerciseTitleComposable = exerciseTitleComposable,
            customComponentWrapper = customComponentWrapper
        )

        is RunningSet -> {
            val runningPrescription = viewModel.exercisesById[updatedState.exerciseId]?.runningPrescription
            if (runningPrescription != null) {
                LaunchedEffect(updatedState) {
                    if (updatedState.startTime == null) {
                        updatedState.startTime = LocalDateTime.now()
                    }
                }
                RunningSetScreen(
                    viewModel = viewModel,
                    hapticsViewModel = hapticsViewModel,
                    modifier = Modifier.fillMaxSize(),
                    state = updatedState,
                    prescription = runningPrescription,
                    onComplete = {
                        advanceAfterSetPersistence(persistNonFinal = false)
                    },
                    exerciseTitleComposable = exerciseTitleComposable,
                    customComponentWrapper = customComponentWrapper,
                    previewState = previewRunTracker?.let { RunningSetScreenPreviewState(it) },
                    reserveCueSpace = reserveCueSpace,
                )
            } else EnduranceSetScreen(
                viewModel = viewModel,
                hapticsViewModel = hapticsViewModel,
                modifier = Modifier.fillMaxSize(),
                state = updatedState,
                onTimerEnd = {
                    if (!MyApplication.isAppInForeground()) {
                        showTimerCompletedNotification(
                            context = context,
                            workoutGlobalId = viewModel.selectedWorkout.value.globalId,
                            title = runFinishedTitle,
                            message = nextSetMessage
                        )
                    }
                    viewModel.storeSetData()
                    advanceAfterSetPersistence(persistNonFinal = true)
                },
                onTimerDisabled = onTimerDisabled,
                onTimerEnabled = onTimerEnabled,
                extraInfo = extraInfo,
                exerciseTitleComposable = exerciseTitleComposable,
                customComponentWrapper = customComponentWrapper
            )
        }

        is RestSet -> throw IllegalStateException("Rest set should not be here")
    }
}
