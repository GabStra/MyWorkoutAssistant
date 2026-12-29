package com.gabstra.myworkoutassistant.screens

import android.app.Application
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCue
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class ExerciseFormVisibilityTest {
    @get:Rule val compose = createComposeRule()

    @Test
    fun onlyApplicableSectionsAreComposed() {
        val app = ApplicationProvider.getApplicationContext<Application>()
        val model = AppViewModel(app)
        val workout = Workout(
            id = UUID.randomUUID(), name = "Test", description = "", workoutComponents = emptyList(),
            order = 0, creationDate = LocalDate.now(), globalId = UUID.randomUUID(), type = 0,
        )
        val recurring = workout.copy(recurringSessionId = UUID.randomUUID(), prescriptionOrdinal = 1)
        fun exercise(type: ExerciseType) = Exercise(
            id = UUID.randomUUID(), enabled = true, name = "Test", notes = "", sets = emptyList(),
            exerciseType = type, minReps = 6, maxReps = 12, lowerBoundMaxHRPercent = null,
            upperBoundMaxHRPercent = null, equipmentId = null, bodyWeightPercentage = null,
        )
        val current = mutableStateOf(exercise(ExerciseType.COUNTDOWN) to recurring)
        var saved: Exercise? = null
        compose.setContent {
            val (item, session) = current.value
            key(item.id, session) {
                MyWorkoutAssistantTheme {
                    ExerciseForm(
                        viewModel = model,
                        onExerciseUpsert = { updated, _ -> saved = updated },
                        onCancel = {},
                        exercise = item,
                        workout = session,
                        recurringFamily = listOf(session),
                    )
                }
            }
        }
        fun checkSection(id: Int, expected: Boolean) {
            val label = app.getString(id)
            val nodes = compose.onAllNodesWithText(label, useUnmergedTree = true).fetchSemanticsNodes()
            assertEquals("${current.value.first.exerciseType}: $label", expected, nodes.isNotEmpty())
        }
        checkSection(R.string.loc_ex_recurring_weight_history, false)
        checkSection(R.string.exercise_duration_progression, false)
        checkSection(R.string.exercise_timed_cues, true)
        checkSection(R.string.cycling_power_target, false)
        checkSection(R.string.exercise_movement, false)
        current.value = exercise(ExerciseType.COUNTDOWN) to workout.copy(cyclingPowerEnabled = true)
        checkSection(R.string.exercise_duration_progression, true)
        checkSection(R.string.cycling_ftp_needs_meter, true)
        checkSection(R.string.cycling_power_target, false)
        model.updateWorkoutStore(model.workoutStore.copy(cyclingPowerDeviceName = "Test meter"), triggerSend = false)
        current.value = exercise(ExerciseType.COUNTDOWN) to workout.copy(cyclingPowerEnabled = true)
        checkSection(R.string.cycling_power_target, true)
        current.value = exercise(ExerciseType.COUNTUP) to workout
        checkSection(R.string.exercise_duration_progression, false)
        checkSection(R.string.exercise_show_countdown_timer, true)
        current.value = exercise(ExerciseType.RUNNING) to recurring
        checkSection(R.string.exercise_running_target, true)
        checkSection(R.string.exercise_equipment, false)
        checkSection(R.string.exercise_unilateral_title, false)
        checkSection(R.string.exercise_timed_cues, true)
        current.value = exercise(ExerciseType.BODY_WEIGHT) to workout
        checkSection(R.string.exercise_timed_cues, false)
        checkSection(R.string.exercise_bodyweight_load_label, true)
        checkSection(R.string.exercise_warmup_progression, false)
        checkSection(R.string.exercise_advanced, false)
        val strength = exercise(ExerciseType.WEIGHT).copy(
            equipmentId = model.GENERIC_ID,
            bodyWeightPercentage = 0.0,
            timedCues = listOf(TimedExerciseCue(0, "")),
            showCountDownTimer = true,
        )
        current.value = strength to workout.copy(cyclingPowerEnabled = true)
        checkSection(R.string.exercise_calibration, true)
        checkSection(R.string.cycling_power_target, false)
        checkSection(R.string.exercise_warmup_progression, true)
        current.value = strength.copy(
            loadHistoryPolicy = LoadHistoryPolicy.PRESCRIBED_WEIGHT,
            requiresLoadCalibration = true,
        ) to recurring
        checkSection(R.string.loc_ex_recurring_weight_history, true)
        checkSection(R.string.exercise_advanced, false)
        checkSection(R.string.exercise_warmup_progression, false)

        compose.onNodeWithText(app.getString(R.string.common_save)).assertIsEnabled().performScrollTo().performClick()
        compose.waitForIdle()
        val result = requireNotNull(saved)
        assertEquals(false, result.requiresLoadCalibration)
        assertEquals(false, result.showCountDownTimer)
        assertEquals(emptyList<TimedExerciseCue>(), result.timedCues)
        assertEquals(strength.bodyWeightPercentage, result.bodyWeightPercentage)
    }
}
