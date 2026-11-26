package com.gabstra.myworkoutassistant.shared.equipments

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EquipmentWeightValidationTest {

    @Test
    fun newEquipmentWeightRequiresFinitePositiveValueWithinCap() {
        assertTrue(isValidNewEquipmentWeight(0.5))
        assertTrue(isValidNewEquipmentWeight(20.0))
        assertTrue(isValidNewEquipmentWeight(MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG))

        assertFalse(isValidNewEquipmentWeight(null))
        assertFalse(isValidNewEquipmentWeight(0.0))
        assertFalse(isValidNewEquipmentWeight(-1.0))
        assertFalse(isValidNewEquipmentWeight(Double.NaN))
        assertFalse(isValidNewEquipmentWeight(Double.POSITIVE_INFINITY))
        assertFalse(isValidNewEquipmentWeight(Double.NEGATIVE_INFINITY))
        assertFalse(isValidNewEquipmentWeight(MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG + 0.0001))
    }

    @Test
    fun parseNewEquipmentWeightRejectsInvalidInputAndKeepsCapBoundary() {
        assertEquals(20.0, parseNewEquipmentWeight("20")!!, 0.0)
        assertEquals(MAX_INDIVIDUAL_EQUIPMENT_WEIGHT_KG, parseNewEquipmentWeight("1000")!!, 0.0)

        assertNull(parseNewEquipmentWeight(""))
        assertNull(parseNewEquipmentWeight("   "))
        assertNull(parseNewEquipmentWeight("abc"))
        assertNull(parseNewEquipmentWeight("0"))
        assertNull(parseNewEquipmentWeight("-5"))
        assertNull(parseNewEquipmentWeight("1000.1"))
        assertNull(parseNewEquipmentWeight("NaN"))
        assertNull(parseNewEquipmentWeight("Infinity"))
    }

    @Test
    fun unchangedExistingEquipmentWeightIsRecognisedForLegacyValues() {
        assertTrue(isUnchangedExistingEquipmentWeight(2_000.0, "2000.0"))
        assertTrue(isUnchangedExistingEquipmentWeight(2_000.0, "2000"))
        assertTrue(isUnchangedExistingEquipmentWeight(Double.NaN, "NaN"))
        assertTrue(isUnchangedExistingEquipmentWeight(Double.POSITIVE_INFINITY, "Infinity"))

        assertFalse(isUnchangedExistingEquipmentWeight(2_000.0, "1001"))
        assertFalse(isUnchangedExistingEquipmentWeight(null, "20"))
    }

    @Test
    fun newPlateThicknessRequiresFinitePositiveValue() {
        assertTrue(isValidNewPlateThicknessMm(0.01))
        assertTrue(isValidNewPlateThicknessMm(25.0))

        assertFalse(isValidNewPlateThicknessMm(null))
        assertFalse(isValidNewPlateThicknessMm(0.0))
        assertFalse(isValidNewPlateThicknessMm(-1.0))
        assertFalse(isValidNewPlateThicknessMm(Double.NaN))
        assertFalse(isValidNewPlateThicknessMm(Double.POSITIVE_INFINITY))
    }

    @Test
    fun parsePlateThicknessRejectsInvalidInput() {
        assertEquals(25.0, parseNewPlateThicknessMm("25")!!, 0.0)

        assertNull(parseNewPlateThicknessMm(""))
        assertNull(parseNewPlateThicknessMm("abc"))
        assertNull(parseNewPlateThicknessMm("0"))
        assertNull(parseNewPlateThicknessMm("-1"))
        assertNull(parseNewPlateThicknessMm("NaN"))
    }
}
