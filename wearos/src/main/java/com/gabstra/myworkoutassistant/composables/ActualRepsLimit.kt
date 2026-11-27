package com.gabstra.myworkoutassistant.composables

import com.gabstra.myworkoutassistant.shared.sets.MAX_SET_REPS
import com.gabstra.myworkoutassistant.shared.sets.MIN_ACTUAL_SET_REPS
import com.gabstra.myworkoutassistant.shared.sets.canIncreaseSetReps
import com.gabstra.myworkoutassistant.shared.sets.setRepsAfterDelta

internal const val MIN_ACTUAL_REPS = MIN_ACTUAL_SET_REPS
internal const val MAX_ACTUAL_REPS = MAX_SET_REPS

/**
 * Wear-facing name for the shared reps edit arithmetic. Keeping this wrapper lets the Wear call
 * sites and tests stay in the `composables` package while the range limits live in one shared
 * implementation used by both phone and Wear editors.
 */
internal fun actualRepsAfterDelta(actualReps: Int, delta: Int): Int =
    setRepsAfterDelta(actualReps, delta)

internal fun canIncreaseActualReps(actualReps: Int): Boolean =
    canIncreaseSetReps(actualReps)
