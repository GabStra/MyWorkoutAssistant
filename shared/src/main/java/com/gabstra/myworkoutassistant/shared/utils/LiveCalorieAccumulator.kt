package com.gabstra.myworkoutassistant.shared.utils

/**
 * Incremental integrator behind the live calorie estimate shown on workout
 * timer screens.
 *
 * Each heart-rate sample charges the interval since the previous sample at the
 * PREVIOUS sample's rate, so the running total is a true integral of past
 * heart-rate data: it only ever grows during a set, a dropped sensor reading
 * simply pauses accumulation, and no later sample can shrink what was already
 * burned. This replaces the stateless `rate(currentHr) x elapsed` display,
 * which fell back whenever the current heart rate dipped.
 *
 * Intervals are measured on the caller's on-screen elapsed clock, so paused
 * time is charged nothing. A clock that jumps backwards well beyond tick
 * jitter (set restarted, next set started) begins a fresh run at zero.
 *
 * Not thread-safe; callers must serialize feeds.
 */
class LiveCalorieAccumulator {

    private var cumulativeKcal = 0.0
    private var lastHeartRateBpm = 0
    private var lastElapsedMillis = NO_SAMPLE

    /**
     * Folds one sample into the running total.
     *
     * @param heartRateBpm the new heart-rate reading
     * @param elapsedMillis the set's on-screen elapsed clock at this sample
     * @param kcalPerMinuteFor converts a heart-rate sample into kcal/minute
     * @return the un-rounded cumulative total in kcal
     */
    fun onSample(
        heartRateBpm: Int,
        elapsedMillis: Long,
        kcalPerMinuteFor: (Int) -> Double,
    ): Double = onSample(
        heartRateBpm = heartRateBpm,
        elapsedMillis = elapsedMillis,
        maxIntervalMillis = MAX_SAMPLE_INTERVAL_MILLIS,
        rejectGapLongerThanMillis = null,
        kcalPerMinuteFor = kcalPerMinuteFor,
    )

    /**
     * Folds one sample, optionally treating a long gap as a broken stream instead of charging it.
     *
     * Freeform recording has no authoritative "set ended" transition for a silent sensor: the
     * selected source can simply stop notifying while its status still says STREAMING. Passing
     * [rejectGapLongerThanMillis] makes such a gap end the run at this sample, so the unknown time
     * is neither charged at the previous rate nor silently capped into a smaller phantom interval.
     * The total is preserved and the next sample seeds a fresh baseline.
     *
     * @param maxIntervalMillis upper bound for a single charged interval
     * @param rejectGapLongerThanMillis gap length above which the run is broken without charging
     */
    fun onSample(
        heartRateBpm: Int,
        elapsedMillis: Long,
        maxIntervalMillis: Long,
        rejectGapLongerThanMillis: Long?,
        kcalPerMinuteFor: (Int) -> Double,
    ): Double {
        if (lastElapsedMillis != NO_SAMPLE &&
            elapsedMillis < lastElapsedMillis - RESTART_TOLERANCE_MILLIS
        ) {
            reset()
        }
        if (lastElapsedMillis == NO_SAMPLE) {
            // First sample of a run: baseline only, there is no interval to charge.
            lastHeartRateBpm = heartRateBpm
            lastElapsedMillis = elapsedMillis
            return cumulativeKcal
        }
        val rawDeltaMillis = elapsedMillis - lastElapsedMillis
        if (rejectGapLongerThanMillis != null && rawDeltaMillis > rejectGapLongerThanMillis) {
            // The stream was silent for longer than the caller trusts: no data exists for that
            // span, so end the run now and keep only the already-integrated total.
            lastHeartRateBpm = heartRateBpm
            lastElapsedMillis = elapsedMillis
            return cumulativeKcal
        }
        val deltaMillis = rawDeltaMillis.coerceIn(0L, maxIntervalMillis)
        if (deltaMillis > 0) {
            // Keytel goes negative at near-resting HR; a rest segment must not
            // drain the total, so the interval rate is floored at zero.
            val rate = kcalPerMinuteFor(lastHeartRateBpm).coerceAtLeast(0.0)
            cumulativeKcal += rate * deltaMillis / 60000.0
        }
        lastHeartRateBpm = heartRateBpm
        lastElapsedMillis = elapsedMillis
        return cumulativeKcal
    }

    fun reset() {
        cumulativeKcal = 0.0
        lastHeartRateBpm = 0
        lastElapsedMillis = NO_SAMPLE
    }

    /**
     * Ends the current integration run without discarding the total.
     *
     * Used when the live heart-rate source changes or stops streaming: the next
     * sample only seeds a new baseline, so a disconnect gap is never charged at
     * the last known rate.
     */
    fun breakRun() {
        lastHeartRateBpm = 0
        lastElapsedMillis = NO_SAMPLE
    }

    private companion object {
        const val NO_SAMPLE = -1L

        // Bounds the charge of a single sample across screen-off gaps or timer
        // edits so one weird reading cannot add minutes of phantom burn.
        const val MAX_SAMPLE_INTERVAL_MILLIS = 120_000L

        // Small backwards jitter (timer re-anchor after recovery) is ignored;
        // only a real restart moves the clock backwards by more than this.
        const val RESTART_TOLERANCE_MILLIS = 5_000L
    }
}

/** Tracks sensor freshness separately from display ticks. */
class LiveCalorieFreshness(private val maxAgeMillis: Long = 15_000L) {
    private var previousSampleMillis: Long? = null

    /** True only when this feed can continue the previous integration run. */
    fun canContinue(sampleMillis: Long?, nowMillis: Long): Boolean {
        val previous = previousSampleMillis
        val fresh = sampleMillis != null && nowMillis >= sampleMillis &&
            nowMillis - sampleMillis <= maxAgeMillis
        previousSampleMillis = if (fresh) sampleMillis else null
        return fresh && previous != null && sampleMillis!! >= previous &&
            sampleMillis - previous <= maxAgeMillis
    }

    fun reset() { previousSampleMillis = null }
}
