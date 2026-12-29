package web

import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.PlateCalculator
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet

/** Returns JSON [[weight,reps],...] for the next session. */
fun nextSession(weights: Array<Double>, reps: Array<Int>, available: Array<Double>, bottom: Int, top: Int): String {
    require(weights.size == reps.size)
    val previous = weights.indices.map { SimpleSet(weights[it], reps[it]) }
    val plan = DoubleProgressionHelper.planNextSession(previous, available.toSet(), bottom..top)
    return plan.sets.joinToString(",", "[", "]") { "[${it.weight},${it.reps}]" }
}

/** One line per set with the plate moves on each side of the bar. */
fun plateSteps(platesPerBothSides: Array<Double>, targets: Array<Double>, barWeight: Double): Array<String> =
    PlateCalculator.calculatePlateChanges(platesPerBothSides.toList(), targets.toList(), barWeight)
        .map { result ->
            result.change.steps.joinToString(", ") {
                (if (it.action == PlateCalculator.Companion.Action.ADD) "+" else "−") + it.weight
            }.ifEmpty { "no change" }
        }
        .toTypedArray()
