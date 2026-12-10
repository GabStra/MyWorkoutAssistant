package com.gabstra.myworkoutassistant.shared.sets

import java.util.UUID

data class EnduranceSet(
    override val id: UUID,
    val timeInMillis: Int,
    val autoStart:Boolean,
    val autoStop:Boolean,
    override val shouldReapplyHistoryToSet: Boolean = true,
    val targetWeight: Double? = null,
    val targetDistanceMeters: Double? = null,
    val targetCalories: Double? = null,
    override val note: String? = null,
    override val shortCue: String? = null,
    override val fullNote: String? = null
)
    : Set(id, shouldReapplyHistoryToSet)
