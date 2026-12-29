@file:OptIn(ExperimentalJsExport::class)

package web

import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerMeasurement

@JsExport
fun prepareExerciseJs(input: String): String = prepareExercise(input)

@JsExport
fun calibratedWeightJs(weight: Double, rir: Double, formBreaks: Boolean, available: Array<Double>): Double =
    calibratedWeight(weight, rir, formBreaks, available)

@JsExport
fun autoRegulatedWeightJs(weight: Double, reps: Int, minReps: Int, maxReps: Int, available: Array<Double>): Double =
    autoRegulatedWeight(weight, reps, minReps, maxReps, available)

@JsExport
fun heartRateStatusJs(bpm: Int, age: Int, maxHr: Int, restingHr: Int, lowerPercent: Double, upperPercent: Double): Array<Int> =
    heartRateStatus(bpm, age, maxHr, restingHr, lowerPercent, upperPercent)

/** Watts from a Cycling Power Measurement packet, or -1 when it is malformed. */
@JsExport
fun cyclingWattsJs(packet: Array<Int>): Int =
    CyclingPowerMeasurement.decode(ByteArray(packet.size) { packet[it].toByte() })?.watts ?: -1
