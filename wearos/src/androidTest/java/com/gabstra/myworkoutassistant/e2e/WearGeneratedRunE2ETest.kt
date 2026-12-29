package com.gabstra.myworkoutassistant.e2e

import androidx.activity.ComponentActivity
import androidx.lifecycle.ViewModelProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.e2e.helpers.TestWorkoutStoreSeeder
import com.gabstra.myworkoutassistant.services.RunningTrackingService
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.export.targetZoneBpmBounds
import com.gabstra.myworkoutassistant.shared.fromJSONToWorkoutPlanPackage
import com.gabstra.myworkoutassistant.shared.fromWorkoutPlanPackageToJSON
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.validateWorkoutStoreForRuntimeUse
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearGeneratedRunE2ETest : WearBaseE2ETest() {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    // Optional emulator-only package in the debug app's cache. Never bundle personal plans.
    private val planFile = InstrumentationRegistry.getArguments().getString("planFile")
    private val plan by lazy {
        val json = planFile?.let { name ->
            require(name.matches(Regex("[A-Za-z0-9_-]+[.]json")))
            context.cacheDir.resolve(name).readText()
        } ?: instrumentation.context.assets.open("running_hr_targets.json").bufferedReader().use { it.readText() }
        val imported = fromJSONToWorkoutPlanPackage(json)
        val rawWorkouts = JSONObject(json).getJSONArray("workouts")
        val roundTripped = fromJSONToWorkoutPlanPackage(fromWorkoutPlanPackageToJSON(imported))
        imported.workouts.forEachIndexed { index, workout ->
            val dates = rawWorkouts.getJSONObject(index).optJSONArray("scheduledDates")
            val expected = List(dates?.length() ?: 0) { requireNotNull(dates).getString(it) }
            assertEquals(expected, workout.scheduledDates.map { it.toString() })
            assertEquals(workout.scheduledDates, roundTripped.workouts[index].scheduledDates)
            assertEquals(workout.exercises().map { it.timedCues }, roundTripped.workouts[index].exercises().map { it.timedCues })
        }
        imported
    }

    override fun seedWorkoutStore() {
        val store = TestWorkoutStoreSeeder.createDefaultTestWorkoutStore().copy(
            workouts = plan.workouts, exerciseDefinitions = plan.exerciseDefinitions,
            equipments = plan.equipments, accessoryEquipments = plan.accessoryEquipments,
            measuredMaxHeartRate = 195, restingHeartRate = 49
        )
        TestWorkoutStoreSeeder.seedWorkoutStore(context, store)
        val saved = WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore()
        validateWorkoutStoreForRuntimeUse(saved)
        assertEquals(plan.workouts.map { it.id }, saved.workouts.map { it.id })
        for ((expected, actual) in plan.workouts.zip(saved.workouts)) {
            assertEquals(expected.scheduledDates, actual.scheduledDates)
            assertEquals(expected.nativeWeeklyProgression, actual.nativeWeeklyProgression)
            assertEquals(expected.recurringSessionId, actual.recurringSessionId)
            assertEquals(expected.prescriptionOrdinal, actual.prescriptionOrdinal)
            val originals = expected.exercises()
            val restored = actual.exercises()
            assertEquals(originals.map { it.id }, restored.map { it.id })
            for ((exercise, savedExercise) in originals.zip(restored)) {
                assertEquals(exercise.progressionMode, savedExercise.progressionMode)
                assertEquals(exercise.requiresLoadCalibration, savedExercise.requiresLoadCalibration)
                assertEquals(exercise.recurringExerciseId, savedExercise.recurringExerciseId)
                assertEquals(exercise.loadHistoryPolicy, savedExercise.loadHistoryPolicy)
                assertEquals(exercise.runningPrescription, savedExercise.runningPrescription)
                assertEquals(exercise.timedCues, savedExercise.timedCues)
                assertEquals(exercise.lowerBoundMaxHRPercent, savedExercise.lowerBoundMaxHRPercent)
                assertEquals(exercise.upperBoundMaxHRPercent, savedExercise.upperBoundMaxHRPercent)
            }
        }
    }

    private fun Workout.exercises() = workoutComponents.flatMap { component ->
        when (component) {
            is Exercise -> listOf(component)
            is Superset -> component.exercises
            else -> emptyList()
        }
    }

    @Test
    fun runFromPickerDisplaysPersonalizedWarnings() {
        val store = WorkoutStoreRepository.forActiveProfile(context).getWorkoutStore()
        val runs = store.workouts.filter { workout -> workout.exercises().any { it.runningPrescription != null } }
        val workout = runs.first()
        val hasWalks = workout.exercises().size > 1
        for (session in runs) {
            val steps = session.exercises()
            assertEquals(if (hasWalks) 3 else 1, steps.size)
            check(steps[steps.size / 2].runningPrescription != null)
            if (hasWalks) {
                for (walk in listOf(steps.first(), steps.last())) {
                    val timer = walk.sets.single() as TimedDurationSet
                    assertEquals(300_000, timer.timeInMillis)
                    check(timer.autoStop)
                    assertNull(walk.lowerBoundMaxHRPercent)
                    assertNull(walk.upperBoundMaxHRPercent)
                }
            }
        }
        val run = workout.exercises().single { it.runningPrescription != null }
        val upper = requireNotNull(targetZoneBpmBounds(run, store)).second
        if (planFile == null) assertEquals(144, upper)
        startWorkout(workout.name)
        val driver = createWorkoutDriver()
        fun clickControl(description: Int) {
            val label = context.getString(description)
            val control = requireNotNull(device.wait(Until.findObject(By.desc(label)), 5000)) { "Missing $label" }
            driver.clickObjectOrAncestor(control)
        }
        if (hasWalks) {
            assertEquals(300, driver.readTimedDurationSeconds())
            clickControl(R.string.set_cd_start)
            check(device.wait(Until.gone(By.text("05:00")), 8000))
            check(driver.readTimedDurationSeconds() in 1..299)
            // End the warm-up via the normal hold action, without advancing the device clock.
            device.pressBack()
            val stop = By.desc(context.getString(R.string.exercise_controls_cd_hold_to_stop))
            val center = requireNotNull(device.wait(Until.findObject(stop), 5000)).visibleCenter
            device.swipe(center.x, center.y, center.x, center.y, 200)
        }
        clickControl(R.string.run_cd_start_run)
        try {
            check(device.wait(Until.hasObject(By.text("OUTDOOR RUN")), 5000))
            // Replace only the emulator's pulse stream after launching the real workout.
            lateinit var pulse: MutableStateFlow<Int?>
            instrumentation.runOnMainSync {
                val activity = ActivityLifecycleMonitorRegistry.getInstance()
                    .getActivitiesInStage(Stage.RESUMED).filterIsInstance<ComponentActivity>().single()
                val sensor = ViewModelProvider(activity)[SensorDataViewModel::class.java]
                sensor.stopMeasuringHeartRate()
                pulse = sensor.heartRateBpm as MutableStateFlow<Int?>
            }
            val high = By.text(context.getString(R.string.chart_hr_above_target))
            pulse.value = upper + 1
            check(device.wait(Until.hasObject(high), 9000)) { "No upper HR warning at ${upper + 1} bpm" }
            pulse.value = upper
            check(device.wait(Until.gone(high), 3000)) { "Should clear at $upper bpm" }
            if (hasWalks) {
                device.pressBack()
                clickControl(R.string.run_cd_finish_run)
                assertEquals(300, driver.readTimedDurationSeconds())
                pulse.value = upper + 1
                check(!device.wait(Until.hasObject(high), 2000)) { "Run HR warning leaked into cool-down" }
            }
        } finally {
            RunningTrackingService.stop(context)
        }
    }
}
