package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class TrainingAnatomyTest {
    private val anatomy = File("src/main/assets/training_anatomy.json")
        .bufferedReader().use { TrainingAnatomy.read(it) }

    @Test
    fun regionalEvidenceReplacesParentDrawingAndKeepsRolesSeparate() {
        val display = anatomy.display(
            mapOf(
                "primary" to listOf("shoulders", "deltoid_posterior", "deltoid_posterior"),
                "secondary" to listOf("deltoid_anterior", "deltoid_posterior")
            ),
            setOf(MuscleGroup.FRONT_DELTOIDS),
            null
        )
        assertEquals(setOf("deltoid_posterior"), display.primary.regions)
        assertEquals(setOf(MuscleGroup.BACK_DELTOIDS), display.primary.groups)
        assertEquals(setOf("deltoid_anterior"), display.secondary.regions)
        assertEquals(setOf(MuscleGroup.FRONT_DELTOIDS), display.secondary.groups)
    }

    @Test
    fun regionsWithSameArtworkRetainTheirOwnRolesWithoutTwoHighlights() {
        val display = anatomy.display(
            mapOf(
                "primary" to listOf("back", "latissimus_dorsi"),
                "secondary" to listOf("upper_back")
            ),
            null, null
        )
        assertTrue(display.hasMuscles)
        assertEquals(setOf("latissimus_dorsi"), display.primary.regions)
        assertEquals(setOf("upper_back"), display.secondary.regions)
        assertEquals(setOf(MuscleGroup.BACK_UPPER_BACK), display.primary.groups)
        assertTrue(display.secondary.groups.isEmpty())
    }

    @Test
    fun unknownIdsAndLegacyRecordsRetainTheirOriginalDisplayWithoutInferringRegions() {
        val primary = setOf(MuscleGroup.FRONT_DELTOIDS)
        val secondary = setOf(MuscleGroup.BACK_CALVES)
        val legacy = anatomy.display(null, primary, secondary)
        assertEquals(MuscleLayer(emptySet(), primary), legacy.primary)
        assertEquals(MuscleLayer(emptySet(), secondary), legacy.secondary)
        assertEquals(legacy, anatomy.display(mapOf("primary" to listOf("future_key")), primary, secondary))
        val broad = anatomy.display(mapOf("primary" to listOf("shoulders")), primary, secondary)
        assertEquals(MuscleLayer(setOf("shoulders"), primary), broad.primary)
        assertEquals(legacy.secondary, broad.secondary)
    }
}
