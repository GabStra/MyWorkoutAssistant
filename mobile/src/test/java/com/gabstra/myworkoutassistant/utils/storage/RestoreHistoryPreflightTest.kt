package com.gabstra.myworkoutassistant.utils.storage

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.fromJSONToWorkoutStore
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.PlanReplacement
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.mergeWorkoutStore
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.FullBackupSettings
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class RestoreHistoryPreflightTest {
    @Test
    fun `restore keeps local calibration markers and renamed plan without accepting altered loads`() {
        val set = WeightSet(UUID.randomUUID(), 8, 24.0)
        val exercise = Exercise(UUID.randomUUID(), true, "Carry", "", listOf(set), ExerciseType.WEIGHT,
            8, 10, null, null, null, null).copy(requiresLoadCalibration = true)
        val plan = WorkoutPlan(UUID.randomUUID(), "Original", listOf(UUID.randomUUID()), 0)
        val workout = Workout(id = plan.workoutIds.single(), name = "A", description = "",
            workoutComponents = listOf(exercise), order = 0, creationDate = LocalDate.of(2026, 1, 1),
            globalId = UUID.randomUUID(), type = 0, workoutPlanId = plan.id)
        val incoming = WorkoutStore(birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0,
            workouts = listOf(workout), workoutPlans = listOf(plan))
        val pending = set.copy(subCategory = SetSubCategory.CalibrationPendingSet)
        fun localWith(row: WeightSet) = incoming.copy(workoutPlans = listOf(plan.copy(name = "Renamed")),
            workouts = listOf(workout.copy(workoutComponents = listOf(exercise.copy(sets = listOf(row))))))
        val local = localWith(pending)
        assertEquals(local, RestoreHistoryPreflight.mergeStores(local, incoming))
        assertTrue(RestoreHistoryPreflight.storeConflict(localWith(pending.copy(weight = 30.0)), incoming))
        assertTrue(RestoreHistoryPreflight.storeConflict(local, incoming.copy(
            workoutPlans = listOf(plan.copy(suggestNextPrescription = false)))))
    }

    @Test
    fun `replacement retires only unchanged unused members even after an earlier additive restore`() {
        val prior = WorkoutPlan(UUID.randomUUID(), "A", listOf(UUID.randomUUID()), 0)
        val next = WorkoutPlan(UUID.randomUUID(), "A", listOf(UUID.randomUUID()), 0)
        val unrelated = WorkoutPlan(UUID.randomUUID(), "A", emptyList(), 1)
        fun member(plan: WorkoutPlan) = Workout(id = plan.workoutIds.single(), name = "Week 1",
            description = "", workoutComponents = emptyList(), order = 0, creationDate = LocalDate.of(2026, 1, 1),
            globalId = UUID.randomUUID(), type = 0, workoutPlanId = plan.id)
        val old = member(prior)
        val incoming = WorkoutStore(birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0,
            workouts = listOf(member(next)), workoutPlans = listOf(next))
        val local = incoming.copy(workoutPlans = listOf(prior, next, unrelated), workouts = incoming.workouts + old)
        val change = PlanReplacement(prior, listOf(old), next.id)
        fun restore(store: WorkoutStore, used: Set<UUID> = emptySet()): WorkoutStore =
            RestoreHistoryPreflight.mergeStores(
                RestoreHistoryPreflight.withoutReplacedPlans(store, incoming, listOf(change), used), incoming)
        val continued = incoming.copy(workouts = listOf(incoming.workouts.single().copy(globalId = old.globalId)))
        val original = local.copy(workoutPlans = listOf(prior), workouts = listOf(old))
        assertTrue(RestoreHistoryPreflight.withoutReplacedPlans(original, continued, listOf(change), emptySet()).workouts.isEmpty())
        assertEquals(original, RestoreHistoryPreflight.withoutReplacedPlans(original, continued, listOf(change), setOf(old.globalId)))
        val result = restore(local)
        assertEquals(listOf(next, unrelated), result.workoutPlans)
        assertEquals(incoming.workouts, result.workouts)
        assertEquals(result, restore(result))
        assertEquals(local, restore(local, setOf(old.globalId)))
        assertEquals(local, restore(local, setOf(old.id)))
        val edited = local.copy(workouts = incoming.workouts + old.copy(name = "Changed"))
        assertEquals(edited, restore(edited))
        assertEquals(local, RestoreHistoryPreflight.mergeStores(local, incoming))
    }

    @Test
    fun `restore rereads shared workouts before restoring each profile without false conflicts`() {
        val exercise = Exercise(UUID.randomUUID(), true, "Carry", "", emptyList(), ExerciseType.WEIGHT,
            8, 10, null, null, null, null)
        val workout = Workout(id = UUID.randomUUID(), name = "Block", description = "",
            workoutComponents = listOf(exercise), order = 0, creationDate = LocalDate.of(2026, 1, 1),
            globalId = UUID.randomUUID(), type = 0)
        val local = WorkoutStore(birthDateYear = 0, weightKg = 0.0, progressionPercentageAmount = 0.0)
        val json = fromWorkoutStoreToJSON(local.copy(workouts = listOf(workout)))
        val source = com.google.gson.JsonParser.parseString(json).asJsonObject
        val entry = source.getAsJsonArray("workouts")[0].asJsonObject.getAsJsonArray("workoutComponents")[0].asJsonObject
        entry.add("muscleGroups", com.google.gson.JsonArray())
        entry.add("secondaryMuscleGroups", com.google.gson.JsonArray())
        val incoming = fromJSONToWorkoutStore(source.toString())
        val shared = RestoreHistoryPreflight.mergeStores(local, incoming)
        val persisted = fromJSONToWorkoutStore(fromWorkoutStoreToJSON(shared))
        assertEquals(shared.workouts, RestoreHistoryPreflight.mergeStores(persisted, incoming).workouts)
    }

    @Test
    fun `restore compares nested equipment by value and applies only explicit visibility changes`() {
        val bar = UUID.randomUUID()
        val bench = UUID.randomUUID()
        val plan = UUID.randomUUID()
        fun store(thickness: Double = 25.0, name: String = "Bench") = WorkoutStore(
            birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 0.0,
            equipments = listOf(Barbell(bar, "Bar", listOf(Plate(10.0, thickness)), 400, 20.0)),
            accessoryEquipments = listOf(AccessoryEquipment(bench, name)),
            workoutPlans = listOf(WorkoutPlan(plan, "Program", emptyList(), 0)),
            visibleWorkoutPlanIds = listOf(plan),
        )
        val local = store()
        val incoming = store().copy(visibleWorkoutPlanIds = emptyList())
        assertEquals(emptyList<UUID>(), RestoreHistoryPreflight.mergeStores(local, incoming).visibleWorkoutPlanIds)
        assertEquals(local, RestoreHistoryPreflight.mergeStores(local, store().copy(visibleWorkoutPlanIds = null)))
        assertTrue(RestoreHistoryPreflight.storeConflict(local, store(30.0)))
        assertTrue(RestoreHistoryPreflight.storeConflict(local, store(name = "Rack")))
        assertTrue(RestoreHistoryPreflight.storeConflict(local, incoming.copy(weightKg = 90.0)))
    }

    @Test
    fun `independent prescription import rebinds the whole family and history once`() {
        val db = Dumbbell(UUID.randomUUID(), "Single DB", emptyList())
        val localDef = ExerciseDefinition(UUID.randomUUID(), name = "Single Dumbbell Carry",
            exerciseType = ExerciseType.WEIGHT, equipmentId = db.id)
        val incomingDef = localDef.copy(id = UUID.randomUUID(), name = "Dumbbell Carry")
        val track = UUID.randomUUID()
        val session = UUID.randomUUID()
        val localWorkout = Workout(id = UUID.randomUUID(), name = "Original", description = "",
            workoutComponents = emptyList(), order = 0, creationDate = LocalDate.of(2026, 1, 1),
            globalId = UUID.randomUUID(), type = 0, recurringSessionId = session, prescriptionOrdinal = 1)
        val local = WorkoutStore(workouts = listOf(localWorkout), birthDateYear = 0, weightKg = 0.0,
            progressionPercentageAmount = 0.0, exerciseDefinitions = listOf(localDef), equipments = listOf(db))
        val workouts = (1..2).map { week ->
            val exercise = Exercise(UUID.randomUUID(), true, incomingDef.name, "Week $week", emptyList(),
                ExerciseType.WEIGHT, 8, 10, null, null, db.id, null,
                recurringExerciseId = track, exerciseDefinitionId = incomingDef.id)
            localWorkout.copy(id = UUID.randomUUID(), globalId = UUID.randomUUID(),
                workoutComponents = listOf(exercise), prescriptionOrdinal = week)
        }
        val variant = incomingDef.copy(id = UUID.randomUUID(), name = "Single-Arm Dumbbell Carry")
        val incoming = local.copy(workouts = workouts, exerciseDefinitions = listOf(incomingDef, variant))
        val (merged, identity) = RestoreHistoryPreflight.prepareStores(local, incoming)
        assertEquals(listOf(localDef, variant), merged.exerciseDefinitions)
        assertEquals(localWorkout, merged.workouts.first())
        val newSession = identity.store.workouts.map { it.recurringSessionId }.distinct().single()
        assertTrue(newSession != null && newSession != session)
        val exercises = identity.store.workouts.map { it.workoutComponents.single() as Exercise }
        assertTrue(exercises.all { it.exerciseDefinitionId == localDef.id })
        assertTrue(exercises.map { it.recurringExerciseId }.distinct().single() != track)
        val record = history().copy(workoutId = workouts.first().id, recurringSessionId = session)
        val set = SetHistory(
            id = UUID.randomUUID(), workoutHistoryId = record.id, recurringExerciseId = track,
            exerciseDefinitionIdSnapshot = incomingDef.id, setId = UUID.randomUUID(), order = 0u,
            startTime = null, endTime = null, skipped = false,
            setData = WeightSetData(actualReps = 3, actualWeight = 10.0, volume = 30.0),
        )
        val backup = AppBackup(incoming, listOf(record), listOf(set), emptyList(), emptyList(), emptyList(), emptyList())
        val aligned = identity.history(backup)
        assertEquals(newSession, aligned.WorkoutHistories.single().recurringSessionId)
        assertEquals(set.copy(recurringExerciseId = exercises.first().recurringExerciseId,
            exerciseDefinitionIdSnapshot = localDef.id), aligned.SetHistories.single())
        assertEquals(merged, RestoreHistoryPreflight.mergeStores(merged, incoming))
        val plan = WorkoutPlan(UUID.randomUUID(), "New", workouts.map { it.id }, 0)
        val imported = mergeWorkoutStore(local, incoming.copy(workoutPlans = listOf(plan)))
        assertEquals(merged.workouts, imported.workouts)
        val retry = incoming.copy(workoutPlans = listOf(plan.copy(id = UUID.randomUUID())))
        assertEquals(imported, mergeWorkoutStore(imported, retry))
    }

    private fun history(id: UUID = UUID.randomUUID()) = WorkoutHistory(
        id = id,
        workoutId = UUID.randomUUID(),
        date = LocalDate.of(2025, 1, 1),
        time = LocalTime.NOON,
        startTime = LocalDateTime.of(2025, 1, 1, 12, 0),
        duration = 60,
        heartBeatRecords = emptyList(),
        isDone = true,
        hasBeenSentToHealth = false,
        globalId = UUID.randomUUID(),
    )

    @Test
    fun `allows identical history and additional backup histories`() {
        val local = history()
        assertNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(local, history()), emptySet()))
    }

    @Test
    fun `rejects local only history that replacement would delete`() {
        assertNotNull(RestoreHistoryPreflight.conflict(listOf(history()), emptyList(), emptySet()))
    }

    @Test
    fun `rejects divergent same id history`() {
        val local = history()
        val backup = local.copy(duration = local.duration + 1)
        assertNotNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(backup), emptySet()))
    }

    @Test
    fun `rejects backup history matching a local deletion tombstone`() {
        val deletedId = UUID.randomUUID()
        assertNotNull(
            RestoreHistoryPreflight.conflict(
                localHistories = emptyList(),
                backupHistories = listOf(history(deletedId)),
                localDeletionIds = setOf(deletedId),
            )
        )
    }

    @Test
    fun `rejects a missing or changed local set even when parent matches`() {
        val local = history()
        val set = SetHistory(
            id = UUID.randomUUID(), workoutHistoryId = local.id, exerciseId = null,
            setId = UUID.randomUUID(), order = 0u, startTime = null, endTime = null,
            setData = WeightSetData(actualReps = 3, actualWeight = 10.0, volume = 30.0), skipped = false,
        )
        assertNotNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(local), emptySet(),
            localSets = listOf(set), backupSets = emptyList()))
        assertNotNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(local), emptySet(),
            localSets = listOf(set), backupSets = listOf(set.copy(skipped = true))))
        assertNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(local), emptySet(),
            localSets = listOf(set), backupSets = listOf(set)))
    }

    @Test
    fun `rejects backup that omits an auxiliary row`() {
        val info = ExerciseInfo(
            id = UUID.randomUUID(), bestSession = ExerciseSessionSnapshot(), lastSuccessfulSession = ExerciseSessionSnapshot(),
            successfulSessionCounter = 1u, sessionFailedCounter = 0u, lastSessionWasDeload = false,
        )
        val schedule = WorkoutSchedule(workoutId = UUID.randomUUID(), hour = 8, minute = 0)
        assertNotNull(RestoreHistoryPreflight.conflict(
            emptyList(), emptyList(), emptySet(),
            localExerciseInfos = listOf(info), backupExerciseInfos = emptyList(),
        ))
        assertNotNull(RestoreHistoryPreflight.conflict(
            emptyList(), emptyList(), emptySet(),
            localSchedules = listOf(schedule), backupSchedules = emptyList(),
        ))
    }

    @Test
    fun `rejects a backup deletion that collides with retained data`() {
        val local = history()
        assertNotNull(RestoreHistoryPreflight.conflict(listOf(local), listOf(local), emptySet(),
            backupDeletionIds = setOf(local.id)))
    }

    @Test
    fun `store preflight preserves local definitions and rejects conflicting definitions`() {
        val workout = Workout(
            id = UUID.randomUUID(), name = "Local", description = "", workoutComponents = emptyList(),
            order = 0, creationDate = LocalDate.of(2026, 1, 1), isActive = true,
            globalId = UUID.randomUUID(), type = 0,
        )
        val local = WorkoutStore(workouts = listOf(workout), birthDateYear = 1990,
            weightKg = 80.0, progressionPercentageAmount = 0.0)
        assertFalse(RestoreHistoryPreflight.storeConflict(local, local.copy(workouts = emptyList())))
        assertEquals(listOf(workout), RestoreHistoryPreflight.mergeStores(local, local.copy(workouts = emptyList())).workouts)
        assertTrue(RestoreHistoryPreflight.storeConflict(local, local.copy(workouts = listOf(workout.copy(name = "Changed")))))
        assertFalse(RestoreHistoryPreflight.storeConflict(local, local))
    }

    @Test
    fun `settings preflight allows absent and identical values but rejects differing local values`() {
        val local = FullBackupSettings(
            mobileLlmEnabled = true,
            workoutInsightsMode = "REMOTE",
            alertSoundEnabled = false,
        )
        assertFalse(RestoreHistoryPreflight.settingsConflict(local, null))
        assertFalse(RestoreHistoryPreflight.settingsConflict(local, FullBackupSettings(mobileLlmEnabled = true)))
        assertTrue(RestoreHistoryPreflight.settingsConflict(local, FullBackupSettings(mobileLlmEnabled = false)))
        assertTrue(RestoreHistoryPreflight.settingsConflict(local, FullBackupSettings(alertSoundEnabled = true)))
    }

    @Test
    fun `movement preflight accepts identical content address and rejects changed version`() {
        val local = ExerciseMovementRef("squat", "local-hash")
        val same = ExerciseMovementBackup(movementRef = local, json = "{}")
        val changed = ExerciseMovementBackup(
            movementRef = local.copy(contentHash = "backup-hash"),
            json = "{}",
        )
        assertFalse(RestoreHistoryPreflight.movementConflict(listOf(local), listOf(same)))
        assertTrue(RestoreHistoryPreflight.movementConflict(listOf(local), listOf(changed)))
        assertTrue(
            RestoreHistoryPreflight.movementConflict(
                emptyList(),
                listOf(same, changed),
            )
        )
    }

}
