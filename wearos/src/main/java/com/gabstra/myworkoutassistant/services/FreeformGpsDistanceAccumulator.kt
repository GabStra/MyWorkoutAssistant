package com.gabstra.myworkoutassistant.services

import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.PI

/** Explicit degrees-to-radians conversion (avoids relying on stdlib helper availability). */
private fun Double.degreesToRadians(): Double = this * (PI / 180.0)

/**
 * One raw GPS position sample for [FreeformGpsDistanceAccumulator].
 *
 * [timestampMillis] must come from a monotonic clock (for example
 * `SystemClock.elapsedRealtime()` or a fix timestamp already normalised to it) so that
 * wall-clock changes can never reorder the stream.
 * [accuracyMeters] is the horizontal accuracy radius when the provider reports one
 * (`Location.hasAccuracy()`), otherwise `null` for "unknown".
 */
internal data class GpsFix(
    val timestampMillis: Long,
    val latitudeDegrees: Double,
    val longitudeDegrees: Double,
    val accuracyMeters: Double? = null,
)

/** Why [FreeformGpsDistanceAccumulator.accept] did not count a fix. */
internal enum class GpsFixRejectionReason {
    /** Coordinates are non-finite or outside valid lat/lon ranges. */
    INVALID_COORDINATES,

    /** Reported accuracy is present but non-finite or not strictly positive. */
    INVALID_ACCURACY,

    /** Timestamp did not strictly advance past the last processed fix (duplicate or replay). */
    NON_MONOTONIC_TIMESTAMP,

    /** Fix is older than the configured staleness window relative to `nowMillis`. */
    STALE_FIX,

    /** Reported accuracy is worse than the configured maximum. */
    INACCURATE_FIX,

    /**
     * Displacement from the held anchor is inside the uncertainty floor (noise band);
     * the anchor is kept so the movement is counted later once the cumulative
     * displacement leaves the noise band.
     */
    JITTER,

    /** Implied speed exceeds the plausible human ceiling; anchor held for re-verification. */
    IMPROBABLE_JUMP,
}

/** Why an accepted fix advanced (or deliberately did not advance) the distance total. */
internal enum class GpsFixAcceptance {
    /** First usable fix: it only established the anchor, no distance or time is counted. */
    SEEDED,

    /** A plausible segment between the held anchor and this fix was counted. */
    MOVED,

    /** Deliberate re-anchor after a sustained discontinuity; the gap is not counted. */
    REANCHORED,
}

/** Outcome of [FreeformGpsDistanceAccumulator.accept]. */
internal sealed interface GpsFixResult {
    /**
     * The fix was processed and the anchor advanced. [deltaMeters] is the newly
     * accumulated distance (0 for [GpsFixAcceptance.SEEDED] and
     * [GpsFixAcceptance.REANCHORED]); [deltaMillis] is the segment duration for
     * [GpsFixAcceptance.MOVED] and zero otherwise; [totalMeters] is the running total.
     * Distinguishing these cases lets movement-time consumers avoid counting a seed or a
     * GPS-loss re-anchor as active movement.
     */
    data class Accepted(
        val deltaMeters: Double,
        val totalMeters: Double,
        val acceptance: GpsFixAcceptance = GpsFixAcceptance.MOVED,
        val deltaMillis: Long = 0L,
    ) : GpsFixResult {
        /** True only for a real, counted movement segment with positive distance and time. */
        val isMovementSegment: Boolean
            get() = acceptance == GpsFixAcceptance.MOVED && deltaMeters > 0.0 && deltaMillis > 0L
    }

    /** The fix was not counted and the accumulated distance did not change. */
    data class Rejected(val reason: GpsFixRejectionReason) : GpsFixResult
}

/**
 * Serializable accumulator state for checkpoint/restore.
 *
 * [anchorFix] is the last fix the next accepted segment will be measured from, and
 * [lastProcessedTimestampMillis] lets a restored accumulator reject replayed or stale
 * fixes from before the checkpoint instead of double-counting them.
 */
internal data class FreeformGpsDistanceCheckpoint(
    val distanceMeters: Double,
    val anchorFix: GpsFix?,
    val lastProcessedTimestampMillis: Long?,
)

/**
 * Reusable, side-effect-free GPS distance accumulator for freeform running.
 *
 * Consumes timestamped [GpsFix] samples and accumulates plausible horizontal distance
 * in meters. It works with any number of fixes including zero: with no fixes the
 * distance simply stays at its initial value.
 *
 * Filtering pipeline per fix (first failing gate wins):
 * 1. Coordinate validation: finite and within lat [-90, 90], lon [-180, 180].
 * 2. Accuracy validation: when reported, finite and > 0.
 * 3. Time validation: timestamps must strictly advance past the last processed fix
 *    (guards against duplicates, replays and non-monotonic streams).
 * 4. Staleness: fixes older than `fixStaleAfterMillis` relative to `nowMillis`
 *    are dropped.
 * 5. Accuracy gate: fixes worse than `maxAccuracyMeters` are dropped.
 * 6. Jitter floor: displacement from the held anchor below
 *    `max(minDisplacementMeters, accuracy * accuracyJitterFactor)` is treated as
 *    uncertainty, not distance. The anchor is *not* moved, so once cumulative
 *    displacement leaves the noise band the whole leg from the held anchor is
 *    measured at once: slow movement is counted late rather than lost. This is a
 *    heuristic, not a guarantee: a stationary receiver whose noise excursion exceeds
 *    the band still adds a spurious segment (overestimate risk), and accuracy alone
 *    cannot prove a small displacement is real.
 * 7. Plausible-speed gate: segments implying more than
 *    `maxPlausibleSpeedMetersPerSecond` are rejected as jumps and the anchor is held.
 *    If `reanchorAfterConsecutiveImplausibleJumps` consecutive jump rejections remain
 *    mutually plausible (each near the previous rejected fix), the last of them is
 *    adopted as the new anchor with zero delta. That bounds lock-in after a genuine
 *    long-gap reacquisition at the cost of not counting the discontinuity segment,
 *    which is the conservative choice for a signal drop / teleport.
 *
 * Distance between accepted positions uses a spherical haversine on the mean Earth
 * radius. Counted segments are straight-line chords between anchors, so a curving
 * run sampled sparsely is systematically underestimated and tight maneuvers are
 * smoothed away; treat the total as a coarse estimate with both upward (noise) and
 * downward (chord shortcut) biases, not a survey-grade distance.
 *
 * Threshold provenance (deliberate honesty): the only values mirrored from
 * `RunningTrackingService` are its 5 s location-fix freshness window (private
 * `LOCATION_FIX_STALE_AFTER_MILLIS`) and its "reject non-finite coordinate values"
 * validation style. That service reports distance from Health Services
 * `DataType.DISTANCE`, not from GPS filtering, so the jitter/accuracy/speed thresholds
 * here are independent conservative defaults for this component.
 * `maxPlausibleSpeedMetersPerSecond` is set above the elite human peak running speed
 * (about 12.4 m/s) to allow for sprinting; noisy fixes can still be rejected. Noise suppression
 * relies on the accuracy-scaled jitter floor, which holds the anchor so slow
 * movement is delayed rather than discarded, accepting the tradeoff that large noise
 * excursions can still enter the total.
 *
 * Instances are thread-safe (`accept`/`checkpoint`/`restore` are synchronized) because
 * callers may deliver fixes from a location callback on another thread.
 */
internal class FreeformGpsDistanceAccumulator(
    val config: Config = Config(),
    checkpoint: FreeformGpsDistanceCheckpoint? = null,
) {
    /**
     * @property fixStaleAfterMillis Fixes older than this relative to `nowMillis` are dropped.
     *   Mirrors `RunningTrackingService`'s location-fix freshness window (5 s).
     * @property maxAccuracyMeters Horizontal accuracy worse than this is never trusted
     *   for distance. Conservative for wrist GPS.
     * @property maxPlausibleSpeedMetersPerSecond Ceiling for a counted segment's implied
     *   speed. Chosen above elite human peak running speed (~12.4 m/s) so sprinting is
     *   accepted, while GPS glitches and vehicle-speed fixes are not.
     * @property minDisplacementMeters Absolute noise floor below which displacement from
     *   the anchor is not counted.
     * @property accuracyJitterFactor Multiplier turning a reported accuracy radius into an
     *   additional per-fix noise floor.
     * @property reanchorAfterConsecutiveImplausibleJumps Number of consecutive, mutually
     *   plausible jump-rejected fixes after which the accumulator re-anchors without
     *   counting the discontinuity. Must be >= 1.
     */
    data class Config(
        val fixStaleAfterMillis: Long = 5_000L,
        val maxAccuracyMeters: Double = 30.0,
        val maxPlausibleSpeedMetersPerSecond: Double = 14.0,
        val minDisplacementMeters: Double = 3.0,
        val accuracyJitterFactor: Double = 1.0,
        val reanchorAfterConsecutiveImplausibleJumps: Int = 2,
    ) {
        init {
            require(fixStaleAfterMillis > 0L) { "fixStaleAfterMillis must be positive" }
            require(maxAccuracyMeters.isFinite() && maxAccuracyMeters > 0.0) { "maxAccuracyMeters must be finite and positive" }
            require(maxPlausibleSpeedMetersPerSecond.isFinite() && maxPlausibleSpeedMetersPerSecond > 0.0) {
                "maxPlausibleSpeedMetersPerSecond must be finite and positive"
            }
            require(minDisplacementMeters.isFinite() && minDisplacementMeters >= 0.0) { "minDisplacementMeters must be finite and non-negative" }
            require(accuracyJitterFactor.isFinite() && accuracyJitterFactor >= 0.0) { "accuracyJitterFactor must be finite and non-negative" }
            require(reanchorAfterConsecutiveImplausibleJumps >= 1) { "reanchorAfterConsecutiveImplausibleJumps must be >= 1" }
        }
    }

    private var totalMeters: Double = 0.0
    private var anchor: GpsFix? = null
    private var lastProcessedTimestampMillis: Long? = null
    private var consecutiveJumpRejections = 0
    private var lastJumpRejectedFix: GpsFix? = null

    /** Current accumulated distance in meters. Zero fixes => unchanged initial value. */
    val distanceMeters: Double
        @Synchronized get() = totalMeters

    init {
        if (checkpoint != null) restore(checkpoint)
    }

    /**
     * Processes one fix. [nowMillis] is the caller's current monotonic time used only
     * for the staleness gate; it defaults to the fix's own timestamp (never stale).
     */
    @Synchronized
    fun accept(fix: GpsFix, nowMillis: Long = fix.timestampMillis): GpsFixResult {
        if (!isValidCoordinates(fix)) return GpsFixResult.Rejected(GpsFixRejectionReason.INVALID_COORDINATES)
        val accuracy = fix.accuracyMeters
        if (accuracy != null && (!accuracy.isFinite() || accuracy <= 0.0)) {
            return GpsFixResult.Rejected(GpsFixRejectionReason.INVALID_ACCURACY)
        }
        val lastProcessed = lastProcessedTimestampMillis
        if (lastProcessed != null && fix.timestampMillis <= lastProcessed) {
            return GpsFixResult.Rejected(GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP)
        }
        val ageMillis = (nowMillis - fix.timestampMillis).coerceAtLeast(0L)
        if (ageMillis > config.fixStaleAfterMillis) {
            return GpsFixResult.Rejected(GpsFixRejectionReason.STALE_FIX)
        }
        // Chronologically usable from here on: consume its timestamp so replays of this
        // or older fixes are rejected even when the fix itself is not counted below.
        lastProcessedTimestampMillis = fix.timestampMillis

        if (accuracy != null && accuracy > config.maxAccuracyMeters) {
            return GpsFixResult.Rejected(GpsFixRejectionReason.INACCURATE_FIX)
        }

        val currentAnchor = anchor ?: return seedAnchor(fix)

        val segmentMeters = distanceMetersBetween(currentAnchor, fix)
        val elapsedSeconds = (fix.timestampMillis - currentAnchor.timestampMillis) / 1000.0
        val jitterFloor = maxOf(
            config.minDisplacementMeters,
            (accuracy ?: 0.0) * config.accuracyJitterFactor,
        )

        if (segmentMeters < jitterFloor) {
            // Inside the uncertainty band: keep the anchor so cumulative real movement
            // is counted later, and end any pending jump episode (we are near the anchor).
            resetJumpEpisode()
            return GpsFixResult.Rejected(GpsFixRejectionReason.JITTER)
        }

        if (elapsedSeconds > 0.0 && segmentMeters / elapsedSeconds > config.maxPlausibleSpeedMetersPerSecond) {
            return handleImplausibleJump(fix)
        }

        totalMeters += segmentMeters
        anchor = fix
        resetJumpEpisode()
        val segmentMillis = (fix.timestampMillis - currentAnchor.timestampMillis).coerceAtLeast(0L)
        return GpsFixResult.Accepted(
            deltaMeters = segmentMeters,
            totalMeters = totalMeters,
            acceptance = GpsFixAcceptance.MOVED,
            deltaMillis = segmentMillis,
        )
    }

    /** Snapshot for persistence; safe to call at any time, including with zero fixes. */
    @Synchronized
    fun checkpoint(): FreeformGpsDistanceCheckpoint =
        FreeformGpsDistanceCheckpoint(
            distanceMeters = totalMeters,
            anchorFix = anchor,
            lastProcessedTimestampMillis = lastProcessedTimestampMillis,
        )

    /**
     * Replaces all accumulator state with [checkpoint]. After a restore, fixes at or
     * before `checkpoint.lastProcessedTimestampMillis` (e.g. stale prior fixes still in
     * flight or a replayed store) are rejected via
     * [GpsFixRejectionReason.NON_MONOTONIC_TIMESTAMP] and cannot overcount; if the
     * checkpoint has no anchor, the next valid fix only seeds the anchor with zero delta.
     */
    @Synchronized
    fun restore(checkpoint: FreeformGpsDistanceCheckpoint) {
        require(checkpoint.distanceMeters.isFinite() && checkpoint.distanceMeters >= 0.0) {
            "checkpoint distanceMeters must be finite and non-negative"
        }
        checkpoint.anchorFix?.let { anchorFix ->
            require(isValidCoordinates(anchorFix)) { "checkpoint anchor has invalid coordinates" }
            anchorFix.accuracyMeters?.let {
                require(it.isFinite() && it > 0.0) { "checkpoint anchor has invalid accuracy" }
            }
            checkpoint.lastProcessedTimestampMillis?.let {
                require(anchorFix.timestampMillis <= it) { "checkpoint anchor must not be newer than lastProcessedTimestampMillis" }
            }
        }
        totalMeters = checkpoint.distanceMeters
        anchor = checkpoint.anchorFix
        lastProcessedTimestampMillis = checkpoint.lastProcessedTimestampMillis
        resetJumpEpisode()
    }

    @Synchronized
    private fun seedAnchor(fix: GpsFix): GpsFixResult {
        anchor = fix
        resetJumpEpisode()
        return GpsFixResult.Accepted(
            deltaMeters = 0.0,
            totalMeters = totalMeters,
            acceptance = GpsFixAcceptance.SEEDED,
        )
    }

    /**
     * Jump gate with bounded lock-in: track consecutive jump rejections that are
     * plausible relative to each other (a genuinely displaced stream), then re-anchor
     * on the newest one without counting the discontinuity. A single glitch fix never
     * moves the anchor, so a spurious teleport followed by normal fixes keeps
     * accumulating from the true anchor.
     */
    private fun handleImplausibleJump(fix: GpsFix): GpsFixResult {
        val previousRejection = lastJumpRejectedFix
        val plausibleRelativeToPreviousRejection = previousRejection?.let { rejected ->
            val seconds = (fix.timestampMillis - rejected.timestampMillis) / 1000.0
            if (seconds <= 0.0) {
                false
            } else {
                distanceMetersBetween(rejected, fix) / seconds <= config.maxPlausibleSpeedMetersPerSecond
            }
        } ?: false

        consecutiveJumpRejections = if (plausibleRelativeToPreviousRejection) {
            consecutiveJumpRejections + 1
        } else {
            1
        }

        if (plausibleRelativeToPreviousRejection &&
            consecutiveJumpRejections >= config.reanchorAfterConsecutiveImplausibleJumps
        ) {
            anchor = fix
            resetJumpEpisode()
            return GpsFixResult.Accepted(
                deltaMeters = 0.0,
                totalMeters = totalMeters,
                acceptance = GpsFixAcceptance.REANCHORED,
            )
        }
        lastJumpRejectedFix = fix
        return GpsFixResult.Rejected(GpsFixRejectionReason.IMPROBABLE_JUMP)
    }

    private fun resetJumpEpisode() {
        consecutiveJumpRejections = 0
        lastJumpRejectedFix = null
    }

    companion object {
        /** Mean Earth radius in meters (IUGG), used by the haversine below. */
        const val EARTH_RADIUS_METERS = 6_371_000.0

        /** Convenience factory: accumulator preloaded from [checkpoint]. */
        fun restored(
            checkpoint: FreeformGpsDistanceCheckpoint,
            config: Config = Config(),
        ): FreeformGpsDistanceAccumulator =
            FreeformGpsDistanceAccumulator(config = config, checkpoint = checkpoint)

        /** True when both coordinates are finite and within valid ranges. */
        fun isValidCoordinates(fix: GpsFix): Boolean =
            fix.latitudeDegrees.isFinite() && fix.longitudeDegrees.isFinite() &&
                fix.latitudeDegrees in -90.0..90.0 && fix.longitudeDegrees in -180.0..180.0

        /** Great-circle distance in meters between two fixes (spherical earth, haversine). */
        fun distanceMetersBetween(from: GpsFix, to: GpsFix): Double {
            val deltaLat = (to.latitudeDegrees - from.latitudeDegrees).degreesToRadians()
            val deltaLon = (to.longitudeDegrees - from.longitudeDegrees).degreesToRadians()
            val lat1 = from.latitudeDegrees.degreesToRadians()
            val lat2 = to.latitudeDegrees.degreesToRadians()
            val sinHalfDeltaLat = sin(deltaLat / 2.0)
            val sinHalfDeltaLon = sin(deltaLon / 2.0)
            val h = sinHalfDeltaLat * sinHalfDeltaLat +
                cos(lat1) * cos(lat2) * sinHalfDeltaLon * sinHalfDeltaLon
            val clamped = h.coerceIn(0.0, 1.0)
            return 2.0 * EARTH_RADIUS_METERS * atan2(sqrt(clamped), sqrt(1.0 - clamped))
        }
    }
}
