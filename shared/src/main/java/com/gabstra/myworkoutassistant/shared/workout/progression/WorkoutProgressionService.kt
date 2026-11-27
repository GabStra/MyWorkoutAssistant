package com.gabstra.myworkoutassistant.shared.workout.progression

import android.util.Log
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.ProgressionMode
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.resolveProgressionDecision
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.resolveDeloadConfig
import com.gabstra.myworkoutassistant.shared.applySetHistoryToProgrammedSet
import com.gabstra.myworkoutassistant.shared.removeRestAndRestPause
import com.gabstra.myworkoutassistant.shared.round
import com.gabstra.myworkoutassistant.shared.toSets
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.sets.Set as WorkoutSet
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.PlateauReason
import com.gabstra.myworkoutassistant.shared.utils.PlateauDetectionHelper
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workout.model.isNormallyCompleted
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutExecutableSets
import java.util.UUID

data class SessionDecision(
    val progressionState: ProgressionState,
    val shouldLoadLastSuccessfulSession: Boolean,
    val lastSuccessfulSession: ExerciseSessionSnapshot
)

data class ProgressionGenerationResult(
    val progressionByExerciseId: Map<UUID, Pair<DoubleProgressionHelper.Plan, ProgressionState>>,
    val plateauReasonByExerciseId: Map<UUID, PlateauReason?>
)

class WorkoutProgressionService(
    private val exerciseInfoDao: () -> ExerciseInfoDao,
    private val setHistoryDao: () -> SetHistoryDao,
    private val workoutHistoryDao: () -> WorkoutHistoryDao,
    private val exerciseSessionProgressionDao: () -> ExerciseSessionProgressionDao,
    private val workoutStoreProvider: () -> WorkoutStore,
) {
    suspend fun computeSessionDecision(exercise: Exercise): SessionDecision {
        val exerciseInfo = exerciseInfoDao().getExerciseInfoById(exercise.id)
        val decision = resolveProgressionDecision(
            exercise = exercise,
            exerciseInfo = exerciseInfo,
            workoutStore = workoutStoreProvider()
        )

        return SessionDecision(
            progressionState = decision.progressionState,
            shouldLoadLastSuccessfulSession = decision.shouldLoadLastSuccessfulSession,
            lastSuccessfulSession = exerciseInfo?.lastSuccessfulSession ?: ExerciseSessionSnapshot()
        )
    }

    suspend fun generateProgressions(
        selectedWorkout: Workout,
        bodyWeightKg: Double,
        getEquipmentById: (UUID) -> WeightLoadedEquipment?,
        getWeightByEquipment: (WeightLoadedEquipment?) -> kotlin.collections.Set<Double>,
        weightsByEquipment: MutableMap<UUID, kotlin.collections.Set<Double>>
    ): ProgressionGenerationResult {
        val progressions = mutableMapOf<UUID, Pair<DoubleProgressionHelper.Plan, ProgressionState>>()
        val plateauReasons = mutableMapOf<UUID, PlateauReason?>()
        val exercises = selectedWorkout.workoutComponents.filterIsInstance<Exercise>() +
            selectedWorkout.workoutComponents
                .filterIsInstance<Superset>()
                .filter { it.enabled }
                .flatMap { it.exercises }

        exercises.filter { it.enabled && it.equipmentId != null }.forEach { exercise ->
            val equipment = exercise.equipmentId?.let(getEquipmentById)
            if (equipment != null && !weightsByEquipment.containsKey(equipment.id)) {
                weightsByEquipment[equipment.id] = equipment.getWeightsCombinations()
            }
        }

        val validExercises = exercises
            .filter {
                it.enabled &&
                    it.progressionMode != ProgressionMode.OFF &&
                    !it.requiresLoadCalibration &&
                    it.loadHistoryPolicy != LoadHistoryPolicy.PRESCRIBED_WEIGHT
            }
            .filter { it.exerciseType == ExerciseType.WEIGHT || it.exerciseType == ExerciseType.BODY_WEIGHT }
            // A set-less or rest-only exercise is a valid draft, but it has no progression
            // target yet. Without this filter an empty previousSets list would crash the
            // double-progression planner during session hydration.
            .filter { WorkoutExecutableSets.hasExecutableWorkSet(it) }

        validExercises.forEach { exercise ->
            val progression = processExercise(
                exercise = exercise,
                bodyWeightKg = bodyWeightKg,
                getEquipmentById = getEquipmentById,
                getWeightByEquipment = getWeightByEquipment,
                weightsByEquipment = weightsByEquipment,
                plateauReasonByExerciseId = plateauReasons
            ) ?: return@forEach
            progressions[exercise.id] = progression
        }

        return ProgressionGenerationResult(
            progressionByExerciseId = progressions,
            plateauReasonByExerciseId = plateauReasons
        )
    }

    fun buildExerciseWithProgression(
        exercise: Exercise,
        plan: DoubleProgressionHelper.Plan,
        bodyWeightKg: Double
    ): Exercise {
        if (exercise.loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT) return exercise
        val validSets = removeRestAndRestPause(
            sets = exercise.sets,
            isRestPause = {
                when (it) {
                    is BodyWeightSet -> it.subCategory == SetSubCategory.RestPauseSet
                    is WeightSet -> it.subCategory == SetSubCategory.RestPauseSet
                    else -> false
                }
            },
            isRestSet = { it is RestSet }
        )
        val distributedSets = plan.sets
        val newSets = mutableListOf<WorkoutSet>()
        val exerciseSets = validSets.filter(WorkoutExecutableSets::isExecutableWorkSet)
        val restSets = validSets.filterIsInstance<RestSet>()

        for ((index, setInfo) in distributedSets.withIndex()) {
            if (index > 0) {
                val previousRestSet = restSets.getOrNull(index - 1)
                if (previousRestSet != null) {
                    newSets.add(previousRestSet)
                }
            }

            val setId = exerciseSets.getOrNull(index)?.id ?: UUID.randomUUID()
            val newSet = when (exercise.exerciseType) {
                ExerciseType.BODY_WEIGHT -> {
                    val relativeBodyWeight = bodyWeightKg * (exercise.bodyWeightPercentage!! / 100)
                    BodyWeightSet(
                        id = setId,
                        reps = setInfo.reps,
                        additionalWeight = setInfo.weight - relativeBodyWeight,
                        shouldReapplyHistoryToSet = false
                    )
                }

                ExerciseType.WEIGHT -> WeightSet(
                    id = setId,
                    reps = setInfo.reps,
                    weight = setInfo.weight,
                    shouldReapplyHistoryToSet = false
                )
                else -> throw IllegalArgumentException("Unknown exercise type")
            }
            newSets.add(newSet)
        }

        return exercise.copy(
            sets = newSets,
            requiredAccessoryEquipmentIds = exercise.requiredAccessoryEquipmentIds ?: emptyList()
        )
    }

    fun buildPreProcessedSets(
        exercise: Exercise,
        latestSetHistoryByKey: Map<Pair<UUID, UUID>, SetHistory>,
        sessionDecision: SessionDecision
    ): List<WorkoutSet> {
        if (exercise.loadHistoryPolicy == LoadHistoryPolicy.PRESCRIBED_WEIGHT) return exercise.sets
        val derivedSets = exercise.sets.map { set ->
            applySetHistoryToProgrammedSet(set, latestSetHistoryByKey[exercise.id to set.id])
        }
        if (!sessionDecision.shouldLoadLastSuccessfulSession) {
            return derivedSets
        }
        val historySets = sessionDecision.lastSuccessfulSession.toSets()
        if (historySets.isEmpty()) {
            return derivedSets
        }
        return mergeLastSuccessfulSessionIntoTemplate(derivedSets, historySets)
    }

    /**
     * Overlays last-successful work-set targets onto the programmed template by set id.
     * Template structure (including every [RestSet] position and duration) is preserved; extra
     * snapshot-only work sets are ignored; template work sets missing from the snapshot are unchanged.
     */
    private fun mergeLastSuccessfulSessionIntoTemplate(
        templateDerivedSets: List<WorkoutSet>,
        snapshotSets: List<WorkoutSet>
    ): List<WorkoutSet> {
        val snapshotWorkById = snapshotSets
            .filter { it !is RestSet }
            .associateBy { it.id }
        return templateDerivedSets.map { set ->
            when (set) {
                is RestSet -> set
                else -> {
                    val replacement = snapshotWorkById[set.id]
                    when {
                        replacement != null && replacement !is RestSet -> replacement
                        else -> set
                    }
                }
            }
        }
    }

    private suspend fun processExercise(
        exercise: Exercise,
        bodyWeightKg: Double,
        getEquipmentById: (UUID) -> WeightLoadedEquipment?,
        getWeightByEquipment: (WeightLoadedEquipment?) -> kotlin.collections.Set<Double>,
        weightsByEquipment: MutableMap<UUID, kotlin.collections.Set<Double>>,
        plateauReasonByExerciseId: MutableMap<UUID, PlateauReason?>
    ): Pair<DoubleProgressionHelper.Plan, ProgressionState>? {
        // Only genuine work sets are progression inputs. Rest, warm-up, calibration and
        // rest-pause sets must not shape the next target, and an exercise without any of them
        // has nothing to progress from (double-progression would throw on an empty list).
        val previousSets = exercise.sets
            .filter(WorkoutExecutableSets::isExecutableWorkSet)
            .map { set ->
                when (set) {
                    is BodyWeightSet -> {
                        val relativeBodyWeight = bodyWeightKg * (exercise.bodyWeightPercentage!! / 100)
                        SimpleSet(set.getWeight(relativeBodyWeight), set.reps)
                    }

                    is WeightSet -> SimpleSet(set.weight, set.reps)
                    else -> throw IllegalStateException("Unknown set type encountered after filtering.")
                }
            }
        if (previousSets.isEmpty()) {
            return null
        }

        val repsRange = IntRange(exercise.minReps, exercise.maxReps)
        val baseAvailableWeights = when (exercise.exerciseType) {
            ExerciseType.WEIGHT -> {
                val equipment = exercise.equipmentId?.let(getEquipmentById)
                if (equipment != null && !weightsByEquipment.containsKey(equipment.id)) {
                    weightsByEquipment[equipment.id] = equipment.getWeightsCombinations()
                }
                exercise.equipmentId?.let { getWeightByEquipment(getEquipmentById(it)) } ?: emptySet()
            }

            ExerciseType.BODY_WEIGHT -> {
                val relativeBodyWeight = bodyWeightKg * (exercise.bodyWeightPercentage!! / 100)
                (exercise.equipmentId?.let {
                    getWeightByEquipment(getEquipmentById(it)).map { value -> relativeBodyWeight + value }.toSet()
                } ?: emptySet()) + setOf(relativeBodyWeight)
            }

            else -> throw IllegalArgumentException("Unknown exercise type")
        }
        val sessionDecision = computeSessionDecision(exercise)
        val setHistories = setHistoryDao().getSetHistoriesByExerciseId(exercise.id)
        val workoutHistoryIds = setHistories.mapNotNull { it.workoutHistoryId }.toSet()
        val workoutHistories = workoutHistoryDao().getAllWorkoutHistories()
            .filter { it.id in workoutHistoryIds && it.isNormallyCompleted() }
            .associateBy { it.id }
        val exerciseProgressions = exerciseSessionProgressionDao().getByExerciseId(exercise.id)
        val progressionStatesByWorkoutHistoryId = exerciseProgressions
            .filter { it.workoutHistoryId in workoutHistoryIds }
            .associate { it.workoutHistoryId to it.progressionState }
        // Prefer equipment from historical snapshot so plateau detection uses the same weight system as past sessions.
        val equipmentIdForPlateau = setHistories.maxByOrNull { it.executionSequence?.toLong() ?: 0L }?.equipmentIdSnapshot
            ?: exercise.equipmentId
        val equipment = equipmentIdForPlateau?.let(getEquipmentById)
        val (isPlateau, _, reason) = PlateauDetectionHelper.detectPlateauFromHistories(
            setHistories = setHistories,
            workoutHistories = workoutHistories,
            progressionStatesByWorkoutHistoryId = progressionStatesByWorkoutHistoryId,
            equipment = equipment
        )
        plateauReasonByExerciseId[exercise.id] = if (isPlateau) reason else null

        val previousVolume = previousSets.sumOf { it.weight * it.reps }
        val availableWeights = baseAvailableWeights.toSet()
        val exerciseProgression = when (sessionDecision.progressionState) {
            ProgressionState.DELOAD -> DoubleProgressionHelper.planDeloadSession(
                previousSets = previousSets,
                availableWeights = availableWeights,
                repsRange = repsRange,
                options = workoutStoreProvider()
                    .resolveDeloadConfig(exercise)
                    .let {
                        DoubleProgressionHelper.DeloadOptions(
                            weightFactor = it.weightFactor,
                            repsDrop = it.repsDrop,
                            cutSetsTo = it.cutSetsTo
                        )
                    }
            )

            ProgressionState.RETRY -> DoubleProgressionHelper.Plan(
                sets = previousSets,
                previousVolume = previousVolume,
                newVolume = previousVolume
            )

            ProgressionState.PROGRESS -> {
                val jumpPolicy = DoubleProgressionHelper.LoadJumpPolicy(
                    defaultPct = exercise.loadJumpDefaultPct ?: 0.025,
                    maxPct = exercise.loadJumpMaxPct ?: 0.5,
                    overcapUntil = exercise.loadJumpOvercapUntil ?: 2
                )
                DoubleProgressionHelper.planNextSession(
                    previousSets = previousSets,
                    availableWeights = availableWeights,
                    repsRange = repsRange,
                    jumpPolicy = jumpPolicy
                )
            }

            else -> throw IllegalStateException("Unknown progression state")
        }
        val progressIncrease = if (exerciseProgression.previousVolume == 0.0) {
            0.0
        } else {
            ((exerciseProgression.newVolume - exerciseProgression.previousVolume) / exerciseProgression.previousVolume) * 100
        }
        Log.d(
            "WorkoutViewModel",
            "${exercise.name}: ${exerciseProgression.previousVolume.round(2)} -> ${exerciseProgression.newVolume.round(2)} (${if (progressIncrease > 0) "+" else ""}${progressIncrease.round(2)}%)"
        )
        val couldNotFindProgression =
            sessionDecision.progressionState == ProgressionState.PROGRESS &&
                exerciseProgression.previousVolume.round(2) == exerciseProgression.newVolume.round(2)
        val progressionState = if (couldNotFindProgression) {
            ProgressionState.FAILED
        } else {
            sessionDecision.progressionState
        }
        return exerciseProgression to progressionState
    }
}
