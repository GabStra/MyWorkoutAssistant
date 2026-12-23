package com.gabstra.myworkoutassistant.shared.utils

import kotlin.math.roundToInt

/**
 * Hydration helpers derived from already-collected workout signals.
 */
object HydrationEstimation {

    private const val REPLACEMENT_FACTOR = 1.25

    /**
     * Sweat replacement target: 125% of measured fluid loss, rounded to the
     * nearest millilitre. Negative losses are clamped to zero.
     */
    fun replacementTargetMl(lossMl: Int): Int =
        (lossMl * REPLACEMENT_FACTOR).roundToInt().coerceAtLeast(0)
}
