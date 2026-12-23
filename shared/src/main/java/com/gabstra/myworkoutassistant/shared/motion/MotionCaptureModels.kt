package com.gabstra.myworkoutassistant.shared.motion

import com.gabstra.myworkoutassistant.shared.ExerciseType
import java.util.UUID

enum class MotionSensorType {
    ACCELEROMETER,
    GYROSCOPE,
    ROTATION_VECTOR,
    HEART_RATE,
    STEP_COUNTER,
    GRAVITY,
    LINEAR_ACCELERATION,
    PRESSURE,
    /** x = watts, y = cadence rpm or NaN, z = left balance percent or NaN; w absent. */
    CYCLING_POWER
}

/**
 * Provenance of one captured sample. [UNSPECIFIED] is the legacy value: v2 chunks and every
 * legacy non-heart-rate sample carry no source identity. External samples written by freeform
 * capture set their collector identity so power can never be confused with heart rate.
 *
 * The declaration order is the on-disk MCF3 source byte and must not be reordered.
 */
enum class MotionSampleSource {
    UNSPECIFIED,
    WATCH_SENSOR,
    SAMSUNG_HEALTH,
    POLAR_BLE,
    WHOOP_BLE,
    BLE_CYCLING_POWER
}

fun ExerciseType.supportsRepAnnotations(): Boolean = when (this) {
    ExerciseType.WEIGHT, ExerciseType.BODY_WEIGHT -> true
    ExerciseType.COUNTUP, ExerciseType.COUNTDOWN, ExerciseType.RUNNING -> false
}

data class MotionSensorSample(
    val sensorType: MotionSensorType,
    val epochTimeMs: Long,
    val elapsedRealtimeNanos: Long,
    val accuracy: Int,
    val x: Float,
    val y: Float,
    val z: Float,
    val w: Float? = null,
    /** Collector identity for external/heart-rate samples; legacy/unspecified otherwise. */
    val source: MotionSampleSource = MotionSampleSource.UNSPECIFIED
)

data class MotionCaptureSensorConfig(
    /** 0 requests each sensor's own maximum rate (clamped by Sensor.getMinDelay). */
    val sampleRateHz: Int = 50,
    /** Hardware FIFO batching window; 0 = deliver immediately. Timestamps stay exact either way. */
    val maxBatchLatencyMs: Int = 0,
    val chunkSampleCount: Int = 500,
    val enabledSensors: List<MotionSensorType> = listOf(
        MotionSensorType.ACCELEROMETER,
        MotionSensorType.GYROSCOPE,
        MotionSensorType.ROTATION_VECTOR,
        MotionSensorType.HEART_RATE,
        MotionSensorType.GRAVITY,
        MotionSensorType.LINEAR_ACCELERATION
    ),
    // Sensors actually present/registered on the capturing device; null on records written before this field existed.
    val observedSensors: List<MotionSensorType>? = null,
    // True only when the user explicitly toggled capture on for this session (vs routine auto-capture
    // that rides the default-on preference); null on legacy records. Drives whether the on-watch
    // review UI is offered after the workout.
    val userInitiated: Boolean? = null,
    // True when the session records a freeform (no workout) capture; null on legacy records.
    val freeform: Boolean? = null,
    // Heart-rate sources that actually produced samples in this session, as enum names.
    // Additive optional metadata: older readers ignore it and older records leave it null.
    val heartRateSources: List<String>? = null,
    /** Optional freeform running summary; absent for older sessions or without a location fix. */
    val runSummary: MotionCaptureRunSummary? = null,
    /** HR-based estimate for a freeform session, absent when no estimate was available. */
    val freeformCaloriesKcal: Int? = null,
    /** Freeform stopwatch times in the order they were recorded; null when none were taken. */
    val stopwatchRecordsMillis: List<Long>? = null
)

data class MotionCaptureRunSummary(
    val totalDistanceMeters: Double,
    val durationMillis: Long,
    /**
     * Time spent in confirmed movement (walking or running), excluding waiting for a fix,
     * stationary periods and rejected-GPS periods. Null means "not measured": either a legacy
     * summary written before this field existed, or a recording without an available step
     * source. Callers must not substitute [durationMillis] and call it moving pace.
     */
    val movingDurationMillis: Long? = null,
    /**
     * Which signal established movement, or [MotionCaptureMovementSource.UNAVAILABLE] when the
     * recording could not measure it. Null on legacy summaries, where the pace fields retained
     * their old total-duration meaning.
     */
    val movementSource: String? = null,
    /**
     * GPS distance covered inside the same confirmed movement intervals as
     * [movingDurationMillis], i.e. the moving-pace numerator. Null on legacy summaries and when
     * movement is not measured; callers then keep the historical [totalDistanceMeters] numerator.
     * A measured zero (for example a fully stationary recording) makes the moving pace
     * unavailable instead of dividing real movement time by drift distance.
     */
    val movingDistanceMeters: Double? = null,
) {
    fun averagePaceSecondsPerKilometer(): Double? =
        if (totalDistanceMeters.isFinite() && totalDistanceMeters > 0.0 && durationMillis > 0) {
            durationMillis.toDouble() / totalDistanceMeters
        } else {
            null
        }

    /**
     * Moving pace in seconds per kilometre. Uses only counted movement time; unlike
     * [averagePaceSecondsPerKilometer] it does not include stops, pre-fix waiting or GPS loss.
     * Returns null for legacy/unknown movement evidence or an empty movement interval, so the UI
     * can show an honest unavailable placeholder instead of an invented pace.
     */
    fun movingPaceSecondsPerKilometer(): Double? {
        val movingMillis = movingDurationMillis ?: return null
        // Prefer the distance sampled over the same step-supported intervals; legacy summaries
        // (no movingDistanceMeters) keep their historical total-distance numerator.
        val meters = movingDistanceMeters ?: totalDistanceMeters
        return if (meters.isFinite() && meters > 0.0 && movingMillis > 0L) {
            movingMillis.toDouble() / meters
        } else {
            null
        }
    }
}

/**
 * Provenance values stored in [MotionCaptureRunSummary.movementSource].
 *
 * Only the hardware step signals are used to establish that the user was actually walking or
 * running. GPS displacement alone is deliberately not recorded as a movement source: a GPS
 * segment can be produced by receiver noise, and speed alone cannot prove running. This keeps
 * persisted summaries honest across sync and backup.
 */
object MotionCaptureMovementSource {
    const val STEP_DETECTOR = "STEP_DETECTOR"
    const val STEP_COUNTER = "STEP_COUNTER"
    const val UNAVAILABLE = "UNAVAILABLE"
}

/** Workout presets. Freeform recordings use their own explicit sensor selection. */
enum class MotionCaptureDetailLevel {
    CORE,
    FULL,
    LIGHTWEIGHT;

    fun toSensorConfig(
        sampleRate: MotionCaptureSampleRate = MotionCaptureSampleRate.HZ_50
    ): MotionCaptureSensorConfig = MotionCaptureSensorConfig(
        sampleRateHz = sampleRate.hz,
        enabledSensors = buildList {
            if (this@MotionCaptureDetailLevel != LIGHTWEIGHT) {
                add(MotionSensorType.ACCELEROMETER)
                add(MotionSensorType.GYROSCOPE)
            }
            if (this@MotionCaptureDetailLevel == FULL) add(MotionSensorType.ROTATION_VECTOR)
            add(MotionSensorType.HEART_RATE)
            add(MotionSensorType.GRAVITY)
            add(MotionSensorType.LINEAR_ACCELERATION)
        }
    )
}

/** User-selectable sampling rate; [hz] is the value requested from each sensor. */
enum class MotionCaptureSampleRate(val hz: Int) {
    HZ_50(50),
    HZ_25(25)
}

enum class MotionCaptureSessionStatus {
    ACTIVE,
    COMPLETED,
    ABANDONED
}

enum class MotionCaptureLabelKind {
    EXERCISE,
    REST,
    TRANSITION
}

enum class MotionCaptureReviewStatus {
    PENDING,
    CONFIRMED,
    RELABELED,
    MARKED_REST,
    DROPPED
}

data class MotionCaptureExerciseCandidate(
    val exerciseId: UUID,
    val exerciseName: String,
    val exerciseType: ExerciseType,
    val supersetId: UUID?,
    val executionOrder: Int,
    val noRepExpected: Boolean = !exerciseType.supportsRepAnnotations()
)

data class MotionCaptureLabel(
    val kind: MotionCaptureLabelKind,
    val stateName: String,
    val exerciseId: UUID? = null,
    val exerciseName: String? = null,
    val setId: UUID? = null,
    val setIndex: UInt? = null,
    val exerciseType: ExerciseType? = null,
    val supersetId: UUID? = null,
    val noRepExpected: Boolean = exerciseType?.supportsRepAnnotations()?.not() ?: false,
    val isWarmupSet: Boolean = false,
    val isCalibrationSet: Boolean = false,
    val isAutoRegulationSet: Boolean = false,
    val isIntraSetRest: Boolean = false
)

data class MotionCaptureSegmentRecord(
    val id: UUID,
    val sessionId: UUID,
    val sequenceIndex: Int,
    val startedAtEpochMs: Long,
    val endedAtEpochMs: Long?,
    val startedAtElapsedRealtimeNanos: Long,
    val endedAtElapsedRealtimeNanos: Long?,
    val stateName: String,
    val autoLabel: MotionCaptureLabel,
    val correctedLabel: MotionCaptureLabel?,
    val reviewStatus: MotionCaptureReviewStatus,
    val chunkFileNames: List<String>
)

data class MotionCaptureSessionRecord(
    val id: UUID,
    val workoutId: UUID,
    val workoutHistoryId: UUID?,
    val status: MotionCaptureSessionStatus,
    val startedAtEpochMs: Long,
    val endedAtEpochMs: Long?,
    val deviceManufacturer: String,
    val deviceModel: String,
    val deviceName: String,
    val appVersion: String,
    val sessionDirectoryName: String,
    val sensorConfig: MotionCaptureSensorConfig,
    val exerciseCandidates: List<MotionCaptureExerciseCandidate>
)

enum class MotionCaptureEventType {
    ENTERED_SET,
    SET_COMPLETED,
    REST_STARTED,
    NEXT_EXERCISE_ENTERED,
    TIMER_STARTED,
    TIMER_FINISHED,
    SKIPPED,
    SEGMENT_REVIEW_CHANGED,
    CAPTURE_ABORTED_LOW_STORAGE
}

data class MotionCaptureEventRecord(
    val eventType: MotionCaptureEventType,
    val epochTimeMs: Long,
    val elapsedRealtimeNanos: Long,
    val stateName: String? = null,
    val exerciseId: UUID? = null,
    val exerciseName: String? = null,
    val setId: UUID? = null,
    val setIndex: UInt? = null,
    val exerciseType: ExerciseType? = null,
    val noRepExpected: Boolean = false,
    val segmentId: UUID? = null,
    val reviewStatus: MotionCaptureReviewStatus? = null,
    val notes: String? = null,
    /** Reps entered for the completed set; null for timed/no-rep states and older sessions. */
    val actualReps: Int? = null,
    /** Reps counted by the on-watch detector for the same set; the tuning pair for [actualReps]. */
    val detectedReps: Int? = null
)

data class MotionCaptureWorkoutContext(
    val workoutId: UUID,
    val workoutHistoryId: UUID?,
    val orderedExerciseCandidates: List<MotionCaptureExerciseCandidate>
)

data class MotionCaptureRawSensorFileReference(
    val fileName: String
)

data class ExerciseDetectionPrediction(
    val label: MotionCaptureLabel,
    val confidence: Float,
    val startedAtElapsedRealtimeNanos: Long,
    val endedAtElapsedRealtimeNanos: Long
)

interface ExerciseDetectionEngine {
    fun predict(
        sensorWindow: List<MotionSensorSample>,
        candidateExercises: List<MotionCaptureExerciseCandidate>
    ): ExerciseDetectionPrediction?
}

object NoOpExerciseDetectionEngine : ExerciseDetectionEngine {
    override fun predict(
        sensorWindow: List<MotionSensorSample>,
        candidateExercises: List<MotionCaptureExerciseCandidate>
    ): ExerciseDetectionPrediction? = null
}
