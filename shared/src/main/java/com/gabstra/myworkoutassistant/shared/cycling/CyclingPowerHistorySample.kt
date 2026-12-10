package com.gabstra.myworkoutassistant.shared.cycling

import java.util.UUID

/** A received power-meter measurement; absent optional measurements remain null. */
data class CyclingPowerHistorySample(
    val epochTimeMs: Long,
    val watts: Int,
    val cadenceRpm: Float?,
    val leftBalancePercent: Float?,
    val exerciseId: UUID? = null,
    val setId: UUID? = null,
    val segmentId: UUID? = null,
    val elapsedRealtimeNanos: Long? = null,
)
