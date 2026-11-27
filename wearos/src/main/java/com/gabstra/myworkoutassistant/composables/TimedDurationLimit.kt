package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.shared.sets.MAX_TIMED_DURATION_MILLIS as SharedMaxTimedDurationMillis
import com.gabstra.myworkoutassistant.shared.sets.MIN_TIMED_DURATION_MILLIS as SharedMinTimedDurationMillis
import com.gabstra.myworkoutassistant.shared.sets.timedDurationMillisAfterDelta as sharedTimedDurationMillisAfterDelta

internal const val MIN_TIMED_DURATION_MILLIS = SharedMinTimedDurationMillis
internal const val MAX_TIMED_DURATION_MILLIS = SharedMaxTimedDurationMillis

/**
 * Wear-facing name for the shared timed-duration edit arithmetic. Keeping this wrapper lets the
 * Wear call sites and tests stay in the `composables` package while the range limits live in one
 * shared implementation used by both phone and Wear editors.
 */
internal fun timedDurationMillisAfterDelta(currentMillis: Int, deltaMillis: Int): Int =
    sharedTimedDurationMillisAfterDelta(currentMillis, deltaMillis)
