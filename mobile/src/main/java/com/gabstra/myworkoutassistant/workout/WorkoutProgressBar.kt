package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.display.buildExerciseSetDisplayRows
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import java.util.UUID

private fun WorkoutState.exerciseIdOrNull(): UUID? = when (this) {
    is WorkoutState.Set -> exerciseId
    is WorkoutState.Rest -> exerciseId
    is WorkoutState.CalibrationLoadSelection -> exerciseId
    is WorkoutState.CalibrationRIRSelection -> exerciseId
    is WorkoutState.AutoRegulationRIRSelection -> exerciseId
    else -> null
}

private fun WorkoutState.setLikeIdOrNull(): UUID? = when (this) {
    is WorkoutState.Set -> set.id
    is WorkoutState.Rest -> set.id
    is WorkoutState.CalibrationLoadSelection -> calibrationSet.id
    is WorkoutState.CalibrationRIRSelection -> calibrationSet.id
    else -> null
}

/** One segment per exercise: the phone's version of the watch's exercise progress ring. */
@Composable
fun WorkoutProgressBar(
    viewModel: WorkoutViewModel,
    state: WorkoutState,
    modifier: Modifier = Modifier,
) {
    val allStates = viewModel.allWorkoutStates
    fun position(target: WorkoutState): Int = allStates.indexOf(target).takeIf { it >= 0 }
        ?: allStates.indexOfFirst { it.setLikeIdOrNull() == target.setLikeIdOrNull() }

    val currentIndex = position(state)
    val currentExerciseId = state.exerciseIdOrNull()
    val exerciseIds = allStates.filterNot { it is WorkoutState.Rest }
        .mapNotNull { it.exerciseIdOrNull() }
        .distinct()
    if (currentIndex < 0 || exerciseIds.isEmpty()) return

    Row(
        modifier = modifier.fillMaxWidth().padding(horizontal = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        exerciseIds.forEach { exerciseId ->
            val rows = buildExerciseSetDisplayRows(viewModel, exerciseId)
            val completed = rows.count { position(it.workoutState()) < currentIndex }
            val progress = completed.toFloat() / rows.size.coerceAtLeast(1)
            val isCurrent = exerciseId == currentExerciseId
            LinearProgressIndicator(
                progress = { progress },
                modifier = Modifier.weight(1f).height(4.dp),
                color = if (isCurrent || progress < 1f) MaterialTheme.colorScheme.primary
                else MaterialTheme.colorScheme.onBackground,
                trackColor = if (isCurrent) MaterialTheme.colorScheme.primary.copy(alpha = 0.5f)
                else MediumDarkGray,
                gapSize = 0.dp,
                drawStopIndicator = {},
            )
        }
    }
}
