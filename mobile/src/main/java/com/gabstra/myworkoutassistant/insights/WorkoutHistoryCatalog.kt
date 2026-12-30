package com.gabstra.myworkoutassistant.insights

import com.gabstra.myworkoutassistant.shared.motion.readRepTimings
import java.io.File
import android.content.Context
import com.gabstra.myworkoutassistant.shared.motion.RepTimingKey
import com.gabstra.myworkoutassistant.shared.motion.RepTiming
import com.gabstra.myworkoutassistant.shared.export.resolveFtpWatts
import com.gabstra.myworkoutassistant.shared.export.intervalEffortSummary
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.WeeklyProgressResolver
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.export.extractActualDurationSeconds
import com.gabstra.myworkoutassistant.shared.export.filterForInsightComparisonSets
import com.gabstra.myworkoutassistant.shared.export.formatSetInlineForExport
import com.gabstra.myworkoutassistant.shared.formatNumber
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.weeklyProgressWorkouts
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalTime
import java.time.temporal.TemporalAdjusters
import java.util.Locale
import java.util.UUID
import kotlin.math.roundToInt

data class HistorySet(
    val line: String,
    /** False for warm-up and calibration sets, which never count toward volume or records. */
    val isWork: Boolean,
    val weightKg: Double? = null,
    val reps: Int? = null,
    val durationSeconds: Int? = null,
    /** A timed interval with its target and result. */
    val interval: Boolean = false,
)

data class HistoryExercise(
    val exerciseId: UUID,
    val definitionId: UUID?,
    val name: String,
    val muscles: List<String>,
    val secondaryMuscles: List<String>,
    val plan: String?,
    val sets: List<HistorySet>,
    val restSeconds: List<Int>,
) {
    val workSets: List<HistorySet> get() = sets.filter { it.isWork }

    fun render(): String = buildString {
        append("EXERCISE ").append(name).append('\n')
        plan?.let { append("Planned: ").append(it).append('\n') }
        append("Done: ").append(sets.joinToString(", ") { it.line }.ifBlank { "no recorded sets" })
        if (restSeconds.isNotEmpty()) append("\nRests: ").append(restSeconds.joinToString(", ") { "$it s" })
    }
}

data class HistorySession(
    val id: UUID,
    val globalId: UUID,
    val date: LocalDate,
    val time: LocalTime?,
    val workoutName: String,
    val isDone: Boolean,
    val finishedEarly: Boolean,
    val imported: Boolean,
    val durationSeconds: Int?,
    val averageBpm: Int?,
    val peakBpm: Int?,
    /** Recorded recovery, heat and power signals, one labeled line each. */
    val signals: List<String>,
    val exercises: List<HistoryExercise>,
    /** Intervals of the last earlier session of this workout, for side-by-side comparison. */
    val previousIntervals: List<String> = emptyList(),
) {
    fun headline(): String = buildString {
        append(date)
        time?.let { append(' ').append(it.withNano(0)) }
        append(" | ").append(workoutName)
        durationSeconds?.takeIf { it > 0 }?.let { append(" | ${(it / 60.0).roundToInt()} minutes") }
        if (averageBpm != null) append(" | avg $averageBpm bpm, peak $peakBpm bpm")
        if (imported) append(" | imported (user-reported)")
        if (finishedEarly) append(" | finished early")
        if (!isDone) append(" | incomplete")
    }

    fun render(): String = buildString {
        append("Session id: ").append(id).append('\n')
        append(headline())
        signals.forEach { append('\n').append(it) }
        exercises.forEach { append("\n\n").append(it.render()) }
        if (previousIntervals.isNotEmpty()) append("\n\n").append(previousIntervals.joinToString("\n"))
    }
}

/** In-memory, newest-first view of the recorded history that the chat tools read. */
class WorkoutHistoryCatalog(
    val sessions: List<HistorySession>,
    val today: LocalDate,
    /** Lines describing actual versus target sessions for the week starting on the given Monday. */
    private val adherence: (LocalDate) -> List<String> = { emptyList() },
    /** Weekly summaries count back from here; the chat subject's date when history is cut there. */
    private val summaryEnd: LocalDate = today,
    /** The athlete's stated plan goals. */
    private val goals: List<String> = emptyList(),
) {
    fun upTo(sessionId: UUID): WorkoutHistoryCatalog {
        val index = sessions.indexOfFirst { it.id == sessionId }
        if (index < 0) return this
        return WorkoutHistoryCatalog(sessions.drop(index), today, adherence, sessions[index].date, goals)
    }

    /** Sessions containing this movement, in any workout, each reduced to that movement. */
    fun sessionsFor(matches: (HistoryExercise) -> Boolean): List<Pair<HistorySession, List<HistoryExercise>>> =
        sessions.mapNotNull { session ->
            session.exercises.filter(matches).takeIf { it.isNotEmpty() }?.let { session to it }
        }

    fun sessionsForName(name: String) = sessionsFor { it.name.equals(name.trim(), ignoreCase = true) }

    fun exerciseNames(): List<String> =
        sessions.flatMap { session -> session.exercises.map { it.name } }.distinct().sorted()

    fun trainingSummary(weeks: Int): String = buildString {
        val lastMonday = summaryEnd.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
        append("Today: ").append(today)
        goals.forEach { append('\n').append(it) }
        for (index in 0 until weeks) {
            val start = lastMonday.minusWeeks(index.toLong())
            val inWeek = sessions.filter { it.isDone && it.date >= start && it.date < start.plusWeeks(1) }
            append("\n\nWeek of ").append(start)
            if (today < start.plusWeeks(1)) append(" (current, not finished)")
            if (index == 0 && summaryEnd != today) append(" (up to the session this chat is about)")
            append(": ${inWeek.size} sessions")
            adherence(start).forEach { append('\n').append(it) }
            val exercises = inWeek.flatMap { it.exercises }
            appendMuscleSets("Work sets by primary muscle", exercises) { it.muscles }
            appendMuscleSets("Work sets by secondary muscle", exercises) { it.secondaryMuscles }
        }
    }

    private fun StringBuilder.appendMuscleSets(
        label: String,
        exercises: List<HistoryExercise>,
        muscles: (HistoryExercise) -> List<String>,
    ) {
        val totals = exercises
            .flatMap { exercise -> muscles(exercise).map { it to exercise.workSets.size } }
            .groupBy({ it.first }, { it.second })
            .mapValues { it.value.sum() }
            .filterValues { it > 0 }
        if (totals.isEmpty()) return
        append('\n').append(label).append(": ")
        append(totals.entries.sortedByDescending { it.value }.joinToString(", ") { "${it.key} ${it.value} sets" })
    }

    /** Best recorded values per exercise. No estimated one-rep maxima: only what was performed. */
    fun records(history: List<Pair<HistorySession, List<HistoryExercise>>>): String {
        val performed = history.filter { it.first.isDone }.flatMap { (session, exercises) ->
            exercises.flatMap { it.workSets }.map { session.date to it }
        }
        // Oldest first among equals, so a record keeps the date it was first reached.
        .asReversed()
        val lines = mutableListOf<String>()
        performed.filter { (it.second.weightKg ?: 0.0) > 0.0 && (it.second.reps ?: 0) > 0 }
            .maxWithOrNull(compareBy<Pair<LocalDate, HistorySet>> { it.second.weightKg }.thenBy { it.second.reps })
            ?.let { (date, set) -> lines += "heaviest set ${formatNumber(set.weightKg!!)} kg for ${set.reps} reps on $date" }
        performed.filter { (it.second.reps ?: 0) > 0 }
            .maxWithOrNull(compareBy<Pair<LocalDate, HistorySet>> { it.second.reps }.thenBy { it.second.weightKg ?: 0.0 })
            ?.let { (date, set) -> lines += "most reps ${set.line} on $date" }
        performed.filter { (it.second.durationSeconds ?: 0) > 0 }
            .maxByOrNull { it.second.durationSeconds!! }
            ?.let { (date, set) -> lines += "longest timed set ${set.line} on $date" }
        return lines.joinToString("; ")
    }

    companion object {
        val EMPTY = WorkoutHistoryCatalog(emptyList(), LocalDate.EPOCH)
    }
}

internal suspend fun buildWorkoutHistoryCatalog(
    workoutHistoryDao: WorkoutHistoryDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    workoutStore: WorkoutStore,
    today: LocalDate = LocalDate.now(),
    repTimings: Map<RepTimingKey, RepTiming> = emptyMap(),
): WorkoutHistoryCatalog {
    val exercisesByWorkout = workoutStore.workouts.associate { it.id to it.allExercises() }
    val anyExercise = exercisesByWorkout.values.flatten().associateBy { it.id }
    val definitions = workoutStore.exerciseDefinitions.associateBy { it.id }
    val ftpWatts = workoutStore.resolveFtpWatts(workoutHistoryDao)
    val userAge = workoutStore.birthDateYear.takeIf { it > 0 }?.let { today.year - it } ?: 0
    val setsByHistory = setHistoryDao.getAllSetHistories().groupBy { it.workoutHistoryId }
    // One row at a time, so only one session's sensor samples are in memory at once.
    val weekEntries = mutableListOf<WorkoutHistory>()
    val sessions = workoutHistoryDao.getWorkoutHistoryIndex().mapNotNull { entry ->
        val history = workoutHistoryDao.getWorkoutHistoryById(entry.id) ?: return@mapNotNull null
        weekEntries += history.copy(
            heartBeatRecords = emptyList(), ibiRecords = emptyList(), heartRateStreams = emptyMap(),
            heartRateStreamTimes = emptyMap(), cyclingPowerSamples = emptyList(), runningResults = emptyList(),
        )
        val workout = workoutStore.workouts.find { it.id == history.workoutId }
        val rows = setsByHistory[history.id].orEmpty()
            .filter { it.exerciseId != null && it.setData !is RestSetData }
            .sortedWith(compareBy<SetHistory> { it.executionSequence ?: it.order }.thenBy { it.startTime })
        if (rows.isEmpty() && history.runningResults.isEmpty()) return@mapNotNull null
        val rests = restHistoryDao.getByWorkoutHistoryIdOrdered(history.id)
        val progressions = exerciseSessionProgressionDao.getByWorkoutHistoryId(history.id)
            .associateBy { it.exerciseId }
        val template = exercisesByWorkout[history.workoutId].orEmpty().associateBy { it.id }
        val runs = history.runningResults.groupBy { it.exerciseId }
        val byExercise = rows.groupBy { it.exerciseId!! }
        val runOnlyIds = runs.keys.mapNotNull { runCatching { UUID.fromString(it) }.getOrNull() } - byExercise.keys

        val exercises = (byExercise.keys + runOnlyIds).map { exerciseId ->
            val exerciseRows = byExercise[exerciseId].orEmpty()
            val exercise = template[exerciseId] ?: anyExercise[exerciseId]
            val definitionId = exerciseRows.firstNotNullOfOrNull { it.exerciseDefinitionIdSnapshot }
                ?: exercise?.exerciseDefinitionId
            val definition = definitionId?.let(definitions::get)
            val workIds = exerciseRows.filterForInsightComparisonSets().mapTo(hashSetOf()) { it.id }
            val planned = progressions[exerciseId]?.expectedSets
                ?.joinToString(", ") { "${formatNumber(it.weight)} kg for ${it.reps} reps" }
                ?.takeIf { it.isNotBlank() }
                ?: template[exerciseId]?.sets
                    ?.filterNot { it is RestSet }
                    ?.joinToString(", ") { formatSetInlineForExport(it) }
                    ?.takeIf { it.isNotBlank() }
            HistoryExercise(
                exerciseId = exerciseId,
                definitionId = definitionId,
                name = exerciseRows.firstNotNullOfOrNull { it.exerciseNameSnapshot?.takeIf(String::isNotBlank) }
                    ?: exercise?.name ?: definition?.name ?: "Unknown exercise",
                muscles = (exercise?.muscleGroups ?: definition?.muscleGroups).orEmpty().map { it.label() },
                secondaryMuscles = (exercise?.secondaryMuscleGroups ?: definition?.secondaryMuscleGroups)
                    .orEmpty().map { it.label() },
                plan = planned,
                sets = exerciseRows.mapNotNull { row ->
                    row.toHistorySet(isWork = row.id in workIds)?.let { set ->
                        intervalEffortSummary(history, exercise, row, workoutStore, userAge, ftpWatts)
                            ?.let { set.copy(line = "${set.line}: $it", interval = true) }
                            ?: repTimingText(row, repTimings)?.let { set.copy(line = "${set.line} ($it)") }
                            ?: set
                    }
                } +
                    runs[exerciseId.toString()].orEmpty().map { it.toHistorySet() },
                restSeconds = rests.filter { it.exerciseId == exerciseId }.mapNotNull { rest ->
                    val start = rest.startTime
                    val end = rest.endTime
                    val elapsed = if (start != null && end != null) {
                        java.time.Duration.between(start, end).seconds.toInt()
                    } else {
                        (rest.setData as? RestSetData)?.startTimer
                    }
                    elapsed?.takeIf { it > 0 }
                },
            )
        }
        val heartRates = history.heartBeatRecords.filter { it > 0 }
        HistorySession(
            id = history.id,
            globalId = history.globalId,
            date = history.date,
            time = history.knownStartTimeOrNull()?.toLocalTime(),
            workoutName = history.recordedWorkoutName ?: workout?.name ?: "Unknown workout",
            isDone = history.isDone,
            finishedEarly = history.endReason == WorkoutSessionEndReason.FINISHED_EARLY,
            imported = history.origin == WorkoutHistoryOrigin.USER_IMPORTED,
            durationSeconds = history.knownDurationSecondsOrNull(),
            averageBpm = heartRates.takeIf { it.isNotEmpty() }?.average()?.roundToInt(),
            peakBpm = heartRates.maxOrNull(),
            signals = listOfNotNull(workout?.intent?.let { "Goal of this session: $it" }) + sessionSignalLines(history),
            exercises = exercises,
        )
    }.sortedWith(
        compareByDescending<HistorySession> { it.date }
            .thenByDescending { it.time != null }
            .thenByDescending { it.time }
            .thenByDescending { it.id.toString() }
    )

    val goals = planGoalLines(workoutStore, workoutStore.workoutPlans.map { it.id }, today)
    return WorkoutHistoryCatalog(withPreviousIntervals(sessions), today, goals = goals, adherence = { weekStart ->
        val weekEnd = weekStart.plusDays(6)
        val progress = WeeklyProgressResolver.resolveForWeek(
            workouts = workoutStore.weeklyProgressWorkouts(),
            workoutHistoriesInWeek = weekEntries.filter { it.date >= weekStart && it.date <= weekEnd },
            weekStart = weekStart,
            weekEnd = weekEnd,
            weeklyProgressOverrides = workoutStore.weeklyProgressOverrides,
        )
        progress.weeklyWorkoutsByActualTarget
            .filterValues { it.second > 0 }
            .map { (workout, count) -> "Plan ${workout.name}: ${count.first} of ${count.second} sessions" }
    })
}

/** [sessions] are newest first. */
internal fun withPreviousIntervals(sessions: List<HistorySession>): List<HistorySession> {
    fun HistorySession.intervals() = exercises.mapNotNull { exercise ->
        exercise.sets.filter { it.interval }.takeIf { it.isNotEmpty() }
            ?.let { sets -> "${exercise.name}: ${sets.joinToString("; ") { it.line }}" }
    }
    return sessions.mapIndexed { index, session ->
        if (session.intervals().isEmpty()) return@mapIndexed session
        val previous = sessions.subList(index + 1, sessions.size).firstOrNull {
            it.isDone && it.workoutName == session.workoutName && it.intervals().isNotEmpty()
        } ?: return@mapIndexed session
        session.copy(
            previousIntervals = listOf("Previous ${previous.workoutName} on ${previous.date}:") + previous.intervals()
        )
    }
}

/** Sensor readings that are recorded per session but absent from the Markdown exports. */
internal fun sessionSignalLines(history: WorkoutHistory): List<String> = buildList {
    history.restRmssdMs?.let { add("Between-set heart-rate variability RMSSD: ${formatNumber(it)} ms") }
    history.restSdnnMs?.let { add("Between-set heart-rate variability SDNN: ${formatNumber(it)} ms") }
    history.sweatLossMl?.let { add("Estimated sweat loss: $it ml") }
    val skinStart = history.skinTempStartC
    val skinMax = history.skinTempMaxC
    if (skinStart != null && skinMax != null) {
        add(String.format(Locale.US, "Skin temperature: start %.1f C, max %.1f C", skinStart, skinMax))
    }
    val power = history.cyclingPowerSamples
    if (power.isNotEmpty()) {
        val cadence = power.mapNotNull { it.cadenceRpm }.takeIf { it.isNotEmpty() }?.average()
        add(
            "Cycling power: average ${power.map { it.watts }.average().roundToInt()} W, " +
                "max ${power.maxOf { it.watts }} W" +
                (cadence?.let { ", average cadence ${it.roundToInt()} rpm" } ?: "")
        )
    }
}

/** Timings from the sensor sessions synced to this phone. */
internal fun loadRepTimings(context: Context): Map<RepTimingKey, RepTiming> =
    readRepTimings(File(context.filesDir, "motion_capture/sessions"))

/** Null unless the watch counted exactly the reps recorded for this set. */
internal fun repTimingText(set: SetHistory, timings: Map<RepTimingKey, RepTiming>): String? {
    val reps = when (val data = set.setData) {
        is WeightSetData -> data.actualReps
        is BodyWeightSetData -> data.actualReps
        else -> return null
    }
    val key = RepTimingKey(set.workoutHistoryId ?: return null, set.exerciseId ?: return null, set.setId, set.order.toInt())
    val timing = timings[key]?.takeIf { it.countedReps == reps && !set.skipped } ?: return null
    // Differences under 15% are within the normal variation between reps.
    val pace = when {
        timing.slowdownPercent >= 15 -> "last reps ${timing.slowdownPercent}% slower than first"
        timing.slowdownPercent <= -15 -> "last reps ${-timing.slowdownPercent}% faster than first"
        else -> "steady rep pace"
    }
    return "watch motion: about ${timing.workSeconds}s of work, $pace"
}

private fun RunningResult.toHistorySet(): HistorySet {
    val seconds = (elapsedTimeMillis / 1000).toInt()
    val line = buildString {
        append("run ${clock(seconds)}")
        distanceMeters?.let { append(String.format(Locale.US, ", %.2f km", it / 1000)) }
        averagePaceSecondsPerKilometer?.let { append(", pace ${clock(it.roundToInt())} per km") }
        averageHeartRateBpm?.let { append(", avg $it bpm") }
    }
    return HistorySet(line = line, isWork = true, durationSeconds = seconds)
}

private fun SetHistory.toHistorySet(isWork: Boolean): HistorySet? {
    val tag = if (isWork) "" else " [warm-up or calibration]"
    return when (val data = setData) {
        is WeightSetData -> HistorySet(
            line = "${formatNumber(data.actualWeight)} kg for ${data.actualReps} reps" +
                rirSuffix(data.autoRegulationRIR ?: data.calibrationRIR) + tag,
            isWork = isWork,
            weightKg = data.actualWeight,
            reps = data.actualReps,
        )
        is BodyWeightSetData -> HistorySet(
            line = "${formatNumber(data.getWeight())} kg for ${data.actualReps} reps" +
                (if (data.additionalWeight != 0.0) " (${formatNumber(data.additionalWeight)} kg added)" else "") +
                rirSuffix(data.autoRegulationRIR ?: data.calibrationRIR) + tag,
            isWork = isWork,
            weightKg = data.getWeight(),
            reps = data.actualReps,
        )
        else -> extractActualDurationSeconds(data)?.takeIf { it > 0 }?.let { seconds ->
            HistorySet(line = clock(seconds) + tag, isWork = isWork, durationSeconds = seconds)
        }
    }?.let { if (skipped) it.copy(line = "${it.line} (skipped)", isWork = false) else it }
}

private fun rirSuffix(rir: Double?): String = rir?.let { " (RIR ${formatNumber(it)})" }.orEmpty()

private fun clock(seconds: Int): String =
    String.format(Locale.US, "%d:%02d", seconds / 60, seconds % 60)

private fun Enum<*>.label(): String =
    name.removePrefix("FRONT_").removePrefix("BACK_").lowercase().replace('_', ' ')

private fun com.gabstra.myworkoutassistant.shared.Workout.allExercises(): List<Exercise> =
    workoutComponents.flatMap { component ->
        when (component) {
            is Exercise -> listOf(component)
            is Superset -> component.exercises
            else -> emptyList()
        }
    }
