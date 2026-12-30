package com.gabstra.myworkoutassistant.insights

import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.motion.RepTiming
import com.gabstra.myworkoutassistant.shared.motion.RepTimingKey
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.util.UUID

class RepTimingTextTest {
    private val set = SetHistory(
        id = UUID.randomUUID(), workoutHistoryId = UUID.randomUUID(), exerciseId = UUID.randomUUID(),
        setId = UUID.randomUUID(), order = 0u, skipped = false, startTime = null, endTime = null,
        setData = WeightSetData(10, 50.0, 500.0, SetSubCategory.WorkSet),
    )
    private val key = RepTimingKey(set.workoutHistoryId!!, set.exerciseId!!, set.setId, 0)

    @Test
    fun describesPaceOnlyWhenTheCountMatchesTheRecordedReps() {
        fun text(reps: Int, slowdown: Int) = repTimingText(set, mapOf(key to RepTiming(reps, 31, slowdown)))

        assertEquals("watch motion: about 31s of work, last reps 40% slower than first", text(10, 40))
        assertEquals("watch motion: about 31s of work, steady rep pace", text(10, 14))
        assertNull(text(9, 40))
    }
}
