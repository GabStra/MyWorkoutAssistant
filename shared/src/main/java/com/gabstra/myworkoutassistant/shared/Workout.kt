package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.adapters.ScheduledDatesSerializer
import com.google.gson.annotations.JsonAdapter
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import java.time.LocalDate
import java.util.UUID
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSampleRate

data class Workout(
    val id: UUID,
    val name: String,
    val description: String,
    val workoutComponents: List<WorkoutComponent>,
    val order : Int,
    val enabled: Boolean = true,
    /** Default live/of-record source; always part of [heartRateSources] via [enabledHeartRateSources]. */
    val heartRateSource: HeartRateSource = HeartRateSource.WATCH_SENSOR,
    /** Every source enabled for this workout; all of them connect and record simultaneously. */
    val heartRateSources: Set<HeartRateSource> = emptySet(),
    val creationDate: LocalDate,
    val previousVersionId: UUID? = null,
    val nextVersionId: UUID? = null,
    val isActive: Boolean = true,
    val timesCompletedInAWeek: Int? = null,
    val globalId: UUID,
    val type: Int,
    val workoutPlanId: UUID? = null,
    /** Opt-in identity shared only by versions of one recurring session template. */
    val recurringSessionId: UUID? = null,
    /** Positive ordinal for explicitly prescribed sequence; never inferred from calendar time. */
    val prescriptionOrdinal: Int? = null,
    val prescriptionLabel: String? = null,
    val cyclingPowerEnabled: Boolean = false,
    val motionCaptureEnabled: Boolean = true,
    /** Null inherits the profile's motion-capture sampling rate. */
    val motionCaptureSampleRate: MotionCaptureSampleRate? = null,
    /** Explicitly allow app-managed progression along linked recurring exercise tracks. */
    val nativeWeeklyProgression: Boolean = false,
    /** What counts as success in this session, such as "easy aerobic"; null when not stated. */
    val intent: String? = null,
    /** Explicit local calendar dates for this prescription. Empty keeps the undated weekly goal. */
    @field:JsonAdapter(ScheduledDatesSerializer::class)
    val scheduledDates: List<LocalDate> = emptyList(),
) {
    val usePolarDevice: Boolean
        get() = heartRateSource == HeartRateSource.POLAR_BLE

    /** Enabled sources, guaranteed to include the default live source. */
    val enabledHeartRateSources: Set<HeartRateSource>
        get() = heartRateSources + heartRateSource

    val usesExternalHeartRateDevice: Boolean
        get() = enabledHeartRateSources.any { it.isExternal }
}
