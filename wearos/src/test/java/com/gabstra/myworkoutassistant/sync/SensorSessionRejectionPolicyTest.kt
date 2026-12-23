package com.gabstra.myworkoutassistant.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.TimeUnit

class SensorSessionRejectionPolicyTest {

    @Test
    fun `chunk recovery requests are not rejections`() {
        assertFalse(SensorSessionRejectionPolicy.isRejection("MISSING_CHUNKS: expected=3"))
        assertFalse(SensorSessionRejectionPolicy.isRejection("MISSING_START: start item not received"))
        assertFalse(SensorSessionRejectionPolicy.isRejection(""))
    }

    @Test
    fun `other phone errors are rejections`() {
        assertTrue(
            SensorSessionRejectionPolicy.isRejection(
                "Sensor session names a profile deleted on this phone (tx=abc)"
            )
        )
    }

    @Test
    fun `cooldown doubles from six hours and caps at seven days`() {
        assertEquals(TimeUnit.HOURS.toMillis(6), SensorSessionRejectionPolicy.cooldownMs(1))
        assertEquals(TimeUnit.HOURS.toMillis(12), SensorSessionRejectionPolicy.cooldownMs(2))
        assertEquals(TimeUnit.DAYS.toMillis(7), SensorSessionRejectionPolicy.cooldownMs(30))
        assertEquals(0L, SensorSessionRejectionPolicy.cooldownMs(0))
    }

    @Test
    fun `a rejected session is retried only after its cooldown`() {
        val rejection = SensorSessionRejection(attempts = 1, lastAttemptEpochMs = 1_000L, message = "x")
        val sixHours = TimeUnit.HOURS.toMillis(6)

        assertTrue(SensorSessionRejectionPolicy.isCoolingDown(rejection, 1_000L + sixHours - 1))
        assertFalse(SensorSessionRejectionPolicy.isCoolingDown(rejection, 1_000L + sixHours))
        assertFalse(SensorSessionRejectionPolicy.isCoolingDown(null, 1_000L))
    }
}
