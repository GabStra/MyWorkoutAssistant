package com.gabstra.myworkoutassistant.shared.motion

import java.io.File
import java.util.UUID
import kotlin.math.roundToInt

/** How long one set's repetitions took, measured from the wrist movement the watch counted. */
data class RepTiming(
    /** Reps the watch counted; only trustworthy when it equals the reps recorded for the set. */
    val countedReps: Int,
    val workSeconds: Int,
    /** How much longer the last reps took than the first; negative when they got faster. */
    val slowdownPercent: Int,
)

data class RepTimingKey(val workoutHistoryId: UUID, val exerciseId: UUID, val setId: UUID, val setIndex: Int)

/** Reads the timings in every synced session report under [sessionsRoot]. */
fun readRepTimings(sessionsRoot: File): Map<RepTimingKey, RepTiming> =
    sessionsRoot.listFiles().orEmpty()
        .map { File(it, SHADOW_REPS_FILE) }
        .filter { it.isFile }
        .flatMap { parseRepTimings(it.readLines()) }
        .groupBy({ it.first }, { it.second })
        // Several rows for one set (one per side) cannot be told apart from the set record.
        .mapNotNull { (key, timings) -> timings.singleOrNull()?.let { key to it } }
        .toMap()

private fun parseRepTimings(lines: List<String>): List<Pair<RepTimingKey, RepTiming>> {
    val columns = lines.firstOrNull()?.split(',')?.withIndex()?.associate { it.value to it.index } ?: return emptyList()
    return lines.drop(1).mapNotNull { line ->
        val cells = line.split(',')
        fun cell(name: String) = columns[name]?.let(cells::getOrNull)
        fun id(name: String) = cell(name)?.let { runCatching { UUID.fromString(it) }.getOrNull() }
        val key = RepTimingKey(
            workoutHistoryId = id("workout") ?: return@mapNotNull null,
            exerciseId = id("exercise") ?: return@mapNotNull null,
            setId = id("setId") ?: return@mapNotNull null,
            setIndex = cell("setIndex")?.toIntOrNull() ?: return@mapNotNull null,
        )
        key to RepTiming(
            countedReps = cell("estimated")?.toIntOrNull() ?: return@mapNotNull null,
            workSeconds = cell("workMs")?.toLongOrNull()?.let { (it / 1000.0).roundToInt() } ?: return@mapNotNull null,
            slowdownPercent = cell("slowdownPercent")?.toIntOrNull() ?: return@mapNotNull null,
        )
    }
}
