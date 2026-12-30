package com.gabstra.myworkoutassistant.shared

import java.time.LocalDate

/**
 * Why one person is following a plan. Kept with their personal settings, keyed by plan id,
 * because plans are shared between profiles while goals and limitations are not.
 */
data class PlanGoal(
    val goal: String? = null,
    val limitations: String? = null,
    val targetDate: LocalDate? = null,
) {
    val isEmpty: Boolean get() = goal.isNullOrBlank() && limitations.isNullOrBlank() && targetDate == null
}
