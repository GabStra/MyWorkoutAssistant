package com.gabstra.myworkoutassistant.shared.setdata

data class WeightSetData (
    val actualReps: Int,
    val actualWeight: Double,
    val volume: Double,
    val subCategory: SetSubCategory = SetSubCategory.WorkSet,
    val calibrationRIR: Double? = null,
    val autoRegulationRIR: Double? = null,
    val alternatingLoad: AlternatingLoad? = null
) : SetData() {
    fun getWeight(): Double {
        return actualWeight
    }

    val performedReps: Long get() = alternatingLoad.performedReps(actualReps)

    fun calculateVolume(): Double = alternatingLoad.movementLoad(actualWeight) * performedReps
}