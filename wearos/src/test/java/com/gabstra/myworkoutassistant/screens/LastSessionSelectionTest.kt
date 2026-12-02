package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class LastSessionSelectionTest {

    private val globalId: UUID = UUID.fromString("11111111-1111-1111-1111-111111111111")
    private val currentWorkoutId: UUID = UUID.fromString("22222222-2222-2222-2222-222222222222")
    private val previousWorkoutId: UUID = UUID.fromString("33333333-3333-3333-3333-333333333333")
    private val exerciseId: UUID = UUID.fromString("44444444-4444-4444-4444-444444444444")

    @Test
    fun `selects most recent completed session for same logical workout only`() {
        val older = history(
            id = UUID.fromString("aaaaaaaa-0000-0000-0000-000000000001"),
            workoutId = previousWorkoutId,
            date = LocalDate.of(2026, 11, 20),
        )
        val inProgress = history(
            id = UUID.fromString("aaaaaaaa-0000-0000-0000-000000000002"),
            workoutId = currentWorkoutId,
            date = LocalDate.of(2026, 11, 25),
            isDone = false,
        )
        val otherWorkout = history(
            id = UUID.fromString("aaaaaaaa-0000-0000-0000-000000000003"),
            workoutId = currentWorkoutId,
            globalId = UUID.randomUUID(),
            date = LocalDate.of(2026, 11, 26),
        )
        val latest = history(
            id = UUID.fromString("aaaaaaaa-0000-0000-0000-000000000004"),
            workoutId = currentWorkoutId,
            date = LocalDate.of(2026, 11, 24),
        )

        val selected = selectLastCompletedSession(
            histories = listOf(older, inProgress, otherWorkout, latest),
            workoutGlobalId = globalId,
        )

        assertSame(latest, selected)
    }

    @Test
    fun `excludes the active session id even when it is marked completed`() {
        val active = history(
            id = UUID.fromString("aaaaaaaa-0000-0000-0000-000000000010"),
            workoutId = currentWorkoutId,
            date = LocalDate.of(2026, 11, 24),
        )

        val selected = selectLastCompletedSession(
            histories = listOf(active),
            workoutGlobalId = globalId,
            currentWorkoutHistoryId = active.id,
        )

        assertNull(selected)
    }

    @Test
    fun `returns empty state basis when no completed session exists`() {
        val selected = selectLastCompletedSession(
            histories = emptyList(),
            workoutGlobalId = globalId,
        )

        assertNull(selected)
        assertTrue(
            matchSetHistoriesToStates(
                exerciseId = exerciseId,
                orderedSetIds = listOf(UUID.randomUUID()),
                histories = emptyList(),
            ).isEmpty()
        )
    }

    @Test
    fun `maps stored sets by id first and order for changed ids`() {
        val firstSetId = UUID.randomUUID()
        val secondSetId = UUID.randomUUID()
        val thirdSetId = UUID.randomUUID()
        val restSetId = UUID.randomUUID()

        val first = setHistory(firstSetId, UUID.randomUUID(), 0u, reps = 8)
        val third = setHistory(thirdSetId, UUID.randomUUID(), 2u, reps = 10)
        val renamedSecond = setHistory(secondSetId, UUID.randomUUID(), 1u, reps = 9)
        val rest = setHistory(
            setId = restSetId,
            id = UUID.randomUUID(),
            sequence = 1u,
            reps = 0,
            data = RestSetData(90, 90),
        )
        val otherExercise = setHistory(
            setId = UUID.randomUUID(),
            id = UUID.randomUUID(),
            sequence = 0u,
            reps = 100,
            exercise = UUID.randomUUID(),
        )

        val assignments = matchSetHistoriesToStates(
            exerciseId = exerciseId,
            orderedSetIds = listOf(firstSetId, secondSetId, thirdSetId),
            histories = listOf(third, renamedSecond, rest, first, otherExercise),
        )

        assertSame(first, assignments[firstSetId])
        assertEquals(renamedSecond.id, assignments[secondSetId]?.id)
        assertSame(third, assignments[thirdSetId])
        assertNull(assignments[restSetId])
        assertEquals(3, assignments.size)
    }

    @Test
    fun `recorded substitution name wins over template name`() {
        val exercise = exercise(name = "Prescribed Press")
        val substitution = setHistory(
            setId = UUID.randomUUID(),
            id = UUID.randomUUID(),
            sequence = 0u,
            reps = 8,
            nameSnapshot = "Substituted Press",
        )

        assertEquals(
            "Substituted Press",
            resolveExerciseDisplayName(exercise, listOf(substitution)),
        )
        assertEquals(
            "Prescribed Press",
            resolveExerciseDisplayName(exercise, emptyList()),
        )
    }

    @Test
    fun `prefers recorded workout version and falls back when unavailable`() {
        val recorded = workout(previousWorkoutId, "Recorded")
        val current = workout(currentWorkoutId, "Current")
        val history = history(
            id = UUID.randomUUID(),
            workoutId = previousWorkoutId,
            date = LocalDate.of(2026, 11, 20),
        )

        assertSame(
            recorded,
            resolveLastSessionWorkout(history, listOf(recorded, current), current),
        )
        assertSame(
            current,
            resolveLastSessionWorkout(history, listOf(current), current),
        )
    }

    private fun setHistory(
        setId: UUID,
        id: UUID,
        sequence: UInt,
        reps: Int,
        exercise: UUID = exerciseId,
        nameSnapshot: String? = null,
        data: com.gabstra.myworkoutassistant.shared.setdata.SetData =
            WeightSetData(reps, 60.0, reps * 60.0, SetSubCategory.WorkSet),
    ): SetHistory = SetHistory(
        id = id,
        workoutHistoryId = UUID.randomUUID(),
        exerciseId = exercise,
        setId = setId,
        order = sequence,
        startTime = LocalDateTime.of(2026, 11, 20, 18, 0).plusMinutes(sequence.toLong()),
        endTime = LocalDateTime.of(2026, 11, 20, 18, 1).plusMinutes(sequence.toLong()),
        setData = data,
        skipped = false,
        executionSequence = sequence,
        exerciseNameSnapshot = nameSnapshot,
    )

    private fun history(
        id: UUID,
        workoutId: UUID,
        date: LocalDate,
        globalId: UUID = this.globalId,
        isDone: Boolean = true,
    ): WorkoutHistory = WorkoutHistory(
        id = id,
        workoutId = workoutId,
        date = date,
        time = LocalTime.NOON,
        startTime = LocalDateTime.of(date, LocalTime.NOON),
        duration = 30,
        heartBeatRecords = emptyList(),
        isDone = isDone,
        hasBeenSentToHealth = false,
        globalId = globalId,
        endReason = WorkoutSessionEndReason.COMPLETED,
    )

    private fun workout(id: UUID, name: String): Workout = Workout(
        id = id,
        name = name,
        description = "",
        workoutComponents = listOf(exercise(name = name)),
        order = 0,
        enabled = true,
        heartRateSource = HeartRateSource.WATCH_SENSOR,
        creationDate = LocalDate.of(2026, 11, 1),
        isActive = true,
        globalId = globalId,
        type = 0,
    )

    private fun exercise(name: String): Exercise = Exercise(
        id = exerciseId,
        enabled = true,
        name = name,
        notes = "",
        sets = listOf(WeightSet(UUID.randomUUID(), reps = 8, weight = 60.0)),
        exerciseType = ExerciseType.WEIGHT,
        minReps = 8,
        maxReps = 12,
        lowerBoundMaxHRPercent = null,
        upperBoundMaxHRPercent = null,
        equipmentId = null,
        bodyWeightPercentage = null,
    )
}
