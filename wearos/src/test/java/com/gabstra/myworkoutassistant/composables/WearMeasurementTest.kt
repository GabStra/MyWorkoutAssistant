package com.gabstra.myworkoutassistant.composables

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.em
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class WearMeasurementTest {
    @Test
    fun loadsKeepTheUnitWithThePerItemWeight() {
        val id = UUID.randomUUID()
        assertEquals("20\u202fkg", wearLoad(20.0, null).text)
        assertEquals("20\u202fkg", wearLoad(20.0, Dumbbell(id, "Single", emptyList())).text)
        assertEquals("10\u202fkg × 2", wearLoad(20.0, Dumbbells(id, "Pair", emptyList())).text)
        assertEquals("BW", wearWeight("BW").text)
    }

    @Test
    fun measurementsKeepPlaceholdersAndInheritColor() {
        assertEquals("—", wearMeasurement("—", "rpm").text)
        assertEquals("—:—", wearMeasurement("—:—", "/km").text)
        val pace = wearMeasurement("05:07", "/mi")
        assertEquals("05:07/mi", pace.text)
        val suffix = pace.spanStyles.single()
        assertEquals(5, suffix.start)
        assertEquals(0.75.em, suffix.item.fontSize)
        assertEquals(Color.Unspecified, suffix.item.color)
    }

    @Test
    fun targetAndCombinedGoalKeepUnitsDistinct() {
        val target = styledWorkoutTarget("TARGET: 160–200 W", "W")
        assertEquals("TARGET: 160–200\u202fW", target.text)
        assertEquals(8, target.spanStyles.single { it.item.color == Color.White }.start)
        assertEquals(2, wearTimedGoal("1.5 km · 12 cal").spanStyles.size)
    }
}
