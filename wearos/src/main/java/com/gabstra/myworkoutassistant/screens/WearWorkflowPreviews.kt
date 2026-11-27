package com.gabstra.myworkoutassistant.screens

import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.NavController
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.ExerciseType
import kotlinx.coroutines.flow.MutableStateFlow
import java.time.LocalDate
import java.util.UUID

/**
 * Deterministic, data-only previews for the Wear home workflow (workout selection, workout
 * detail and the settings surface).
 *
 * The files render the real production composables, not a redrawn approximation:
 * - [WorkoutSelectionContent] is the exact list/scaffold the screen uses.
 * - [WorkoutDetailScreen] and [WearSettingsDialog] are invoked directly with preview fixtures.
 *
 * Fixtures only use fixed identifiers, fixed dates and synthetic exercise names. They never read
 * the user's workout store or any persisted profile, so a capture is reproducible and contains no
 * user data. Both target viewports (Watch4 396x396 and Watch7 480x480) come from
 * [WearDevicePreviews].
 */

private const val PREVIEW_CURRENT_YEAR = 2026
private const val PREVIEW_BIRTH_YEAR = 1994

@WearDevicePreviews
@Composable
private fun WorkoutSelectionScreenPreview() {
    MyWorkoutAssistantTheme {
        WorkoutSelectionContent(
            workoutSections = previewSelectionSections(),
            completedWorkoutHistories = emptyList(),
            userAge = PREVIEW_CURRENT_YEAR - PREVIEW_BIRTH_YEAR,
            currentYear = PREVIEW_CURRENT_YEAR,
            canScheduleExactAlarms = true,
            canUseFullScreenIntent = true,
            isPhoneConnectedAndHasApp = false,
            showFreeformEntry = true,
            onVersionLongClick = {},
            onOpenReminderSettings = {},
            onOpenFullScreenSettings = {},
            onOpenPhoneApp = {},
            onWorkoutClick = { _ -> },
            onFreeformClick = {},
            onSettingsClick = {},
        )
    }
}

@WearDevicePreviews
@Composable
private fun WorkoutDetailScreenPreview() {
    val context = LocalContext.current
    val viewModel = remember { buildPreviewDetailViewModel() }
    val navController = remember(context) { NavController(context) }
    val hapticsViewModel = remember(context) { HapticsViewModel(context, HapticsHelper(context)) }
    val hrViewModel = remember(context) { SensorDataViewModel(SensorDataRepository(context)) }

    MyWorkoutAssistantTheme {
        WorkoutDetailScreen(
            navController = navController,
            viewModel = viewModel,
            hapticsViewModel = hapticsViewModel,
            hrViewModel = hrViewModel,
        )
    }
}

@WearDevicePreviews
@Composable
private fun WearSettingsDialogPreview() {
    MyWorkoutAssistantTheme {
        WearSettingsDialog(
            onProfileSelectorClick = {},
            onClearLocalData = {},
            onDismiss = {},
        )
    }
}

/**
 * Builds the same plan/selection sections production derives from the workout store, but from a
 * fixed synthetic store. The ungrouped workout exercises the headerless trailing section.
 */
private fun previewSelectionSections(): List<WorkoutPlanSection> {
    val upperBodyPlanId = UUID.fromString("30000000-0000-0000-0000-000000000001")
    val plan = WorkoutPlan(
        id = upperBodyPlanId,
        name = "Upper Body",
        workoutIds = listOf(
            UUID.fromString("10000000-0000-0000-0000-000000000001"),
            UUID.fromString("10000000-0000-0000-0000-000000000002"),
        ),
        order = 0,
    )
    val workouts = listOf(
        previewWorkout(
            id = UUID.fromString("10000000-0000-0000-0000-000000000001"),
            name = "Push Day",
            order = 0,
            planId = upperBodyPlanId,
        ),
        previewWorkout(
            id = UUID.fromString("10000000-0000-0000-0000-000000000002"),
            name = "Pull Day",
            order = 1,
            planId = upperBodyPlanId,
        ),
        previewWorkout(
            id = UUID.fromString("10000000-0000-0000-0000-000000000003"),
            name = "Leg Day",
            order = 2,
            planId = null,
        ),
    )
    return buildWorkoutSelectionSections(
        workouts = workouts,
        plans = listOf(plan),
        visiblePlanIds = null,
    )
}

private fun buildPreviewDetailViewModel(): AppViewModel {
    val workout = previewWorkout(
        id = UUID.fromString("10000000-0000-0000-0000-000000000010"),
        name = "Push Day",
        order = 0,
        planId = null,
    )
    val viewModel = AppViewModel()
    viewModel.updateWorkoutStore(
        WorkoutStore(
            workouts = listOf(workout),
            birthDateYear = PREVIEW_BIRTH_YEAR,
            weightKg = 75.0,
            equipments = emptyList(),
            workoutPlans = emptyList(),
            progressionPercentageAmount = 0.0,
        )
    )
    setFieldValue(viewModel, "_selectedWorkoutId", mutableStateOf<UUID?>(workout.id))
    val hasExercises = findFieldRecursively(viewModel::class.java, "_hasExercises")
    if (hasExercises != null) {
        hasExercises.isAccessible = true
        @Suppress("UNCHECKED_CAST")
        val hasExercisesFlow = hasExercises.get(viewModel) as? MutableStateFlow<Boolean>
        hasExercisesFlow?.value = true
    }
    return viewModel
}

/**
 * Deterministic weight workout with a realistic three-set bench press prescription. All identities
 * are derived from [id] so each fixture is stable across renders.
 */
private fun previewWorkout(
    id: UUID,
    name: String,
    order: Int,
    planId: UUID?,
): Workout {
    val suffix = id.toString().substringAfterLast('-')
    val exercise = Exercise(
        id = UUID.fromString("20000000-0000-0000-0000-$suffix"),
        enabled = true,
        name = "Bench Press",
        notes = "",
        sets = listOf(
            WeightSet(
                id = UUID.fromString("21000000-0000-0000-0000-$suffix"),
                reps = 8,
                weight = 80.0,
            ),
            WeightSet(
                id = UUID.fromString("22000000-0000-0000-0000-$suffix"),
                reps = 8,
                weight = 85.0,
            ),
            WeightSet(
                id = UUID.fromString("23000000-0000-0000-0000-$suffix"),
                reps = 6,
                weight = 90.0,
            ),
        ),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 6,
        maxReps = 10,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
    )
    return Workout(
        id = id,
        name = name,
        description = "",
        workoutComponents = listOf(exercise),
        order = order,
        creationDate = LocalDate.of(2026, 1, 1),
        globalId = id,
        type = 0,
        workoutPlanId = planId,
    )
}
