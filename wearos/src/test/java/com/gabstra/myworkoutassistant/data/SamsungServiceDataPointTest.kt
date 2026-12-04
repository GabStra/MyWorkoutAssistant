package com.gabstra.myworkoutassistant.data

import com.samsung.android.service.health.tracking.data.ServiceDataPoint
import com.samsung.android.service.health.tracking.data.ServiceValue
import com.samsung.android.service.health.tracking.data.ValueKey
import org.junit.Assert.assertEquals
import org.junit.Test

class SamsungServiceDataPointTest {
    @Test
    fun `heart rate decoding preserves service timestamp and sample values`() {
        val serviceTimestamp = 1_798_874_154_000L
        val payload = ServiceDataPoint(
            serviceTimestamp,
            listOf(54, 0, 1, 1, 1111, 1).map { ServiceValue(it, 0f, 0L) },
        )

        val decoded = payload.convertHrToDataPoint()

        assertEquals(serviceTimestamp, decoded.timestamp)
        assertEquals(54, decoded.getValue<Int>(ValueKey.HeartRateSet.HEART_RATE))
        assertEquals(listOf(1111), decoded.getValue<List<Int>>(ValueKey.HeartRateSet.IBI_LIST))
    }

    @Test
    fun `other tracker decoding preserves an explicitly unknown timestamp`() {
        val payload = ServiceDataPoint(0L, List(3) { ServiceValue(it, 0f, 0L) })

        assertEquals(0L, payload.convertAccToDataPoint().timestamp)
    }
}
