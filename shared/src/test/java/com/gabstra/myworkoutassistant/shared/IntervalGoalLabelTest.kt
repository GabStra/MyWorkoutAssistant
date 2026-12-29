package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class IntervalGoalLabelTest {
    @Test
    fun intervalLabelsPreserveFractionalTargets() {
        val timed = TimedDurationSet(UUID.randomUUID(), 90000, false, true, targetDistanceMeters = 350.5)
        assertEquals("350.5 m", buildTimedSetGoalLabel(timed))
        assertEquals("1.2345 km", buildTimedSetGoalLabel(timed.copy(targetDistanceMeters = 1234.5)))
        val open = EnduranceSet(UUID.randomUUID(), 0, false, false, targetCalories = 12.25)
        assertEquals("12.25 cal", buildTimedSetGoalLabel(open))
        assertEquals("12 cal", buildTimedSetGoalLabel(open.copy(targetCalories = 12.0)))
        assertNull(buildTimedSetGoalLabel(open.copy(targetCalories = null)))
    }
}
