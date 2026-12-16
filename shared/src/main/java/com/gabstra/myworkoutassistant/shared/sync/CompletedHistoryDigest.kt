package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import java.security.MessageDigest

/** Content receipt for one completed session, including raw samples and every history child. */
object CompletedHistoryDigest {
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
        fun hash(value: Any): String = MessageDigest.getInstance("SHA-256")
            .digest(CanonicalSyncJson.write(value).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
        return buildMap {
            if (history.heartBeatRecords.isNotEmpty()) put("heartbeats", hash(history.heartBeatRecords))
            if (history.ibiRecords.isNotEmpty()) put("ibi", hash(history.ibiRecords))
            if (history.cyclingPowerSamples.isNotEmpty()) put("cycling", hash(history.cyclingPowerSamples))
            history.heartRateStreamsStartEpochMs?.let { put("stream-start", hash(it)) }
            history.heartRateStreams.forEach { (key, values) -> put("stream:$key", hash(values)) }
            history.heartRateStreamTimes.forEach { (key, values) -> put("stream-time:$key", hash(values)) }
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
        return MessageDigest.getInstance("SHA-256")
            .digest(CanonicalSyncJson.write(snapshot).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }
}
