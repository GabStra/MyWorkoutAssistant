package com.gabstra.myworkoutassistant.running

import android.content.Context
import android.content.Intent
import android.os.SystemClock
import androidx.core.content.ContextCompat
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceAccumulator
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceCheckpoint
import com.gabstra.myworkoutassistant.shared.running.GpsFix
import com.gabstra.myworkoutassistant.shared.running.GpsFixRejectionReason
import com.gabstra.myworkoutassistant.shared.running.GpsFixResult
import com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

data class PhoneRunState(
    val setId: UUID? = null,
    val running: Boolean = false,
    val startedAtRealtime: Long = 0L,
    val pausedAtRealtime: Long? = null,
    val pausedTotalMillis: Long = 0L,
    val route: List<RunningRoutePoint> = emptyList(),
    val distanceMeters: Double = 0.0,
    val heartRates: List<Int> = emptyList(),
    val lastFixRealtime: Long = 0L,
) {
    val paused: Boolean get() = pausedAtRealtime != null

    fun elapsedMillis(now: Long = SystemClock.elapsedRealtime()): Long =
        if (startedAtRealtime == 0L) 0L
        else ((pausedAtRealtime ?: now) - startedAtRealtime - pausedTotalMillis).coerceAtLeast(0L)
}

/**
 * The run in progress, kept outside composition so paging, rotation and backgrounding do not
 * lose it. Outdoor runs also start [RunningLocationService] to keep GPS alive.
 */
object PhoneRunTracker {
    private val mutableState = MutableStateFlow(PhoneRunState())
    // Same jitter/accuracy/jump filtering as the watch's GPS recording.
    private var gps = FreeformGpsDistanceAccumulator()
    val state = mutableState.asStateFlow()

    fun start(context: Context, setId: UUID, useGps: Boolean) {
        stop(context)
        gps = FreeformGpsDistanceAccumulator()
        mutableState.value = PhoneRunState(
            setId = setId,
            running = true,
            startedAtRealtime = SystemClock.elapsedRealtime(),
        )
        if (useGps) {
            ContextCompat.startForegroundService(context, Intent(context, RunningLocationService::class.java))
        }
    }

    fun pause() = mutableState.update {
        if (!it.running || it.paused) it else it.copy(pausedAtRealtime = SystemClock.elapsedRealtime())
    }

    fun resume() = mutableState.update {
        val pausedAt = it.pausedAtRealtime ?: return@update it
        // Movement while paused must not count: the next fix only seeds a new anchor.
        gps.restore(FreeformGpsDistanceCheckpoint(it.distanceMeters, null, null))
        it.copy(
            pausedAtRealtime = null,
            pausedTotalMillis = it.pausedTotalMillis + SystemClock.elapsedRealtime() - pausedAt,
        )
    }

    /** Freezes the measurements and releases GPS; the result stays readable until the next run. */
    fun stop(context: Context) {
        pause()
        mutableState.update { it.copy(running = false) }
        context.stopService(Intent(context, RunningLocationService::class.java))
    }

    fun addHeartRate(bpm: Int) = mutableState.update {
        if (!it.running || it.paused || bpm <= 0) it else it.copy(heartRates = it.heartRates + bpm)
    }

    fun addLocation(
        latitude: Double,
        longitude: Double,
        altitudeMeters: Double?,
        accuracyMeters: Double?,
        fixTimeMillis: Long,
    ) {
        val current = mutableState.value
        if (!current.running || current.paused) return
        val result = gps.accept(
            GpsFix(fixTimeMillis, latitude, longitude, accuracyMeters),
            nowMillis = SystemClock.elapsedRealtime(),
        )
        // A fix inside the noise band still proves the signal is alive.
        val jitter = result is GpsFixResult.Rejected && result.reason == GpsFixRejectionReason.JITTER
        if (result !is GpsFixResult.Accepted && !jitter) return
        mutableState.update {
            it.copy(
                route = if (jitter) it.route
                else it.route + RunningRoutePoint(latitude, longitude, it.elapsedMillis(), altitudeMeters),
                distanceMeters = gps.distanceMeters,
                lastFixRealtime = SystemClock.elapsedRealtime(),
            )
        }
    }
}
