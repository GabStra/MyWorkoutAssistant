package com.gabstra.myworkoutassistant.shared.workout.assembly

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

    /**
     * Cardio/countdown exercises can still carry a legacy or imported
     * `intraSetRestInSeconds = 0`; treating that stale value as paired-side execution would
     * split a single timed set into left/right states and show a bogus side label.
     * [Exercise.hasPairedSideExecution] restricts the intent to strength exercise types.
     */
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
        return WorkoutState.Set(
            exercise.id,
            set,
            setIndex.toUInt(),
            previousSetData,
            currentSetDataState = mutableStateOf(currentSetData),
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
            equipmentId = historySet?.equipmentIdSnapshot ?: exercise.equipmentId,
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
        val secondSideSetState = setState.copy(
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
