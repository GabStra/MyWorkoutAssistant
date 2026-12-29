package com.gabstra.myworkoutassistant.e2e.fixtures

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.composables.WorkoutPagerPageSafeAreaPadding
import com.gabstra.myworkoutassistant.composables.workout.pages.ProgressionComparisonPage
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.createPreviewWorkoutStateMachine
import com.gabstra.myworkoutassistant.screens.setCurrentWorkoutState
import com.gabstra.myworkoutassistant.screens.setFieldValue
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID

/**
 * Deterministic source of the production [ProgressionComparisonPage].
 *
 * The fixture builds the same production inputs a live session would carry:
 * a real [AppViewModel], the previous session's workout definition, executed [SetHistory]
 * rows for that workout, a production [WorkoutState.Set] state machine, and a real barbell
 * equipment entry used for weight formatting. The page itself performs the history lookup,
 * comparison and rendering through production code.
 */
object ProgressionComparisonPageFixture {
    const val PAGE_TEST_TAG = "progression-comparison-page"
    const val EXERCISE_NAME = "Bench Press Comparison"
    const val PRIOR_WEIGHT_KG = 82.5
    const val PRIOR_REPS = 8
    const val CURRENT_WEIGHT_KG = 85.0
    const val CURRENT_REPS = 9

    val EXERCISE_ID: UUID = UUID.fromString("5e4f2a6b-7c8d-4e9f-a0b1-c2d3e4f5a6b7")
    val WORKOUT_ID: UUID = UUID.fromString("6f5a3b7c-8d9e-4fa0-b1c2-d3e4f5a6b7c8")
    val WORKOUT_GLOBAL_ID: UUID = UUID.fromString("7a6b4c8d-9e0f-4ab1-c2d3-e4f5a6b7c8d9")
    val SET_ID: UUID = UUID.fromString("8b7c5d9e-0f1a-4bc2-d3e4-f5a6b7c8d9e0")
    val PREVIOUS_HISTORY_ID: UUID = UUID.fromString("ad9e7f1a-2b3c-4de4-f5a6-b7c8d9e0f1a2")

    fun create(context: Context, timed: Boolean = false): ProgressionComparisonPageScenario {
        val equipment = TestBarbellFactory.createTestBarbell()
        val exercise = Exercise(
            id = EXERCISE_ID,
            enabled = true,
            name = EXERCISE_NAME,
            notes = "",
            sets = if (timed) listOf(TimedDurationSet(SET_ID, 60_000, false, false)) else listOf(
                WeightSet(
                    id = SET_ID,
                    reps = CURRENT_REPS,
                    weight = CURRENT_WEIGHT_KG,
                    subCategory = SetSubCategory.WorkSet,
                )
            ),
            exerciseType = if (timed) ExerciseType.COUNTDOWN else ExerciseType.WEIGHT,
            minReps = 6,
            maxReps = 12,
            lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null,
            equipmentId = if (timed) null else equipment.id,
            bodyWeightPercentage = null,
            generateWarmUpSets = false,
            progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
            keepScreenOn = false,
            showCountDownTimer = false,
            intraSetRestInSeconds = null,
            loadJumpDefaultPct = 0.025,
            loadJumpMaxPct = 0.5,
            loadJumpOvercapUntil = 2,
        )

        val previousExercise = if (timed) exercise else exercise.copy(
            sets = listOf(
                WeightSet(
                    id = SET_ID,
                    reps = PRIOR_REPS,
                    weight = PRIOR_WEIGHT_KG,
                    subCategory = SetSubCategory.WorkSet,
                )
            )
        )
        val previousWorkout = Workout(
            id = WORKOUT_ID,
            name = "Previous Bench Session",
            description = "Deterministic previous-session source for the comparison page",
            workoutComponents = listOf(previousExercise),
            order = 0,
            enabled = true,
            heartRateSource = HeartRateSource.WATCH_SENSOR,
            creationDate = LocalDate.of(2026, 3, 10),
            previousVersionId = null,
            nextVersionId = null,
            isActive = true,
            timesCompletedInAWeek = null,
            globalId = WORKOUT_GLOBAL_ID,
            type = 0,
        )
        val previousHistory = SetHistory(
            id = PREVIOUS_HISTORY_ID,
            workoutHistoryId = UUID.fromString("beaf802b-3c4d-4ef5-a6b7-c8d9e0f1a2b3"),
            exerciseId = exercise.id,
            equipmentIdSnapshot = exercise.equipmentId,
            setId = SET_ID,
            order = 1u,
            startTime = LocalDateTime.of(2026, 3, 10, 18, 0),
            endTime = LocalDateTime.of(2026, 3, 10, 18, 1),
            setData = if (timed) TimedDurationSetData(60_000, 0, false, false, hasBeenExecuted = true) else WeightSetData(
                actualReps = PRIOR_REPS,
                actualWeight = PRIOR_WEIGHT_KG,
                volume = PRIOR_WEIGHT_KG * PRIOR_REPS,
                subCategory = SetSubCategory.WorkSet,
            ),
            skipped = false,
            executionSequence = 0u,
        )

        val currentState = WorkoutState.Set(
            exerciseId = exercise.id,
            set = exercise.sets.first(),
            setIndex = 0u,
            previousSetData = null,
            currentSetDataState = mutableStateOf(
                if (timed) TimedDurationSetData(60_000, 45_000, false, false) else WeightSetData(
                    actualReps = CURRENT_REPS,
                    actualWeight = CURRENT_WEIGHT_KG,
                    volume = CURRENT_WEIGHT_KG * CURRENT_REPS,
                    subCategory = SetSubCategory.WorkSet,
                )
            ),
            hasNoHistory = false,
            skipped = false,
            currentBodyWeight = 75.0,
            streak = 0,
            progressionState = null,
            isWarmupSet = false,
            equipmentId = if (timed) null else equipment.id,
            hasBeenExecuted = !timed,
        )

        val viewModel = AppViewModel()
        viewModel.initExerciseInfoDao(context)
        viewModel.exercisesById = mapOf(exercise.id to exercise)
        viewModel.workoutStore = WorkoutStore(
            workouts = listOf(previousWorkout),
            equipments = listOf(equipment),
            birthDateYear = 1990,
            weightKg = 75.0,
            progressionPercentageAmount = 0.0,
        )
        viewModel.lastSessionWorkout = previousWorkout
        viewModel.latestSetHistoriesByExerciseId[exercise.id] = listOf(previousHistory)
        setFieldValue(
            viewModel,
            "stateMachine",
            createPreviewWorkoutStateMachine(
                states = listOf(currentState),
                startIndex = 0,
            ),
        )
        setCurrentWorkoutState(viewModel, currentState)

        return ProgressionComparisonPageScenario(
            context = context.applicationContext,
            viewModel = viewModel,
            exercise = exercise,
            state = currentState,
            equipment = equipment,
            priorWeightText = equipment.formatWeight(PRIOR_WEIGHT_KG) + "\u202fkg",
            priorRepsText = PRIOR_REPS.toString(),
            currentWeightText = equipment.formatWeight(CURRENT_WEIGHT_KG) + "\u202fkg",
            currentRepsText = CURRENT_REPS.toString(),
        )
    }
}

data class ProgressionComparisonPageScenario(
    val context: Context,
    val viewModel: AppViewModel,
    val exercise: Exercise,
    val state: WorkoutState.Set,
    val equipment: com.gabstra.myworkoutassistant.shared.equipments.Barbell,
    val priorWeightText: String,
    val priorRepsText: String,
    val currentWeightText: String,
    val currentRepsText: String,
)

@Composable
fun ProgressionComparisonPageFixtureContent(
    scenario: ProgressionComparisonPageScenario,
    modifier: Modifier = Modifier,
) {
    MyWorkoutAssistantTheme {
        val context = LocalContext.current
        val hapticsViewModel = remember(context) {
            HapticsViewModel(context, HapticsHelper(context))
        }
        DisposableEffect(scenario.viewModel) {
            onDispose { scenario.viewModel.workoutTimerService.unregisterAll() }
        }
        Box(
            modifier = modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
        ) {
            // Mirrors the production pager page bounds (ExerciseScreen/RestScreen).
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(WorkoutPagerPageSafeAreaPadding)
                    .clipToBounds()
                    .testTag(ProgressionComparisonPageFixture.PAGE_TEST_TAG)
            ) {
                ProgressionComparisonPage(
                    viewModel = scenario.viewModel,
                    hapticsViewModel = hapticsViewModel,
                    exercise = scenario.exercise,
                    state = scenario.state,
                    isPageVisible = true,
                )
            }
        }
    }
}
