package com.gabstra.myworkoutassistant.repository

import android.hardware.Sensor
import android.hardware.SensorEventListener2
import android.hardware.SensorManager
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import io.mockk.every
import io.mockk.mockk
import io.mockk.slot
import io.mockk.verify
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.shadows.SensorEventBuilder

@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class)
class WatchHeartRateTest {
    private val manager = mockk<SensorManager>(relaxed = true)
    private val sensor = mockk<Sensor> {
        every { type } returns Sensor.TYPE_HEART_RATE
        every { reportingMode } returns Sensor.REPORTING_MODE_ON_CHANGE
        every { minDelay } returns 0
        every { fifoMaxEventCount } returns 0
    }

    @Test
    fun motionSharesCurrentReadingAndEveryChangeUntilLastConsumerCloses() {
        val listener = slot<SensorEventListener2>()
        every { manager.registerListener(capture(listener), sensor, 0) } returns true
        val live = mutableListOf<Float>()
        val subscription = checkNotNull(WatchHeartRate.listen(manager, sensor) { live += it.bpm })
        val saved = mutableListOf<MotionSensorSample>()
        val stream = MotionRegistration(manager) { saved += it }
        val event = SensorEventBuilder.newBuilder(sensor, floatArrayOf(91.25f)).build()
        fun emit(ns: Long, accuracy: Int) {
            event.timestamp = ns
            event.accuracy = accuracy
            listener.captured.onSensorChanged(event)
        }
        emit(11, 1)
        event.values[0] = 91.375f
        stream.register(MotionSensorType.HEART_RATE, sensor, 20_000)
        emit(22, 2)
        subscription.close()
        verify(exactly = 0) { manager.unregisterListener(listener.captured, sensor) }
        emit(33, 3)
        stream.close()
        assertEquals(listOf(91.25f, 91.375f), live)
        assertEquals(listOf(91.25f, 91.375f, 91.375f), saved.map { it.x })
        assertEquals(listOf(11L, 22L, 33L), saved.map { it.elapsedRealtimeNanos })
        assertEquals(listOf(1, 2, 3), saved.map { it.accuracy })
        verify(exactly = 0) { manager.registerListener(any(), sensor, any(), any<Int>()) }
        verify(exactly = 1) { manager.unregisterListener(listener.captured, sensor) }
        val next = mutableListOf<WatchReading>()
        checkNotNull(WatchHeartRate.listen(manager, sensor) { next += it }).close()
        assertTrue(next.isEmpty())
    }

    @Test
    @OptIn(ExperimentalCoroutinesApi::class)
    fun motionFlushWaitsForBothHardwareQueues() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        try {
            val listener = slot<SensorEventListener2>()
            every { manager.registerListener(capture(listener), sensor, 0) } returns true
            every { manager.registerListener(any(), any(), any(), any<Int>()) } returns true
            every { manager.flush(any()) } returns true
            val gyro = mockk<Sensor> {
                every { type } returns Sensor.TYPE_GYROSCOPE
                every { fifoMaxEventCount } returns 64
            }
            val live = checkNotNull(WatchHeartRate.listen(manager, sensor) {})
            val stream = MotionRegistration(manager) {}
            stream.register(MotionSensorType.GYROSCOPE, gyro, 20_000)
            stream.register(MotionSensorType.HEART_RATE, sensor, 20_000)
            val flush = async { stream.flush() }
            testScheduler.runCurrent()
            stream.onFlushCompleted(gyro)
            testScheduler.runCurrent()
            assertFalse(flush.isCompleted)
            listener.captured.onFlushCompleted(sensor)
            testScheduler.runCurrent()
            assertTrue(flush.isCompleted)
            stream.close()
            verify(exactly = 0) { manager.unregisterListener(listener.captured, sensor) }
            live.close()
        } finally {
            Dispatchers.resetMain()
        }
    }

    @Test
    fun continuousHardwareKeepsSeparateRequestedRates() {
        every { sensor.reportingMode } returns Sensor.REPORTING_MODE_CONTINUOUS
        every { manager.registerListener(any(), sensor, 0) } returns true
        every { manager.registerListener(any(), sensor, 20_000, 0) } returns true
        val live = checkNotNull(WatchHeartRate.listen(manager, sensor) {})
        val stream = MotionRegistration(manager) {}
        stream.register(MotionSensorType.HEART_RATE, sensor, 20_000)
        verify(exactly = 1) { manager.registerListener(stream, sensor, 20_000, 0) }
        stream.close()
        live.close()
    }

    @Test
    fun recorderAloneRetainsConfiguredPeriodAndZeroLatency() {
        every { manager.registerListener(any(), sensor, 40_000, 0) } returns true
        val stream = MotionRegistration(manager) {}
        stream.register(MotionSensorType.HEART_RATE, sensor, 40_000)
        verify(exactly = 1) { manager.registerListener(stream, sensor, 40_000, 0) }
        stream.close()
    }
}
