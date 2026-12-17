package com.gabstra.myworkoutassistant.data

import android.hardware.Sensor
import android.hardware.SensorEventListener2
import android.hardware.SensorManager
import android.os.Looper
import android.os.SystemClock
import com.gabstra.myworkoutassistant.repository.MotionRegistration
import com.gabstra.myworkoutassistant.reps.RepDetector
import com.gabstra.myworkoutassistant.reps.ShadowWindow
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelKind
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.*
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import java.time.Duration
import kotlin.math.PI
import kotlin.math.sin
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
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
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.SensorEventBuilder

@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class)
class MotionBatchingTest {
    @OptIn(ExperimentalCoroutinesApi::class)
    @Test
    fun detectorSwitchesWithoutChangingPeriodAndFlushWaitsForEverySensor() = runTest {
        Dispatchers.setMain(StandardTestDispatcher(testScheduler))
        try {
            val manager = mockk<SensorManager>(relaxed = true)
            fun sensor(id: Int, capacity: Int) = mockk<Sensor> {
                every { type } returns id
                every { fifoMaxEventCount } returns capacity
            }
            val linear = sensor(Sensor.TYPE_LINEAR_ACCELERATION, 64)
            val gyro = sensor(Sensor.TYPE_GYROSCOPE, 64)
            val rotation = sensor(Sensor.TYPE_ROTATION_VECTOR, 0)
            val listeners = mutableListOf<SensorEventListener2>()
            every { manager.registerListener(any(), any(), any(), any<Int>()) } returns true
            every { manager.flush(any()) } answers {
                listeners += firstArg<SensorEventListener2>()
                true
            }
            val stream = MotionRegistration(manager) {}
            stream.register(LINEAR_ACCELERATION, linear, 20_000)
            stream.register(GYROSCOPE, gyro, 20_000)
            stream.register(ROTATION_VECTOR, rotation, 20_000)
            stream.setActiveSet(true)
            val flush = async { stream.flush() }
            testScheduler.runCurrent()
            assertEquals(2, listeners.size)
            listeners.first().onFlushCompleted(gyro)
            listeners.first().onFlushCompleted(rotation)
            testScheduler.runCurrent()
            assertFalse(flush.isCompleted)
            listeners.last().onFlushCompleted(linear)
            testScheduler.runCurrent()
            assertTrue(flush.isCompleted)
            stream.setActiveSet(false)
            verify(exactly = 2) { manager.registerListener(any(), linear, 20_000, 0) }
            verify(exactly = 1) { manager.registerListener(any(), linear, 20_000, 100_000) }
            verify(exactly = 1) { manager.registerListener(any(), gyro, 20_000, 200_000) }
            verify(exactly = 1) { manager.registerListener(any(), rotation, 20_000, 0) }
            stream.close()
        } finally {
            Dispatchers.resetMain()
        }
    }

    @Test
    fun queuedBurstSurvivesWriterStallAndUsesAcquisitionTimeForShadow() = runTest {
        val window = ShadowWindow()
        val written = mutableListOf<Long>()
        val queue = MotionSampleInbox { samples ->
            samples.forEach {
                window.add(it)
                written += it.epochTimeMs
            }
        }
        queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, LINEAR_ACCELERATION)
        val manager = mockk<SensorManager>(relaxed = true)
        every { manager.registerListener(any(), any(), any(), any<Int>()) } returns true
        val gyro = mockk<Sensor> {
            every { type } returns Sensor.TYPE_GYROSCOPE
            every { fifoMaxEventCount } returns 64
        }
        val stream = MotionRegistration(manager) { assertTrue(queue.offer(it)) }
        stream.register(GYROSCOPE, gyro, 20_000)
        val writer = launch { queue.consume() }
        val event = SensorEventBuilder.newBuilder(gyro, floatArrayOf(1f, 2f, 3f)).build()
        val start = android.os.SystemClock.elapsedRealtimeNanos()
        repeat(500) { index ->
            event.timestamp = start + index * 20_000_000L
            stream.onSensorChanged(event)
        }
        stream.close()
        queue.afterSamples(writer) {
            val first = written.first()
            assertEquals((first until first + 10_000 step 20).toList(), written)
            assertEquals(167, window.snapshot(first, first + 9_999).size)
        }
        queue.close()
        writer.join()
    }

    @Test
    fun burstDuringCheckpointCannotMutateClaimedSamplesOrCrossSetBarrier() = runTest {
        val resume = CompletableDeferred<Unit>()
        val batches = mutableListOf<List<MotionSensorSample>>()
        val queue = MotionSampleInbox { samples ->
            batches.add(samples)
            resume.await()
        }
        val writer = launch { queue.consume() }
        queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, LINEAR_ACCELERATION)
        val readings = List(5) { i ->
            MotionSensorSample(LINEAR_ACCELERATION, i * 20L, i * 20_000_000L, 3, 1f, 2f, 3f)
        }
        queue.offer(readings[0])
        testScheduler.runCurrent()
        queue.offer(readings[1])
        queue.offer(readings[2])
        val barrier = launch {
            queue.afterSamples(writer) {
                assertEquals(readings.take(3), batches.flatten())
            }
        }
        testScheduler.runCurrent()
        queue.offer(readings[3])
        queue.setWorkoutPhase(MotionCaptureLabelKind.REST, LINEAR_ACCELERATION)
        queue.offer(readings[4])
        assertEquals(listOf(readings.take(1)), batches)
        queue.close()
        resume.complete(Unit)
        barrier.join()
        writer.join()
        assertEquals(listOf(1, 2, 1, 1), batches.map { it.size })
        assertEquals(readings, batches.flatten())
    }

    @Test
    fun activeBatchesPreserveStrokesAndDrainBeforeSetCompletion() = runTest {
        val detector = RepDetector(subtractGravity = false)
        val written = mutableListOf<MotionSensorSample>()
        var batches = 0
        val queue = MotionSampleInbox { samples ->
            batches++
            written.addAll(samples)
            samples.filter { it.sensorType == LINEAR_ACCELERATION }.forEach {
                detector.addSample(it.elapsedRealtimeNanos, it.x, it.y, it.z)
            }
        }
        val writer = launch { queue.consume() }
        queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, LINEAR_ACCELERATION)
        val expected = mutableListOf<MotionSensorSample>()
        repeat(500) { i ->
            val z = (4 * sin(2 * PI * i / 50)).toFloat()
            val sample = MotionSensorSample(
                LINEAR_ACCELERATION, i * 20L, SystemClock.elapsedRealtimeNanos(), 3, 0f, 0f, z
            )
            val gyro = sample.copy(sensorType = GYROSCOPE)
            expected.add(gyro)
            expected.add(sample)
            assertTrue(queue.offer(gyro))
            assertTrue(queue.offer(sample))
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(20))
        }
        val tail = expected.last().copy(sensorType = GRAVITY)
        expected.add(tail)
        assertTrue(queue.offer(tail))
        queue.afterSamples(writer) {
            assertEquals(expected, written)
            assertEquals(10, detector.reps)
            assertTrue(batches < expected.size)
        }
        queue.close()
        writer.join()
    }

    @Test
    fun detectorFlushesImmediatelyEvenAfterHardwareDelayAndFreeformDoesNotBatch() = runTest {
        val written = mutableListOf<MotionSensorSample>()
        val queue = MotionSampleInbox { written.addAll(it) }
        val writer = launch { queue.consume() }
        queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, LINEAR_ACCELERATION)
        val gyro = MotionSensorSample(GYROSCOPE, 0, SystemClock.elapsedRealtimeNanos(), 3, 1f, 2f, 3f)
        val old = gyro.copy(
            sensorType = LINEAR_ACCELERATION,
            elapsedRealtimeNanos = gyro.elapsedRealtimeNanos - 70_000_000L
        )
        queue.offer(gyro)
        queue.offer(old)
        testScheduler.runCurrent()
        assertEquals(listOf(gyro, old), written)
        queue.setWorkoutPhase(null, LINEAR_ACCELERATION)
        val freeform = old.copy(elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos())
        queue.offer(freeform)
        queue.offer(gyro)
        testScheduler.runCurrent()
        assertEquals(listOf(gyro, old, freeform, gyro), written)
        queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, LINEAR_ACCELERATION)
        queue.offer(gyro)
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(100))
        testScheduler.runCurrent()
        assertEquals(listOf(gyro, old, freeform, gyro, gyro), written)
        queue.offer(gyro)
        queue.close()
        writer.join()
        assertEquals(listOf(gyro, old, freeform, gyro, gyro, gyro), written)
        assertFalse(queue.offer(freeform))
    }

    @Test
    fun restBatchesUntilStillnessReadingAndDrainsTailBeforeExercise() = runTest {
        val batches = mutableListOf<List<MotionSensorSample>>()
        val queue = MotionSampleInbox { batches.add(it) }
        val writer = launch { queue.consume() }
        val gyro = MotionSensorSample(GYROSCOPE, 10, 10_000_000L, 3, 1f, 2f, 3f)
        val gravity = gyro.copy(sensorType = GRAVITY, accuracy = 2)
        for (detector in listOf(LINEAR_ACCELERATION, ACCELEROMETER)) {
            queue.setWorkoutPhase(MotionCaptureLabelKind.REST, detector)
            val stillness = gyro.copy(sensorType = detector, elapsedRealtimeNanos = 11_000_000L)
            queue.offer(gyro)
            queue.offer(gravity)
            testScheduler.runCurrent()
            assertTrue(batches.isEmpty())
            queue.offer(stillness)
            testScheduler.runCurrent() // No clock advance: the detector must not wait for a timeout.
            assertEquals(listOf(listOf(gyro, gravity, stillness)), batches)

            queue.offer(gravity)
            queue.setWorkoutPhase(MotionCaptureLabelKind.EXERCISE, detector)
            testScheduler.runCurrent()
            assertEquals(listOf(gravity), batches.last())
            batches.clear()
        }
        queue.close()
        writer.join()
    }
}
