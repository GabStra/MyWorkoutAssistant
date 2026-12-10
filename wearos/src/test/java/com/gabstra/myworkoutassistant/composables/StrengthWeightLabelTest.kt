package com.gabstra.myworkoutassistant.composables

import org.junit.Assert.assertEquals
import org.junit.Test

class StrengthWeightLabelTest {
    @Test fun wholeWeightsAreCompactOnlyOutsideEditing() {
        assertEquals("80", strengthWeightLabel("80.00", isEditing = false))
        assertEquals("12 x 2", strengthWeightLabel("12.00 x 2", isEditing = false))
        assertEquals("12.50 x 2", strengthWeightLabel("12.50 x 2", isEditing = false))
        assertEquals("80.00", strengthWeightLabel("80.00", isEditing = true))
        assertEquals("12.00 x 2", strengthWeightLabel("12.00 x 2", isEditing = true))
        assertEquals("BW", strengthWeightLabel("BW", isEditing = false))
    }
}
