package com.gabstra.myworkoutassistant.shared.sets

/**
 * Lowest reps a user edit of an executed set may produce.
 *
 * This preserves the existing phone/Wear behaviour where reps never drop below one.
 */
const val MIN_ACTUAL_SET_REPS = 1

/**
 * Highest reps a user edit of a workout set may produce.
 *
 * 999 is a practical ceiling: it is far beyond any real set, still fits comfortably on the
 * narrow Wear display, and avoids the integer-overflow/blank-render problems seen with
 * [Int.MAX_VALUE]. Existing stored values above this cap are still rendered unchanged; only new
 * edits are limited.
 */
const val MAX_SET_REPS = 999

/**
 * Applies a +/- reps edit while keeping the result inside the shared phone/Wear range.
 *
 * The addition is performed in [Long] so a positive delta near [MAX_SET_REPS] saturates instead
 * of wrapping. A legacy stored value above [MAX_SET_REPS] is normalized on the first user edit.
 */
fun setRepsAfterDelta(currentReps: Int, delta: Int): Int =
    (currentReps.toLong() + delta)
        .coerceIn(MIN_ACTUAL_SET_REPS.toLong(), MAX_SET_REPS.toLong())
        .toInt()

/** True when a reps increase should be offered by an editor. */
fun canIncreaseSetReps(reps: Int): Boolean = reps < MAX_SET_REPS

/**
 * Normalizes a reps value that is being written by an explicit user edit (for example restoring
 * the previous set's reps). Read-only rendering of stored values must not call this.
 */
fun coerceActualSetReps(reps: Int): Int =
    reps.coerceIn(MIN_ACTUAL_SET_REPS, MAX_SET_REPS)
