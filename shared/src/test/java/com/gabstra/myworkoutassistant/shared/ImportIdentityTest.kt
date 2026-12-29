package com.gabstra.myworkoutassistant.shared

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class ImportIdentityTest {
    private val bikeId = UUID.fromString("567028fe-e672-41af-bc6d-bb1fc3089d10")

    private fun bikeDefinition(
        name: String,
        type: ExerciseType = ExerciseType.COUNTUP,
        id: UUID = UUID.randomUUID(),
    ) = ExerciseDefinition(
        id = id,
        name = name,
        exerciseType = type,
        equipmentId = bikeId,
    )

    private fun storeWith(vararg definitions: ExerciseDefinition) = WorkoutStore(
        birthDateYear = 1990,
        weightKg = 75.0,
        progressionPercentageAmount = 2.5,
        exerciseDefinitions = definitions.toList(),
    )

    @Test
    fun `binds reordered exercise name when setup matches uniquely`() {
        val local = bikeDefinition("Seated Spin Bike Cycling")
        val incoming = bikeDefinition("Spin Bike Seated Cycling")
        val store = storeWith(local)

        val bindings = store.importDefinitionBindings(listOf(incoming))

        assertEquals(local.id, bindings[incoming.id]?.id)
    }

    @Test
    fun `does not bind reordered exercise name when tracking type differs`() {
        val local = bikeDefinition("Seated Spin Bike Cycling", type = ExerciseType.COUNTUP)
        val incoming = bikeDefinition("Spin Bike Seated Cycling", type = ExerciseType.COUNTDOWN)
        val store = storeWith(local)

        val bindings = store.importDefinitionBindings(listOf(incoming))

        assertTrue(bindings.isEmpty())
    }

    @Test
    fun `does not bind when multiple local definitions share the same token key`() {
        val first = bikeDefinition("Seated Spin Bike Cycling")
        val second = bikeDefinition("Spin Bike Seated Cycling")
        val incoming = bikeDefinition("Cycling Seated Spin Bike")
        val store = storeWith(first, second)

        val bindings = store.importDefinitionBindings(listOf(incoming))

        assertTrue(bindings.isEmpty())
    }
}
