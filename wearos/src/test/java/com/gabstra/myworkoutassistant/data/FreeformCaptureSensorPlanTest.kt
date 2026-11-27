package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FreeformCaptureSensorPlanTest {

    private val allSensors = MotionSensorType.entries.toSet()

    @Test
    fun `empty selection reports a concrete blocker`() {
        val plan = planFreeformCaptureSensors(emptySet(), allSensors)

        assertEquals(FreeformCaptureFailure.NO_SENSORS_SELECTED, plan.failure)
        assertTrue(plan.captureSensors.isEmpty())
        assertFalse(plan.heartRateEnabled)
    }

    @Test
    fun `heart rate alone is a valid recording when the sensor is available`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(MotionSensorType.HEART_RATE),
            availableSensors = allSensors,
        )

        assertNull(plan.failure)
        assertTrue(plan.heartRateEnabled)
        assertTrue(plan.captureSensors.isEmpty())
        assertEquals(setOf(MotionSensorType.HEART_RATE), plan.enabledSensors)
    }

    @Test
    fun `heart rate alone is blocked when the watch has no heart rate source`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(MotionSensorType.HEART_RATE),
            availableSensors = setOf(MotionSensorType.ACCELEROMETER),
        )

        assertEquals(FreeformCaptureFailure.SENSORS_UNAVAILABLE, plan.failure)
        assertFalse(plan.heartRateEnabled)
        assertTrue(plan.captureSensors.isEmpty())
    }

    @Test
    fun `disabled heart rate stays out of motion capture`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(
                MotionSensorType.ACCELEROMETER,
                MotionSensorType.PRESSURE,
            ),
            availableSensors = allSensors,
        )

        assertNull(plan.failure)
        assertFalse(plan.heartRateEnabled)
        assertEquals(
            setOf(MotionSensorType.ACCELEROMETER, MotionSensorType.PRESSURE),
            plan.captureSensors,
        )
    }

    @Test
    fun `selected heart rate is reported but kept out of the capture stream`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(
                MotionSensorType.GYROSCOPE,
                MotionSensorType.HEART_RATE,
            ),
            availableSensors = allSensors,
        )

        assertNull(plan.failure)
        assertTrue(plan.heartRateEnabled)
        assertEquals(
            setOf(MotionSensorType.GYROSCOPE, MotionSensorType.HEART_RATE),
            plan.enabledSensors,
        )
        assertEquals(setOf(MotionSensorType.GYROSCOPE), plan.captureSensors)
    }

    @Test
    fun `a single non-core motion sensor is a valid subset`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(MotionSensorType.ACCELEROMETER),
            availableSensors = allSensors,
        )

        assertNull(plan.failure)
        assertEquals(setOf(MotionSensorType.ACCELEROMETER), plan.captureSensors)
    }

    @Test
    fun `sensors missing from the hardware are dropped`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(
                MotionSensorType.ACCELEROMETER,
                MotionSensorType.PRESSURE,
                MotionSensorType.HEART_RATE,
            ),
            availableSensors = setOf(MotionSensorType.ACCELEROMETER),
        )

        assertNull(plan.failure)
        assertEquals(setOf(MotionSensorType.ACCELEROMETER), plan.captureSensors)
        assertFalse(plan.heartRateEnabled)
    }

    @Test
    fun `only unavailable selections report the availability blocker`() {
        val plan = planFreeformCaptureSensors(
            selectedSensors = setOf(MotionSensorType.PRESSURE, MotionSensorType.HEART_RATE),
            availableSensors = setOf(MotionSensorType.ACCELEROMETER),
        )

        assertEquals(FreeformCaptureFailure.SENSORS_UNAVAILABLE, plan.failure)
        assertFalse(plan.heartRateEnabled)
    }

    @Test
    fun `entry helper follows the same subset rules`() {
        assertTrue(
            hasRecordableFreeformSensors(
                selectedSensors = setOf(MotionSensorType.ACCELEROMETER),
                availableSensors = allSensors,
            )
        )
        assertFalse(
            hasRecordableFreeformSensors(
                selectedSensors = setOf(MotionSensorType.HEART_RATE),
                availableSensors = setOf(MotionSensorType.ACCELEROMETER),
            )
        )
        assertTrue(
            hasRecordableFreeformSensors(
                selectedSensors = setOf(MotionSensorType.HEART_RATE),
                availableSensors = allSensors,
            )
        )
    }
}
