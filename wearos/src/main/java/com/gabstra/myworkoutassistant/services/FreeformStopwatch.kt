package com.gabstra.myworkoutassistant.services

/**
 * The freeform page's stopwatch. Times are differences between two
 * [android.os.SystemClock.elapsedRealtime] readings, so screen-off, ambient and wall-clock
 * changes cannot skew them. Records are kept oldest first and are only ever appended.
 */
data class FreeformStopwatch(
    val startedAtElapsedMs: Long? = null,
    val recordsMillis: List<Long> = emptyList(),
) {
    val isRunning: Boolean get() = startedAtElapsedMs != null

    fun start(nowElapsedMs: Long): FreeformStopwatch =
        if (isRunning) this else copy(startedAtElapsedMs = nowElapsedMs)

    fun stop(nowElapsedMs: Long): FreeformStopwatch {
        val startedAt = startedAtElapsedMs ?: return this
        return FreeformStopwatch(
            recordsMillis = recordsMillis + (nowElapsedMs - startedAt).coerceAtLeast(0L),
        )
    }

    /** The running time, or the last record while stopped. */
    fun displayMillis(nowElapsedMs: Long): Long = startedAtElapsedMs
        ?.let { (nowElapsedMs - it).coerceAtLeast(0L) }
        ?: recordsMillis.lastOrNull()
        ?: 0L
}
