package com.gabstra.myworkoutassistant.samsung

import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.awaitCancellation
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SamsungHeartRateAvailabilityTest {

    @Test
    fun `rejected listener is unavailable while data or a silent open stream is accepted`() = runBlocking {
        assertFalse(emptyFlow<SamsungSample>().isAccepted())
        assertTrue(flowOf<SamsungSample>(SamsungSample.HeartRate(70, emptyList(), 1, 0L)).isAccepted())
        assertTrue(flow<SamsungSample> { awaitCancellation() }.isAccepted(timeoutMs = 20L))
    }
}
