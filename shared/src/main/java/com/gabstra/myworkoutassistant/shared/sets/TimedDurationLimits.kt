package com.gabstra.myworkoutassistant.shared.sets

/**
 * Lowest duration a timed-duration or endurance editor may produce.
 *
 * Shared by the phone and Wear duration editors so they cannot drift apart.
 */
const val MIN_TIMED_DURATION_MILLIS = 5_000

/**
 * Highest duration a user edit in a timed-duration or endurance editor may produce.
 *
 * 23:59:59 is the largest value the shared H/M/S editors can express and is far above any
 * practical workout set, while still leaving headroom below the backing [Int] millisecond field.
 *
 * Existing stored sets above this cap are still rendered unchanged; only new edits are limited.
 */
const val MAX_TIMED_DURATION_MILLIS = 86_399_000

/** Highest duration a user edit may produce, expressed in whole seconds (23:59:59). */
const val MAX_TIMED_DURATION_SECONDS = MAX_TIMED_DURATION_MILLIS / 1_000

/**
 * Applies a +/- edit to a timed-duration value while keeping it inside the range supported by
 * the shared phone/Wear duration editors.
 *
 * The addition is performed in [Long] so a positive delta near [MAX_TIMED_DURATION_MILLIS]
 * saturates at the upper bound instead of wrapping negative. A legacy stored value above
 * [MAX_TIMED_DURATION_MILLIS] is normalized down to the cap on the first user edit rather than
 * being migrated in storage.
 */
fun timedDurationMillisAfterDelta(currentMillis: Int, deltaMillis: Int): Int =
    (currentMillis.toLong() + deltaMillis)
        .coerceIn(MIN_TIMED_DURATION_MILLIS.toLong(), MAX_TIMED_DURATION_MILLIS.toLong())
        .toInt()

/**
 * Caps an H/M/S editor value to the shared upper bound.
 *
 * Used by the phone set forms after an explicit field change. It intentionally does not touch the
 * initial value of an existing set, so legacy data above the cap is preserved until the user edits
 * the duration.
 */
fun coerceTimedDurationSecondsForEdit(totalSeconds: Int): Int =
    totalSeconds.coerceIn(0, MAX_TIMED_DURATION_SECONDS)
