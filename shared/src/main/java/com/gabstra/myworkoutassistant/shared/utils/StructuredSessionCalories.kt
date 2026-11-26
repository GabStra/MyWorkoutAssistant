package com.gabstra.myworkoutassistant.shared.utils

/** Integrates gross calories from one selected stream, breaking on unknown intervals. */
class StructuredSessionCalories(private val maxGapMillis: Long = 15_000L) {
    var totalKcal: Double = 0.0
        private set
    var hasEstimate: Boolean = false
        private set
    private var previousTime: Long? = null
    private var previousRate = 0.0
    private var previousSource: String? = null

    @Synchronized fun sample(source: String, timeMillis: Long, rateKcalPerMinute: Double) {
        if (!rateKcalPerMinute.isFinite() || rateKcalPerMinute < 0.0) {
            breakRun()
            return
        }
        val previous = previousTime
        if (previous != null && source == previousSource) {
            val delta = timeMillis - previous
            if (delta in 1..maxGapMillis) {
                totalKcal += previousRate * delta / 60_000.0
                hasEstimate = true
            }
        }
        previousTime = timeMillis
        previousRate = rateKcalPerMinute
        previousSource = source
    }

    @Synchronized fun breakRun() { previousTime = null; previousSource = null }
    @Synchronized fun restore(total: Double, hasValue: Boolean) {
        totalKcal = total.takeIf { it.isFinite() && it >= 0.0 } ?: 0.0
        hasEstimate = hasValue && total.isFinite() && total >= 0.0
        breakRun()
    }
    @Synchronized fun reset() = restore(0.0, false)
}
