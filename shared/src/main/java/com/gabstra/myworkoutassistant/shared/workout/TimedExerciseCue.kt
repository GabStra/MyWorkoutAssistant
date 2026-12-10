package com.gabstra.myworkoutassistant.shared.workout

/** A user-authored instruction, scheduled by elapsed time within each timed set. */
data class TimedExerciseCue(val elapsedSeconds: Int, val text: String)

data class TimedExerciseCueEvent(val id: Long, val text: String, val emittedAtElapsedMillis: Long)

/** Tracks elapsed-time crossings once per set execution, without replaying old cues on resume. */
class TimedExerciseCueTracker {
    private var execution: Any? = null
    private var lastMillis: Long? = null
    private val delivered = mutableSetOf<Int>()

    fun reset() { execution = null; lastMillis = null; delivered.clear() }

    fun advance(key: Any, elapsedMillis: Long, cues: List<TimedExerciseCue>): List<TimedExerciseCue> {
        val elapsed = elapsedMillis.coerceAtLeast(0)
        if (execution != key) {
            execution = key
            lastMillis = null
            delivered.clear()
        }
        val previous = lastMillis
        if (previous != null && elapsed < previous) {
            delivered.clear()
            lastMillis = null
        }
        val before = lastMillis
        val due = cues.mapIndexedNotNull { index, cue ->
            val at = cue.elapsedSeconds.toLong() * 1000L
            val crossed = if (before == null) at <= elapsed && elapsed - at <= 1_500L
                else at > before && at <= elapsed
            if (cue.elapsedSeconds >= 0 && cue.text.isNotBlank() && crossed && delivered.add(index)) cue else null
        }
        lastMillis = elapsed
        return due
    }
}
