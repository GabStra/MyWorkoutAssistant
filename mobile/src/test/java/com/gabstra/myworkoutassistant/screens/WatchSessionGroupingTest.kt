package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.calculateWorkoutStoreHash
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.util.UUID

class WatchSessionGroupingTest {

    @Test
    fun groupsActiveSessionsUnderTheirPlanAndKeepsEmptyPlans() {
        val planA = plan("Push")
        val emptyPlan = plan("Legacy day", order = -1)
        val backwards = session("Incline press", order = 1, planId = planA.id)
        val forwards = session("Panca piana", order = 0, planId = planA.id)
        val inactive = session("Retired", order = 0, planId = planA.id, isActive = false)

        val groups = buildWatchSessionGroups(
            workouts = listOf(backwards, forwards, inactive),
            plans = listOf(planA, emptyPlan),
        )

        assertEquals(listOf(emptyPlan, planA), groups.map { it.plan })
        assertTrue(groups.first().workouts.isEmpty())
        // User-authored names survive unchanged and sessions keep their configured order.
        assertEquals(
            listOf("Panca piana", "Incline press"),
            groups.last().workouts.map { it.name },
        )
        assertTrue(groups.flatMap { it.workouts }.none { it.id == inactive.id })
    }

    @Test
    fun missingReservedAndUnknownPlansFallIntoOneTrailingUngroupedSection() {
        val plan = plan("Pull")
        val reserved = plan("Unassigned", order = -10)
        val unknownPlanId = UUID.randomUUID()
        val grouped = session("Row", order = 2, planId = plan.id)
        val noPlan = session("Loose session", order = 1, planId = null)
        val reservedPlanSession = session("Legacy session", order = 0, planId = reserved.id)
        val unknownPlanSession = session("Detached session", order = 3, planId = unknownPlanId)

        val groups = buildWatchSessionGroups(
            workouts = listOf(grouped, noPlan, reservedPlanSession, unknownPlanSession),
            plans = listOf(plan, reserved),
        )

        assertEquals(listOf(plan, null), groups.map { it.plan })
        assertEquals(
            listOf("Legacy session", "Loose session", "Detached session"),
            groups.last().workouts.map { it.name },
        )
    }

    @Test
    fun togglingPreservesNullAndExplicitEmptySelections() {
        val first = UUID.randomUUID()
        val second = UUID.randomUUID()
        val allIds = setOf(first, second)

        // Null means "everything": the first toggle materializes the remaining explicit choice.
        val withoutFirst = toggleVisibleId(selectedIds = null, allIds = allIds, id = first)
        assertEquals(setOf(second), withoutFirst)

        val none = toggleVisibleId(selectedIds = setOf(first), allIds = allIds, id = first)
        // An explicit empty selection stays a Set, never collapsing back to the null "all" default.
        assertEquals(emptySet<UUID>(), none)

        val restored = toggleVisibleId(selectedIds = none, allIds = allIds, id = first)
        assertEquals(setOf(first), restored)
    }

    @Test
    fun groupedVisibilityKeepsPlanAndWorkoutsInSync() {
        val planId = UUID.randomUUID()
        val otherPlan = UUID.randomUUID()
        val first = UUID.randomUUID()
        val second = UUID.randomUUID()
        val unrelated = UUID.randomUUID()
        val plans = setOf(planId, otherPlan)
        val all = setOf(first, second, unrelated)
        val group = setOf(first, second)

        val deselected = setVisibleIds(null, all, group, false)
        assertEquals(setOf(unrelated), deselected)
        assertEquals(all, setVisibleIds(deselected, all, group, true))

        val oneLeft = setGroupedWorkoutVisibility(null, null, plans, all, planId, group, setOf(first), false)
        assertEquals(null, oneLeft.first)
        assertEquals(setOf(second, unrelated), oneLeft.second)
        val noneLeft = setGroupedWorkoutVisibility(oneLeft.first, oneLeft.second, plans, all, planId, group, setOf(second), false)
        assertEquals(setOf(otherPlan), noneLeft.first)
        assertEquals(setOf(unrelated), noneLeft.second)
        val selected = setGroupedWorkoutVisibility(noneLeft.first, noneLeft.second, plans, all, planId, group, setOf(first), true)
        assertEquals(plans, selected.first)
        assertEquals(setOf(first, unrelated), selected.second)

        // Old inconsistent state: checking one workout must not reveal other hidden workouts.
        val wholeSession = setGroupedWorkoutVisibility(setOf(otherPlan), null, plans, all, planId, group, group, true)
        assertEquals(all, wholeSession.second)
        val legacy = setGroupedWorkoutVisibility(setOf(otherPlan), null, plans, all, planId, group, setOf(first), true)
        assertEquals(plans, legacy.first)
        assertEquals(setOf(first, unrelated), legacy.second)
    }

    @Test
    fun storeFingerprintReflectsPlanAndSessionVisibility() {
        val planId = UUID.randomUUID()
        val workoutId = UUID.randomUUID()
        val base = WorkoutStore(
            workouts = emptyList(),
            equipments = emptyList(),
            accessoryEquipments = emptyList(),
            workoutPlans = emptyList(),
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
        )
        val baseHash = calculateWorkoutStoreHash(base)

        assertNotEquals(
            baseHash,
            calculateWorkoutStoreHash(base.copy(visibleWorkoutPlanIds = listOf(planId))),
        )
        assertNotEquals(
            baseHash,
            calculateWorkoutStoreHash(base.copy(visibleWorkoutIds = listOf(workoutId))),
        )
        assertNotEquals(
            calculateWorkoutStoreHash(base.copy(visibleWorkoutIds = emptyList())),
            calculateWorkoutStoreHash(base.copy(visibleWorkoutIds = null)),
        )
    }

    private fun plan(name: String, order: Int = 0) = WorkoutPlan(
        id = UUID.randomUUID(),
        name = name,
        workoutIds = emptyList(),
        order = order,
    )

    private fun session(
        name: String,
        order: Int,
        planId: UUID?,
        isActive: Boolean = true,
    ) = Workout(
        id = UUID.randomUUID(),
        name = name,
        description = "",
        workoutComponents = emptyList(),
        order = order,
        creationDate = LocalDate.of(2026, 1, 1),
        isActive = isActive,
        globalId = UUID.randomUUID(),
        type = 0,
        workoutPlanId = planId,
    )
}
