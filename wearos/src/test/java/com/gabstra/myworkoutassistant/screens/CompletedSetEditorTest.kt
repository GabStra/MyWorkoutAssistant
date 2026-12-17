package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class CompletedSetEditorTest {
    @Test
    fun onlyFinishedCountdownsAndEnduranceSetsAllowTimeCorrections() {
        val timer = TimedDurationSetData(60_000, 15_000, false, true, hasBeenExecuted = true, actualWeight = 5.0)
        val row = SetHistory(
            id = UUID.randomUUID(), setId = UUID.randomUUID(), order = 0u,
            startTime = null, endTime = null, setData = timer, skipped = false
        )
        assertTrue(canEditCompletedSet(row))
        assertEquals(timer.copy(endTimer = 20_000), correctedTimedData(timer, 40))
        assertEquals(timer.copy(startTimer = 65_000, endTimer = 0), correctedTimedData(timer, 65))

        assertFalse(canEditCompletedSet(row.copy(skipped = true)))
        assertFalse(canEditCompletedSet(row.copy(setData = timer.copy(hasBeenExecuted = false))))
        val endurance = EnduranceSetData(60_000, 45_000, false, false, hasBeenExecuted = true, actualWeight = 5.0)
        assertTrue(canEditCompletedSet(row.copy(setData = endurance)))
        assertEquals(endurance.copy(endTimer = 75_000), correctedTimedData(endurance, 75))
        assertFalse(canEditCompletedSet(row.copy(setData = endurance.copy(hasBeenExecuted = false))))
        assertFalse(canEditCompletedSet(row.copy(setData = RestSetData(60, 0))))
        assertFalse(canEditCompletedSet(row.copy(setData = RunningSetData(true))))
    }
}
