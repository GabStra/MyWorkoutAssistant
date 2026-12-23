package com.gabstra.myworkoutassistant.sync

import android.content.Context
import androidx.core.content.edit
import java.util.UUID
import java.util.concurrent.TimeUnit

internal data class SensorSessionRejection(
    val attempts: Int,
    val lastAttemptEpochMs: Long,
    val message: String,
)

/**
 * A phone that answers with an error other than a chunk-recovery request has understood the
 * transfer and refused it (for example an unknown profile). Retrying immediately cannot change
 * that, so rejected sessions wait out a growing cooldown instead of being resent on every sweep.
 * They are never dropped: the recording stays on the watch and is retried after the cooldown.
 */
internal object SensorSessionRejectionPolicy {
    private val FIRST_COOLDOWN_MS = TimeUnit.HOURS.toMillis(6)
    private val MAX_COOLDOWN_MS = TimeUnit.DAYS.toMillis(7)

    /** Chunk-recovery requests are transient; anything else the phone reports is a rejection. */
    fun isRejection(errorMessage: String): Boolean =
        errorMessage.isNotBlank() &&
            !errorMessage.startsWith("MISSING_CHUNKS:") &&
            !errorMessage.startsWith("MISSING_START:")

    fun cooldownMs(attempts: Int): Long {
        if (attempts <= 0) return 0L
        val doublings = (attempts - 1).coerceAtMost(10)
        return (FIRST_COOLDOWN_MS shl doublings).coerceAtMost(MAX_COOLDOWN_MS)
    }

    fun isCoolingDown(rejection: SensorSessionRejection?, nowEpochMs: Long): Boolean =
        rejection != null &&
            nowEpochMs - rejection.lastAttemptEpochMs < cooldownMs(rejection.attempts)
}

internal object SensorSessionRejectionStore {
    private const val PREFS_NAME = "sensor_session_rejections"

    fun get(context: Context, sessionId: UUID): SensorSessionRejection? {
        val raw = prefs(context).getString(sessionId.toString(), null) ?: return null
        val parts = raw.split('|', limit = 3)
        if (parts.size < 3) return null
        return SensorSessionRejection(
            attempts = parts[0].toIntOrNull() ?: return null,
            lastAttemptEpochMs = parts[1].toLongOrNull() ?: return null,
            message = parts[2],
        )
    }

    fun record(context: Context, sessionId: UUID, message: String, nowEpochMs: Long): SensorSessionRejection {
        val updated = SensorSessionRejection(
            attempts = (get(context, sessionId)?.attempts ?: 0) + 1,
            lastAttemptEpochMs = nowEpochMs,
            message = message.take(300).replace('\n', ' '),
        )
        prefs(context).edit {
            putString(sessionId.toString(), "${updated.attempts}|${updated.lastAttemptEpochMs}|${updated.message}")
        }
        return updated
    }

    fun clear(context: Context, sessionId: UUID) {
        prefs(context).edit { remove(sessionId.toString()) }
    }

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
}
