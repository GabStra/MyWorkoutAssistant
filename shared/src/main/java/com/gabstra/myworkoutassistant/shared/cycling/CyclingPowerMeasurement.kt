package com.gabstra.myworkoutassistant.shared.cycling

/** Bluetooth SIG Cycling Power Measurement (0x2A63), not a heart-rate measurement. */
data class CyclingPowerMeasurement(
    val watts: Int,
    val pedalBalancePercent: Float?,
    val balanceIsLeft: Boolean,
    val crankRevolutions: Int?,
    val crankEventTicks: Int?,
) {
    val leftBalancePercent: Float?
        get() = pedalBalancePercent.takeIf { balanceIsLeft }

    companion object {
        /** Reject truncated optional fields, even when they are not consumed by this app. */
        fun decode(bytes: ByteArray): CyclingPowerMeasurement? {
            if (bytes.size < 4) return null
            fun u16(offset: Int) =
                (bytes[offset].toInt() and 255) or ((bytes[offset + 1].toInt() and 255) shl 8)
            val flags = u16(0)
            val lengths = mapOf(0 to 1, 2 to 2, 4 to 6, 5 to 4, 6 to 4, 7 to 4,
                8 to 3, 9 to 2, 10 to 2, 11 to 2)
            val required = 4 + lengths.entries.sumOf { (bit, size) ->
                if (flags and (1 shl bit) != 0) size else 0
            }
            if (bytes.size < required) return null
            var offset = 4
            val balance = if (flags and 1 != 0) {
                ((bytes[offset++].toInt() and 255) / 2f).takeIf { it <= 100f }
            } else null
            if (flags and 4 != 0) offset += 2
            if (flags and 16 != 0) offset += 6
            val crank = if (flags and 32 != 0) u16(offset) else null
            val ticks = if (crank != null) u16(offset + 2) else null
            return CyclingPowerMeasurement(u16(2).toShort().toInt(), balance,
                flags and 2 != 0, crank, ticks)
        }
    }
}

/**
 * Cadence from successive crank events (1/1024 s), with 16-bit rollover.
 * Only distinct crank events advance the baseline. Power notifications can arrive
 * between revolutions or omit the optional crank fields altogether.
 */
class CyclingCadenceTracker {
    private var previous: CyclingPowerMeasurement? = null
    private var previousAtMs = 0L

    fun reset() {
        previous = null
        previousAtMs = 0
    }

    fun update(measurement: CyclingPowerMeasurement, elapsedMs: Long): Float? {
        val revolutions = measurement.crankRevolutions ?: return null
        val ticks = measurement.crankEventTicks ?: return null
        val old = previous
        if (old?.crankRevolutions == revolutions && old.crankEventTicks == ticks) return null
        val gap = elapsedMs - previousAtMs
        previous = measurement
        previousAtMs = elapsedMs
        val oldRevolutions = old?.crankRevolutions ?: return null
        val oldTicks = old.crankEventTicks ?: return null
        if (gap !in 0..30_000) return null
        val deltaTicks = (ticks - oldTicks) and 0xffff
        val deltaRevolutions = (revolutions - oldRevolutions) and 0xffff
        if (deltaTicks == 0 || deltaRevolutions == 0) return null
        return (deltaRevolutions * 60f * 1024f / deltaTicks).takeIf { it <= 300f }
    }
}

data class CyclingPowerReading(
    val measurement: CyclingPowerMeasurement,
    val cadenceRpm: Float?,
    val epochTimeMs: Long,
    val elapsedRealtimeNanos: Long,
)
