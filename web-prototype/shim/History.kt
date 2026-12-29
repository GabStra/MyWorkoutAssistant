package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet

/** What a set was last done with. The app reads the same values from its database rows. */
class SetHistory(val type: String, val reps: Int, val weight: Double, val millis: Int)

/** Mirrors the app's function of the same name for the set types the website runs. */
fun applySetHistoryToProgrammedSet(set: Set, setHistory: SetHistory?): Set {
    if (setHistory == null || !set.shouldReapplyHistoryToSet) return set
    return when {
        set is WeightSet && setHistory.type == "WeightSetData" -> set.copy(weight = setHistory.weight, reps = setHistory.reps)
        set is BodyWeightSet && setHistory.type == "BodyWeightSetData" -> set.copy(additionalWeight = setHistory.weight, reps = setHistory.reps)
        set is TimedDurationSet && setHistory.type == "TimedDurationSetData" -> set.copy(timeInMillis = setHistory.millis)
        set is EnduranceSet && setHistory.type == "EnduranceSetData" -> set.copy(timeInMillis = setHistory.millis)
        else -> set
    }
}

class ExerciseSessionSnapshot(val sets: List<Set> = emptyList())
fun ExerciseSessionSnapshot.toSets(): List<Set> = sets
