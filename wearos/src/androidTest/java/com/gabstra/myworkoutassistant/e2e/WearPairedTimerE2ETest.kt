package com.gabstra.myworkoutassistant.e2e

import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.lifecycle.ViewModelProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.e2e.fixtures.TimedDurationManualStartWorkoutStoreFixture
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearPairedTimerE2ETest : WearBaseE2ETest() {
    override fun prepareAppStateBeforeLaunch() {
        TimedDurationManualStartWorkoutStoreFixture.setupWorkoutStore(context, paired = true)
    }

    private fun awaitState(timeoutMs: Long, expected: String, matches: (AppViewModel, WorkoutState) -> Boolean) {
        val deadline = SystemClock.elapsedRealtime() + timeoutMs
        var last = "no foreground activity"
        while (SystemClock.elapsedRealtime() < deadline) {
            var found = false
            InstrumentationRegistry.getInstrumentation().runOnMainSync {
                val activity = ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                    .filterIsInstance<ComponentActivity>().firstOrNull() ?: return@runOnMainSync
                val vm = ViewModelProvider(activity)[AppViewModel::class.java]
                val state = vm.workoutState.value
                last = "${state.javaClass.simpleName} side=${(state as? WorkoutState.Set)?.intraSetCounter} saved=${vm.executedSetsHistory.size}"
                found = matches(vm, state)
            }
            if (found) return
            SystemClock.sleep(200)
        }
        error("Expected $expected, got $last")
    }

    @Test
    fun manualCountdownAdvancesToFreshSecondSideBeforeRest() {
        val driver = createWorkoutDriver()
        startWorkout(TimedDurationManualStartWorkoutStoreFixture.getWorkoutName())
        val start = context.getString(R.string.set_cd_start)
        fun startSide(side: UInt) {
            awaitState(40_000, "side $side awaiting Start") { vm, state ->
                state is WorkoutState.Set && vm.getUnilateralSideIndex(state) == side &&
                    state.startTime == null && !state.hasBeenExecuted &&
                    (state.currentSetData as? TimedDurationSetData)?.endTimer == 25_000 &&
                    vm.executedSetsHistory.size == side.toInt() - 1
            }
            val button = device.wait(Until.findObject(By.desc(start)), 5_000)
                ?: device.findObject(By.text(start)) ?: error("No Start control on side $side")
            SystemClock.sleep(1_500)
            check(driver.readTimedDurationSeconds() == 25) { "Timer started without input on side $side" }
            driver.clickObjectOrAncestor(button)
            awaitState(10_000, "side $side counting down") { vm, state ->
                state is WorkoutState.Set && vm.getUnilateralSideIndex(state) == side &&
                    state.startTime != null
            }
        }
        startSide(1u)
        startSide(2u)
        awaitState(40_000, "45s round rest after two saved sides") { vm, state ->
            state is WorkoutState.Rest && (state.set as? RestSet)?.timeInSeconds == 45 &&
                vm.executedSetsHistory.map { it.setId }.distinct().size == 2 &&
                vm.executedSetsHistory.all { (it.setData as? TimedDurationSetData)?.endTimer == 0 }
        }
    }

}
