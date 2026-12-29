package parity

import web.nextSession
import web.plateSteps

/** Deterministic inputs run on JVM and JS; the two outputs must be identical. */
fun scenarios(): String {
    var seed = 7
    fun next(bound: Int): Int {
        seed = (seed * 75 + 74) % 65537
        return seed % bound
    }
    // Kotlin/JS prints 20.0 as "20"; compare values, not formatting.
    fun String.normalized() = replace(Regex("\\.0(?!\\d)"), "")
    val lines = StringBuilder()
    val available = Array(60) { 2.5 * (it + 1) }
    repeat(500) {
        val count = 1 + next(5)
        val weights = Array(count) { 2.5 * (4 + next(20)) }
        val reps = Array(count) { next(16) }
        val bottom = 4 + next(8)
        lines.appendLine(nextSession(weights, reps, available, bottom, bottom + next(5)).normalized())
    }
    val plates = arrayOf(20.0, 20.0, 15.0, 15.0, 10.0, 10.0, 5.0, 5.0, 2.5, 2.5, 1.25, 1.25)
    repeat(50) {
        val targets = Array(4) { 20.0 + 5.0 * next(15) }
        lines.appendLine(plateSteps(plates, targets, 20.0).joinToString("|").normalized())
    }
    return lines.toString()
}
