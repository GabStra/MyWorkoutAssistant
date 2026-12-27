package com.gabstra.myworkoutassistant.shared.utils

import android.util.Log
import com.gabstra.myworkoutassistant.shared.ExerciseCategory
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Equipment
import com.gabstra.myworkoutassistant.shared.equipments.EquipmentType
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlin.math.abs

object WarmupPlanner {
    private const val TAG = "WarmupPlanner"
    private const val EPS = 1e-9

    private data class WarmupStep(
        val targetFraction: Double,
        val reps: Int,
    )

    // Low-volume, lift-specific preparation (PMID 39593476, PMCID PMC7558980).
    // The exact fractions, rep caps and rests are app defaults, not validated cutoffs.
    // Scheduled prior exercises can include unperformed superset partners.
    private fun resolveWarmupSteps(
        workReps: Int,
        maxWarmups: Int,
        exercise: Exercise,
        equipment: Equipment?,
    ): List<WarmupStep> {
        val steps = when (exercise.exerciseCategory) {
            ExerciseCategory.HEAVY_COMPOUND -> when {
                workReps <= 5 -> {
                    val primer = WarmupStep(0.85, 1)
                    val middle = WarmupStep(0.60, 3)
                    when (maxWarmups) {
                        2 -> listOf(middle, primer)
                        3 -> listOf(WarmupStep(0.40, 5), middle, primer)
                        else -> listOf(WarmupStep(0.40, 5), middle, WarmupStep(0.75, 2), primer)
                    }
                }
                workReps <= 10 -> listOf(WarmupStep(0.40, 5), WarmupStep(0.60, 3), WarmupStep(0.80, 1))
                else -> listOf(WarmupStep(0.45, 5), WarmupStep(0.70, 3))
            }
            ExerciseCategory.MODERATE_COMPOUND -> listOf(WarmupStep(0.50, 5), WarmupStep(0.75, 2))
            ExerciseCategory.ISOLATION -> listOf(WarmupStep(0.60, 5))
            null -> {
                // Preserve the shorter legacy profile for uncategorized machines and dumbbells.
                val short = workReps >= 8 || equipment?.type in setOf(
                    EquipmentType.MACHINE, EquipmentType.DUMBBELL, EquipmentType.DUMBBELLS
                )
                if (short) listOf(WarmupStep(0.50, 5), WarmupStep(0.70, 2))
                else listOf(WarmupStep(0.0, 6), WarmupStep(0.50, 3), WarmupStep(0.75, 1))
            }
        }
        return capPreservingLast(steps, maxWarmups)
    }

    fun restSeconds(total: Double, workWeight: Double, workReps: Int, isLast: Boolean): Int {
        val fraction = total / workWeight
        return when {
            isLast && workReps <= 5 && fraction >= 0.75 -> 120
            isLast && fraction >= 0.75 -> 90
            fraction >= 0.55 -> 60
            else -> 45
        }
    }

    // Apply after rounding and plate optimization, including when several steps hit the same load.
    private fun guardedSet(total: Double, reps: Int, workWeight: Double): Pair<Double, Int>? {
        val fraction = total / workWeight
        val limit = when {
            total <= 0.0 || fraction > 0.90 + EPS -> return null
            fraction >= 0.80 -> 1
            fraction >= 0.70 -> 3
            fraction >= 0.65 -> 4
            else -> reps
        }
        return total to minOf(reps, limit)
    }

    private fun capPreservingLast(
        steps: List<WarmupStep>,
        maxWarmups: Int,
    ): List<WarmupStep> {
        if (maxWarmups <= 0) return emptyList()
        if (steps.size <= maxWarmups) return steps
        if (maxWarmups == 1) return listOf(steps.last())

        return steps.take(maxWarmups - 1) + steps.last()
    }

    /** All loads include the bar or effective body weight. Fractions use the full work load. */
    fun buildWarmupSets(
        availableTotals: Collection<Double>,
        workWeight: Double,
        workReps: Int,
        exercise: Exercise,
        priorExercises: List<Exercise>,
        equipment: Equipment?,
        maxWarmups: Int = 4,
        baseAnchorTotal: Double? = null,
        convenienceStepKgTotal: Double? = null,
    ): List<Pair<Double, Int>> {
        if (availableTotals.isEmpty()) return emptyList()

        val choicesRaw = availableTotals
            .filter { it < workWeight }
            .distinct()
            .sorted()
        if (choicesRaw.isEmpty()) return emptyList()

        val anchor = baseAnchorTotal ?: choicesRaw.first()

        // Optional barbell-style convenience filter (e.g., 5 kg total jumps)
        val choices = if (convenienceStepKgTotal != null && convenienceStepKgTotal > 0.0) {
            val tol = 0.125 // kg tolerance for float rounding
            val filtered = choicesRaw.filter { isMultipleOfStep(anchor, it, convenienceStepKgTotal, tol) }
            if (filtered.size >= 2) filtered else choicesRaw // fall back if too aggressive
        } else {
            choicesRaw
        }

        val steps = resolveWarmupSteps(workReps, maxWarmups, exercise, equipment)
        if (steps.isEmpty()) return emptyList()

        // With small added loads, rehearse unloaded once instead of doing near-work doubles.
        val minimum = choices.first()
        if (exercise.exerciseType == ExerciseType.BODY_WEIGHT && minimum > 0.90 * workWeight) {
            return if (workReps > 1) listOf(minimum to 1) else emptyList()
        }

        return steps.mapNotNull { step ->
            val total = floorToChoice(choices, workWeight * step.targetFraction) ?: minimum
            guardedSet(total, step.reps, workWeight)
        }.dedupeAdjacentWarmupTotals()
    }

    private fun isMultipleOfStep(anchor: Double, value: Double, step: Double, tol: Double): Boolean {
        val diff = value - anchor
        if (diff < -tol) return false
        val rem = diff % step
        return abs(rem) <= tol || abs(rem - step) <= tol
    }

    private fun floorToChoice(choices: List<Double>, target: Double): Double? {
        var lo = 0
        var hi = choices.lastIndex
        var ans: Double? = null
        while (lo <= hi) {
            val mid = (lo + hi) ushr 1
            val v = choices[mid]
            if (v <= target) { ans = v; lo = mid + 1 } else hi = mid - 1
        }
        return ans
    }

    /**
     * Barbell-specific warm-up planner that optimizes weights to minimize plate changes
     * while staying close to desired work weight percentages.
     *
     * This function combines the percentage-based warm-up planning with plate change optimization
     * specifically for barbell exercises. It uses the new optimizeWeightsForPercentages method
     * which provides two-phase optimization (add-only first, then fallback).
     *
     * @param availableTotals Feasible totals for the barbell (including bar weight), sorted
     * @param workWeight Planned working total (bar + plates)
     * @param workReps Target reps of the working set
     * @param barbell The barbell equipment instance
     * @param exercise The exercise for which warmups are being generated
     * @param priorExercises List of exercises that appeared before this one in the workout
     * @param initialSetup List of plates already on one side of the bar before the first set
     * @param maxWarmups Maximum number of warm-up sets to generate
     * @param baseAnchorTotal Anchor to compute convenience steps from (e.g., 20.0 empty bar)
     * @param convenienceStepKgTotal If set (e.g., 5.0 for barbells = 2.5/side), keep only totals aligned to this step
     * @param additionalWorkWeights Optional list of known work weights after the first (e.g. set 2, set 3). The optimizer minimizes plate changes across warmups → workWeight → additionalWorkWeights.
     * @return List of optimized warm-up sets as (weight, reps) pairs
     */
    fun buildWarmupSetsForBarbell(
        availableTotals: Collection<Double>,
        workWeight: Double,
        workReps: Int,
        barbell: Barbell,
        exercise: Exercise,
        priorExercises: List<Exercise>,
        initialSetup: List<Double> = emptyList(),
        maxWarmups: Int = 4,
        baseAnchorTotal: Double? = null,
        convenienceStepKgTotal: Double? = null,
        additionalWorkWeights: List<Double> = emptyList(),
    ): List<Pair<Double, Int>> {
        require(barbell.barWeight.isFinite() && barbell.barWeight >= 0.0) { "Invalid bar weight" }
        val workWeights = listOf(workWeight) + additionalWorkWeights
        require(workWeights.all { weight ->
            weight.isFinite() && weight > 0.0 && weight >= barbell.barWeight &&
                availableTotals.any { abs(it - weight) < EPS }
        }) { "Work weights must be achievable barbell totals" }
        if (workWeight == barbell.barWeight) return emptyList()

        val steps = resolveWarmupSteps(workReps, maxWarmups, exercise, barbell)
        if (steps.isEmpty()) return emptyList()

        // Filter out 0.0 (empty bar) to get work weight percentages
        val workWeightPercentages = steps
            .filter { it.targetFraction > EPS }
            .map { it.targetFraction }

        // Try using the new optimizeWeightsForPercentages method
        try {
            if (workWeightPercentages.isNotEmpty()) {
                val optimizedWeights = PlateCalculator.optimizeWeightsForPercentages(
                    workWeight = workWeight,
                    weightPercentages = workWeightPercentages,
                    barbell = barbell,
                    initialPlates = initialSetup,
                    toleranceBandPercent = 0.05,
                    additionalWorkWeights = additionalWorkWeights
                )

                // Check if we got valid results
                if (optimizedWeights.isNotEmpty() && optimizedWeights.size == workWeightPercentages.size) {
                    // Map optimized weights back to (weight, reps) pairs using fixed reps
                    val optimizedWarmups = mutableListOf<Pair<Double, Int>>()

                    // Handle empty bar (0.0 percentage) if it was in the original profile
                    var weightIndex = 0

                    for (step in steps) {
                        if (abs(step.targetFraction) < EPS) {
                            // Empty bar - use bar weight only
                            optimizedWarmups.add(barbell.barWeight to step.reps)
                        } else {
                            // Use optimized weight
                            if (weightIndex < optimizedWeights.size) {
                                optimizedWarmups.add(optimizedWeights[weightIndex] to step.reps)
                                weightIndex++
                            }
                        }
                    }

                    val warmups = optimizedWarmups
                        .mapNotNull { (weight, reps) -> guardedSet(weight, reps, workWeight) }
                        .dedupeAdjacentWarmupTotals()
                        .take(maxWarmups.coerceAtLeast(0))
                    if (warmups.isEmpty() && barbell.barWeight > 0.90 * workWeight) return emptyList()
                    if (warmups.isNotEmpty() &&
                        warmups.all { (weight, _) -> availableTotals.any { abs(it - weight) < EPS } } &&
                        warmups.zipWithNext().all { (previous, next) -> previous.first < next.first }
                    ) {
                        return warmups
                    }
                    Log.w(TAG, "Plate optimization produced no feasible progressive warm-up ramp")
                }
            }
        } catch (e: IllegalArgumentException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Plate optimization failed; using feasible warm-up ramp", e)
        }

        return buildWarmupSets(
            availableTotals = availableTotals,
            workWeight = workWeight,
            workReps = workReps,
            exercise = exercise,
            priorExercises = priorExercises,
            equipment = barbell,
            maxWarmups = maxWarmups,
            baseAnchorTotal = baseAnchorTotal,
            convenienceStepKgTotal = convenienceStepKgTotal,
        )
    }

    private fun List<Pair<Double, Int>>.dedupeAdjacentWarmupTotals(): List<Pair<Double, Int>> {
        if (isEmpty()) return emptyList()

        val deduped = mutableListOf<Pair<Double, Int>>()
        for (warmup in this) {
            val previous = deduped.lastOrNull()
            if (previous != null && abs(previous.first - warmup.first) < EPS) {
                continue
            }
            deduped.add(warmup)
        }
        return deduped
    }
}
