package com.gabstra.myworkoutassistant.screens

import android.app.Application
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionConfig
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class SetFormVisibilityTest {
    @get:Rule val compose = createComposeRule()
    private val app = ApplicationProvider.getApplicationContext<Application>()
    private val model by lazy { AppViewModel(app) }

    private fun exercise(type: ExerciseType, set: Set? = null) = Exercise(
        id = UUID.randomUUID(), enabled = true, name = "Test", notes = "", sets = listOfNotNull(set),
        exerciseType = type, minReps = 6, maxReps = 12, lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null, equipmentId = null, bodyWeightPercentage = null,
    )

    private fun visible(id: Int, expected: Boolean) {
        val text = app.getString(id)
        val nodes = compose.onAllNodesWithText(text, useUnmergedTree = true).fetchSemanticsNodes()
        assertEquals(text, expected, nodes.isNotEmpty())
    }

    private fun save() {
        compose.onNodeWithText(app.getString(R.string.common_save)).performScrollTo().performClick()
        compose.waitForIdle()
    }

    @Test
    fun timerControlsFollowExecutionAndUnrelatedEditsKeepTargets() {
        val timer = TimedDurationSet(
            UUID.randomUUID(), 25_500, autoStart = true, autoStop = false,
            targetDistanceMeters = 200.0, targetCalories = 40.0, fullNote = "",
        )
        val item = mutableStateOf(exercise(ExerciseType.COUNTDOWN, timer))
        var saved: Set? = null
        compose.setContent {
            val current = item.value
            key(current.id) {
                MyWorkoutAssistantTheme {
                    SetForm(model, { saved = it }, {}, current.sets.firstOrNull(), current)
                }
            }
        }
        visible(R.string.form_auto_stop, false)
        visible(R.string.form_auto_start, true)
        visible(R.string.form_target_load, false)
        visible(R.string.set_inherit_exercise_note, false)
        visible(R.string.set_inherit_exercise_cue, false)
        visible(R.string.loc_reapply_history_title, true)
        save()
        assertEquals(timer, saved)

        val countUp = EnduranceSet(UUID.randomUUID(), 30_000, false, true, targetDistanceMeters = 100.0)
        item.value = exercise(ExerciseType.COUNTUP, countUp).copy(
            shortCue = "Go", placementNotes = "Plan", equipmentId = model.GENERIC_ID,
        )
        visible(R.string.form_auto_stop, true)
        visible(R.string.form_target_load, true)
        visible(R.string.set_inherit_exercise_cue, true)
        visible(R.string.set_inherit_exercise_note, true)
        save()
        assertEquals(countUp, saved)

        item.value = exercise(ExerciseType.COUNTUP)
        visible(R.string.set_form_auto_stop_duration, true)
        item.value = exercise(ExerciseType.COUNTUP, WeightedEffortSet(UUID.randomUUID()))
        visible(R.string.form_duration, false)
        visible(R.string.loc_reapply_history_title, false)
        item.value = exercise(ExerciseType.RUNNING)
        visible(R.string.loc_scr_running_sets_managed, true)
        visible(R.string.common_save, false)
    }

    @Test
    fun strengthControlsRespectEquipmentAndOwnershipOfTheLoad() {
        val item = mutableStateOf(exercise(ExerciseType.BODY_WEIGHT, BodyWeightSet(UUID.randomUUID(), 8, 0.0)))
        var saved: Set? = null
        compose.setContent {
            val current = item.value
            key(current.id) {
                MyWorkoutAssistantTheme {
                    SetForm(model, { saved = it }, {}, current.sets.firstOrNull(), current)
                }
            }
        }
        visible(R.string.form_additional_weight_kg, false)
        visible(R.string.form_repetitions, true)
        visible(R.string.loc_reapply_history_title, true)
        item.value = exercise(ExerciseType.WEIGHT)
        visible(R.string.loc_scr_add_equipment_before_weight_set, true)
        visible(R.string.common_save, false)
        val weight = WeightSet(UUID.randomUUID(), 8, 35.0)
        item.value = exercise(ExerciseType.WEIGHT, weight).copy(
            equipmentId = model.GENERIC_ID, requiresLoadCalibration = true, recurringExerciseId = UUID.randomUUID(),
        )
        visible(R.string.form_waiting_calibration, true)
        visible(R.string.loc_reapply_history_title, false)
        save()
        assertEquals(weight, saved)
        item.value = exercise(ExerciseType.WEIGHT, weight).copy(
            equipmentId = model.GENERIC_ID, requiresLoadCalibration = true,
            loadHistoryPolicy = LoadHistoryPolicy.PRESCRIBED_WEIGHT,
        )
        visible(R.string.form_waiting_calibration, false)
        visible(R.string.loc_reapply_history_title, false)
    }

    @Test
    fun restsKeepMetadataWithoutOfferingWorkSetHistory() {
        val rest = RestSet(UUID.randomUUID(), 60, SetSubCategory.BackOffSet, true, fullNote = "Recover")
        var saved: RestSet? = null
        compose.setContent {
            MyWorkoutAssistantTheme {
                RestSetForm(onRestSetUpsert = { saved = it }, onCancel = {}, restSet = rest)
            }
        }
        visible(R.string.loc_reapply_history_title, false)
        save()
        assertEquals(rest, saved)
    }

    @Test
    fun onlyEligibleDurationProgressionOwnsTheTimer() {
        val timer = TimedDurationSet(UUID.randomUUID(), 60_000, false, true)
        val cardio = CardioMachine(UUID.randomUUID(), "Bike")
        val exercise = exercise(ExerciseType.COUNTDOWN, timer).copy(
            durationProgression = DurationProgressionConfig(), lowerBoundMaxHRPercent = 65f,
            upperBoundMaxHRPercent = 75f, equipmentId = cardio.id,
        )
        val options = SetFormCapabilities(exercise, timer, cardio)
        assertNull(options.loadEquipment)
        assertFalse(options.showHistory(timer))
        assertTrue(options.showHistory(timer.copy(targetWeight = 10.0)))
        assertFalse(options.canAddRest)
        val twoTimers = exercise.copy(sets = listOf(timer, timer.copy(id = UUID.randomUUID())))
        assertTrue(SetFormCapabilities(twoTimers, null, cardio).canAddRest)
    }
}
