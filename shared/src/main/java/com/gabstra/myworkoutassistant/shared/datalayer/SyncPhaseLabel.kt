package com.gabstra.myworkoutassistant.shared.datalayer

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import com.gabstra.myworkoutassistant.shared.R
import kotlin.math.roundToInt

enum class SyncVerification(val label: Int) {
    VERIFYING(R.string.sync_status_verifying),
    UNCHANGED(R.string.sync_status_unchanged),
}

/** CONNECTING is also the legacy wire name for starting a profile on an established link. */
fun SyncPhase.statusLabelRes(peerReachable: Boolean): Int =
    when (this) {
        SyncPhase.CONNECTING -> if (peerReachable) R.string.sync_status_preparing else R.string.sync_status_connecting
        SyncPhase.TRANSFERRING -> R.string.sync_status_transferring
        SyncPhase.PROCESSING -> R.string.sync_status_processing
        SyncPhase.COMPLETED -> R.string.sync_status_complete
        SyncPhase.MOVEMENT_ERROR -> R.string.sync_status_movement_error
    }

/** Render actual profile receipts, not separate clock-based estimates on the two devices. */
fun SyncPhase.transferPercent(progress: Float?): Int? {
    if (this != SyncPhase.TRANSFERRING || progress == null || !progress.isFinite()) return null
    if (progress >= 1f) return 100
    return (progress.coerceAtLeast(0f) * 100f).roundToInt().coerceAtMost(99)
}

fun SyncPhase.syncProgressDetail(profile: String?, percent: Int?): String? = when {
    this == SyncPhase.COMPLETED -> null
    percent == null -> profile
    profile.isNullOrBlank() -> "$percent%"
    else -> "$profile · $percent%"
}

val SyncPhase.guidanceRes: Int?
    get() = if (this == SyncPhase.MOVEMENT_ERROR) R.string.sync_status_movement_error_guidance else null

/** Optional paired-test probe. Observe applied Compose values, not incoming packet timestamps. */
object SyncFrameTrace {
    @Volatile var enabled = false

    @Composable
    fun Observe(phase: SyncPhase, fraction: Float?, verification: SyncVerification? = null) {
        if (!enabled && !android.util.Log.isLoggable("SyncFrame", android.util.Log.DEBUG)) return
        SideEffect { android.util.Log.d("SyncFrame", "${verification?.name ?: phase.name} ${fraction ?: "-"}") }
        DisposableEffect(Unit) {
            onDispose { android.util.Log.d("SyncFrame", "DISMISSED") }
        }
    }
}
