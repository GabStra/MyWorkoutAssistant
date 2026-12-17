package com.gabstra.myworkoutassistant.reps

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType.*
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ShadowTempoTest {
    @Test
    fun intactExcursionsSurviveTempoChangesSlowNegativesAndHolds() {
        val patterns = listOf(
            List(8) { 8 to 8 }, List(8) { 30 to 30 }, List(8) { 90 to 90 },
            List(8) { 12 to 80 }, List(8) { if (it < 4) 10 to 10 else 40 to 80 }
        )
        for (pattern in patterns) {
            val window = ShadowWindow()
            val start = 100000L
            var time = start
            fun sample(angle: Double, velocity: Double, acceleration: Double = 0.0) {
                fun emit(type: MotionSensorType, x: Double, z: Double) {
                    window.add(MotionSensorSample(type, time, time * 1000000, 3, x.toFloat(), 0f, z.toFloat()))
                }
                emit(GYROSCOPE, velocity, 0.0)
                emit(LINEAR_ACCELERATION, acceleration, 0.0)
                emit(ACCELEROMETER, 9.81 * sin(angle) + acceleration, 9.81 * cos(angle))
                emit(GRAVITY, 9.81 * sin(angle), 9.81 * cos(angle))
                time += 50
            }
            for ((rep, durations) in pattern.withIndex()) {
                for ((side, ticks) in listOf(durations.first, durations.second).withIndex()) {
                    for (i in 0 until ticks) {
                        val phase = PI * (side + i.toDouble() / ticks)
                        val omega = PI / (ticks * 0.05)
                        sample(-cos(phase), sin(phase) * omega, 0.25 * cos(phase) * omega * omega)
                    }
                    if (side == 0 && rep == 3 && ticks > 8) repeat(180) { sample(1.0, 0.0) }
                }
            }
            sample(-1.0, 0.0)
            val result = ShadowRepEstimator.predict(window.snapshot(start, time), start, time, null, false, emptyMap())
            assertEquals(pattern.toString(), 8, result.estimate)
            val withoutGyro = window.snapshot(start, time).filterNot { it.sensorType == GYROSCOPE }
            assertEquals(result, ShadowRepEstimator.predict(withoutGyro, start, time, null, false, emptyMap()))
        }
    }

    @Test
    fun stationarySensorNoiseCannotBecomeRepsAfterNormalization() {
        val noise = java.util.Random(23)
        val samples = buildList {
            repeat(1200) { i ->
                val time = 100000L + i * 50L
                fun noiseAxis() = (noise.nextGaussian() * 0.015).toFloat()
                add(MotionSensorSample(LINEAR_ACCELERATION, time, time * 1000000, 3, noiseAxis(), noiseAxis(), noiseAxis()))
                add(MotionSensorSample(GYROSCOPE, time, time * 1000000, 3, noiseAxis(), noiseAxis(), noiseAxis()))
            }
        }
        assertNull(ShadowRepEstimator.predict(samples, 100000L, 160000L, 10, false, emptyMap()).estimate)
    }
}
