package com.gabstra.myworkoutassistant.complications

import android.app.Application
import androidx.wear.watchface.complications.data.TimeDifferenceComplicationText
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService.TimerType
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService.TimerUiState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import java.time.Instant
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class)
class WorkoutComplicationTest {
    private val context get() = RuntimeEnvironment.getApplication()
    private val rest = TimerUiState(UUID.randomUUID(), TimerType.REST, 60, 60_000, 60, true)

    @Test
    fun runningRestCountsDownWithoutRepublishingAndHandlesEditsPauseAndClear() {
        WorkoutComplication.update(context, rest)
        val text = requireNotNull(WorkoutComplication.currentText(context))
        assertTrue(text is TimeDifferenceComplicationText)
        val now = Instant.now()
        assertEquals("00:58", text.getTextAt(context.resources, now.plusMillis(2500)).toString())
        assertEquals("00:00", text.getTextAt(context.resources, now.plusSeconds(61)).toString())
        val description = requireNotNull(WorkoutComplication.currentText(context, description = true))
        assertTrue(description.getTextAt(context.resources, now.plusMillis(2500)).toString().endsWith("00:58"))
        val edited = rest.copy(displayMillis = 90_000, displaySeconds = 90)
        WorkoutComplication.update(context, edited)
        assertEquals("01:30", WorkoutComplication.currentValue(context))
        WorkoutComplication.update(context, edited.copy(isRunning = false))
        val frozen = requireNotNull(WorkoutComplication.currentText(context))
        assertEquals("01:30", frozen.getTextAt(context.resources, now.plusSeconds(30)).toString())
        WorkoutComplication.update(context, edited)
        assertTrue(WorkoutComplication.currentText(context) is TimeDifferenceComplicationText)
        WorkoutComplication.clear(context)
        assertNull(WorkoutComplication.currentText(context))
    }

    @Test
    fun timedAndEnduranceUseFloorSecondsAndLongTimersRetainSeconds() {
        val timed = rest.copy(timerType = TimerType.TIMED_DURATION_SET, displayMillis = 60_720)
        WorkoutComplication.update(context, timed)
        val countdown = requireNotNull(WorkoutComplication.currentText(context))
        assertEquals("00:59", countdown.getTextAt(context.resources, Instant.now().plusMillis(900)).toString())
        val elapsed = timed.copy(timerType = TimerType.ENDURANCE_SET)
        WorkoutComplication.update(context, elapsed)
        val countUp = requireNotNull(WorkoutComplication.currentText(context))
        assertEquals("01:01", countUp.getTextAt(context.resources, Instant.now().plusMillis(900)).toString())
        WorkoutComplication.update(context, elapsed.copy(displayMillis = 3_601_000, displaySeconds = 3601))
        assertEquals("1:00:01", WorkoutComplication.currentValue(context))
    }
}
