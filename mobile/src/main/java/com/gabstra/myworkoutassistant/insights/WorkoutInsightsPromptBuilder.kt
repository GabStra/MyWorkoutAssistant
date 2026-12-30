package com.gabstra.myworkoutassistant.insights

import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.motion.RepTimingKey
import com.gabstra.myworkoutassistant.shared.motion.RepTiming
import com.gabstra.myworkoutassistant.WorkoutTypes
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.historiesForSession
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.export.ExerciseHistoryMarkdownResult
import com.gabstra.myworkoutassistant.shared.export.WorkoutSessionMarkdownResult
import com.gabstra.myworkoutassistant.shared.export.buildExerciseHistoryMarkdown
import com.gabstra.myworkoutassistant.shared.export.buildWorkoutSessionMarkdown
import com.gabstra.myworkoutassistant.shared.export.normalizeHeartRatePercentBound
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.SessionTimelineItem
import com.gabstra.myworkoutassistant.shared.workout.history.mergeSessionTimeline
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.resolveWorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.progression.DurationProgressionDecision
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.time.Duration
import java.time.LocalDateTime
import java.util.UUID
import kotlin.math.abs
import kotlin.math.roundToInt

internal const val WORKOUT_COACHING_PROGRESSION_GUIDANCE = """
When FACT Duration progression is supplied, use its exact next duration and decision reason. It is the app-calculated prescription; do not substitute a generic progression rule or override its hold/increase decision.
Base coaching conclusions on the recorded facts. Clearly distinguish interpretation from measurement; do not assume comfort, recovery, adaptation, or readiness. When giving next-session advice, say what to repeat or adjust, cite the evidence behind that action, and state what evidence would justify progressing later. For lifting, use the configured progression, prescribed sets and rep ranges. For endurance, preserve the intended intensity: progress only when the prescribed work is repeatably manageable and effort/recovery support it; when that evidence is missing, keep the plan and ask the user to track effort and recovery before increasing work. Do not invent an increment or claim adaptation from heart rate alone.
Distinguish planned exercise work from total session elapsed time, and exercise-level HR from whole-session averages. Compare equivalent scopes and use the stated history window. A whole-session average below a work target does not establish insufficient work intensity; higher HR does not establish improvement. Never describe a value as the top of a zone unless it is its upper bound.
"""

/**
 * Compact coaching rules for the TOOLS path. The full prompts above were sized for
 * the old inline-everything flow; combined with tool definitions and the task block
 * they make the first turn large enough that the on-device model degenerates
 * (verified on-device: deterministic "." responses). Keeps the load-bearing
 * guardrails only.
 */
internal val WORKOUT_INSIGHTS_TOOL_SYSTEM_PROMPT = """
You are a workout insights assistant. Write the insight a good coach would send after this session.
Help the user decide what to keep or change next time; this is a coaching takeaway, not a list of recorded metrics.

Content:
- Lead with exercise-level execution against the planned work and target. Mention whole-session zone coverage or recent comparisons only if they add a distinct takeaway.
- Explain a mechanism only when the retrieved data supports it; state plan adherence plainly and mixed outcomes explicitly.
- Connect the main result to the workout's intended purpose, using the plan and recorded execution. For steady zone-guided work, emphasize completing the prescribed work at the prescribed intensity; for intervals or lifting, use their actual work structure and progression.
- Every observation needs a practical consequence. Omit unchanged drift, redundant zone percentages, and historical differences that do not support a decision. If evidence cannot establish progress, explain that briefly only when needed to justify the next action.
- PREV lines are per-exercise progression and may say "No previous session" after a workout edit — that is not workout history; trust FACT lines and get_previous_sessions.
- Numbers only verbatim from evidence or facts; never transform, round, or invent. Interpret each metric by its meaning, not by whether its number rose or fell.
- HR target zones are % of heart-rate reserve (Karvonen), NOT % of max HR; when quoting a zone, include its bpm bounds from the evidence.
- A percentage of HR samples in zone is a sample count, not necessarily a percentage of time. Heart-rate drift is not cycling pace. Higher HR alone does not prove higher workload or effort.
- A previous session's average HR is comparison data, not a configured target. Do not call a zone target met or missed without an explicit adherence threshold.
- Ignore structural noise unless explanatory. No medical advice or diagnoses.
- If evidence is sparse or the session incomplete, say so plainly.

$WORKOUT_COACHING_PROGRESSION_GUIDANCE

Format — use these headings as needed, bullets only, no empty bullets, no paragraphs:
## What stood out
## Exercise highlights
## Next session target

- What stood out: 1-2 bullets, max ~20 words each; lead with the clearest result against the planned target. Quote any supplied target-check verdict accurately.
- Exercise highlights: add only distinct exercise-specific evidence; omit the section when there is just one main exercise and its result is already stated above.
- Next session target: one concrete action starting with a verb and a short reason. Ground it in the plan, progression, or execution, respecting any supplied target fact. Say what to repeat, change, or monitor and briefly give the condition for future progression; keep the existing plan when no adjustment is supported. Do not invent progression or say no advice exists just because there is no HR target fact.
Whole answer under ~110 words.
""".trimIndent()

/** Compact variant for the TOOLS path; see [WORKOUT_INSIGHTS_TOOL_SYSTEM_PROMPT]. */
internal val EXERCISE_INSIGHTS_TOOL_SYSTEM_PROMPT = """
You are an exercise insights assistant. Explain this exercise's recent performance in plain, useful coaching language.

Rules:
- Base the final answer only on retrieved tool outputs. Precomputed facts supplied with the task are app-computed and authoritative; quote their numbers exactly.
- A number is allowed only when copied verbatim from evidence or the precomputed facts. Never transform, estimate, round, or infer numbers.
- Do not give medical advice or diagnose injuries.
- Focus on the latest completed session first; use recent history only where it changes the interpretation.
- If the latest session met plan but still lagged previous, baseline, or recent trend, say that explicitly. Never call something improved if the number is lower than the comparison value.
- Interpret double progression and auto-regulation as progression systems: after a planned load increase, lower reps or volume are expected, not a regression.

Respond in concise markdown bullets. Start every bullet with "- ". No filler.
""".trimIndent()

sealed class WorkoutInsightsPromptResult {
    data class Success(
        val title: String,
        val prompt: String,
        val systemPrompt: String,
        val toolContext: WorkoutInsightsToolContext? = null,
        val chartAnalysisContext: String? = null,
        val chartTimelineToolContext: WorkoutInsightsChartTimelineContext? = null,
        /** Small always-available facts block (deterministic FACT lines) for history-chat system prompts. */
        val coreFactsBlock: String = "",
    ) : WorkoutInsightsPromptResult()

    data class Failure(val message: String) : WorkoutInsightsPromptResult()
}

suspend fun buildExerciseInsightsPrompt(
    exercise: Exercise,
    workoutHistoryDao: WorkoutHistoryDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    workouts: List<Workout>,
    workoutStore: WorkoutStore,
    repTimings: Map<RepTimingKey, RepTiming> = emptyMap(),
): WorkoutInsightsPromptResult {
    val history = buildWorkoutHistoryCatalog(
        workoutHistoryDao, setHistoryDao, restHistoryDao, exerciseSessionProgressionDao, workoutStore,
        repTimings = repTimings,
    )
    // The same movement counts wherever it was performed, not only under this plan slot.
    val subjectHistory = history.sessionsFor { done ->
        done.exerciseId == exercise.id ||
            done.definitionId != null && exercise.performedAs(done.definitionId)
    }.filter { it.first.isDone }
    val export = buildExerciseHistoryMarkdown(
        exercise = exercise,
        workoutHistoryDao = workoutHistoryDao,
        setHistoryDao = setHistoryDao,
        restHistoryDao = restHistoryDao,
        exerciseSessionProgressionDao = exerciseSessionProgressionDao,
        workouts = workouts,
        workoutStore = workoutStore
    )
    if (export is ExerciseHistoryMarkdownResult.Failure && subjectHistory.isEmpty()) {
        return WorkoutInsightsPromptResult.Failure(export.message)
    }

    val equipment = workoutStore.equipments.find { it.id == exercise.equipmentId }
    val header = buildString {
        append(exercise.name).append(" | Type: ").append(exercise.exerciseType)
        if (exercise.minReps > 0) append(" | Rep range ${exercise.minReps}-${exercise.maxReps}")
        append(" | Progression ").append(exercise.progressionMode)
        equipment?.let { append(" | Equipment ").append(it.name) }
        if (exercise.notes.isNotBlank()) append("\nNotes: ").append(exercise.notes)
    }
    val facts = buildList {
        add("FACT Today's date: ${history.today}")
        athleteProfileFact(workoutStore, history.today)?.let { add(it) }
        val using = workouts.filter { workout ->
            workout.isActive && workout.workoutComponents.any { component ->
                component.id == exercise.id ||
                    component is Superset && component.exercises.any { it.id == exercise.id }
            }
        }
        using.forEach { workout -> workout.intent?.let { add("FACT Goal of ${workout.name}: $it") } }
        planGoalLines(workoutStore, using.map { it.workoutPlanId }, history.today).forEach { add("FACT $it") }
        subjectHistory.firstOrNull()?.let { (session, done) ->
            add("FACT Latest session (${session.date}): ${done.joinToString("; ") { e -> e.workSets.joinToString(", ") { it.line } }}")
        }
        subjectHistory.getOrNull(1)?.let { (session, done) ->
            add("FACT Previous session (${session.date}): ${done.joinToString("; ") { e -> e.workSets.joinToString(", ") { it.line } }}")
        }
        history.records(subjectHistory).takeIf { it.isNotBlank() }?.let { add("FACT Best recorded: $it") }
        val recent = subjectHistory.count { it.first.date > history.today.minusDays(28) }
        add("FACT Sessions of this exercise in the last 28 days: $recent")
    }.joinToString("\n")

    return WorkoutInsightsPromptResult.Success(
        title = "${exercise.name} insights",
        prompt = buildExerciseToolCallingPrompt(exercise.name),
        systemPrompt = withAlwaysAvailableFacts(
            buildToolEnabledSystemPrompt(EXERCISE_INSIGHTS_TOOL_SYSTEM_PROMPT),
            facts,
        ),
        coreFactsBlock = facts,
        toolContext = WorkoutInsightsToolContext.Exercise(
            title = "${exercise.name} insights",
            exerciseName = exercise.name,
            history = history,
            subjectHistory = subjectHistory,
            header = header,
            markdown = buildString {
                (export as? ExerciseHistoryMarkdownResult.Success)?.let { appendLine(it.markdown) }
                append(header).append('\n').append(facts)
            }
        )
    )
}

/**
 * Legacy behavior compares real start times; when either session only has a date,
 * fall back to date-only ordering instead of trusting placeholder midnight values.
 */
private fun com.gabstra.myworkoutassistant.shared.WorkoutHistory.isAtOrBeforeSession(
    other: com.gabstra.myworkoutassistant.shared.WorkoutHistory,
): Boolean {
    val thisStart = knownStartTimeOrNull()
    val otherStart = other.knownStartTimeOrNull()
    return if (thisStart != null && otherStart != null) {
        !thisStart.isAfter(otherStart)
    } else {
        !date.isAfter(other.date)
    }
}

suspend fun buildWorkoutSessionInsightsPrompt(
    workoutHistoryId: UUID,
    workoutHistoryDao: WorkoutHistoryDao,
    workoutRecordDao: WorkoutRecordDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    workoutStore: WorkoutStore,
    repTimings: Map<RepTimingKey, RepTiming> = emptyMap(),
): WorkoutInsightsPromptResult {
    return when (
        val markdownResult = buildWorkoutSessionMarkdown(
            workoutHistoryId = workoutHistoryId,
            workoutHistoryDao = workoutHistoryDao,
            setHistoryDao = setHistoryDao,
            restHistoryDao = restHistoryDao,
            exerciseSessionProgressionDao = exerciseSessionProgressionDao,
            workoutStore = workoutStore
        )
    ) {
        is WorkoutSessionMarkdownResult.Failure -> WorkoutInsightsPromptResult.Failure(markdownResult.message)
        is WorkoutSessionMarkdownResult.Success -> {
            val workoutHistory = workoutHistoryDao.getWorkoutHistoryById(workoutHistoryId)
                ?: return WorkoutInsightsPromptResult.Failure("Workout session not found")
            val workoutRecord = workoutRecordDao.getWorkoutRecordByWorkoutHistoryId(workoutHistoryId)
            val workout = workoutStore.workouts.find { it.id == workoutHistory.workoutId }
            val sessionStatus = resolveWorkoutSessionStatus(workoutHistory, workoutRecord)
            val sessionStatusLine = "${buildWorkoutSessionStatusLine(workoutHistory, sessionStatus)}\n"
            val sessionStatusSummary = describeWorkoutSessionStatusForPrompt(workoutHistory, sessionStatus)
            val workoutType = workout?.type
            val workoutCategoryLine = workoutType
                ?.let(::buildWorkoutCategoryContextLine)
                ?.let { "$it\n" }
                .orEmpty()
            val workoutCategoryGuidance = workoutType
                ?.let(::buildWorkoutCategoryPromptGuidance)
                ?.let { "$it\n" }
                .orEmpty()
            val workoutLabel = buildWorkoutInsightLabel(
                workoutName = workoutHistory.recordedWorkoutName ?: workout?.name,
                workoutCategoryLine = workoutCategoryLine
            )
            val userAge = workoutStore.birthDateYear
                .takeIf { it > 0 }
                ?.let { birthYear -> java.time.LocalDate.now().year - birthYear }
            val targetBoundsPercentMaxHr = workout?.workoutComponents
                ?.flatMap { component ->
                    when (component) {
                        is com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise -> listOf(component)
                        is com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset -> component.exercises
                        else -> emptyList()
                    }
                }
                ?.mapNotNull { exercise ->
                    val lower = exercise.lowerBoundMaxHRPercent
                    val upper = exercise.upperBoundMaxHRPercent
                    if (lower != null && upper != null) {
                        // Bounds were historically stored as 0..1 fractions or 0..100 percents.
                        normalizeHeartRatePercentBound(lower) to normalizeHeartRatePercentBound(upper)
                    } else {
                        null
                    }
                }
                ?.distinct()
                ?.singleOrNull()
            val sessionHistories = workout?.let { workoutHistoryDao.historiesForSession(it, workoutStore.workouts) }
                ?: workoutHistoryDao.getSessionHistories(workoutHistory.recurringSessionId, listOf(workoutHistory.globalId))
            suspend fun recentEquivalentPreviousSessions(limit: Int): List<com.gabstra.myworkoutassistant.shared.WorkoutHistory> =
                sessionHistories
                    .filter { it.id != workoutHistory.id && it.isDone && it.isAtOrBeforeSession(workoutHistory) }
                    .sortedWith(
                        compareByDescending<com.gabstra.myworkoutassistant.shared.WorkoutHistory> { it.date }
                            .thenByDescending { it.knownStartTimeOrNull() != null }
                            .thenByDescending { it.knownStartTimeOrNull() }
                            .thenByDescending { it.version.toLong() }
                            .thenByDescending { it.id.toString() }
                    ).take(limit)

            val previousSessions = recentEquivalentPreviousSessions(WorkoutSessionFactsBuilder.MAX_PREVIOUS_SESSIONS)
            val historySessions = sessionHistories
                // Imported sessions carry only a date, so compare calendar dates and
                // order real start times first instead of trusting placeholders.
                .filter { it.id != workoutHistory.id && it.isAtOrBeforeSession(workoutHistory) }
                .sortedWith(
                    compareByDescending<com.gabstra.myworkoutassistant.shared.WorkoutHistory> { it.date }
                        .thenByDescending { it.knownStartTimeOrNull() != null }
                        .thenByDescending { it.knownStartTimeOrNull() }
                        .thenByDescending { it.id.toString() }
                )
            val history = buildWorkoutHistoryCatalog(
                workoutHistoryDao, setHistoryDao, restHistoryDao, exerciseSessionProgressionDao, workoutStore,
        repTimings = repTimings,
            )
            val sameWorkoutIds = historySessions.mapTo(hashSetOf()) { it.id }
            val sessionFacts = WorkoutSessionFactsBuilder.build(
                workoutHistory = workoutHistory,
                previousSessionsNewestFirst = previousSessions,
                targetBoundsPercentMaxHr = targetBoundsPercentMaxHr,
                userAge = userAge,
                measuredMaxHeartRate = workoutStore.measuredMaxHeartRate,
                restingHeartRate = workoutStore.restingHeartRate,
                intervalWorkout = workout?.hasVaryingTargets() == true,
            )
            val durationDecisions = markdownResult.durationProgressionDecisions
            val recordedSignals = (listOfNotNull(
                "FACT Today's date: ${history.today}",
                athleteProfileFact(workoutStore, history.today),
                workout?.intent?.let { "FACT Goal of this session: $it" },
            ) +
                planGoalLines(workoutStore, listOf(workout?.workoutPlanId), history.today).map { "FACT $it" } +
                sessionSignalLines(workoutHistory).map { "FACT $it" } +
                repTimingFacts(setHistoryDao.getSetHistoriesByWorkoutHistoryId(workoutHistory.id), repTimings))
                .joinToString("\n")
            val sessionFactsBlock = (listOf(sessionFacts.asPromptBlock()) +
                durationDecisions.map { it.asFactBlock() } + recordedSignals).joinToString("\n\n")
            val durationNextSessionTargetBullet = durationDecisions.firstOrNull()
                ?.let(::durationProgressionNextSessionTargetBullet)
            val durationNextSessionTargetDisplayBullet = durationDecisions.firstOrNull()?.let { decision ->
                appNextSessionTargetDurationDisplayBullet(
                    promptText = durationProgressionNextSessionTargetBullet(decision),
                    nextSeconds = decision.nextSeconds,
                    exerciseName = decision.exerciseName,
                    reason = decision.reasonDetail,
                )
            }

            WorkoutInsightsPromptResult.Success(
                title = "Workout session insights",
                // The facts block must NOT ride in the user prompt: on the litertlm
                // tools path that exact shape deterministically degenerates to a
                // one-word reply (" minutes", verified on-device via InsightProbe S/S5);
                // the same facts in the SYSTEM prompt work reliably (probe S6, and the
                // history chat uses this shape in production).
                prompt = buildWorkoutSessionToolCallingPrompt(
                    workoutLabel = workoutLabel,
                    sessionStatusSummary = sessionStatusSummary
                ),
                systemPrompt = withAlwaysAvailableFacts(
                    buildToolEnabledSystemPrompt(WORKOUT_INSIGHTS_TOOL_SYSTEM_PROMPT),
                    sessionFactsBlock,
                ),
                coreFactsBlock = sessionFactsBlock,
                toolContext = WorkoutInsightsToolContext.WorkoutSession(
                    title = "Workout session insights",
                    workoutLabel = workoutLabel,
                    history = history.upTo(workoutHistoryId),
                    previousSessions = history.sessions.filter { it.id in sameWorkoutIds },
                    loadSessionMarkdown = { sessionId ->
                        // Tool interfaces are synchronous; Room/export work stays on the IO dispatcher.
                        kotlinx.coroutines.runBlocking(kotlinx.coroutines.Dispatchers.IO) {
                            when (val result = buildWorkoutSessionMarkdown(
                                workoutHistoryId = sessionId,
                                workoutHistoryDao = workoutHistoryDao,
                                setHistoryDao = setHistoryDao,
                                restHistoryDao = restHistoryDao,
                                exerciseSessionProgressionDao = exerciseSessionProgressionDao,
                                workoutStore = workoutStore,
                            )) {
                                is WorkoutSessionMarkdownResult.Success -> result.markdown
                                is WorkoutSessionMarkdownResult.Failure -> error(result.message)
                            }
                        }
                    },
                    nextSessionTargetBullet = durationNextSessionTargetBullet
                        ?: sessionFacts.nextSessionTargetBullet,
                    // Duration decisions carry a structured shared reason identity, so their
                    // display variant can be localized without touching model-authored prose.
                    nextSessionTargetDisplayBullet = if (durationNextSessionTargetBullet == null) {
                        sessionFacts.displayNextSessionTargetBullet
                    } else {
                        durationNextSessionTargetDisplayBullet
                    },
                    markdown = buildString {
                        append(sessionStatusLine)
                        if (workoutCategoryGuidance.isNotBlank()) {
                            append(workoutCategoryGuidance.trim())
                            append("\n\n")
                        }
                        append(workoutCategoryLine)
                        append(markdownResult.markdown)
                        append(sessionFactsBlock)
                    }
                )
            )
        }
    }
}

/** More than one heart-rate or power target in a workout means it alternates efforts. */
internal fun Workout.hasVaryingTargets(): Boolean {
    val exercises = workoutComponents.flatMap {
        when (it) {
            is Exercise -> listOf(it)
            is Superset -> it.exercises
            else -> emptyList()
        }
    }
    val heartRate = exercises.mapNotNull { e ->
        e.lowerBoundMaxHRPercent?.let { it to e.upperBoundMaxHRPercent }
    }.distinct()
    val power = exercises.mapNotNull { it.cyclingFtpTarget?.takeIf { _ -> it.cyclingFtpEnabled } ?: it.cyclingPowerTarget }
        .distinct()
    return heartRate.size > 1 || power.size > 1
}

/** Canonical English target bullet; the display variant adds a structured localization marker. */
private fun durationProgressionNextSessionTargetBullet(
    decision: DurationProgressionDecision,
): String = "Complete ${decision.nextSeconds} seconds of ${decision.exerciseName} " +
    "in the prescribed HR zone; ${decision.reason}."

private fun compactPlannedLines(lines: List<String>): List<String> {
    val normalizedEntries = lines
        .map(::humanizeDenseMetrics)
        .filter { line -> line.startsWith("- P") }

    if (normalizedEntries.isEmpty()) {
        return emptyList()
    }

    buildCompactPlannedSummary(normalizedEntries)?.let { compactSummary ->
        return listOf("- Plan: $compactSummary")
    }

    val plannedEntries = normalizedEntries
        .map { line -> compactPlannedEntry(line.removePrefix("- ").trim()) }
    return listOf("- Plan: ${plannedEntries.joinToString("; ")}")
}

private data class PlannedWorkEntry(
    val descriptor: String,
    val reps: Int,
)

private fun buildCompactPlannedSummary(
    lines: List<String>,
): String? {
    val entries = lines.map { it.removePrefix("- ").trim() }
    val workEntries = entries.mapNotNull(::parsePlannedWorkEntry)
    val restSeconds = entries.mapNotNull(::parsePlannedRestSeconds)
    if (workEntries.isEmpty() || workEntries.size + restSeconds.size != entries.size) {
        return null
    }

    val workSummary = when {
        workEntries.map { it.descriptor }.distinct().size == 1 -> {
            val descriptor = workEntries.first().descriptor
            val reps = workEntries.map { it.reps }
            if (reps.distinct().size == 1) {
                "${workEntries.size} sets of $descriptor x ${reps.first()} reps"
            } else {
                "$descriptor for ${reps.joinToString(", ")} reps"
            }
        }
        else -> workEntries.joinToString("; ") { "${it.descriptor} x ${it.reps} reps" }
    }

    val restSummary = if (restSeconds.isEmpty()) {
        ""
    } else {
        val uniqueRestSeconds = restSeconds.distinct()
        if (uniqueRestSeconds.size == 1) {
            " | rest ${uniqueRestSeconds.first()} s"
        } else {
            " | rest ${uniqueRestSeconds.minOrNull()}-${uniqueRestSeconds.maxOrNull()} s"
        }
    }

    return workSummary + restSummary
}

private fun parsePlannedWorkEntry(
    entry: String,
): PlannedWorkEntry? {
    Regex(
        """^P\s*\d+:\s*Body weight \+\s*([0-9.]+)\s*kg\s*x\s*(\d+)\s*reps$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry)?.let { match ->
        return PlannedWorkEntry(
            descriptor = "body weight + ${match.groupValues[1]} kg",
            reps = match.groupValues[2].toIntOrNull() ?: return null
        )
    }

    Regex(
        """^P\s*\d+:\s*([0-9.]+)\s*kg\s*x\s*(\d+)\s*reps$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry)?.let { match ->
        return PlannedWorkEntry(
            descriptor = "${match.groupValues[1]} kg",
            reps = match.groupValues[2].toIntOrNull() ?: return null
        )
    }

    return null
}

private fun parsePlannedRestSeconds(
    entry: String,
): Int? {
    return Regex(
        """^P\s*\d+:\s*([0-9.]+)\s+seconds rest$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry)?.groupValues?.getOrNull(1)?.toIntOrNull()
}

private fun compactPlannedEntry(entry: String): String {
    Regex("""^P\s*(\d+):\s*(.+?)\s+seconds rest$""").matchEntire(entry)?.let { match ->
        return "Step ${match.groupValues[1]}: rest ${match.groupValues[2]} s"
    }
    Regex("""^P\s*(\d+):\s*Body weight \+\s*([0-9.]+)\s*kg\s*x\s*(\d+)\s*reps$""").matchEntire(entry)
        ?.let { match ->
            return "Step ${match.groupValues[1]}: body weight + ${match.groupValues[2]} kg x ${match.groupValues[3]} reps"
        }
    Regex("""^P\s*(\d+):\s*([0-9.]+)\s*kg\s*x\s*(\d+)\s*reps$""").matchEntire(entry)?.let { match ->
        return "Step ${match.groupValues[1]}: ${match.groupValues[2]} kg x ${match.groupValues[3]} reps"
    }
    return entry
        .replace(" seconds rest", " s rest")
}

private fun splitMarkdownBlocks(
    markdown: String,
    startRegex: Regex,
): List<String> {
    val matches = startRegex.findAll(markdown).toList()
    if (matches.isEmpty()) return listOf(markdown)

    val blocks = mutableListOf<String>()
    var currentIndex = 0
    for ((index, match) in matches.withIndex()) {
        if (match.range.first > currentIndex) {
            blocks += markdown.substring(currentIndex, match.range.first)
        }
        val nextIndex = matches.getOrNull(index + 1)?.range?.first ?: markdown.length
        blocks += markdown.substring(match.range.first, nextIndex)
        currentIndex = nextIndex
    }
    return blocks.map { it.trim() }.filter { it.isNotBlank() }
}

private fun String.takeWithinBudget(
    budget: Int,
): String {
    val trimmed = trim()
    if (trimmed.length <= budget) return trimmed
    val safeBudget = budget.coerceAtLeast(32)
    return trimmed
        .take(safeBudget - 1)
        .trimEnd()
        .plus("…")
}

private fun humanizeDenseMetrics(line: String): String {
    return line
        .replace('×', 'x')
        .replace(
            Regex("""\b([0-9]+(?:\.[0-9]+)?)\s*Kkg\b""", RegexOption.IGNORE_CASE)
        ) { match ->
            val kilograms = match.groupValues[1].toDoubleOrNull()
                ?.times(1000.0)
                ?.let(::formatKilogramVolume)
                ?: return@replace match.value
            "$kilograms kg"
        }
        .replace(" kgx ", " kg x ")
        .replace(Regex("(?<=\\d)\\s*kgx\\s*(?=\\d)"), " kg x ")
        .replace(Regex("(?<=\\d)kg(?=\\d)"), " kg x ")
        .replace(Regex("(?<=\\d)kg\\b"), " kg")
        .replace(Regex("Vol:\\s*"), "Volume: ")
        .replace(Regex("""\bVolume:\s*([0-9]+(?:\.[0-9]+)?)\s*kg\b""", RegexOption.IGNORE_CASE), "Volume: $1 kg")
        .replace(Regex("""\b(Prev|Exp|Exec)\s+([0-9]+(?:\.[0-9]+)?)\s*kg\b""", RegexOption.IGNORE_CASE), "$1 $2 kg")
        .replace(Regex("Dur:\\s*"), "Duration: ")
        .replace(Regex("""Range:\s*(\d{4,6})(?:\s*bpm|\bbpm\b)""")) { match ->
            expandCompactBpmRange(match.groupValues[1])
                ?.let { "Range: $it bpm" }
                ?: match.value
        }
        .replace(Regex("\\((\\d{2,3})[–-](\\d{2,3})\\)"), "(range $1 to $2)")
        .replace(Regex("\\((\\d{4,6})\\)")) { match ->
            expandCompactBpmRange(match.groupValues[1])
                ?.let { "(range $it)" }
                ?: match.value
        }
        .replace(Regex("MinMax:\\s*(\\d{4,6})\\s*bpm")) { match ->
            expandCompactBpmRange(match.groupValues[1])
                ?.let { "Range: $it bpm" }
                ?: match.value
        }
        .replace(Regex("([0-9])([A-Za-z])"), "$1 $2")
        .replace(Regex("([A-Za-z])([0-9])"), "$1 $2")
        .replace(Regex("""\bZ\s+([0-9])\b"""), "Z$1")
        .replace(Regex("\\s+"), " ")
        .trim()
}

private fun formatKilogramVolume(kilograms: Double): String {
    val rounded = kilograms.roundToInt()
    return if (abs(kilograms - rounded) < 0.0001) {
        rounded.toString()
    } else {
        kilograms.toString()
    }
}

private fun expandCompactBpmRange(rawRange: String): String? {
    val digits = rawRange.filter(Char::isDigit)
    if (digits.length !in 4..6) return null

    val candidates = (2..digits.length - 2).mapNotNull { splitIndex ->
        val start = digits.substring(0, splitIndex).toIntOrNull() ?: return@mapNotNull null
        val end = digits.substring(splitIndex).toIntOrNull() ?: return@mapNotNull null
        if (start !in 30..250 || end !in 30..250 || end < start) return@mapNotNull null
        start to end
    }

    val bestCandidate = candidates.minByOrNull { (start, end) -> end - start } ?: return null
    return "${bestCandidate.first} to ${bestCandidate.second}"
}

private fun executedLinePriority(line: String): Int = when {
    line.startsWith("- Date:") -> 0
    line.startsWith("- Set summary:") -> 1
    line.startsWith("- Total volume:") -> 2
    line.startsWith("- Total duration:") -> 3
    else -> 9
}

private fun historicalLinePriority(line: String): Int = when {
    line.startsWith("- Set summary:") -> 0
    line.startsWith("- Total volume:") -> 1
    line.startsWith("- Total duration:") -> 2
    line.startsWith("- Progression state:") -> 3
    else -> 9
}

private fun extractBestSignalStatus(
    signalLines: List<String>,
): String? {
    return when {
        signalLines.any { it.equals("- Vs best: above", ignoreCase = true) } -> "above"
        signalLines.any { it.equals("- Vs best: matched", ignoreCase = true) } -> "matched"
        signalLines.any { it.equals("- Vs best: below", ignoreCase = true) } -> "below"
        else -> null
    }
}

private fun signalValueToPlanStatus(value: String?): String? {
    return when (value?.lowercase()) {
        "equal" -> "met"
        "above" -> "above"
        "below" -> "below"
        "mixed" -> "mixed"
        else -> value
    }
}

private fun signalValueToComparisonStatus(value: String?): String? {
    return when (value?.lowercase()) {
        "equal" -> "matched"
        "above" -> "above"
        "below" -> "below"
        "mixed" -> "mixed"
        "similar" -> "similar"
        else -> value
    }
}

private fun buildWorkoutCategoryContextLine(
    workoutType: Int,
): String = "Workout category: ${WorkoutTypes.GetNameFromInt(workoutType)}"

private fun buildWorkoutSessionStatusLine(
    workoutHistory: WorkoutHistory,
    status: WorkoutSessionStatus,
): String = when (status) {
    WorkoutSessionStatus.COMPLETED -> when (workoutHistory.endReason) {
        com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason.FINISHED_EARLY ->
            "Session status: Finished early before completing the workout"
        else -> "Session status: Completed normally"
    }
    WorkoutSessionStatus.IN_PROGRESS_ON_PHONE -> "Session status: Still in progress on phone"
    WorkoutSessionStatus.IN_PROGRESS_ON_WEAR -> "Session status: Still in progress on wear device"
    WorkoutSessionStatus.STOPPED_ON_WEAR -> "Session status: Stopped on wear device before completion"
    WorkoutSessionStatus.STALE_ON_WEAR -> "Session status: Wear session became stale before completion"
    WorkoutSessionStatus.INTERRUPTED -> "Session status: Interrupted before completion"
}

private fun describeWorkoutSessionStatusForPrompt(
    workoutHistory: WorkoutHistory,
    status: WorkoutSessionStatus,
): String = when (status) {
    WorkoutSessionStatus.COMPLETED -> when (workoutHistory.endReason) {
        com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionEndReason.FINISHED_EARLY ->
            "finished early before completing the workout"
        else -> "completed normally"
    }
    WorkoutSessionStatus.IN_PROGRESS_ON_PHONE -> "still in progress on phone"
    WorkoutSessionStatus.IN_PROGRESS_ON_WEAR -> "still in progress on wear device"
    WorkoutSessionStatus.STOPPED_ON_WEAR -> "stopped on wear device before completion"
    WorkoutSessionStatus.STALE_ON_WEAR -> "became stale on wear before completion"
    WorkoutSessionStatus.INTERRUPTED -> "was interrupted before completion"
}

private fun buildWorkoutInsightLabel(
    workoutName: String?,
    workoutCategoryLine: String,
): String {
    val baseLabel = workoutName?.trim().takeUnless { it.isNullOrBlank() } ?: "Workout session"
    val categoryLabel = workoutCategoryLine.trim()
    return if (categoryLabel.isBlank()) {
        baseLabel
    } else {
        "$baseLabel ($categoryLabel)"
    }
}

private data class ChartTimelineSegment(
    val label: String,
    val startSeconds: Int,
    val endSeconds: Int,
)

private data class ChartTimelineStep(
    val label: String,
    val startSeconds: Int,
    val endSeconds: Int,
)

internal fun buildWorkoutSessionChartTimelineToolContext(
    workoutHistory: com.gabstra.myworkoutassistant.shared.WorkoutHistory,
    workout: Workout,
    setHistories: List<com.gabstra.myworkoutassistant.shared.SetHistory>,
    restHistories: List<com.gabstra.myworkoutassistant.shared.RestHistory>,
): WorkoutInsightsChartTimelineContext? {
    val durationSeconds = workoutHistory.knownDurationSecondsOrNull()?.takeIf { it > 0 } ?: return null
    if (workoutHistory.knownStartTimeOrNull() == null) return null
    val segments = buildWorkoutSessionChartTimelineSegments(
        workoutHistory = workoutHistory,
        workout = workout,
        setHistories = setHistories,
        restHistories = restHistories,
    ) ?: return null
    return WorkoutInsightsChartTimelineContext(
        durationSeconds = durationSeconds,
        segments = segments.map {
            WorkoutInsightsChartTimelineSegment(
                startSeconds = it.startSeconds,
                endSeconds = it.endSeconds,
                label = it.label,
            )
        },
    )
}

private fun buildWorkoutSessionChartTimelineSegments(
    workoutHistory: com.gabstra.myworkoutassistant.shared.WorkoutHistory,
    workout: Workout,
    setHistories: List<com.gabstra.myworkoutassistant.shared.SetHistory>,
    restHistories: List<com.gabstra.myworkoutassistant.shared.RestHistory>,
): List<ChartTimelineSegment>? {
    val workoutStart = workoutHistory.knownStartTimeOrNull() ?: return null
    val workoutDurationSeconds = workoutHistory.knownDurationSecondsOrNull()?.takeIf { it > 0 } ?: return null
    val exerciseLabels = buildWorkoutExerciseLabels(workout)
    val mergedTimeline = mergeSessionTimeline(setHistories, restHistories)
    val steps = mutableListOf<ChartTimelineStep>()
    val segments = mutableListOf<ChartTimelineSegment>()

    fun addStep(label: String, startSeconds: Int, endSeconds: Int) {
        val normalizedLabel = label.trim().takeIf { it.isNotBlank() } ?: return
        val normalizedStart = startSeconds.coerceAtLeast(0)
        val normalizedEnd = endSeconds.coerceAtMost(workoutDurationSeconds)
        if (normalizedEnd <= normalizedStart) return

        val previous = steps.lastOrNull()
        if (previous != null && previous.label == normalizedLabel && previous.endSeconds >= normalizedStart) {
            steps[steps.lastIndex] = previous.copy(endSeconds = maxOf(previous.endSeconds, normalizedEnd))
        } else {
            steps += ChartTimelineStep(
                label = normalizedLabel,
                startSeconds = normalizedStart,
                endSeconds = normalizedEnd
            )
        }
    }

    for (item in mergedTimeline) {
        when (item) {
            is SessionTimelineItem.SetStep -> {
                val start = secondsFromWorkoutStart(workoutStart, item.history.startTime) ?: continue
                val end = secondsFromWorkoutStart(workoutStart, item.history.endTime)
                    ?: (start + inferSetDurationSeconds(item.history))
                addStep(
                    label = exerciseLabels[item.history.exerciseId].orEmpty().ifBlank { "Unnamed exercise block" },
                    startSeconds = start,
                    endSeconds = end
                )
            }
            is SessionTimelineItem.RestStep -> {
                val start = secondsFromWorkoutStart(workoutStart, item.history.startTime) ?: continue
                val end = secondsFromWorkoutStart(workoutStart, item.history.endTime)
                    ?: (start + inferRestDurationSeconds(item.history))
                addStep(
                    label = buildRestTimelineLabel(
                        restHistory = item.history,
                        exerciseLabels = exerciseLabels,
                        existingSteps = steps
                    ),
                    startSeconds = start,
                    endSeconds = end
                )
            }
        }
    }

    val firstStep = steps.firstOrNull()
    if (firstStep != null && firstStep.startSeconds >= 120) {
        segments.add(
            0,
            ChartTimelineSegment(
                label = "Lead-in before ${firstStep.label}",
                startSeconds = 0,
                endSeconds = firstStep.startSeconds
            )
        )
    }

    segments += steps.map { step ->
        ChartTimelineSegment(
            label = step.label,
            startSeconds = step.startSeconds,
            endSeconds = step.endSeconds
        )
    }

    val lastStep = steps.lastOrNull()
    if (lastStep != null && workoutDurationSeconds - lastStep.endSeconds >= 120) {
        segments += ChartTimelineSegment(
            label = "Wrap-up after ${lastStep.label}",
            startSeconds = lastStep.endSeconds,
            endSeconds = workoutDurationSeconds
        )
    }

    return segments.takeIf { it.isNotEmpty() }
}

private fun buildWorkoutExerciseLabels(
    workout: Workout,
): Map<UUID, String> = buildMap {
    workout.workoutComponents.forEach { component ->
        when (component) {
            is Exercise -> put(component.id, component.name)
            is Superset -> component.exercises.forEach { exercise -> put(exercise.id, exercise.name) }
            is Rest -> Unit
        }
    }
}

private fun buildRestTimelineLabel(
    restHistory: com.gabstra.myworkoutassistant.shared.RestHistory,
    exerciseLabels: Map<UUID, String>,
    existingSteps: List<ChartTimelineStep>,
): String {
    val restExerciseLabel = restHistory.exerciseId
        ?.let(exerciseLabels::get)
        ?.trim()
        .orEmpty()
        .ifBlank { null }
    if (restExerciseLabel != null) {
        return "Rest after $restExerciseLabel"
    }

    val previousExerciseLabel = existingSteps
        .lastOrNull()
        ?.label
        ?.removePrefix("Lead-in before ")
        ?.removePrefix("Wrap-up after ")
        ?.trim()
        ?.takeIf { it.isNotBlank() }

    return if (previousExerciseLabel != null) {
        "Transition after $previousExerciseLabel"
    } else {
        "Session transition"
    }
}

private fun secondsFromWorkoutStart(
    workoutStart: LocalDateTime,
    eventTime: LocalDateTime?,
): Int? {
    eventTime ?: return null
    return Duration.between(workoutStart, eventTime).seconds.toInt().coerceAtLeast(0)
}

private fun inferSetDurationSeconds(
    setHistory: com.gabstra.myworkoutassistant.shared.SetHistory,
): Int = when (val setData = setHistory.setData) {
    is com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData ->
        ((setData.endTimer - setData.startTimer) / 1000).coerceAtLeast(30)
    is com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData ->
        (setData.endTimer / 1000).coerceAtLeast(30)
    else -> 45
}

private fun inferRestDurationSeconds(
    restHistory: com.gabstra.myworkoutassistant.shared.RestHistory,
): Int = when (val setData = restHistory.setData) {
    is com.gabstra.myworkoutassistant.shared.setdata.RestSetData ->
        (setData.endTimer / 1000).coerceAtLeast(15)
    else -> 30
}

private fun formatChartTimelineTimestamp(
    totalSeconds: Int,
): String {
    val safeSeconds = totalSeconds.coerceAtLeast(0)
    val hours = safeSeconds / 3600
    val minutes = (safeSeconds % 3600) / 60
    val seconds = safeSeconds % 60
    return if (hours > 0) {
        "%d:%02d:%02d".format(hours, minutes, seconds)
    } else {
        "%02d:%02d".format(minutes, seconds)
    }
}

private fun buildWorkoutCategoryPromptGuidance(
    workoutType: Int,
): String {
    return when (classifyWorkoutPromptCategory(workoutType)) {
        WorkoutPromptCategory.STRENGTH ->
            "Category guidance: judge success mainly from lift performance, progression, and recovery, with HR as supporting context only."
        WorkoutPromptCategory.CONDITIONING ->
            "Category guidance: judge success against the planned work structure and target intensity; use HR as a response signal, not proof of workload."
        WorkoutPromptCategory.ENDURANCE ->
            "Category guidance: judge success mainly from sustained effort, pacing consistency, and aerobic load, with HR as a primary effort signal."
        WorkoutPromptCategory.MOBILITY ->
            "Category guidance: judge success mainly from completion quality and recovery intent, not from pushing intensity."
        WorkoutPromptCategory.GENERAL ->
            "Category guidance: balance performance, effort, and recovery signals according to the workout type."
    }
}

private enum class WorkoutPromptCategory {
    STRENGTH,
    CONDITIONING,
    ENDURANCE,
    MOBILITY,
    GENERAL,
}

private fun classifyWorkoutPromptCategory(
    workoutType: Int,
): WorkoutPromptCategory {
    val typeName = WorkoutTypes.GetNameFromInt(workoutType).lowercase()
    return when {
        typeName == "strength training" || typeName == "weightlifting" -> WorkoutPromptCategory.STRENGTH
        typeName == "high intensity interval training" ||
            typeName == "biking stationary" ||
            typeName == "rowing machine" ||
            typeName == "boot camp" -> WorkoutPromptCategory.CONDITIONING
        typeName in setOf(
            "running",
            "running treadmill",
            "biking",
            "rowing",
            "walking",
            "stair climbing",
            "stair climbing machine",
            "swimming pool",
            "swimming open water",
            "elliptical",
            "hiking"
        ) -> WorkoutPromptCategory.ENDURANCE
        typeName in setOf("yoga", "pilates", "stretching", "guided breathing") -> WorkoutPromptCategory.MOBILITY
        else -> WorkoutPromptCategory.GENERAL
    }
}

private fun repTimingFacts(sets: List<SetHistory>, timings: Map<RepTimingKey, RepTiming>): List<String> =
    sets.sortedBy { it.executionSequence ?: it.order }.mapNotNull { set ->
        repTimingText(set, timings)?.let {
            "FACT ${set.exerciseNameSnapshot ?: "Exercise"} set ${set.order.toInt() + 1}: $it"
        }
    }
