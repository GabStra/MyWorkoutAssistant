package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.data.FreeformHeartRateSource
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class FreeformHeartRateReadinessTest {
    @Test
    fun `heart rate only startup allows a cold sensor to produce its first valid reading`() = runTest {
        val source = FreeformHeartRateSource.SAMSUNG_HEALTH
        val readings = MutableStateFlow<Map<FreeformHeartRateSource, Int>>(emptyMap())
        val ready = async { awaitFreeformHeartRateReadiness(readings, setOf(source), true) }
        runCurrent()

        // The physical watch emitted warmup packets for more than 30s before valid BPM.
        advanceTimeBy(35_000L)
        runCurrent()
        assertFalse("Do not tear down a still-warming sensor after 20s", ready.isCompleted)
        readings.value = mapOf(source to 70)
        assertTrue(ready.await())
    }

    @Test
    fun `readiness stays bounded and does not delay motion fallback`() = runTest {
        val source = FreeformHeartRateSource.WATCH_SENSOR
        val readings = MutableStateFlow<Map<FreeformHeartRateSource, Int>>(emptyMap())
        val heartRateOnly = async {
            awaitFreeformHeartRateReadiness(readings, setOf(source), true) to testScheduler.currentTime
        }
        val withMotion = async {
            awaitFreeformHeartRateReadiness(readings, setOf(source), false) to testScheduler.currentTime
        }

        assertEquals(false to 5_000L, withMotion.await())
        assertEquals(false to 60_000L, heartRateOnly.await())
    }
}
