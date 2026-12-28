package com.gabstra.myworkoutassistant.insights

import android.app.Application
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.*
import com.gabstra.myworkoutassistant.shared.equipments.BaseWeight
import com.gabstra.myworkoutassistant.shared.equipments.WeightVest
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID

/** Runs the chat tools over real database rows and the real exporter. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class WorkoutHistoryToolsTest {
    private lateinit var db: AppDatabase
    private val vest = UUID.randomUUID()
    private val pullUpDefinition = UUID.randomUUID()
    private val pullUp = exercise("Pull Up", pullUpDefinition)
    private val pullUpElsewhere = exercise("Pull Up", pullUpDefinition)
    private val pair = listOf(exercise("Pike Push Up"), exercise("Ring Row"))
    private val superset = Superset(UUID.randomUUID(), true, pair, emptyMap())
    private val plank = exercise("Plank").copy(
        exerciseType = ExerciseType.COUNTDOWN,
        sets = listOf(TimedDurationSet(UUID.randomUUID(), 60_000, false, false)),
    )
    private val upper = workout("Upper", listOf(pullUp, plank, superset))
    private val other = workout("Back Day", listOf(pullUpElsewhere))
    private val store = WorkoutStore(
        workouts = listOf(upper, other),
        equipments = listOf(WeightVest(id = vest, name = "Vest", availableWeights = listOf(BaseWeight(10.0)))),
        birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 2.5,
        measuredMaxHeartRate = null, restingHeartRate = null,
    )
    private lateinit var upperSessions: List<UUID>

    @Before
    fun setUp() = runBlocking {
        db = Room.inMemoryDatabaseBuilder(ApplicationProvider.getApplicationContext(), AppDatabase::class.java)
            .allowMainThreadQueries().build()
        upperSessions = (1..8).map { day -> insertSession(upper, day, reps = 4 + day, listOf(pullUp, plank) + pair) }
        insertSession(other, 9, reps = 20, listOf(pullUpElsewhere))
        Unit
    }

    @After
    fun tearDown() = db.close()

    @Test
    fun exerciseToolsReturnNewestSessionsFromEveryWorkout() = runBlocking {
        val context = exerciseContext()
        val tools = WorkoutInsightsToolExecutor(context)

        val overview = tools.text("get_context_overview")
        assertTrue(overview, overview.indexOf("2026-03-09") in 0 until overview.indexOf("2026-03-08"))
        assertTrue(overview, overview.contains("70 kg for 20 reps"))

        val latest = tools.text("get_exercise_history", mapOf("page_size" to 1))
        assertTrue(latest, latest.contains("2026-03-09") && latest.contains("Back Day"))

        val seen = StringBuilder()
        var offset: Int? = 0
        while (offset != null) {
            val page = JSONObject(tools.executeToJsonString("get_exercise_history", mapOf("offset" to offset)))
            assertTrue(page.getString("entries").length <= TOOL_PAGE_CHARS + 100)
            seen.append(page.getString("entries"))
            offset = if (page.isNull("nextOffset")) null else page.getInt("nextOffset")
        }
        (1..9).forEach { assertTrue("day $it", seen.contains("2026-03-0$it")) }
    }

    @Test
    fun sessionToolsKeepPlanPreviousNumbersSupersetNamesAndTimedWork() = runBlocking {
        val tools = WorkoutInsightsToolExecutor(sessionContext())

        val overview = buildString {
            var offset: Int? = 0
            while (offset != null) {
                val page = JSONObject(tools.executeToJsonString("get_context_overview", mapOf("offset" to offset)))
                append(page.getString("text"))
                offset = if (page.isNull("nextOffset")) null else page.getInt("nextOffset")
            }
        }
        assertTrue(overview, overview.contains("Body weight + 10 kg for 8 reps"))
        assertTrue(overview, overview.contains("70 kg for 11 reps"))
        assertTrue(overview, overview.contains("Pike Push Up:") && overview.contains("Ring Row:"))
        assertTrue(overview, overview.contains("EXERCISE Plank"))

        val section = tools.text("get_session_section", mapOf("section_title" to "Ring Row"))
        assertTrue(section, section.contains("#### Executed Timeline"))

        val previous = tools.text("get_previous_sessions", mapOf("page_size" to 1))
        assertTrue(previous, previous.contains("2026-03-07") && previous.contains("1:00"))
    }

    @Test
    fun crossWorkoutToolsSummarizeTrainingAndRecords() = runBlocking {
        val tools = WorkoutInsightsToolExecutor(sessionContext())

        val records = tools.text("get_personal_records", mapOf("exercise_name" to "Pull Up"))
        // The chat is about 8 March, so the later 20-rep set is out of scope.
        assertTrue(records, records.contains("70 kg for 12 reps"))
        assertFalse(records, records.contains("20 reps"))

        val summary = tools.text("get_training_summary", mapOf("weeks" to 2))
        assertTrue(summary, summary.contains("Week of 2026-03-02"))
        assertTrue(summary, summary.contains("back") && summary.contains("sets"))

        val unknown = tools.executeToJsonString("get_exercise_history", mapOf("exercise_name" to "Squat"))
        assertTrue(unknown, unknown.contains("Recorded exercises"))
    }

    @Test
    fun numbersReadThroughToolsSurviveReplyFiltering() = runBlocking {
        val context = sessionContext()
        WorkoutInsightsToolExecutor(context).executeToJsonString("get_personal_records", emptyMap())
        val reply = "- Your best set was 70 kg for 12 reps."

        assertEquals(reply, postProcessInsightMarkdown(reply, context, preserveMarkdown = true))
    }

    @Test
    fun exerciseExportHeadingsAreSplitIntoSessions() = runBlocking {
        val parts = compactExerciseHistoryParts(exerciseContext().markdown)

        assertEquals(8, parts.sessions.size)
        assertTrue(parts.sessions.last(), parts.sessions.last().contains("70 kg for 12 reps"))
    }

    private fun WorkoutInsightsToolExecutor.text(name: String, args: Map<String, Any?> = emptyMap()): String {
        val result = JSONObject(executeToJsonString(name, args))
        assertTrue(result.toString(), result.getBoolean("ok"))
        return if (result.has("text")) result.getString("text") else result.getString("entries")
    }

    private suspend fun exerciseContext(): WorkoutInsightsToolContext.Exercise {
        val result = buildExerciseInsightsPrompt(
            pullUp, db.workoutHistoryDao(), db.setHistoryDao(), db.restHistoryDao(),
            db.exerciseSessionProgressionDao(), store.workouts, store,
        ) as WorkoutInsightsPromptResult.Success
        return result.toolContext as WorkoutInsightsToolContext.Exercise
    }

    private suspend fun sessionContext(): WorkoutInsightsToolContext.WorkoutSession {
        val result = buildWorkoutSessionInsightsPrompt(
            upperSessions.last(), db.workoutHistoryDao(), db.workoutRecordDao(), db.setHistoryDao(),
            db.restHistoryDao(), db.exerciseSessionProgressionDao(), store,
        ) as WorkoutInsightsPromptResult.Success
        return (result.toolContext as WorkoutInsightsToolContext.WorkoutSession).copy(crossWorkoutTools = true)
    }

    private fun exercise(name: String, definition: UUID? = null) = Exercise(
        id = UUID.randomUUID(), enabled = true, name = name, notes = "",
        sets = (1..3).map { BodyWeightSet(id = UUID.randomUUID(), reps = 8, additionalWeight = 10.0) },
        exerciseType = ExerciseType.BODY_WEIGHT, minReps = 6, maxReps = 10,
        lowerBoundMaxHRPercent = null, upperBoundMaxHRPercent = null, equipmentId = vest,
        bodyWeightPercentage = 75.0, progressionMode = ProgressionMode.DOUBLE_PROGRESSION,
        muscleGroups = setOf(MuscleGroup.BACK_UPPER_BACK), exerciseDefinitionId = definition,
    )

    private fun workout(name: String, components: List<com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent>) =
        Workout(
            id = UUID.randomUUID(), name = name, description = "", workoutComponents = components,
            order = 0, enabled = true, creationDate = LocalDate.of(2026, 1, 1),
            globalId = UUID.randomUUID(), type = 0,
        )

    private suspend fun insertSession(workout: Workout, day: Int, reps: Int, exercises: List<Exercise>): UUID {
        val id = UUID.randomUUID()
        val start = LocalDateTime.of(2026, 3, day, 9, 0)
        db.workoutHistoryDao().insert(
            WorkoutHistory(
                id = id, workoutId = workout.id, date = start.toLocalDate(), time = start.toLocalTime(),
                startTime = start, duration = 3600, heartBeatRecords = List(600) { 100 + it % 50 },
                isDone = true, hasBeenSentToHealth = false, globalId = workout.globalId,
            )
        )
        var order = 0u
        exercises.forEach { exercise ->
            exercise.sets.forEachIndexed { index, set ->
                val time = start.plusMinutes(order.toLong() * 2)
                val data = if (set is TimedDurationSet) {
                    TimedDurationSetData(60_000, 0, false, false, hasBeenExecuted = true)
                } else {
                    BodyWeightSetData(
                        actualReps = reps, additionalWeight = 10.0, relativeBodyWeightInKg = 60.0,
                        volume = 70.0 * reps, bodyWeightPercentageSnapshot = 75.0,
                    )
                }
                val inPair = exercise in pair
                db.setHistoryDao().insert(
                    SetHistory(
                        id = UUID.randomUUID(), workoutHistoryId = id, exerciseId = exercise.id,
                        setId = set.id, order = index.toUInt(), startTime = time, endTime = time.plusSeconds(60),
                        setData = data, skipped = false, executionSequence = order,
                        supersetId = if (inPair) superset.id else null,
                        supersetRound = if (inPair) index.toUInt() else null,
                        supersetExerciseIndex = if (inPair) pair.indexOf(exercise).toUInt() else null,
                        exerciseDefinitionIdSnapshot = exercise.exerciseDefinitionId,
                    )
                )
                order++
            }
        }
        return id
    }
}
