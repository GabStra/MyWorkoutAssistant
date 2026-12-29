package com.gabstra.myworkoutassistant.shared.running

import java.util.Locale
import kotlin.math.roundToLong

private val DistanceUnit.kilometersPerUnit: Double
    get() = if (this == DistanceUnit.MILES) 1.609344 else 1.0

/** Pace inputs and display use the selected unit, stored prescriptions always use seconds/km. */
fun formatRunningPace(secondsPerKilometer: Double, unit: DistanceUnit): String {
    val total = (secondsPerKilometer * unit.kilometersPerUnit).roundToLong()
    return "%02d:%02d".format(Locale.ROOT, total / 60, total % 60)
}

private val pacePattern = Regex("([0-9]+):([0-5][0-9])")

fun parseRunningPace(text: String, unit: DistanceUnit): Double? {
    val match = pacePattern.matchEntire(text.trim()) ?: return null
    val minutes = match.groupValues[1].toIntOrNull() ?: return null
    val seconds = minutes * 60.0 + match.groupValues[2].toInt()
    return seconds.takeIf { it > 0.0 }?.div(unit.kilometersPerUnit)
}
