package com.gabstra.myworkoutassistant.shared.cycling

/** Absolute target after any user-selected target representation has been resolved to watts. */
data class CyclingPowerTarget(val minimumWatts: Int, val maximumWatts: Int) {
    init {
        require(minimumWatts >= 0 && maximumWatts >= minimumWatts)
    }

    fun classify(watts: Int): CyclingPowerTargetStatus = when {
        watts < minimumWatts -> CyclingPowerTargetStatus.BELOW
        watts > maximumWatts -> CyclingPowerTargetStatus.ABOVE
        else -> CyclingPowerTargetStatus.IN_RANGE
    }
}

enum class CyclingPowerTargetStatus { BELOW, IN_RANGE, ABOVE }
