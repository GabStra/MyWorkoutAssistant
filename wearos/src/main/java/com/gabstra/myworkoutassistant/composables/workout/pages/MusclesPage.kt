package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.*
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.muscleDisplay
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

@Composable
fun MusclesPage(
    exercise: Exercise
) {
    val context = LocalContext.current
    val display = remember(context, exercise.trainingMuscles, exercise.muscleGroups, exercise.secondaryMuscleGroups) {
        exercise.muscleDisplay(context)
    }
    val muscleGroups = display.primary.groups
    val secondaryMuscleGroups = display.secondary.groups
    val description = display.describe(context)
    
    // Determine which view mode to use based on available muscles (including secondary)
    val allMuscleGroups = remember(muscleGroups, secondaryMuscleGroups) {
        muscleGroups + secondaryMuscleGroups
    }
    val hasFrontMuscles = remember(allMuscleGroups) {
        allMuscleGroups.any { it.name.startsWith("FRONT_") }
    }
    val hasBackMuscles = remember(allMuscleGroups) {
        allMuscleGroups.any { it.name.startsWith("BACK_") }
    }
    
    // Auto-select view mode based on available muscles
    val effectiveViewMode = remember(hasFrontMuscles, hasBackMuscles) {
        when {
            hasFrontMuscles && hasBackMuscles -> MuscleViewMode.BOTH
            hasFrontMuscles -> MuscleViewMode.FRONT_ONLY
            hasBackMuscles -> MuscleViewMode.BACK_ONLY
            else -> MuscleViewMode.BOTH
        }
    }
    
    Column(
        modifier = Modifier.fillMaxSize(),
    ) {
        WorkoutPagerTitle(
            text = stringResource(R.string.components_muscle_groups_title),
            modifier = Modifier.padding(horizontal = 22.5.dp),
        )

        if (muscleGroups.isEmpty() && secondaryMuscleGroups.isEmpty()) {
            Text(
                text = stringResource(R.string.components_muscle_groups_empty),
                modifier = Modifier.fillMaxWidth(),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.tertiaryContent,
                textAlign = TextAlign.Center
            )
        } else {
            MuscleHeatMap(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                    .semantics { if (description.isNotEmpty()) contentDescription = description },
                activeMuscles = muscleGroups,
                secondaryMuscles = secondaryMuscleGroups,
                viewMode = effectiveViewMode
            )
        }
    }
}

@WearDevicePreviews
@Composable
private fun MusclesPagePreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        // Create a sample exercise with muscle groups
        val sampleExercise = Exercise(
            id = UUID.randomUUID(),
            enabled = true,
            name = "Bench Press",
            notes = "",
            sets = emptyList(),
            exerciseType = ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = null,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = com.gabstra.myworkoutassistant.shared.ProgressionMode.OFF,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = null,
            loadJumpMaxPct = null,
            loadJumpOvercapUntil = null,
            muscleGroups = setOf(
                MuscleGroup.FRONT_CHEST,
                MuscleGroup.FRONT_DELTOIDS,
                MuscleGroup.BACK_LOWER_BACK,
                MuscleGroup.BACK_TRAPEZIUS
            ),
            secondaryMuscleGroups = setOf(
                MuscleGroup.FRONT_ABS,

            )
        )
        
        MusclesPage(exercise = sampleExercise)
    }
}
