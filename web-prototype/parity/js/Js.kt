@file:OptIn(kotlin.js.ExperimentalJsExport::class)

package web

@JsExport
fun nextSessionJs(weights: Array<Double>, reps: Array<Int>, available: Array<Double>, bottom: Int, top: Int): String =
    nextSession(weights, reps, available, bottom, top)

@JsExport
fun plateStepsJs(plates: Array<Double>, targets: Array<Double>, barWeight: Double): Array<String> =
    plateSteps(plates, targets, barWeight)

@JsExport
fun parityOutput(): String = parity.scenarios()
