package com.gabstra.myworkoutassistant.shared.workoutcomponents

import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionConfig

import com.gabstra.myworkoutassistant.shared.ExerciseCategory
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.running.RunningPrescription
import java.util.UUID

/** Explicit load behavior. NONE preserves legacy history/progression behavior. */
enum class LoadHistoryPolicy { NONE, LAST_WORKING_LOAD, PRESCRIBED_WEIGHT }

/** Unit of a stored rep count, independent of how many execution states a set uses. */
enum class RepCountingMode { TOTAL, PER_SIDE }

private const val DEFAULT_PER_SIDE_SUFFIX = "/side"

fun Exercise?.formatReps(reps: Int, perSideSuffix: String = DEFAULT_PER_SIDE_SUFFIX): String =
    formatRepTarget(reps.toString(), perSideSuffix)

fun Exercise?.formatRepTarget(target: String, perSideSuffix: String = DEFAULT_PER_SIDE_SUFFIX): String =
    if (this?.effectiveRepCountingMode == RepCountingMode.PER_SIDE && !hasPairedSideExecution) "$target$perSideSuffix" else target

data class Exercise (
    override val id: UUID,
    override val enabled: Boolean,
    val name: String,
    val notes: String,
    val sets: List<Set>,
    val exerciseType: ExerciseType,
    val minReps : Int,
    val maxReps : Int,

    val lowerBoundMaxHRPercent: Float?,
    val upperBoundMaxHRPercent: Float?,
    val equipmentId: UUID?,
    val bodyWeightPercentage: Double?,
    val generateWarmUpSets: Boolean = false,
    val progressionMode: ProgressionMode = ProgressionMode.OFF,
    val keepScreenOn: Boolean = false,
    val showCountDownTimer: Boolean = false,
    val intraSetRestInSeconds : Int? = null,

    val loadJumpDefaultPct: Double? = null,
    val loadJumpMaxPct: Double? = null,
    val loadJumpOvercapUntil: Int? = null,
    val muscleGroups: kotlin.collections.Set<MuscleGroup>? = null,
    val secondaryMuscleGroups: kotlin.collections.Set<MuscleGroup>? = null,
    val requiredAccessoryEquipmentIds: List<UUID>? = null,
    val requiresLoadCalibration: Boolean = false,
    val exerciseCategory: ExerciseCategory? = null,
    val deloadFailedSessionsThreshold: Int? = null,
    val deloadCompletedSessionsInterval: Int? = null,
    val deloadWeightFactor: Double? = null,
    val deloadRepsDrop: Int? = null,
    val deloadCutSetsTo: Int? = null,
    val movementRef: ExerciseMovementRef? = null,
    /** Canonical schema-v2 definition link. Legacy identity fields above stay materialized. */
    val exerciseDefinitionId: UUID? = null,
    /** Notes specific to this workout occurrence. */
    val placementNotes: String? = null,
    /** Optional workout-specific display name. Null follows the linked definition name. */
    val nameOverride: String? = null,
    /** Present for a running step; prescription belongs to this workout occurrence. */
    val runningPrescription: RunningPrescription? = null,
    val durationProgression: DurationProgressionConfig? = null,
    val trainingMuscles: Map<String, List<String>>? = null,
    /** Stable identity of this slot within a recurring session, independent of library identity. */
    val recurringExerciseId: UUID? = null,
    val loadHistoryPolicy: LoadHistoryPolicy = LoadHistoryPolicy.NONE,
    val cyclingPowerTarget: com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerTarget? = null,
    val timedCues: List<com.gabstra.myworkoutassistant.shared.workout.TimedExerciseCue> = emptyList(),
    val shortCue: String? = null,
    val timedPerSide: Boolean = false,
    val repCountingMode: RepCountingMode = RepCountingMode.TOTAL,
    /** The exercise this entry was before a correction moved it. Its recorded sets still count. */
    val previousDefinitionId: UUID? = null,
    val ftpTest20Min: Boolean = false,
    val cyclingFtpEnabled: Boolean = false,
    val cyclingFtpTarget: com.gabstra.myworkoutassistant.shared.cycling.CyclingFtpTarget? = null,
    ): WorkoutComponent(id,enabled) {

    /** Whether sets recorded under [definitionId] were sets of this entry's exercise. */
    fun performedAs(definitionId: UUID?): Boolean =
        definitionId == exerciseDefinitionId || (definitionId != null && definitionId == previousDefinitionId)

    // Pre-mode strength prescriptions already stored one side's count for paired sets.
    val effectiveRepCountingMode: RepCountingMode
        get() = when {
            exerciseType != ExerciseType.WEIGHT && exerciseType != ExerciseType.BODY_WEIGHT -> RepCountingMode.TOTAL
            hasPairedSideExecution -> RepCountingMode.PER_SIDE
            else -> repCountingMode
        }

    val supportsPairedSideExecution: Boolean get() = exerciseType.supportsPairedSides

    /** Older timers can have a stray zero rest. Only explicitly paired timers run twice. */
    val hasPairedSideExecution: Boolean
        get() = supportsPairedSideExecution && (!exerciseType.isSideTimer || timedPerSide) &&
            intraSetRestInSeconds?.let { it >= 0 } == true

    // Custom hashCode and equals to safely handle null requiredAccessoryEquipmentIds
    // (which can occur when Gson sets it to null via reflection)
    override fun hashCode(): Int {
        var result = id.hashCode()
        result = 31 * result + enabled.hashCode()
        result = 31 * result + name.hashCode()
        result = 31 * result + notes.hashCode()
        result = 31 * result + sets.hashCode()
        result = 31 * result + exerciseType.hashCode()
        result = 31 * result + minReps.hashCode()
        result = 31 * result + maxReps.hashCode()
        result = 31 * result + (lowerBoundMaxHRPercent?.hashCode() ?: 0)
        result = 31 * result + (upperBoundMaxHRPercent?.hashCode() ?: 0)
        result = 31 * result + (equipmentId?.hashCode() ?: 0)
        result = 31 * result + (bodyWeightPercentage?.hashCode() ?: 0)
        result = 31 * result + generateWarmUpSets.hashCode()
        result = 31 * result + progressionMode.hashCode()
        result = 31 * result + keepScreenOn.hashCode()
        result = 31 * result + showCountDownTimer.hashCode()
        result = 31 * result + (intraSetRestInSeconds?.hashCode() ?: 0)
        result = 31 * result + (loadJumpDefaultPct?.hashCode() ?: 0)
        result = 31 * result + (loadJumpMaxPct?.hashCode() ?: 0)
        result = 31 * result + (loadJumpOvercapUntil?.hashCode() ?: 0)
        result = 31 * result + (muscleGroups?.hashCode() ?: 0)
        result = 31 * result + (secondaryMuscleGroups?.hashCode() ?: 0)
        result = 31 * result + (trainingMuscles?.hashCode() ?: 0)
        result = 31 * result + (requiredAccessoryEquipmentIds?.hashCode() ?: 0)
        result = 31 * result + requiresLoadCalibration.hashCode()
        result = 31 * result + (exerciseCategory?.hashCode() ?: 0)
        result = 31 * result + (deloadFailedSessionsThreshold?.hashCode() ?: 0)
        result = 31 * result + (deloadCompletedSessionsInterval?.hashCode() ?: 0)
        result = 31 * result + (deloadWeightFactor?.hashCode() ?: 0)
        result = 31 * result + (deloadRepsDrop?.hashCode() ?: 0)
        result = 31 * result + (deloadCutSetsTo?.hashCode() ?: 0)
        result = 31 * result + (movementRef?.hashCode() ?: 0)
        result = 31 * result + (runningPrescription?.hashCode() ?: 0)
        result = 31 * result + (durationProgression?.hashCode() ?: 0)
        result = 31 * result + (recurringExerciseId?.hashCode() ?: 0)
        result = 31 * result + loadHistoryPolicy.hashCode()
        result = 31 * result + (cyclingPowerTarget?.hashCode() ?: 0)
        result = 31 * result + timedCues.hashCode()
        result = 31 * result + ftpTest20Min.hashCode()
        result = 31 * result + cyclingFtpEnabled.hashCode()
        result = 31 * result + (cyclingFtpTarget?.hashCode() ?: 0)
        result = 31 * result + repCountingMode.hashCode()
        result = 31 * result + timedPerSide.hashCode()
        result = 31 * result + (shortCue?.hashCode() ?: 0)
        return result
    }
    
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is Exercise) return false
        
        if (id != other.id) return false
        if (enabled != other.enabled) return false
        if (name != other.name) return false
        if (notes != other.notes) return false
        if (sets != other.sets) return false
        if (exerciseType != other.exerciseType) return false
        if (minReps != other.minReps) return false
        if (maxReps != other.maxReps) return false
        if (lowerBoundMaxHRPercent != other.lowerBoundMaxHRPercent) return false
        if (upperBoundMaxHRPercent != other.upperBoundMaxHRPercent) return false
        if (equipmentId != other.equipmentId) return false
        if (bodyWeightPercentage != other.bodyWeightPercentage) return false
        if (generateWarmUpSets != other.generateWarmUpSets) return false
        if (progressionMode != other.progressionMode) return false
        if (keepScreenOn != other.keepScreenOn) return false
        if (showCountDownTimer != other.showCountDownTimer) return false
        if (intraSetRestInSeconds != other.intraSetRestInSeconds) return false
        if (loadJumpDefaultPct != other.loadJumpDefaultPct) return false
        if (loadJumpMaxPct != other.loadJumpMaxPct) return false
        if (loadJumpOvercapUntil != other.loadJumpOvercapUntil) return false
        if (muscleGroups != other.muscleGroups) return false
        if (secondaryMuscleGroups != other.secondaryMuscleGroups) return false
        if (trainingMuscles != other.trainingMuscles) return false
        if ((requiredAccessoryEquipmentIds ?: emptyList<UUID>()) != (other.requiredAccessoryEquipmentIds ?: emptyList<UUID>())) return false
        if (requiresLoadCalibration != other.requiresLoadCalibration) return false
        if (exerciseCategory != other.exerciseCategory) return false
        if (deloadFailedSessionsThreshold != other.deloadFailedSessionsThreshold) return false
        if (deloadCompletedSessionsInterval != other.deloadCompletedSessionsInterval) return false
        if (deloadWeightFactor != other.deloadWeightFactor) return false
        if (deloadRepsDrop != other.deloadRepsDrop) return false
        if (deloadCutSetsTo != other.deloadCutSetsTo) return false
        if (movementRef != other.movementRef) return false
        if (runningPrescription != other.runningPrescription) return false
        if (durationProgression != other.durationProgression) return false
        if (recurringExerciseId != other.recurringExerciseId) return false
        if (loadHistoryPolicy != other.loadHistoryPolicy) return false
        if (cyclingPowerTarget != other.cyclingPowerTarget) return false
        if (ftpTest20Min != other.ftpTest20Min) return false
        if (cyclingFtpEnabled != other.cyclingFtpEnabled) return false
        if (cyclingFtpTarget != other.cyclingFtpTarget) return false
        if (timedCues != other.timedCues) return false
        if (repCountingMode != other.repCountingMode) return false
        if (timedPerSide != other.timedPerSide) return false
        if (shortCue != other.shortCue) return false
        
        return true
    }
}
