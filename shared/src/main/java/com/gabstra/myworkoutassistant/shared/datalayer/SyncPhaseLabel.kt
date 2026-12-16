package com.gabstra.myworkoutassistant.shared.datalayer

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.SideEffect
import com.gabstra.myworkoutassistant.shared.R

val SyncPhase.labelRes: Int
    get() = when (this) {
        SyncPhase.CONNECTING -> R.string.sync_status_connecting
        SyncPhase.TRANSFERRING -> R.string.sync_status_transferring
        SyncPhase.PROCESSING -> R.string.sync_status_processing
        SyncPhase.COMPLETED -> R.string.sync_status_complete
        SyncPhase.MOVEMENT_ERROR -> R.string.sync_status_movement_error
    }

val SyncPhase.guidanceRes: Int?
    get() = if (this == SyncPhase.MOVEMENT_ERROR) R.string.sync_status_movement_error_guidance else null

/** Optional paired-test probe. Observe applied Compose values, not incoming packet timestamps. */
object SyncFrameTrace {
    @Volatile var enabled = false

    @Composable
    fun Observe(phase: SyncPhase, fraction: Float?) {
        if (!enabled) return
        SideEffect { android.util.Log.d("SyncFrame", "$phase ${fraction ?: "-"}") }
        DisposableEffect(Unit) {
            onDispose { android.util.Log.d("SyncFrame", "DISMISSED") }
        }
    }
}
