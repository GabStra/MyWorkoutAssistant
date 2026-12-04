package com.gabstra.myworkoutassistant.e2e

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.viewModelScope
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.composables.HeartRateCircularChart
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import com.gabstra.myworkoutassistant.data.FreeformHeartRatePermissions
import com.gabstra.myworkoutassistant.data.FreeformSensorPreferences
import com.gabstra.myworkoutassistant.data.HapticsHelper
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.MotionCaptureCaptureOwnership
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.repository.SamsungHeartRatePreferences
import com.gabstra.myworkoutassistant.repository.SamsungSensorDataRepository
import com.gabstra.myworkoutassistant.repository.SensorDataRepository
import com.gabstra.myworkoutassistant.screens.FreeformHeartRateIndicator
import com.gabstra.myworkoutassistant.services.FreeformHeartRateStatus
import com.gabstra.myworkoutassistant.services.FreeformRecordingService
import com.gabstra.myworkoutassistant.services.FreeformRecordingStatus
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.utils.HeartRateQuality
import com.gabstra.myworkoutassistant.shared.viewmodels.HeartRateChangeViewModel
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Real sensor -> workout consumer/indicator, then real freeform service -> indicator.
 * No workout is started/saved. Only this test's temporary debug freeform session is discarded.
 */
@OptIn(ExperimentalCoroutinesApi::class)
@RunWith(AndroidJUnit4::class)
class WearSamsungHeartRateFlowsE2ETest {
    @Test
    fun workoutAndFreeformReceiveLiveSamsungHeartRate() = runBlocking {
        withSamsungLiveHardwareTest { context, activity ->
            check(context.packageName == "com.gabstra.myworkoutassistant.debug") {
                "This test must never run against the user's release package"
            }
            val missing = FreeformHeartRatePermissions.missingPermissions(
                context, setOf(FreeformHeartRateSource.SAMSUNG_HEALTH),
            )
            check(missing.isEmpty()) { "Grant the freeform Samsung permissions to debug app: $missing" }
            val sessions = AppDatabase.getDatabase(context).motionCaptureSessionDao()
            check(!FreeformRecordingService.state.value.isActive)
            check(MotionCaptureCaptureOwnership.owner() == null)
            check(sessions.getByStatus("ACTIVE").isEmpty()) { "Preserve existing debug capture" }
            val preferences = listOf("samsung_sensor_prefs", FreeformSensorPreferences.PREFS_NAME)
                .associate { name ->
                    val prefs = context.getSharedPreferences(name, Context.MODE_PRIVATE)
                    prefs to prefs.all.toMap()
                }
            try {
                SamsungHeartRatePreferences.setSamsungHeartRateEnabled(context, true)
                val workout = AppViewModel()
                val sensor = SensorDataViewModel(
                    SensorDataRepository(context), SamsungSensorDataRepository(context),
                )
                val haptics = HapticsViewModel(context, HapticsHelper(context))
                val changes = HeartRateChangeViewModel()
                val readings = withContext(Dispatchers.Main) {
                    activity.viewModelStore.put("live-workout", workout)
                    activity.viewModelStore.put("live-sensor", sensor)
                    activity.viewModelStore.put("live-haptics", haptics)
                    activity.viewModelStore.put("live-changes", changes)
                    sensor.initApplicationContext(context)
                    activity.setContent {
                        val bpm by sensor.heartRateBpm.collectAsState()
                        MyWorkoutAssistantTheme {
                            HeartRateCircularChart(
                                modifier = Modifier.fillMaxSize(),
                                appViewModel = workout,
                                hapticsViewModel = haptics,
                                heartRateChangeViewModel = changes,
                                hr = bpm ?: 0,
                                age = 30,
                                lowerBoundMaxHRPercent = null,
                                upperBoundMaxHRPercent = null,
                                sourceLabelOverride = "Samsung Health",
                            )
                        }
                    }
                    try {
                        withTimeout(60_000L) {
                            val received = async(start = CoroutineStart.UNDISPATCHED) {
                                sensor.heartRateSamples
                                    .filter { it.bpm > 0 && HeartRateQuality.isUsable(it.heartRateStatus) }
                                    .onEach { sample ->
                                        // Same consumer call as WorkoutScreen's session collector.
                                        workout.registerHeartBeat(
                                            sample.bpm, sample.ibiList, sample.ibiStatusList,
                                            sample.heartRateStatus, HeartRateSource.WATCH_SENSOR,
                                        )
                                        Log.i(TAG, "WORKOUT bpm=${sample.bpm} timestamp=${sample.timestampMs}")
                                    }.take(3).toList()
                            }
                            sensor.startMeasuringHeartRate()
                            received.await()
                        }
                    } finally {
                        sensor.stopMeasuringHeartRate()
                    }
                }
                assertEquals(readings.map { it.bpm }, workout.heartRateStreamSnapshot()[HeartRateSource.WATCH_SENSOR.name])
                assertTrue(readings.all { it.timestampMs > 0L })
                assertTrue(readings.map { it.timestampMs }.distinct().size > 1)
                assertRenderedBpm(readings.last().bpm)
                Log.i(TAG, "WORKOUT consumer and real indicator passed")
                val sensorJob = sensor.viewModelScope.coroutineContext[Job]
                withContext(Dispatchers.Main) {
                    activity.viewModelStore.clear()
                }
                // Both flows use the same package identity at HealthPlatform. Finish the old
                // repository's listener teardown before freeform registers its replacement.
                sensorJob?.join()

                FreeformSensorPreferences.SELECTABLE_SENSORS.forEach {
                    FreeformSensorPreferences.setEnabled(context, it, it == MotionSensorType.HEART_RATE)
                }
                FreeformSensorPreferences.setRunningGpsEnabled(context, false)
                FreeformSensorPreferences.setHeartRateSource(context, FreeformHeartRateSource.SAMSUNG_HEALTH)
                FreeformHeartRateSource.entries.forEach {
                    FreeformSensorPreferences.setHeartRateSourceEnabled(
                        context, it, it == FreeformHeartRateSource.SAMSUNG_HEALTH,
                    )
                }
                val freeformUi = AppViewModel()
                val freeformHaptics = HapticsViewModel(context, HapticsHelper(context))
                val freeformChanges = HeartRateChangeViewModel()
                withContext(Dispatchers.Main) {
                    activity.viewModelStore.put("freeform-ui", freeformUi)
                    activity.viewModelStore.put("freeform-haptics", freeformHaptics)
                    activity.viewModelStore.put("freeform-changes", freeformChanges)
                    activity.setContent {
                        val state by FreeformRecordingService.state.collectAsState()
                        MyWorkoutAssistantTheme {
                            FreeformHeartRateIndicator(
                                state = state, appViewModel = freeformUi,
                                hapticsViewModel = freeformHaptics, heartRateChangeViewModel = freeformChanges,
                                age = 30, measuredMaxHeartRate = null, restingHeartRate = null,
                                onCycleSource = {}, modifier = Modifier.fillMaxSize(),
                            )
                        }
                    }
                    FreeformRecordingService.start(context)
                }
                var testSessionId: java.util.UUID? = null
                try {
                    // Covers the production 60s HR-only warmup plus capability/session setup.
                    val live = withTimeout(75_000L) {
                        FreeformRecordingService.state.first {
                            it.status == FreeformRecordingStatus.FAILED ||
                            (it.status == FreeformRecordingStatus.RECORDING &&
                                it.heartRateStatus == FreeformHeartRateStatus.STREAMING &&
                                (it.heartRateBpmBySource[FreeformHeartRateSource.SAMSUNG_HEALTH] ?: 0) > 0)
                        }
                    }
                    assertEquals("Freeform startup failed: ${live.failure}", FreeformRecordingStatus.RECORDING, live.status)
                    testSessionId = MotionCaptureCaptureOwnership.owner()
                    checkNotNull(testSessionId) { "Freeform did not establish capture ownership" }
                    assertEquals(setOf(FreeformHeartRateSource.SAMSUNG_HEALTH), live.heartRateSources)
                    val bpm = live.heartRateBpmBySource.getValue(FreeformHeartRateSource.SAMSUNG_HEALTH)
                    assertRenderedBpm(bpm)
                    Log.i(TAG, "FREEFORM service and real indicator passed bpm=$bpm session=$testSessionId")
                } finally {
                    withContext(NonCancellable) {
                        // Preflight refused any existing capture; never use a global database reset.
                        val owner = MotionCaptureCaptureOwnership.owner()
                        check(testSessionId == null || owner == null || owner == testSessionId)
                        assertTrue("Temporary test session discard failed", FreeformRecordingService.discardAndAwait(context))
                        testSessionId?.let { assertNull(sessions.getById(it)) }
                        assertFalse(FreeformRecordingService.state.value.isActive)
                        Log.i(TAG, "FREEFORM temporary session discarded; no save or sync")
                    }
                }
            } finally {
                withContext(Dispatchers.Main + NonCancellable) { activity.viewModelStore.clear() }
                preferences.forEach { (prefs, values) -> restorePreferences(prefs, values) }
            }
        }
    }

    private fun assertRenderedBpm(bpm: Int) {
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        assertTrue("Live BPM $bpm not rendered", device.wait(Until.hasObject(By.text(bpm.toString())), 5_000))
    }

    private fun restorePreferences(prefs: SharedPreferences, values: Map<String, *>) {
        val editor = prefs.edit().clear()
        values.forEach { (key, value) ->
            when (value) {
                is Boolean -> editor.putBoolean(key, value)
                is String -> editor.putString(key, value)
                is Int -> editor.putInt(key, value)
                is Long -> editor.putLong(key, value)
                is Float -> editor.putFloat(key, value)
                is Set<*> -> editor.putStringSet(key, value.filterIsInstance<String>().toSet())
            }
        }
        check(editor.commit()) { "Failed restoring debug-only preferences" }
    }

    private companion object {
        const val TAG = "SamsungLiveFlowsE2E"
    }
}
