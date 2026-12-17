package com.gabstra.myworkoutassistant.shared.setdata

import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode

/** Snapshot the load convention with the log, not the mutable exercise library.
 * Null retains ordinary, separately executed and legacy set semantics.
 */
enum class AlternatingLoad { PER_MOVEMENT, PAIR_TOTAL }

internal fun AlternatingLoad?.performedReps(loggedReps: Int): Long =
    loggedReps.toLong() * if (this == null) 1 else 2

internal fun AlternatingLoad?.movementLoad(external: Double, body: Double = 0.0): Double =
    body + if (this == AlternatingLoad.PAIR_TOTAL) external / 2 else external

/** Bind at assembly and again on save, including restored sessions and equipment edits.
 * Never change actualReps or the load used by progression.
 */
internal fun SetData.withVolumeContext(exercise: Exercise?, equipmentType: EquipmentType?): SetData {
    if (exercise == null) return this
    val alternating = exercise.effectiveRepCountingMode == RepCountingMode.PER_SIDE &&
        !exercise.hasPairedSideExecution
    fun basis(previous: AlternatingLoad?) = when {
        !alternating -> null
        equipmentType == EquipmentType.DUMBBELLS -> AlternatingLoad.PAIR_TOTAL
        equipmentType == null && previous != null -> previous
        else -> AlternatingLoad.PER_MOVEMENT
    }
    return when (this) {
        is WeightSetData -> if (!alternating && alternatingLoad == null) this else
            copy(alternatingLoad = basis(alternatingLoad)).let { it.copy(volume = it.calculateVolume()) }
        is BodyWeightSetData -> if (!alternating && alternatingLoad == null) this else
            copy(alternatingLoad = basis(alternatingLoad)).let { it.copy(volume = it.calculateVolume()) }
        else -> this
    }
}
