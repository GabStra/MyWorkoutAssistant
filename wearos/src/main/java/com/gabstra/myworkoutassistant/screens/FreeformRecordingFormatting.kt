package com.gabstra.myworkoutassistant.screens

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Elapsed time for the ongoing recording page. Kept pure so the clock rendering is covered by a
 * focused unit test instead of relying on a device run.
 */
internal fun formatFreeformRecordingElapsed(elapsedMillis: Long): String {
    val totalSeconds = (elapsedMillis.coerceAtLeast(0L) / 1_000L)
    val hours = totalSeconds / 3_600L
    val minutes = (totalSeconds % 3_600L) / 60L
    val seconds = totalSeconds % 60L
    return if (hours > 0) {
        String.format(Locale.ROOT, "%d:%02d:%02d", hours, minutes, seconds)
    } else {
        String.format(Locale.ROOT, "%02d:%02d", minutes, seconds)
    }
}

/** Locale-aware start date/time shown on the recording page and in its notification. */
internal fun formatFreeformRecordingStart(
    startedAtEpochMs: Long,
    zoneId: ZoneId = ZoneId.systemDefault(),
    locale: Locale = Locale.getDefault(),
): String {
    val formatter = DateTimeFormatter.ofPattern("EEE d MMM, HH:mm", locale)
    return formatter.format(Instant.ofEpochMilli(startedAtEpochMs).atZone(zoneId))
}
