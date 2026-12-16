package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import java.security.MessageDigest

/** Content receipt for one completed session, including raw samples and every history child. */
object CompletedHistoryDigest {
    private fun digest(value: Any): String =
        sha256Hex(CanonicalSyncJson.write(value).toByteArray(Charsets.UTF_8))

    private fun sha256Hex(bytes: ByteArray): String {
        val hash = MessageDigest.getInstance("SHA-256").digest(bytes)
        val chars = CharArray(hash.size * 2)
        val hex = "0123456789abcdef"
        hash.forEachIndexed { index, byte ->
            val unsigned = byte.toInt() and 0xff
            chars[index * 2] = hex[unsigned ushr 4]
            chars[index * 2 + 1] = hex[unsigned and 0x0f]
        }
        return String(chars)
    }

    fun hasSamples(history: WorkoutHistory): Boolean =
        history.heartBeatRecords.isNotEmpty() || history.ibiRecords.isNotEmpty() ||
            history.heartRateStreams.isNotEmpty() || history.heartRateStreamTimes.isNotEmpty() ||
            history.heartRateStreamsStartEpochMs != null || history.cyclingPowerSamples.isNotEmpty()

    fun withoutSamples(history: WorkoutHistory, sets: List<SetHistory>, rests: List<RestHistory>, progressions: List<ExerciseSessionProgression>): String =
        of(history.copy(heartBeatRecords = emptyList(), ibiRecords = emptyList(), heartRateStreams = emptyMap(),
            heartRateStreamTimes = emptyMap(), heartRateStreamsStartEpochMs = null, cyclingPowerSamples = emptyList()),
            sets, rests, progressions)

    /** Hash each populated sample component so a phone superset can be recognized safely. */
    fun sampleComponents(history: WorkoutHistory): Map<String, String> {
        return buildMap {
            if (history.heartBeatRecords.isNotEmpty()) put("heartbeats", digest(history.heartBeatRecords))
            if (history.ibiRecords.isNotEmpty()) put("ibi", digest(history.ibiRecords))
            if (history.cyclingPowerSamples.isNotEmpty()) put("cycling", digest(history.cyclingPowerSamples))
            history.heartRateStreamsStartEpochMs?.let { put("stream-start", digest(it)) }
            history.heartRateStreams.forEach { (key, values) -> put("stream:$key", digest(values)) }
            history.heartRateStreamTimes.forEach { (key, values) -> put("stream-time:$key", digest(values)) }
        }
    }

    /** A watch row is covered only if every populated component is present on the phone. */
    fun isCovered(history: WorkoutHistory, sets: List<SetHistory>, rests: List<RestHistory>,
        progressions: List<ExerciseSessionProgression>, fullDigest: String?, samplelessDigest: String?,
        phoneSampleComponents: Map<String, String>? = null): Boolean {
        if (fullDigest != null && fullDigest == of(history, sets, rests, progressions)) return true
        if (samplelessDigest == null || samplelessDigest != withoutSamples(history, sets, rests, progressions)) return false
        if (!hasSamples(history)) return true
        val phone = phoneSampleComponents ?: return false
        return sampleComponents(history).all { (component, digest) -> phone[component] == digest }
    }
    private data class Snapshot(
        val history: WorkoutHistory,
        val sets: List<SetHistory>,
        val rests: List<RestHistory>,
        val progressions: List<ExerciseSessionProgression>,
    )

    fun of(history: WorkoutHistory, sets: List<SetHistory>, rests: List<RestHistory>, progressions: List<ExerciseSessionProgression>): String {
        val snapshot = Snapshot(
            // Health Connect export state is phone-local and is not workout content.
            history.copy(hasBeenSentToHealth = false),
            sets.sortedBy { it.id.toString() },
            rests.sortedBy { it.id.toString() },
            progressions.sortedBy { it.id.toString() },
        )
        return digest(snapshot)
    }
}
