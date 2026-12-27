package com.gabstra.myworkoutassistant.services

import com.gabstra.myworkoutassistant.shared.running.GpsFix
import com.gabstra.myworkoutassistant.shared.running.GpsFixResult
import com.gabstra.myworkoutassistant.shared.running.FreeformGpsDistanceAccumulator
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureMovementSource
import kotlin.math.max
import kotlin.math.min

/** Capability outcome for the hardware step signal used as movement evidence. */
internal enum class FreeformStepSourceStatus(val movementSourceId: String?) {
    /** Step tracking was never started (for example GPS is disabled for this recording). */
    NOT_STARTED(null),

    /** The hardware step detector is registered and delivering step events. */
    STEP_DETECTOR(MotionCaptureMovementSource.STEP_DETECTOR),

    /** The hardware step counter is the only available step signal. */
    STEP_COUNTER(MotionCaptureMovementSource.STEP_COUNTER),

    /** ACTIVITY_RECOGNITION was not granted, so no step signal can be read. */
    PERMISSION_DENIED(MotionCaptureMovementSource.UNAVAILABLE),

    /** The watch exposes neither a step detector nor a step counter. */
    SENSOR_UNAVAILABLE(MotionCaptureMovementSource.UNAVAILABLE);

    val isAvailable: Boolean
        get() = this == STEP_DETECTOR || this == STEP_COUNTER
}

/**
 * Accumulates movement time and supported distance for freeform pace from two independent
 * signals:
 *
 * 1. accepted GPS segments from [FreeformGpsDistanceAccumulator] (distance and segment bounds);
 * 2. low-power hardware step events (walking or running - the tracker deliberately does not
 *    distinguish them and never uses GPS speed as a gait classifier).
 *
 * A GPS segment contributes movement time *and* distance only for the portion covered by
 * step-activity evidence. GPS displacement alone is therefore never presented as proof of
 * movement, and a stationary period adds neither movement time nor distance even when the
 * receiver produces a small drift segment. [movingDurationMillisOrNull] and
 * [supportedDistanceMetersOrNull] are always sampled over the same covered intervals, so the
 * moving pace built from them cannot mix a full-gap distance with a shortened time span.
 *
 * Step events may arrive after the GPS fix that closes their segment; the overlap is recomputed
 * from timestamps, so delayed/batched steps still classify the correct interval. Step evidence is
 * retained until no segment (open or future) can still reference it: intervals are only released
 * once they end before the segment-retention horizon *and* before the currently held GPS anchor,
 * which is where every future segment starts. A long GPS outage therefore no longer prunes the
 * evidence its closing segment will need.
 *
 * The step-evidence lease ([Config.stepEvidenceBeforeMillis]/[stepEvidenceAfterMillis]) is not a
 * walking/running threshold. It only bridges the expected gap between consecutive steps and
 * bounds the extra time counted after the last step of a stop.
 *
 * Batched step-counter callbacks must not be treated as a single step: [onSteps] bounds the
 * evidence to what the counted steps can justify ([Config.maxMillisPerCounterStep]), never
 * asserting movement across an unobserved span that the step count cannot support.
 *
 * If the step capability or permission is unavailable, both values are null rather than zero:
 * the tracker cannot distinguish "stationary" from "no evidence", and callers must show an
 * unavailable pace instead of inventing one.
 *
 * Thread-safe: the recording service calls it from the location and sensor callbacks.
 */
internal class FreeformMovementPaceTracker(
    private val config: Config = Config(),
) {
    data class Config(
        /** Movement evidence extends this far before each step timestamp. */
        val stepEvidenceBeforeMillis: Long = 1_500L,
        /** Movement evidence extends this far after each step timestamp. */
        val stepEvidenceAfterMillis: Long = 1_500L,
        /** Segments older than this (relative to the newest step) are settled and released. */
        val segmentRetentionMillis: Long = 60_000L,
        /**
         * Upper bound on the movement time a single counted step can justify. It is the slowest
         * plausible gait (one step per second), so a batched counter delta of `n` steps can
         * support at most `n` seconds of movement and never an unbounded unobserved gap.
         */
        val maxMillisPerCounterStep: Long = 1_000L,
    ) {
        init {
            require(stepEvidenceBeforeMillis >= 0L) { "stepEvidenceBeforeMillis must be non-negative" }
            require(stepEvidenceAfterMillis >= 0L) { "stepEvidenceAfterMillis must be non-negative" }
            require(segmentRetentionMillis > 0L) { "segmentRetentionMillis must be positive" }
            require(maxMillisPerCounterStep > 0L) { "maxMillisPerCounterStep must be positive" }
        }
    }

    private data class Segment(
        val startMillis: Long,
        val endMillis: Long,
        val meters: Double,
    )

    private data class ActiveInterval(var startMillis: Long, var endMillis: Long)

    private val segments = ArrayDeque<Segment>()
    private val activeIntervals = ArrayDeque<ActiveInterval>()

    private var stepSourceStatus = FreeformStepSourceStatus.NOT_STARTED
    private var latestStepTimestampMillis = Long.MIN_VALUE
    /** End of the last accepted GPS fix; every future segment starts at or after it. */
    private var heldAnchorTimestampMillis = Long.MIN_VALUE
    private var settledMovingMillis = 0L
    private var settledSupportedMeters = 0.0
    private var cachedMovingMillis = 0L
    private var cachedSupportedMeters = 0.0

    /** Current step capability status; [FreeformStepSourceStatus.NOT_STARTED] until resolved. */
    val stepSource: FreeformStepSourceStatus
        @Synchronized get() = stepSourceStatus

    /**
     * Confirmed movement time, or null when the step capability/permission is unavailable.
     * Zero is a valid, measured value (for example a fully stationary recording).
     */
    val movingDurationMillisOrNull: Long?
        @Synchronized get() = if (stepSourceStatus.isAvailable) cachedMovingMillis else null

    /**
     * GPS distance covered inside the same confirmed movement intervals as
     * [movingDurationMillisOrNull], or null when the step capability/permission is unavailable.
     * Segments (or parts of segments) without step evidence are excluded so the moving-pace
     * numerator and denominator describe the same span.
     */
    val supportedDistanceMetersOrNull: Double?
        @Synchronized get() = if (stepSourceStatus.isAvailable) cachedSupportedMeters else null

    /** Provenance for [MotionCaptureRunSummary.movementSource]. */
    val movementSourceId: String
        @Synchronized get() = stepSourceStatus.movementSourceId ?: MotionCaptureMovementSource.UNAVAILABLE

    @Synchronized
    fun setStepSource(status: FreeformStepSourceStatus) {
        stepSourceStatus = status
    }

    /** Records one hardware step event timestamped on the same monotonic clock as GPS fixes. */
    @Synchronized
    fun onStep(timestampMillis: Long) {
        require(timestampMillis >= 0L) { "step timestamp must be non-negative" }
        if (!stepSourceStatus.isAvailable) return
        latestStepTimestampMillis = max(latestStepTimestampMillis, timestampMillis)
        addActiveInterval(
            ActiveInterval(
                startMillis = (timestampMillis - config.stepEvidenceBeforeMillis).coerceAtLeast(0L),
                endMillis = timestampMillis + config.stepEvidenceAfterMillis,
            )
        )
        pruneSettled(timestampMillis)
        recompute()
    }

    /**
     * Records a batch of [count] counted steps reported at [endMillis], where [startMillis] is
     * the previous counter callback (the only span those steps can have happened in).
     *
     * A counter is delivered periodically, so one callback can cover many steps over several
     * seconds. The evidence is therefore extended over at most `count * maxMillisPerCounterStep`
     * backwards from [endMillis] (clamped to the callback span), plus the normal detection lease.
     * It never claims the whole unobserved span for a handful of steps.
     */
    @Synchronized
    fun onSteps(startMillis: Long, endMillis: Long, count: Int) {
        require(startMillis >= 0L) { "step start timestamp must be non-negative" }
        require(endMillis >= startMillis) { "step end timestamp must not precede its start" }
        if (!stepSourceStatus.isAvailable || count <= 0) return
        val provenStart = max(
            startMillis,
            endMillis - count.toLong() * config.maxMillisPerCounterStep,
        ).coerceAtLeast(0L)
        latestStepTimestampMillis = max(latestStepTimestampMillis, endMillis)
        addActiveInterval(
            ActiveInterval(
                startMillis = (provenStart - config.stepEvidenceBeforeMillis).coerceAtLeast(0L),
                endMillis = endMillis + config.stepEvidenceAfterMillis,
            )
        )
        pruneSettled(endMillis)
        recompute()
    }

    /**
     * Records an accepted GPS fix. Every accepted fix advances the held anchor; only
     * [GpsFixResult.Accepted.isMovementSegment] also contributes a distance/time segment.
     * Seeds and GPS-loss re-anchors are ignored as movement so their gaps never become
     * movement time or supported distance.
     */
    @Synchronized
    fun onAcceptedFix(fix: GpsFix, result: GpsFixResult) {
        if (result !is GpsFixResult.Accepted) return
        heldAnchorTimestampMillis = max(heldAnchorTimestampMillis, fix.timestampMillis)
        if (result.isMovementSegment) {
            val end = fix.timestampMillis
            val start = (end - result.deltaMillis).coerceAtLeast(0L)
            if (end > start) {
                segments.addLast(
                    Segment(startMillis = start, endMillis = end, meters = result.deltaMeters)
                )
            }
        }
        // Settle against the newest evidence *or* this fix, so segments still finalize when the
        // user stops stepping and GPS keeps producing fixes (no new step would ever advance the
        // retention horizon otherwise).
        val newestEvidence = latestStepTimestampMillis.takeUnless { it == Long.MIN_VALUE }
            ?: fix.timestampMillis
        pruneSettled(max(newestEvidence, fix.timestampMillis))
        recompute()
    }

    /** Finalises the current movement total; safe to call more than once. */
    @Synchronized
    fun finish() {
        recompute()
    }

    private fun addActiveInterval(newInterval: ActiveInterval) {
        if (activeIntervals.isEmpty()) {
            activeIntervals.addLast(newInterval)
            return
        }
        val merged = ArrayDeque<ActiveInterval>()
        var added = false
        for (interval in activeIntervals) {
            when {
                interval.endMillis < newInterval.startMillis -> merged.addLast(interval)
                interval.startMillis > newInterval.endMillis -> {
                    if (!added) {
                        merged.addLast(newInterval)
                        added = true
                    }
                    merged.addLast(interval)
                }
                else -> {
                    newInterval.startMillis = min(newInterval.startMillis, interval.startMillis)
                    newInterval.endMillis = max(newInterval.endMillis, interval.endMillis)
                }
            }
        }
        if (!added) merged.addLast(newInterval)
        activeIntervals.clear()
        activeIntervals.addAll(merged)
    }

    private fun pruneSettled(referenceTimestampMillis: Long) {
        val cutoff = referenceTimestampMillis - config.segmentRetentionMillis
        while (segments.isNotEmpty() && segments.first().endMillis <= cutoff) {
            val segment = segments.removeFirst()
            val overlap = overlapMillis(segment)
            settledMovingMillis += overlap
            settledSupportedMeters += supportedMeters(segment, overlap)
        }
        val earliestRemainingSegmentStart = segments.firstOrNull()?.startMillis ?: Long.MAX_VALUE
        // A future segment can only start at the held anchor, so evidence ending before it can
        // never be referenced again. Without this bound a long GPS outage (no segment in
        // flight) would prune exactly the intervals its closing segment needs.
        val nextPossibleSegmentStart = heldAnchorTimestampMillis.takeUnless { it == Long.MIN_VALUE }
            ?: Long.MAX_VALUE
        val intervalCutoff = min(cutoff, min(earliestRemainingSegmentStart, nextPossibleSegmentStart))
        while (activeIntervals.isNotEmpty() && activeIntervals.first().endMillis <= intervalCutoff) {
            activeIntervals.removeFirst()
        }
    }

    private fun recompute() {
        var moving = settledMovingMillis
        var supported = settledSupportedMeters
        for (segment in segments) {
            val overlap = overlapMillis(segment)
            moving += overlap
            supported += supportedMeters(segment, overlap)
        }
        cachedMovingMillis = moving
        cachedSupportedMeters = supported
    }

    /** Distance of [segment] that is covered by step evidence, proportional to its covered time. */
    private fun supportedMeters(segment: Segment, overlapMillis: Long): Double {
        val durationMillis = segment.endMillis - segment.startMillis
        if (durationMillis <= 0L || overlapMillis <= 0L) return 0.0
        return segment.meters * (overlapMillis.toDouble() / durationMillis.toDouble())
    }

    private fun overlapMillis(segment: Segment): Long {
        var total = 0L
        for (interval in activeIntervals) {
            if (interval.endMillis <= segment.startMillis) continue
            if (interval.startMillis >= segment.endMillis) break
            total += (min(segment.endMillis, interval.endMillis) -
                max(segment.startMillis, interval.startMillis)).coerceAtLeast(0L)
        }
        return total
    }
}