package com.gabstra.myworkoutassistant.shared.workout.session

import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.LoadHistoryPolicy
import java.util.UUID

internal fun SetData.withLastWorkingLoad(set: Set, history: SetHistory): SetData? = when {
    this is WeightSetData && set is WeightSet && history.setData is WeightSetData ->
        copy(actualWeight = history.setData.actualWeight).let { it.copy(volume = it.calculateVolume()) }
    this is BodyWeightSetData && set is BodyWeightSet && history.setData is BodyWeightSetData ->
        copy(additionalWeight = history.setData.additionalWeight).let { it.copy(volume = it.calculateVolume()) }
    else -> null
}

internal fun Set.withLastWorkingLoad(history: SetHistory): Set = when {
    this is WeightSet && history.setData is WeightSetData ->
        copy(weight = history.setData.actualWeight)
    this is BodyWeightSet && history.setData is BodyWeightSetData ->
        copy(additionalWeight = history.setData.additionalWeight)
    else -> this
}

internal fun Exercise.withLastWorkingLoads(historyBySetId: Map<UUID, SetHistory>): Exercise = copy(
    sets = sets.map { set -> historyBySetId[set.id]?.let(set::withLastWorkingLoad) ?: set }
)

internal fun Exercise.withHistoryPolicyLoads(
    historyBySetId: Map<UUID, SetHistory>,
    nativeWeeklyProgression: Boolean = false,
): Exercise {
    if (loadHistoryPolicy != LoadHistoryPolicy.LAST_WORKING_LOAD) return this
    if (!requiresLoadCalibration) return withLastWorkingLoads(historyBySetId)
    if (!nativeWeeklyProgression || recurringExerciseId == null) return this

    // A linked occurrence can reuse a calibrated load only when every work set is covered.
    val work = sets.filter(WorkoutExecutableSets::isExecutableWorkSet)
    if (work.isEmpty() || !work.all { set ->
            val row = historyBySetId[set.id] ?: return@all false
            !row.skipped && when (val data = row.setData) {
                is WeightSetData -> set is WeightSet && data.actualWeight.isFinite() && data.actualWeight > 0
                is BodyWeightSetData -> set is BodyWeightSet && data.getWeight().isFinite() && data.getWeight() > 0
                else -> false
            }
        }
    ) return this
    return withLastWorkingLoads(historyBySetId).copy(requiresLoadCalibration = false)
}
