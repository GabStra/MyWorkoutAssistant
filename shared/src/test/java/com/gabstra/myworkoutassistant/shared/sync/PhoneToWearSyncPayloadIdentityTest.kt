package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseSessionSnapshot
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryScope
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.workout.state.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Base64
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class PhoneToWearSyncPayloadIdentityTest {

    private val now: LocalDateTime = LocalDateTime.of(2026, 4, 17, 12, 0)

    // ---- Exact-artifact identity -------------------------------------------------------------

    @Test
    fun payloadIdentity_isDeterministicAndVersioned() {
        val first = PhoneToWearSyncPayloadIdentity.payloadIdentity(baseBackup(), INDEX_JSON)
        val second = PhoneToWearSyncPayloadIdentity.payloadIdentity(baseBackup(), INDEX_JSON)

        assertEquals(first, second)
        assertTrue(first.startsWith("v${PhoneToWearSyncPayloadIdentity.CANONICAL_VERSION}:"))
        val hex = first.substringAfter(':')
        assertEquals(64, hex.length)
        assertTrue(hex.all { it in '0'..'9' || it in 'a'..'f' })
    }

    @Test
    fun payloadIdentity_changesWhenProfileNameChanges() {
        val alice = PhoneToWearSyncPayloadIdentity.payloadIdentity(baseBackup(profileName = "Alice"), INDEX_JSON)
        val bob = PhoneToWearSyncPayloadIdentity.payloadIdentity(baseBackup(profileName = "Bob"), INDEX_JSON)

        assertNotEquals(alice, bob)
    }

    @Test
    fun payloadIdentity_includesProfileIndexSideChannel() {
        val backup = baseBackup()
        val withFirstIndex = PhoneToWearSyncPayloadIdentity.payloadIdentity(backup, INDEX_JSON)
        val withSecondIndex = PhoneToWearSyncPayloadIdentity.payloadIdentity(backup, """[{"id":"other"}]""")
        val withoutIndex = PhoneToWearSyncPayloadIdentity.payloadIdentity(backup, null)

        assertNotEquals(withFirstIndex, withSecondIndex)
        assertNotEquals(withFirstIndex, withoutIndex)
        assertNotEquals(withSecondIndex, withoutIndex)
    }

    @Test
    fun payloadIdentity_isExactOverWireBytes() {
        // Exact-byte identity: a purely row-order difference changes the identity. This is the safe
        // direction (an extra resend), never a missed update.
        val forward = PhoneToWearSyncPayloadIdentity.payloadIdentity(populatedBackup(reversed = false), INDEX_JSON)
        val reversed = PhoneToWearSyncPayloadIdentity.payloadIdentity(populatedBackup(reversed = true), INDEX_JSON)

        assertNotEquals(forward, reversed)
    }

    // ---- Movement coverage / bytes -----------------------------------------------------------

    @Test
    fun freezeSendArtifact_rejectsMissingMovementPayloads() {
        val reference = movementReference(MOVEMENT_JSON)
        val backup = baseBackup(store = store(movementRef = reference), exerciseMovements = null)

        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        }

        val emptyMovements = backup.copy(ExerciseMovements = emptyList())
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(emptyMovements, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_rejectsBlankMovementContentHash() {
        val blankReference = ExerciseMovementRef(movementId = MOVEMENT_ID, contentHash = "")
        val backup = baseBackup(
            store = store(movementRef = blankReference),
            exerciseMovements = listOf(movementBackup(MOVEMENT_JSON)),
        )

        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_rejectsMovementHashMismatch() {
        val reference = movementReference(MOVEMENT_JSON)
        val backup = baseBackup(
            store = store(movementRef = reference),
            // Bytes belong to a different movement than the referenced content hash.
            exerciseMovements = listOf(movementBackup(OTHER_MOVEMENT_JSON)),
        )

        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_rejectsAmbiguousMovementRepresentation() {
        val reference = movementReference(MOVEMENT_JSON)
        val doubleRepresentation = ExerciseMovementBackup(
            movementRef = reference,
            json = MOVEMENT_JSON,
            compressedJsonBase64 = compressedBase64(MOVEMENT_JSON),
            compression = ExerciseMovementBackup.COMPRESSION_GZIP_BASE64,
        )
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(
                baseBackup(store = store(movementRef = reference), exerciseMovements = listOf(doubleRepresentation)),
                INDEX_JSON,
            )
        }

        val missingCompression = ExerciseMovementBackup(
            movementRef = reference,
            compressedJsonBase64 = compressedBase64(MOVEMENT_JSON),
            compression = null,
        )
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(
                baseBackup(store = store(movementRef = reference), exerciseMovements = listOf(missingCompression)),
                INDEX_JSON,
            )
        }
    }

    @Test
    fun payloadIdentity_includesMovementBytes() {
        val reference = movementReference(MOVEMENT_JSON)
        val otherReference = movementReference(OTHER_MOVEMENT_JSON)

        val artifact = PhoneToWearSyncPayloadIdentity.freezeSendArtifact(
            baseBackup(store = store(movementRef = reference), exerciseMovements = listOf(movementBackup(MOVEMENT_JSON))),
            INDEX_JSON,
        )
        // The movement bytes are physically part of the frozen payload body.
        val reparsedMovements = fromJSONtoAppBackup(artifact.payloadJson).ExerciseMovements
        assertEquals(compressedBase64(MOVEMENT_JSON), reparsedMovements!!.single().compressedJsonBase64)

        val otherArtifact = PhoneToWearSyncPayloadIdentity.freezeSendArtifact(
            baseBackup(
                store = store(movementRef = otherReference),
                exerciseMovements = listOf(movementBackup(OTHER_MOVEMENT_JSON)),
            ),
            INDEX_JSON,
        )
        assertNotEquals(artifact.identity, otherArtifact.identity)
    }

    // ---- Fail-closed payload shape -----------------------------------------------------------

    @Test
    fun freezeSendArtifact_rejectsElidedStore() {
        val excluded = baseBackup().copy(IncludeWorkoutStore = false)
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(excluded, INDEX_JSON)
        }

        val ambiguous = baseBackup().copy(IncludeWorkoutStore = null)
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(ambiguous, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_rejectsDuplicateWorkoutIds() {
        val backup = baseBackup().copy(
            WorkoutRecords = listOf(
                workoutRecord(id = RECORD_ID, workoutId = WORKOUT_ID),
                workoutRecord(id = RECORD_ID_2, workoutId = WORKOUT_ID),
            ),
        )
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        }

        val reversed = backup.copy(WorkoutRecords = backup.WorkoutRecords.reversed())
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(reversed, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_rejectsDuplicateHistoryIds() {
        val backup = baseBackup().copy(
            WorkoutHistories = listOf(
                history(id = HISTORY_ID, isDone = true),
                history(id = HISTORY_ID, isDone = false),
            ),
        )
        assertThrows(IllegalArgumentException::class.java) {
            PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        }
    }

    @Test
    fun freezeSendArtifact_isImmutableAfterSourceMutation() {
        val mutableHistories = mutableListOf(history(id = HISTORY_ID, isDone = true))
        val backup = baseBackup().copy(WorkoutHistories = mutableHistories)
        val artifact = PhoneToWearSyncPayloadIdentity.freezeSendArtifact(backup, INDEX_JSON)
        val frozenPayload = artifact.payloadJson
        val frozenIdentity = artifact.identity

        mutableHistories.add(history(id = HISTORY_ID_2, isDone = true))

        assertEquals(frozenPayload, artifact.payloadJson)
        assertEquals(frozenIdentity, artifact.identity)
        // The mutated source now freezes to a different artifact, proving the frozen one is detached.
        assertNotEquals(frozenIdentity, PhoneToWearSyncPayloadIdentity.payloadIdentity(backup, INDEX_JSON))
    }

    // ---- Store hash (separate elision projection) -------------------------------------------

    @Test
    fun storeHash_ignoresUnorderedStoreCollectionsButTracksValues() {
        val first = store(
            muscleGroups = linkedSetOf(MuscleGroup.FRONT_CHEST, MuscleGroup.BACK_DELTOIDS),
            trainingMuscles = linkedMapOf("chest" to listOf("pec"), "back" to listOf("lats")),
        )
        val reordered = store(
            muscleGroups = linkedSetOf(MuscleGroup.BACK_DELTOIDS, MuscleGroup.FRONT_CHEST),
            trainingMuscles = linkedMapOf("back" to listOf("lats"), "chest" to listOf("pec")),
        )
        val changed = store(
            muscleGroups = linkedSetOf(MuscleGroup.FRONT_CHEST),
            trainingMuscles = linkedMapOf("chest" to listOf("pec"), "back" to listOf("lats")),
        )

        assertEquals(
            PhoneToWearSyncPayloadIdentity.storeHash(first),
            PhoneToWearSyncPayloadIdentity.storeHash(reordered),
        )
        assertNotEquals(
            PhoneToWearSyncPayloadIdentity.storeHash(first),
            PhoneToWearSyncPayloadIdentity.storeHash(changed),
        )
    }

    // ---- Helpers ----------------------------------------------------------------------------

    private fun baseBackup(
        store: WorkoutStore = store(),
        profileName: String = "Alice",
        exerciseMovements: List<ExerciseMovementBackup>? = null,
    ): AppBackup = populatedBackup(
        reversed = false,
        store = store,
        profileName = profileName,
    ).copy(ExerciseMovements = exerciseMovements)

    private fun populatedBackup(
        reversed: Boolean,
        store: WorkoutStore = store(),
        profileName: String = "Alice",
    ): AppBackup {
        val histories = listOf(history(id = HISTORY_ID, isDone = true), history(id = HISTORY_ID_2, isDone = true))
        val sets = listOf(setHistory(id = SET_ID, reps = 5), setHistory(id = SET_ID_2, reps = 6))
        val rests = listOf(restHistory(id = REST_ID), restHistory(id = REST_ID_2))
        val infos = listOf(exerciseInfo(id = INFO_ID), exerciseInfo(id = INFO_ID_2))
        val schedules = listOf(workoutSchedule(id = SCHEDULE_ID), workoutSchedule(id = SCHEDULE_ID_2))
        val records = listOf(
            workoutRecord(id = RECORD_ID, workoutId = WORKOUT_ID),
            workoutRecord(id = RECORD_ID_2, workoutId = WORKOUT_ID_2),
        )
        val progressions = listOf(progression(id = PROGRESSION_ID), progression(id = PROGRESSION_ID_2))
        val errors = listOf(errorLog(id = "error-a", message = "a"), errorLog(id = "error-b", message = "b"))
        return AppBackup(
            WorkoutStore = store,
            WorkoutHistories = histories.let { if (reversed) it.reversed() else it },
            SetHistories = sets.let { if (reversed) it.reversed() else it },
            ExerciseInfos = infos.let { if (reversed) it.reversed() else it },
            WorkoutSchedules = schedules.let { if (reversed) it.reversed() else it },
            WorkoutRecords = records.let { if (reversed) it.reversed() else it },
            ExerciseSessionProgressions = progressions.let { if (reversed) it.reversed() else it },
            ErrorLogs = errors.let { if (reversed) it.reversed() else it },
            RestHistories = rests.let { if (reversed) it.reversed() else it },
            ProfileId = "profile-alice",
            ProfileName = profileName,
            IncludeWorkoutStore = true,
        )
    }

    private fun store(
        weightKg: Double = 80.0,
        muscleGroups: Set<MuscleGroup> = linkedSetOf(MuscleGroup.FRONT_CHEST),
        trainingMuscles: Map<String, List<String>> = linkedMapOf("chest" to listOf("pec")),
        movementRef: ExerciseMovementRef? = null,
    ): WorkoutStore = WorkoutStore(
        workouts = listOf(
            Workout(
                id = WORKOUT_ID,
                name = "Push",
                description = "",
                workoutComponents = listOf(
                    Exercise(
                        id = EXERCISE_ID,
                        enabled = true,
                        name = "Bench Press",
                        notes = "",
                        sets = emptyList(),
                        exerciseType = ExerciseType.WEIGHT,
                        minReps = 5,
                        maxReps = 8,
                        lowerBoundMaxHRPercent = null,
                        upperBoundMaxHRPercent = null,
                        equipmentId = null,
                        bodyWeightPercentage = null,
                        muscleGroups = muscleGroups,
                        trainingMuscles = trainingMuscles,
                        movementRef = movementRef,
                    ),
                ),
                order = 0,
                creationDate = LocalDate.of(2026, 4, 17),
                globalId = GLOBAL_ID,
                type = 0,
            ),
        ),
        equipments = emptyList(),
        accessoryEquipments = emptyList(),
        workoutPlans = emptyList(),
        birthDateYear = 1990,
        weightKg = weightKg,
        progressionPercentageAmount = 0.1,
    )

    private fun movementReference(json: String): ExerciseMovementRef =
        ExerciseMovementRef.forWearSkeletonJson(MOVEMENT_ID, json)

    private fun movementBackup(json: String): ExerciseMovementBackup = ExerciseMovementBackup(
        movementRef = movementReference(json),
        compressedJsonBase64 = compressedBase64(json),
        compression = ExerciseMovementBackup.COMPRESSION_GZIP_BASE64,
    )

    private fun compressedBase64(json: String): String =
        Base64.getEncoder().encodeToString(compressString(json))

    private fun history(
        id: String,
        isDone: Boolean,
        duration: Int = 30,
        streams: Map<String, List<Int>> = emptyMap(),
        heartBeatRecords: List<Int> = streams.values.flatten(),
    ): WorkoutHistory = WorkoutHistory(
        id = uuid(id),
        workoutId = WORKOUT_ID,
        date = LocalDate.of(2026, 4, 17),
        time = LocalTime.of(12, 0),
        startTime = now,
        duration = duration,
        heartBeatRecords = heartBeatRecords,
        heartRateStreams = streams,
        heartRateStreamTimes = streams.mapValues { (_, values) -> values.indices.map { it.toLong() } },
        isDone = isDone,
        hasBeenSentToHealth = false,
        globalId = GLOBAL_ID,
    )

    private fun setHistory(id: String, reps: Int): SetHistory = SetHistory(
        id = uuid(id),
        workoutHistoryId = uuid(HISTORY_ID),
        exerciseId = EXERCISE_ID,
        setId = SET_DEFINITION_ID,
        order = 0u,
        startTime = now,
        endTime = now.plusMinutes(1),
        setData = WeightSetData(reps, 50.0, 50.0, SetSubCategory.WorkSet),
        skipped = false,
    )

    private fun restHistory(id: String): RestHistory = RestHistory(
        id = uuid(id),
        workoutHistoryId = uuid(HISTORY_ID),
        scope = RestHistoryScope.INTRA_EXERCISE,
        setData = RestSetData(60, 60, SetSubCategory.WorkSet),
        startTime = now,
        endTime = now.plusSeconds(60),
        exerciseId = EXERCISE_ID,
        restSetId = REST_SET_ID,
        order = 1u,
    )

    private fun exerciseInfo(id: String): ExerciseInfo = ExerciseInfo(
        id = uuid(id),
        bestSession = ExerciseSessionSnapshot(),
        lastSuccessfulSession = ExerciseSessionSnapshot(),
        successfulSessionCounter = 1u,
        sessionFailedCounter = 0u,
        lastSessionWasDeload = false,
    )

    private fun workoutSchedule(id: String): WorkoutSchedule = WorkoutSchedule(
        id = uuid(id),
        workoutId = WORKOUT_ID,
        hour = 7,
        minute = 30,
    )

    private fun workoutRecord(id: String, workoutId: UUID): WorkoutRecord = WorkoutRecord(
        id = uuid(id),
        workoutId = workoutId,
        workoutHistoryId = uuid(HISTORY_ID),
        setIndex = 0u,
        exerciseId = EXERCISE_ID,
    )

    private fun progression(id: String): ExerciseSessionProgression = ExerciseSessionProgression(
        id = uuid(id),
        workoutHistoryId = uuid(HISTORY_ID),
        exerciseId = EXERCISE_ID,
        expectedSets = listOf(SimpleSet(50.0, 5)),
        progressionState = ProgressionState.PROGRESS,
        vsExpected = Ternary.EQUAL,
        vsPrevious = Ternary.ABOVE,
        previousSessionVolume = 100.0,
        expectedVolume = 100.0,
        executedVolume = 200.0,
    )

    private fun errorLog(id: String, message: String): ErrorLog = ErrorLog(
        id = id,
        timestamp = now,
        threadName = "test",
        exceptionType = "IllegalStateException",
        message = message,
        stackTrace = "stack",
    )

    private fun uuid(value: String): UUID = UUID.fromString(value)

    private companion object {
        const val HISTORY_ID = "00000000-0000-0000-0000-000000000001"
        const val HISTORY_ID_2 = "00000000-0000-0000-0000-000000000002"
        const val SET_ID = "00000000-0000-0000-0000-000000000003"
        const val SET_ID_2 = "00000000-0000-0000-0000-000000000004"
        const val REST_ID = "00000000-0000-0000-0000-000000000005"
        const val REST_ID_2 = "00000000-0000-0000-0000-000000000006"
        const val INFO_ID = "00000000-0000-0000-0000-000000000007"
        const val INFO_ID_2 = "00000000-0000-0000-0000-000000000008"
        const val SCHEDULE_ID = "00000000-0000-0000-0000-000000000009"
        const val SCHEDULE_ID_2 = "00000000-0000-0000-0000-00000000000a"
        const val RECORD_ID = "00000000-0000-0000-0000-00000000000b"
        const val RECORD_ID_2 = "00000000-0000-0000-0000-00000000000c"
        const val PROGRESSION_ID = "00000000-0000-0000-0000-00000000000d"
        const val PROGRESSION_ID_2 = "00000000-0000-0000-0000-00000000000e"
        const val MOVEMENT_ID = "movement-1"
        const val INDEX_JSON = """[{"id":"profile-alice","name":"Alice"}]"""
        val MOVEMENT_JSON = """{"value":"a"}"""
        val OTHER_MOVEMENT_JSON = """{"value":"b"}"""

        val WORKOUT_ID: UUID = UUID.fromString("10000000-0000-0000-0000-000000000001")
        val WORKOUT_ID_2: UUID = UUID.fromString("10000000-0000-0000-0000-000000000002")
        val EXERCISE_ID: UUID = UUID.fromString("30000000-0000-0000-0000-000000000001")
        val SET_DEFINITION_ID: UUID = UUID.fromString("30000000-0000-0000-0000-000000000002")
        val REST_SET_ID: UUID = UUID.fromString("30000000-0000-0000-0000-000000000003")
        val GLOBAL_ID: UUID = UUID.fromString("20000000-0000-0000-0000-000000000001")
    }
}
