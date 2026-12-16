package com.gabstra.myworkoutassistant.shared.cycling

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkFormat
import com.gabstra.myworkoutassistant.shared.motion.MotionSampleSource
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.*
import org.junit.Test

class CyclingPowerMeasurementTest {
    private fun bytes(vararg values: Int) = values.map { it.toByte() }.toByteArray()

    @Test fun `standard flags preserve signed watts and unknown balance reference`() {
        assertEquals(-10, CyclingPowerMeasurement.decode(bytes(0, 0, 246, 255))!!.watts)
        assertEquals(0, CyclingPowerMeasurement.decode(bytes(0, 0, 0, 0))!!.watts)
        val unknown = CyclingPowerMeasurement.decode(bytes(1, 0, 250, 0, 98))!!
        assertEquals(49f, unknown.pedalBalancePercent)
        assertNull(unknown.leftBalancePercent)
        assertEquals(49f, CyclingPowerMeasurement.decode(bytes(3, 0, 250, 0, 98))!!.leftBalancePercent)
    }

    @Test fun `optional torque and wheel fields do not shift crank parsing`() {
        val packet = bytes(0x37, 0, 250, 0, 98, 0x34, 0x12,
            4, 3, 2, 1, 0x78, 0x56, 0xff, 0xff, 0, 0xfc)
        val decoded = CyclingPowerMeasurement.decode(packet)!!
        assertEquals(65535, decoded.crankRevolutions)
        assertEquals(64512, decoded.crankEventTicks)
        for (size in 0 until packet.size) assertNull(CyclingPowerMeasurement.decode(packet.copyOf(size)))
        // An optional field after the crank must be validated too.
        assertNull(CyclingPowerMeasurement.decode(bytes(0, 8, 250, 0)))
    }

    @Test fun `cadence rollover duplicates gaps and reconnect never manufacture a reading`() {
        val tracker = CyclingCadenceTracker()
        fun crank(revs: Int, ticks: Int) = CyclingPowerMeasurement(250, null, false, revs, ticks)
        assertNull(tracker.update(crank(65535, 64512), 1000))
        assertEquals(60f, tracker.update(crank(0, 0), 2000))
        assertNull(tracker.update(crank(0, 0), 3000))
        assertNull(tracker.update(crank(1, 1024), 65000))
        tracker.reset()
        assertNull(tracker.update(crank(2, 2048), 66000))
        assertEquals(60f, tracker.update(crank(3, 3072), 67000))
    }

    @Test fun `interleaved power notifications preserve the last distinct crank event without refreshing it`() {
        val tracker = CyclingCadenceTracker()
        fun crank(revs: Int) = CyclingPowerMeasurement(185, null, false, revs, revs * 1024)
        val wattsOnly = CyclingPowerMeasurement.decode(bytes(0, 0, 185, 0))!!
        assertNull(tracker.update(crank(1), 1000))
        assertNull(tracker.update(wattsOnly, 1500))
        assertEquals(60f, tracker.update(crank(2), 2000))
        assertNull(tracker.update(crank(2), 2500))
        assertEquals(60f, tracker.update(crank(3), 3000))
        assertNull(tracker.update(crank(3), 32_000))
        assertNull(tracker.update(crank(4), 34_000))
    }

    @Test fun `power survives session codec without changing legacy ordinals or HR`() {
        assertEquals(3, MotionSensorType.HEART_RATE.ordinal)
        assertEquals(7, MotionSensorType.PRESSURE.ordinal)
        assertEquals(4, MotionSampleSource.WHOOP_BLE.ordinal)
        val power = MotionSensorSample(MotionSensorType.CYCLING_POWER, 123, 456, 0,
            250f, Float.NaN, 49f, source = MotionSampleSource.BLE_CYCLING_POWER)
        val hr = power.copy(sensorType = MotionSensorType.HEART_RATE, x = 70f,
            source = MotionSampleSource.WHOOP_BLE)
        val decoded = MotionCaptureChunkFormat.decode(MotionCaptureChunkFormat.encode(listOf(hr, power)))
        assertEquals(listOf(hr, power), decoded)
        assertTrue(decoded[1].y.isNaN())
    }
}
