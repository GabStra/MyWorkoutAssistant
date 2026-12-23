package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.RepCountingMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.util.UUID

class PlanUpdateTest {
    private val equipmentId = UUID.randomUUID()
    private val curl = ExerciseDefinition(
        id = UUID.randomUUID(), name = "Biceps Curl", exerciseType = ExerciseType.WEIGHT, equipmentId = equipmentId,
    )
    private val alternating = curl.copy(
        id = UUID.randomUUID(), name = "Alternating Curl",
        movementRef = ExerciseMovementRef("alternating", "hash", "wear_skeleton_json_v1", 1),
    )
    private val entry = Exercise(
        id = UUID.randomUUID(), enabled = true, name = "Alternating Curl", nameOverride = "Alternating Curl",
        notes = "", sets = listOf(TimedDurationSet(UUID.randomUUID(), 30_000, autoStart = true, autoStop = true)),
        exerciseType = ExerciseType.WEIGHT, minReps = 5, maxReps = 8,
        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null,
        equipmentId = equipmentId, bodyWeightPercentage = null, exerciseDefinitionId = curl.id,
    )
    private val workout = Workout(
        id = UUID.randomUUID(), name = "A", description = "", workoutComponents = listOf(entry), order = 0,
        creationDate = LocalDate.of(2025, 1, 1), globalId = UUID.randomUUID(), type = 0,
    )
    private val store = WorkoutStore(
        workouts = listOf(workout), exerciseDefinitions = listOf(curl, alternating),
        birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 0.05,
    )

    private fun change(field: PlanUpdateField, from: String?, to: String?) =
        PlanUpdateChange(workout.globalId, entry.id, field, from, to)

    @Test
    fun movesEntryAndChangesSettingsKeepingEntryAndSetIds() {
        val result = store.planUpdate(
            listOf(
                change(PlanUpdateField.EXERCISE_DEFINITION, curl.id.toString(), alternating.id.toString()),
                change(PlanUpdateField.REP_COUNTING_MODE, "TOTAL", "PER_SIDE"),
                change(PlanUpdateField.AUTO_START, "true", "false"),
            )
        )

        assertTrue(result.rows.all { it.status == PlanUpdateStatus.APPLY })
        val updated = result.workouts.single().second.workoutComponents.single() as Exercise
        assertEquals(entry.id, updated.id)
        assertEquals(entry.sets.single().id, updated.sets.single().id)
        assertEquals(alternating.id, updated.exerciseDefinitionId)
        assertEquals(alternating.movementRef, updated.movementRef)
        // Sets recorded before the move still count, also after the store is saved and read back.
        val saved = store.copy(workouts = listOf(result.workouts.single().second))
        val reread = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(saved))
            .workouts.single().workoutComponents.single() as Exercise
        assertTrue(reread.performedAs(curl.id) && reread.performedAs(alternating.id))
        assertTrue(!entry.performedAs(alternating.id) && !reread.performedAs(null))
        assertEquals(null, updated.nameOverride)
        assertEquals(RepCountingMode.PER_SIDE, updated.repCountingMode)
        assertEquals(false, (updated.sets.single() as TimedDurationSet).autoStart)
    }

    @Test
    fun leavesLaterEditsAndAppliedOrUnusableChangesAlone() {
        val otherType = alternating.copy(id = UUID.randomUUID(), exerciseType = ExerciseType.COUNTDOWN)
        val result = store.copy(exerciseDefinitions = store.exerciseDefinitions + otherType).planUpdate(
            listOf(
                change(PlanUpdateField.AUTO_STOP, "false", "maybe"),
                change(PlanUpdateField.AUTO_START, "false", "true"),
                change(PlanUpdateField.SHORT_CUE, "old cue", "new cue"),
                change(PlanUpdateField.EXERCISE_DEFINITION, curl.id.toString(), otherType.id.toString()),
                change(PlanUpdateField.SHORT_CUE, null, null).copy(exerciseId = UUID.randomUUID()),
            )
        )

        assertEquals(
            listOf(
                PlanUpdateStatus.CHANGED_SINCE, PlanUpdateStatus.ALREADY_APPLIED, PlanUpdateStatus.CHANGED_SINCE,
                PlanUpdateStatus.INCOMPATIBLE, PlanUpdateStatus.NOT_FOUND,
            ),
            result.rows.map { it.status },
        )
        assertTrue(result.workouts.isEmpty())
    }

    @Test
    fun parsesFileAndRejectsIncompleteChanges() {
        val ids = """"workoutGlobalId":"${workout.globalId}","exerciseId":"${entry.id}""""
        val parsed = fromJSONToPlanUpdatePackage(
            """{"format":"$PLAN_UPDATE_FORMAT","changes":[{$ids,"field":"SHORT_CUE","to":"x"}]}"""
        )
        assertEquals(change(PlanUpdateField.SHORT_CUE, null, "x"), parsed.changes.single())
        assertEquals(BackupFileType.PLAN_UPDATE, detectBackupFileType("""{"format":"$PLAN_UPDATE_FORMAT"}"""))
        val incomplete = """{"format":"$PLAN_UPDATE_FORMAT","changes":[{$ids,"field":"NOPE"}]}"""
        assertTrue(runCatching { fromJSONToPlanUpdatePackage(incomplete) }.isFailure)
    }
}
