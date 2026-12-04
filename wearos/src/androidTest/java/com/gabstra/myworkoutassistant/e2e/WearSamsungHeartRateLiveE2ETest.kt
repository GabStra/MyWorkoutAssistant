package com.gabstra.myworkoutassistant.e2e

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.PowerManager
import android.util.Log
import android.view.WindowManager
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.samsung.SamsungConnectionState
import com.gabstra.myworkoutassistant.samsung.SamsungSample
import com.gabstra.myworkoutassistant.samsung.SamsungTrackerType
import com.gabstra.myworkoutassistant.samsung.createSamsungHealthTrackerClient
import com.gabstra.myworkoutassistant.shared.utils.HeartRateQuality
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Opt-in hardware probe: no fixtures, preferences, workouts, pairing or data resets. */
@RunWith(AndroidJUnit4::class)
class WearSamsungHeartRateLiveE2ETest {
    @Test
    fun continuousTrackerDeliversLiveHeartRate() = runBlocking {
        withSamsungLiveHardwareTest { context, _ ->
            collectLiveHeartRate(context)
        }
    }

    private suspend fun collectLiveHeartRate(context: Context) {
        val client = createSamsungHealthTrackerClient(context)
        val errors = mutableListOf<String>()
        withContext(Dispatchers.Main) {
            val errorJob = launch(start = CoroutineStart.UNDISPATCHED) {
                client.errorEvents.collect {
                    errors.add(it)
                    Log.e(TAG, it)
                }
            }
            try {
                client.connect()
                assertEquals(errors.toString(), SamsungConnectionState.Connected, client.connectionState.value)
                val trackers = client.availableTrackers()
                Log.i(TAG, "Supported trackers: $trackers")
                assertTrue(SamsungTrackerType.HEART_RATE_CONTINUOUS in trackers)
                var lastSample: SamsungSample.HeartRate? = null
                val samples = withTimeoutOrNull(60_000L) {
                    client.samples(SamsungTrackerType.HEART_RATE_CONTINUOUS)
                        .filterIsInstance<SamsungSample.HeartRate>()
                        .onEach {
                            lastSample = it
                            Log.i(TAG, "HR bpm=${it.bpm} status=${it.status} timestamp=${it.timestampMs}")
                        }
                        .filter { it.bpm > 0 && HeartRateQuality.isUsable(it.status) }
                        .take(3)
                        .toList()
                }
                assertTrue(
                    "No valid live HR; check wrist contact, Sensors permission and SDK entitlement. " +
                        "Last sample=$lastSample errors=$errors",
                    samples?.size == 3,
                )
                assertTrue("Expected fresh advancing sensor timestamps", samples.orEmpty().map { it.timestampMs }.distinct().size > 1)
            } finally {
                client.disconnect()
                errorJob.cancelAndJoin()
            }
        }
    }

    private companion object {
        const val TAG = "SamsungLiveHrE2E"
    }
}

/** Reversible, test-local foreground/wake ownership; never changes global sleep settings. */
internal suspend fun withSamsungLiveHardwareTest(
    block: suspend (Context, ComponentActivity) -> Unit,
) {
    assumeTrue(
        "Run explicitly with -InstrumentationExtras samsung_live_hr=true on a worn Samsung watch",
        InstrumentationRegistry.getArguments().getString("samsung_live_hr") == "true",
    )
    val instrumentation = InstrumentationRegistry.getInstrumentation()
    val context = instrumentation.targetContext
    assertEquals(
        "Grant Sensors permission to the isolated test app before running",
        PackageManager.PERMISSION_GRANTED,
        context.checkSelfPermission(Manifest.permission.BODY_SENSORS),
    )
    val powerManager = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    val wakeLock = powerManager.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "MyWorkout:LiveHrTest")
    wakeLock.acquire(180_000L)
    try {
        // KEEP_SCREEN_ON cannot wake an already-dozing watch. Wake at test execution time,
        // not before installation, which can take longer than the display's timeout.
        UiDevice.getInstance(instrumentation).wakeUp()
        ActivityScenario.launch(ComponentActivity::class.java).use { scenario ->
            lateinit var testActivity: ComponentActivity
            scenario.onActivity { activity ->
                testActivity = activity
                activity.setTurnScreenOn(true)
                activity.window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                activity.setContentView(TextView(activity).apply {
                    text = "Samsung HR live test\nKeep watch on wrist"
                    gravity = android.view.Gravity.CENTER
                })
            }
            block(context, testActivity)
        }
    } finally {
        if (wakeLock.isHeld) wakeLock.release()
    }
}
