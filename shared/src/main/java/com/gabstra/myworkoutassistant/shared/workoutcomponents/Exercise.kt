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
    ): WorkoutComponent(id,enabled) {

    /**
     * Paired-side execution is a strength-only concept. A stale/imported
     * [intraSetRestInSeconds] value on a timed or running exercise must not make that
     * exercise unilateral.
     */
    val supportsPairedSideExecution: Boolean
        get() = exerciseType == ExerciseType.WEIGHT || exerciseType == ExerciseType.BODY_WEIGHT

    /** Null is bilateral; zero selects paired sides without an inter-side rest. */
    val hasPairedSideExecution: Boolean
        get() = supportsPairedSideExecution && intraSetRestInSeconds?.let { it >= 0 } == true
    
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
        if (timedCues != other.timedCues) return false
        if (shortCue != other.shortCue) return false
        
        return true
    }
}
