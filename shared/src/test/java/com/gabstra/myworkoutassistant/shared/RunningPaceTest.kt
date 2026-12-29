package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.RunningEnvironment
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import com.gabstra.myworkoutassistant.shared.running.RunningTargetType
import com.gabstra.myworkoutassistant.shared.running.formatRunningPace
import com.gabstra.myworkoutassistant.shared.running.parseRunningPace
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RunningPaceTest {
    @Test
    fun metricAndImperialRoundTrip() {
        assertEquals(330.0, parseRunningPace("5:30", DistanceUnit.KILOMETERS)!!, 0.00001)
        assertEquals("08:51", formatRunningPace(330.0, DistanceUnit.MILES))
        val milePace = parseRunningPace("08:00", DistanceUnit.MILES)!!
        assertEquals(480.0 / 1.609344, milePace, 0.00001)
        assertEquals("08:00", formatRunningPace(milePace, DistanceUnit.MILES))
        assertEquals("05:00", formatRunningPace(299.8, DistanceUnit.KILOMETERS))
    }

    @Test
    fun malformedPaceCannotBecomeAGoal() {
        for (text in listOf("", "01:60", "00:00", "5:9", "-1:30", "5.5", "1:23:45")) {
            assertNull(parseRunningPace(text, DistanceUnit.KILOMETERS))
        }
        for (pace in listOf(0.0, -0.5, Double.NaN, Double.POSITIVE_INFINITY)) {
            assertTrue(runCatching {
                RunningPrescription(RunningEnvironment.OUTDOOR, RunningTargetType.TIME, 120.0, pace)
            }.exceptionOrNull() is IllegalArgumentException)
        }
    }
}
