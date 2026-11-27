package com.gabstra.myworkoutassistant.e2e

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.SetValueSemantics
import com.gabstra.myworkoutassistant.e2e.driver.WearWorkoutDriver
import com.gabstra.myworkoutassistant.e2e.fixtures.TimedDurationManualStartWorkoutStoreFixture
import java.io.File
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.min
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Live end-to-end contract for the timed-duration exercise indicator.
 *
 * The deterministic screenshot test drives the production composable with injected timer
 * snapshots; this test instead starts a real workout in the installed app, starts the real
 * [com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService] countdown through
 * the UI, lets wall-clock time pass, and reads the segment fraction that the production
 * ExerciseIndicator actually publishes to accessibility. It also captures the real rendered
 * ring before/after so the arc motion can be inspected visually.
 *
 * It runs only against the isolated `com.gabstra.myworkoutassistant.syncsafe` package; the base
 * class clears that package's test data, never the user's debug app data.
 */
@RunWith(AndroidJUnit4::class)
class WearTimedExerciseIndicatorLiveE2ETest : WearBaseE2ETest() {
    private lateinit var workoutDriver: WearWorkoutDriver
    private lateinit var evidenceDir: File

    @Before
    override fun baseSetUp() {
        super.baseSetUp()
        workoutDriver = createWorkoutDriver()
        evidenceDir = File(
            InstrumentationRegistry.getInstrumentation().targetContext.getExternalFilesDir(null),
            "wear-timed-indicator-live-${System.currentTimeMillis()}",
        ).apply { mkdirs() }
    }

    override fun prepareAppStateBeforeLaunch() {
        TimedDurationManualStartWorkoutStoreFixture.setupWorkoutStore(context)
    }

    @Test
    fun timedDurationIndicatorAdvancesWhileRealTimerRuns() {
        startWorkout(TimedDurationManualStartWorkoutStoreFixture.getWorkoutName())

        require(
            device.wait(
                Until.hasObject(By.descContains(SetValueSemantics.TimedDurationValueDescription)),
                defaultTimeoutMs * 3,
            )
        ) { "Timed duration set screen did not appear" }

        val beforeStart = sample("before_start")
        assertTrue(
            "Timed segment must not be filled before the real timer starts: ${beforeStart.fractions}",
            beforeStart.fractions.isNotEmpty() &&
                beforeStart.fractions.max() <= 0.02f,
        )

        val startLabel = context.getString(R.string.set_cd_start)
        val startControl = device.findObject(By.desc(startLabel))
            ?: device.findObject(By.text(startLabel))
            ?: error("Timed duration start control '$startLabel' not found")
        workoutDriver.clickObjectOrAncestor(startControl)

        // Wait for the real countdown to advance past the initial full duration. No timer state is
        // injected anywhere in this path.
        val earlyDeadline = System.currentTimeMillis() + 8_000
        var early = sample("running_early")
        while (
            System.currentTimeMillis() < earlyDeadline &&
            (early.seconds >= 60 || early.fractions.isEmpty() || early.fractions.max() <= 0.005f)
        ) {
            SystemClock.sleep(250)
            early = sample("running_early")
        }
        assertTrue(
            "Real timed countdown did not start: seconds=${early.seconds} " +
                "fractions=${early.fractions}",
            early.seconds < 60 && early.fractions.isNotEmpty() && early.fractions.max() > 0.005f,
        )

        SystemClock.sleep(5_000)
        val later = sample("running_later")

        assertTrue(
            "Real countdown must keep decreasing: early=${early.seconds}s later=${later.seconds}s",
            later.seconds <= early.seconds - 3,
        )
        assertTrue(
            "Exercise indicator segment must advance while the real timer runs: " +
                "early=${early.fractions} later=${later.fractions}",
            later.fractions.isNotEmpty() &&
                later.fractions.max() >= early.fractions.max() + 0.04f,
        )
        assertTrue(
            "Indicator must stay a valid fraction: ${later.fractions}",
            later.fractions.all { it in -0.001f..1.001f },
        )

        val changedRingPixels = topRightRingDifferencePixels(early, later)
        assertTrue(
            "Rendered indicator arc must visibly change between samples " +
                "(changed=$changedRingPixels, early=${early.screenshot.absolutePath}, " +
                "later=${later.screenshot.absolutePath})",
            changedRingPixels > 20,
        )

        println(
            "TIMED_INDICATOR_LIVE earlySeconds=${early.seconds} laterSeconds=${later.seconds} " +
                "earlyFractions=${early.fractions} laterFractions=${later.fractions} " +
                "changedRingPixels=$changedRingPixels evidenceDir=${evidenceDir.absolutePath}",
        )
    }

    private data class IndicatorSample(
        val seconds: Int,
        val fractions: List<Float>,
        val screenshot: File,
    )

    private fun sample(label: String): IndicatorSample {
        val fractions = readIndicatorFractions()
        val seconds = runCatching { workoutDriver.readTimedDurationSeconds() }
            .getOrElse { 60 }
        val screenshot = File(evidenceDir, "$label.png")
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        val captured = device.takeScreenshot(screenshot)
        check(captured) { "Screenshot capture failed for $label" }
        return IndicatorSample(
            seconds = seconds,
            fractions = fractions,
            screenshot = screenshot,
        )
    }

    /**
     * Reads the fractions the production ExerciseIndicator publishes through
     * `progressBarRangeInfo` semantics. Only the exercise-indicator segments publish progress
     * ranges on this screen, and they always use the 0..1 range.
     */
    private fun readIndicatorFractions(): List<Float> {
        val root = InstrumentationRegistry.getInstrumentation().uiAutomation.rootInActiveWindow
            ?: return emptyList()
        val fractions = mutableListOf<Float>()
        val diagnostics = mutableListOf<String>()
        fun visit(node: AccessibilityNodeInfo?) {
            if (node == null) return
            node.refresh()
            val range = node.rangeInfo
            if (range != null) {
                diagnostics +=
                    "range(current=${range.current},min=${range.min},max=${range.max}," +
                        "type=${range.type},desc=${node.contentDescription})"
                if (abs(range.max - 1f) < 0.01f) {
                    fractions += range.current
                }
            }
            for (index in 0 until node.childCount) {
                visit(node.getChild(index))
            }
        }
        visit(root)
        if (fractions.isEmpty()) {
            println("TIMED_INDICATOR_NO_PROGRESS_NODES ${diagnostics.joinToString(" | ")}")
        }
        return fractions
    }

    private fun topRightRingDifferencePixels(
        first: IndicatorSample,
        second: IndicatorSample,
    ): Int {
        val firstBitmap = BitmapFactory.decodeFile(first.screenshot.absolutePath)
        val secondBitmap = BitmapFactory.decodeFile(second.screenshot.absolutePath)
        require(firstBitmap != null && secondBitmap != null) { "Could not decode indicator screenshots" }
        require(firstBitmap.width == secondBitmap.width &&
            firstBitmap.height == secondBitmap.height) { "Indicator screenshots changed size" }
        val width = firstBitmap.width
        val height = firstBitmap.height
        val firstPixels = IntArray(width * height)
        val secondPixels = IntArray(width * height)
        firstBitmap.getPixels(firstPixels, 0, width, 0, 0, width, height)
        secondBitmap.getPixels(secondPixels, 0, width, 0, 0, width, height)
        val centerX = width / 2f
        val centerY = height / 2f
        val maxRadius = min(width, height) / 2f
        var changed = 0
        for (y in 0 until height) {
            for (x in 0 until width) {
                val dx = x - centerX
                val dy = y - centerY
                val radius = kotlin.math.sqrt(dx * dx + dy * dy) / maxRadius
                // ExerciseIndicator's segments occupy the right-hand arc (-50..+50 degrees,
                // zero at 3 o'clock); heart-rate zone arcs live on the opposite/bottom side.
                val angle = Math.toDegrees(atan2(dy, dx).toDouble())
                if (radius < 0.82f || radius > 0.99f || angle < -55.0 || angle > 55.0) continue
                val index = y * width + x
                val a = firstPixels[index]
                val b = secondPixels[index]
                val delta = abs((a shr 16 and 0xFF) - (b shr 16 and 0xFF)) +
                    abs((a shr 8 and 0xFF) - (b shr 8 and 0xFF)) +
                    abs((a and 0xFF) - (b and 0xFF))
                if (delta > 48) changed++
            }
        }
        firstBitmap.recycle()
        secondBitmap.recycle()
        return changed
    }
}
