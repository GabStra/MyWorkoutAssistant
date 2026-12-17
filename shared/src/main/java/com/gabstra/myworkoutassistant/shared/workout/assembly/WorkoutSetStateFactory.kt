package com.gabstra.myworkoutassistant.shared.workout.assembly

import com.gabstra.myworkoutassistant.shared.setdata.withVolumeContext
import androidx.compose.runtime.mutableStateOf
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.initializeSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.workout.state.ExerciseChildItem
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import java.util.UUID

class WorkoutSetStateFactory {
    fun isWarmupSet(set: Set): Boolean = when (set) {
        is BodyWeightSet -> set.subCategory == SetSubCategory.WarmupSet
        is WeightSet -> set.subCategory == SetSubCategory.WarmupSet
        else -> false
    }

    fun isCalibrationSet(set: Set): Boolean = when (set) {
        is BodyWeightSet -> set.subCategory == SetSubCategory.CalibrationSet
        is WeightSet -> set.subCategory == SetSubCategory.CalibrationSet
        else -> false
    }

    fun isUnilateralExercise(exercise: Exercise): Boolean {
        return exercise.hasPairedSideExecution
    }

    fun buildCalibrationLoadSelectionState(
        exercise: Exercise,
        set: Set,
        setIndex: Int,
        previousSetData: SetData?,
        currentSetData: SetData,
        bodyWeightKg: Double,
        isUnilateral: Boolean,
        getEquipmentById: (UUID) -> WeightLoadedEquipment?
    ): WorkoutState.CalibrationLoadSelection {
        return WorkoutState.CalibrationLoadSelection(
            exerciseId = exercise.id,
            calibrationSet = set,
            setIndex = setIndex.toUInt(),
            previousSetData = previousSetData,
            currentSetDataState = mutableStateOf(currentSetData),
            equipmentId = exercise.equipmentId,
            lowerBoundMaxHRPercent = exercise.lowerBoundMaxHRPercent,
            upperBoundMaxHRPercent = exercise.upperBoundMaxHRPercent,
            currentBodyWeight = bodyWeightKg,
            isUnilateral = isUnilateral
        )
    }

    fun buildWorkoutSetState(
        exercise: Exercise,
        set: Set,
        setIndex: Int,
        previousSetData: SetData?,
        currentSetData: SetData,
        historicalSetData: SetData? = null,
        historySet: SetHistory?,
        plateChangeResult: PlateCalculator.Companion.PlateChangeResult?,
        exerciseInfo: ExerciseInfo?,
        progressionState: ProgressionState?,
        isWarmupSet: Boolean,
        bodyWeightKg: Double,
        isUnilateral: Boolean,
        isCalibrationSet: Boolean,
        isCalibrationManagedWorkSet: Boolean,
        isAutoRegulationWorkSet: Boolean = false,
        getEquipmentById: (UUID) -> WeightLoadedEquipment?
    ): WorkoutState.Set {
        val equipmentId = historySet?.equipmentIdSnapshot ?: exercise.equipmentId
        val liveData = currentSetData.withVolumeContext(exercise, equipmentId?.let(getEquipmentById)?.type)
        return WorkoutState.Set(
            exercise.id,
            set,
            setIndex.toUInt(),
            previousSetData,
            currentSetDataState = mutableStateOf(liveData),
            historicalSetData = historicalSetData,
            hasNoHistory = historySet == null,
            startTime = null,
            skipped = false,
            lowerBoundMaxHRPercent = exercise.lowerBoundMaxHRPercent,
            upperBoundMaxHRPercent = exercise.upperBoundMaxHRPercent,
            currentBodyWeight = bodyWeightKg,
            plateChangeResult = plateChangeResult,
            streak = exerciseInfo?.successfulSessionCounter?.toInt() ?: 0,
            progressionState = progressionState,
            isWarmupSet = isWarmupSet,
            equipmentId = equipmentId,
            isUnilateral = isUnilateral,
            isCalibrationSet = isCalibrationSet,
            isCalibrationManagedWorkSet = isCalibrationManagedWorkSet,
            isAutoRegulationWorkSet = isAutoRegulationWorkSet,
            hasBeenExecuted = when (currentSetData) {
                is TimedDurationSetData -> currentSetData.hasBeenExecuted
                is EnduranceSetData -> currentSetData.hasBeenExecuted
                else -> false
            }
        )
    }

    fun buildUnilateralSetBlock(
        exercise: Exercise,
        setState: WorkoutState.Set,
        setIndex: Int
    ): ExerciseChildItem.UnilateralSetBlock? {
        if (!isUnilateralExercise(exercise)) return null
        val restDuration = exercise.intraSetRestInSeconds ?: return null
        val firstSideSetState = setState.copy(
            isUnilateral = true,
            intraSetTotal = 2u,
            intraSetCounter = 1u
        )
        // A timer needs independent countdown, recovery and history identity on each side.
        // Strength sides intentionally share their set and load/reps.
        fun secondId() = UUID.nameUUIDFromBytes("timer-side-2:${setState.set.id}".toByteArray())
        val secondSet = when (val set = setState.set) {
            is TimedDurationSet -> set.copy(id = secondId())
            is EnduranceSet -> set.copy(id = secondId())
            else -> set
        }
        val secondSideSetState = setState.copy(
            set = secondSet,
            currentSetDataState = if (secondSet === setState.set) setState.currentSetDataState
                else mutableStateOf(initializeSetData(secondSet)),
            hasBeenExecuted = secondSet === setState.set && setState.hasBeenExecuted,
            isUnilateral = true,
            intraSetTotal = 2u,
            intraSetCounter = 2u
        )
        val childStates = mutableListOf<WorkoutState>(firstSideSetState)
        if (restDuration > 0) {
            val restSet = RestSet(UUID.randomUUID(), restDuration)
            childStates += WorkoutState.Rest(
                set = restSet,
                order = setIndex.toUInt(),
                currentSetDataState = mutableStateOf(initializeSetData(restSet)),
                nextState = secondSideSetState,
                exerciseId = exercise.id,
                isIntraSetRest = true
            )
        }
        childStates += secondSideSetState
        return ExerciseChildItem.UnilateralSetBlock(
            childStates
        )
    }
}
