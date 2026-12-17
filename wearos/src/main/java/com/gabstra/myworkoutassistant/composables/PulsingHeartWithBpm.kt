package com.gabstra.myworkoutassistant.composables

import android.os.SystemClock
import androidx.compose.animation.core.FastOutLinearInEasing
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.MotionDurationScale
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive

private const val PulseFps = 15L

private fun pulseScale(phase: Float): Float {
    val peak = 0.33f
    return if (phase < peak) {
        0.8f + 0.4f * FastOutLinearInEasing.transform(phase / peak)
    } else {
        1.2f - 0.4f * FastOutLinearInEasing.transform((phase - peak) / (1f - peak))
    }
}

@Composable
private fun rememberPulseScale(bpm: Int): State<Float> {
    val liveBpm = rememberUpdatedState(bpm)
    val scale = remember { mutableFloatStateOf(0.8f) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(lifecycle) {
        val durationScale = coroutineContext[MotionDurationScale]
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            val start = SystemClock.uptimeMillis()
            var previous = start
            var phase = 0.0
            while (isActive) {
                val durationMultiplier = durationScale?.scaleFactor ?: 1f
                if (durationMultiplier <= 0f) {
                    scale.floatValue = 1f
                    snapshotFlow { durationScale?.scaleFactor ?: 1f }.first { it > 0f }
                    previous = SystemClock.uptimeMillis()
                    continue
                }

                // Preserve beat phase across BPM changes and skip missed frames after stalls.
                val now = SystemClock.uptimeMillis()
                phase = (phase + (now - previous) * liveBpm.value / (60_000.0 * durationMultiplier)) % 1.0
                previous = now
                scale.floatValue = pulseScale(phase.toFloat())

                // Absolute deadlines alternate 66/67 ms without driving the screen's frame clock.
                val nextFrame = (now - start) * PulseFps / 1000L + 1
                val deadline = start + (nextFrame * 1000L + PulseFps - 1) / PulseFps
                delay((deadline - SystemClock.uptimeMillis()).coerceAtLeast(1L))
            }
        }
    }
    return scale
}

@Composable
fun PulsingHeartWithBpm(
    modifier: Modifier = Modifier,
    bpm: Int,
    tint: Color,
    size: Dp = 15.dp
) {
    val scale = if (bpm > 0 && decorativeAnimationsEnabled) rememberPulseScale(bpm) else null
    HeartIcon(
        modifier = modifier
            .size(size)
            .graphicsLayer {
                val factor = scale?.value ?: 1f
                scaleX = factor
                scaleY = factor
            },
        tint = tint
    )
}
