package com.gabstra.myworkoutassistant.shared.workout.history

import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData

/** Which recorded sets watch and phone may correct, and how a correction is encoded. */
object CompletedSetCorrection {
    fun canEdit(row: SetHistory): Boolean =
        !row.skipped && when (val data = row.setData) {
            is WeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
            is BodyWeightSetData -> data.actualReps > 0 && data.subCategory != SetSubCategory.CalibrationPendingSet
            is EnduranceSetData -> data.hasBeenExecuted && data.endTimer > 0
            is TimedDurationSetData -> data.hasBeenExecuted && data.endTimer in 0 until data.startTimer
            else -> false
        }

    fun timedData(original: SetData, seconds: Int): SetData {
        require(seconds in 1..Int.MAX_VALUE / 1000)
        val elapsed = seconds * 1000
        if (original is EnduranceSetData) return original.copy(endTimer = elapsed)
        require(original is TimedDurationSetData)
        // Keep the countdown target for an early stop. Never encode a negative remainder.
        val start = maxOf(original.startTimer, elapsed)
        return original.copy(startTimer = start, endTimer = start - elapsed)
    }

    fun strengthData(original: SetData, reps: Int, load: Double): SetData {
        require(reps > 0 && load.isFinite())
        return when (original) {
            is WeightSetData -> {
                require(load >= 0)
                val result = original.copy(actualReps = reps, actualWeight = load)
                result.copy(volume = result.calculateVolume())
            }
            is BodyWeightSetData -> {
                val result = original.copy(actualReps = reps, additionalWeight = load)
                require(result.getWeight() >= 0)
                result.copy(volume = result.calculateVolume())
            }
            else -> error("Not a manual strength set")
        }
    }
}
