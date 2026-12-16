package com.gabstra.myworkoutassistant.sync

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutHistoryAcknowledgementPolicyTest {
    @Test
    fun `acknowledgement keeps newly queued correction when sent snapshot was empty`() {
        assertTrue(
            shouldDequeueAcknowledgedHistory(
                sentCorrectionBaseDigests = null,
                currentCorrectionBaseDigests = null
            )
        )
        assertFalse(
            shouldDequeueAcknowledgedHistory(
                sentCorrectionBaseDigests = null,
                currentCorrectionBaseDigests = listOf("new-correction")
            )
        )
    }

    @Test
    fun `acknowledgement clears only matching correction snapshot`() {
        val snapshot = listOf("base-a", "base-b")

        assertTrue(shouldDequeueAcknowledgedHistory(snapshot, snapshot))
        assertFalse(shouldDequeueAcknowledgedHistory(snapshot, listOf("base-a", "corrected-b")))
    }
}
