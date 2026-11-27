package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.Set as WorkoutSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService

/**
 * Timer kinds that can drive the fraction of a single exercise segment on the
 * [ExerciseIndicator] ring.
 */
internal enum class ExerciseIndicatorTimerKind {
    TIMED_DURATION,
    ENDURANCE,
}

/**
 * Resolves which timer kind drives the segment for [set], or null when the set is not
 * executed by the per-set count-up/count-down timer.
 *
 * [fallbackStartValue] lets a WeightedEffortSet without a configured target adopt a live
 * timer target edited during the session; distance-only weighted efforts stay non-timer.
 */
internal fun exerciseIndicatorTimerKind(
    set: WorkoutSet,
    fallbackStartValue: Int? = null,
): ExerciseIndicatorTimerKind? = when (set) {
    is TimedDurationSet -> ExerciseIndicatorTimerKind.TIMED_DURATION
    is EnduranceSet -> ExerciseIndicatorTimerKind.ENDURANCE
    is WeightedEffortSet -> {
        val targetMillis = set.timeInMillis ?: fallbackStartValue ?: 0
        if (targetMillis > 0) ExerciseIndicatorTimerKind.ENDURANCE else null
    }
    else -> null
}

/**
 * Platform-free snapshot of one timer's progress.
 *
 * [displayMillis] and [startValue] use the same unit so the fraction can be
 * derived without knowing whether the timer counts up or down.
 */
internal data class ExerciseIndicatorTimerProgress(
    val timerKind: ExerciseIndicatorTimerKind,
    val displayMillis: Int,
    val startValue: Int,
) {
    fun progressFractionOrNull(): Float? {
        if (startValue <= 0) return null
        val ratio = displayMillis.coerceIn(0, startValue).toFloat() / startValue
        val fraction = when (timerKind) {
            ExerciseIndicatorTimerKind.TIMED_DURATION -> 1f - ratio
            ExerciseIndicatorTimerKind.ENDURANCE -> ratio
        }
        return fraction.coerceIn(0f, 1f)
    }
}

internal fun indicatorTimerProgress(
    timerUiState: WorkoutTimerService.TimerUiState?,
): ExerciseIndicatorTimerProgress? {
    val uiState = timerUiState ?: return null
    val kind = when (uiState.timerType) {
        WorkoutTimerService.TimerType.TIMED_DURATION_SET -> ExerciseIndicatorTimerKind.TIMED_DURATION
        WorkoutTimerService.TimerType.ENDURANCE_SET -> ExerciseIndicatorTimerKind.ENDURANCE
        // Rest and superset container timers never describe a single exercise segment.
        WorkoutTimerService.TimerType.REST,
        WorkoutTimerService.TimerType.SUPERSET_CAP,
        WorkoutTimerService.TimerType.SUPERSET_ROUND_CADENCE -> return null
    }
    return ExerciseIndicatorTimerProgress(
        timerKind = kind,
        displayMillis = uiState.displayMillis,
        startValue = uiState.startValue,
    )
}

internal fun indicatorTimerProgress(setData: Any?): ExerciseIndicatorTimerProgress? = when (setData) {
    is TimedDurationSetData -> ExerciseIndicatorTimerProgress(
        timerKind = ExerciseIndicatorTimerKind.TIMED_DURATION,
        displayMillis = setData.endTimer,
        startValue = setData.startTimer,
    )
    is EnduranceSetData -> ExerciseIndicatorTimerProgress(
        timerKind = ExerciseIndicatorTimerKind.ENDURANCE,
        displayMillis = setData.endTimer,
        startValue = setData.startTimer,
    )
    else -> null
}

internal data class ExerciseIndicatorProgressLayer(
    val baseProgress: Float,
    val completedOverlayProgress: Float? = null,
)

internal data class ExerciseIndicatorProgressInput(
    val completedCount: Int,
    val totalCount: Int,
    val isCurrentExercise: Boolean,
    /** Timer kind of the set currently being executed, or null when it is not a timer set. */
    val currentSetTimerKind: ExerciseIndicatorTimerKind?,
    /** True while the current state is an executing set (not a rest/calibration screen). */
    val currentSetActive: Boolean,
    /** Progress of the current set; null when the timer is not registered yet. */
    val currentTimerProgress: ExerciseIndicatorTimerProgress?,
    /** True when the current timer set was already executed (e.g. navigated back). */
    val currentSetCompleted: Boolean,
    /** True when the selected exercise has a not-completed timer set to preview. */
    val hasSelectedTimerSet: Boolean,
    val selectedTimerProgress: ExerciseIndicatorTimerProgress?,
)

/**
 * Resolves the fill fraction for one exercise segment.
 *
 * A timed-duration or endurance segment is driven only by its own timer so it
 * advances while running, freezes while paused and restarts at zero when the
 * workout moves to the next segment. Other set types keep filling their current
 * segment as soon as they become active.
 */
internal fun resolveExerciseIndicatorProgress(
    input: ExerciseIndicatorProgressInput,
): ExerciseIndicatorProgressLayer {
    val total = input.totalCount.coerceAtLeast(1)
    val completed = input.completedCount.coerceIn(0, total)
    val completedProgress = completed.toFloat() / total.toFloat()

    if (input.isCurrentExercise && input.currentSetTimerKind != null) {
        val timerFraction = input.currentTimerProgress?.progressFractionOrNull()
            ?: if (input.currentSetCompleted) 1f else 0f
        return ExerciseIndicatorProgressLayer(
            baseProgress = ((completed + timerFraction) / total).coerceIn(0f, 1f),
            completedOverlayProgress = completedProgress,
        )
    }

    if (input.isCurrentExercise && input.currentSetActive) {
        return ExerciseIndicatorProgressLayer(
            baseProgress = ((completed + 1).coerceAtMost(total)).toFloat() / total.toFloat(),
            completedOverlayProgress = completedProgress,
        )
    }

    if (input.hasSelectedTimerSet) {
        val timerFraction = input.selectedTimerProgress?.progressFractionOrNull() ?: 0f
        return ExerciseIndicatorProgressLayer(
            baseProgress = ((completed + timerFraction) / total).coerceIn(0f, 1f),
        )
    }

    if (input.isCurrentExercise) {
        return ExerciseIndicatorProgressLayer(
            baseProgress = ((completed + 1).coerceAtMost(total)).toFloat() / total.toFloat(),
            completedOverlayProgress = completedProgress,
        )
    }

    return ExerciseIndicatorProgressLayer(baseProgress = completedProgress)
}
