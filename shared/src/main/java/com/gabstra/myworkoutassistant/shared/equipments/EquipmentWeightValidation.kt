package com.gabstra.myworkoutassistant.shared.equipments

/**
 * Practical upper bound for a single user-entered equipment weight, in kilograms.
 *
 * This applies to individual weight entries (bar weight, plate, dumbbell, machine weight, etc.),
 * not to the total load of an equipment combination. A barbell total can legitimately exceed this
 * value because the individual plates (and bar) are combined, and combinations differ per setup.
 *
 * Existing imported or previously saved equipment values are stored as-is. This cap only gates new
 * user input; editing unrelated fields of legacy equipment must not rewrite or reject its weights.
 */
const val MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG: Double = 1_000.0

/**
 * Returns true when [weight] is a usable weight for a new individual equipment entry.
 *
 * Rejects null, NaN, infinities, non-positive values and values above
 * [MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG].
 */
fun isValidNewEquipmentWeight(weight: Double?): Boolean =
    weight != null &&
        weight.isFinite() &&
        weight > 0.0 &&
        weight <= MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG

/**
 * Parses user input in kilograms and returns it only when it is valid for a new individual
 * equipment weight. Returns null for blank, non-numeric, non-finite or out-of-range input.
 */
fun parseNewEquipmentWeight(input: String): Double? =
    input.trim().toDoubleOrNull()?.takeIf(::isValidNewEquipmentWeight)

/**
 * Returns true when [input] still represents an existing equipment weight, so legacy values above
 * the cap can be saved unchanged while the user edits other fields.
 *
 * The string comparison keeps non-finite legacy values (for example `NaN` or `Infinity`) recognised
 * as unchanged; the numeric comparison accepts equivalent spellings such as `2000` vs `2000.0`.
 */
fun isUnchangedExistingEquipmentWeight(originalWeight: Double?, input: String): Boolean =
    originalWeight != null &&
        (input == originalWeight.toString() || input.trim().toDoubleOrNull() == originalWeight)

/**
 * Returns true when [thicknessMm] is a usable plate thickness for a new entry.
 *
 * Thickness is a geometric dimension, not a weight, so no 1000 kg weight cap applies here. It must
 * still be finite and positive so combination/sleeve-length checks remain meaningful.
 */
fun isValidNewPlateThicknessMm(thicknessMm: Double?): Boolean =
    thicknessMm != null && thicknessMm.isFinite() && thicknessMm > 0.0

/** Parses plate thickness input in millimetres, returning it only when valid for a new plate. */
fun parseNewPlateThicknessMm(input: String): Double? =
    input.trim().toDoubleOrNull()?.takeIf(::isValidNewPlateThicknessMm)
