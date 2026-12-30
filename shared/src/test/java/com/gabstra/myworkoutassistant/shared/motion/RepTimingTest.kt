package com.gabstra.myworkoutassistant.shared.motion

import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

class RepTimingTest {
    @get:Rule val folder = TemporaryFolder()
    private val workout = UUID.randomUUID()
    private val exercise = UUID.randomUUID()
    private val set = UUID.randomUUID()

    @Test
    fun readsTimedRowsAndSkipsUntimedOrAmbiguousOnes() {
        val header = "workout,exercise,setId,setIndex,estimated,workMs,slowdownPercent"
        val perSide = UUID.randomUUID()
        folder.newFolder("session").resolve(SHADOW_REPS_FILE).writeText(
            listOf(
                header,
                "$workout,$exercise,$set,0,10,31600,22",
                "$workout,$exercise,$set,1,10,,",
                "$workout,$exercise,$perSide,0,10,30000,0",
                "$workout,$exercise,$perSide,0,10,30000,0",
            ).joinToString("\n")
        )
        folder.newFolder("old-report").resolve(SHADOW_REPS_FILE).writeText("estimated,confirmed\n8,9\n")

        assertEquals(
            mapOf(RepTimingKey(workout, exercise, set, 0) to RepTiming(10, 32, 22)),
            readRepTimings(folder.root),
        )
    }
}
