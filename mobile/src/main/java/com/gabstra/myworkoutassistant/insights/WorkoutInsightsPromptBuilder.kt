package com.gabstra.myworkoutassistant.insights


import com.gabstra.myworkoutassistant.WorkoutTypes
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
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

private const val MIN_EXERCISE_SESSIONS = 2
/** The exporter writes "## S1 (date)"; older exports wrote "## S1: date". */
private val EXERCISE_SESSION_HEADING = Regex("(?m)^## S\\d+[: ]")
// Gemma 4 E4B/E2B bundles support up to 32K context; 8K keeps KV memory sane on
// 8GB devices while doubling the evidence budget the compactor works with.
private const val MODEL_CONTEXT_WINDOW_TOKENS = 8_192
private const val RESERVED_OUTPUT_TOKENS = 512
private const val RESERVED_SAFETY_TOKENS = 128
private const val MAX_INPUT_TOKEN_BUDGET =
    MODEL_CONTEXT_WINDOW_TOKENS - RESERVED_OUTPUT_TOKENS - RESERVED_SAFETY_TOKENS
private const val ESTIMATED_CHARS_PER_TOKEN_NUMERATOR = 3
private const val ESTIMATED_CHARS_PER_TOKEN_DENOMINATOR = 1
private const val TARGET_MARKDOWN_CHAR_BUDGET =
    MAX_INPUT_TOKEN_BUDGET * ESTIMATED_CHARS_PER_TOKEN_NUMERATOR / ESTIMATED_CHARS_PER_TOKEN_DENOMINATOR
private const val MIN_MARKDOWN_CHAR_BUDGET = 1_800
private const val MARKDOWN_BUDGET_REDUCTION_STEP = 300
private const val MAX_SECTION_CHAR_BUDGET = 2_400
private const val MAX_SUBSECTION_CHAR_BUDGET = 500
private const val MAX_SESSION_HR_LINES = 6

private const val FINAL_RESPONSE_NUMERIC_POLICY = """
Final-response numeric policy:
- Exact numbers are allowed only when copied verbatim from the evidence or the Precomputed session facts.
- When Precomputed session facts are supplied, prefer quoting them: they are computed by the app from the recorded data and are authoritative.
- Never transform, estimate, round, concatenate, or infer numeric values, and never write a number that is not present in the evidence or facts; describe those relationships qualitatively instead.
"""

private const val WORKOUT_INSIGHTS_SYSTEM_PROMPT_BASE = """
You are a workout insights assistant.

Goal:
Explain the workout in plain, useful coaching language.
Help the user decide what to keep or change next time. Connect each important observation to its practical meaning; omit metrics that do not affect that decision.

Rules:
- Use only the evidence returned by tools.
- Precomputed session facts, when supplied with the task, are computed by the app from the recorded data; treat them as authoritative and quote their numbers exactly.
- Do not invent data.
- Do not provide medical advice or diagnose injuries.
- If the data is sparse, trimmed, inconsistent, or the workout is incomplete, say so plainly.
- Do not describe an incomplete or stopped session as completed, finished, or fully completed unless the evidence says that directly.
- Preserve the direction of explicit evidence: if the data says zero, none, no previous, disabled, stopped, incomplete, missed, or below target, do not rewrite it as a positive or completed outcome.
- If metrics conflict, prefer the most explicit numeric fields first:
  1. explicit numeric fields such as Exec, Prev, Best, volume, duration, executed sets, reps, load, pace, distance, time
  2. progression fields such as Progression state, Vs expected, Vs previous, Vs baseline, expected sets, auto RIR
  3. session state and status labels
  4. HR cues from text metrics only
- If a status label conflicts with explicit numeric values, trust the numeric values.
- Interpret metric changes by their meaning; a lower value is not automatically better or worse.
- If one exercise improved and another regressed or lagged versus previous, say that explicitly.
- For lifting-dominant sessions, prioritize load, reps, completed work, and exercise-by-exercise comparison; use HR only as supporting context.
- Do not call recovery inadequate from elevated HR alone.
- Avoid generic advice.
- Write for a normal user, not for an analyst.
- Prefer plain language over internal labels such as "vs baseline", "load profile", "constraint", or "drift" unless those terms are necessary.
- Translate the data into direct coaching takeaways instead of restating metric labels.

Progression knowledge:
- Double progression means the app normally adds reps at the current working load until work sets reach the top of the rep range, then raises load when a suitable heavier weight is available.
- After a double-progression load increase, lower reps or lower total volume can be expected; do not call that a regression if the session met the expected sets or clearly advanced load as planned.
- Auto-regulation uses the same double-progression baseline, then adjusts later work sets during the session from rep performance or recorded auto RIR on non-last work sets.
- For auto-regulation, around 2 RIR or reps inside the target range usually means keep the load, clearly below the minimum rep target means the load was likely too high and later sets may drop, and clearly above the maximum rep target or higher RIR means later sets may rise.
- Treat auto-regulated load changes as intended when the set data supports them; do not flatten them into inconsistency or simple volume drift.
- Progression state PROGRESS/RETRY/DELOAD/FAILED and comparisons vs expected or previous describe the app's progression decision; expected sets are the session target, and previous successful baseline is the success baseline.
- For double-progression or auto-regulated exercises, judge success against expected sets and progression comparisons before raw total volume.

Respond in markdown using these sections:
## What stood out
## Exercise highlights
## Next session target

Requirements:
- Use as many bullets as needed for grounded, decision-useful details.
- Do not omit grounded, decision-useful details just to satisfy brevity, but merge related exercises when one concise bullet can cover them accurately.
- Keep each bullet short, focused, and non-redundant.
- Do not repeat the same fact in multiple sections; if a section would only repeat an earlier point, skip that bullet.
- If session status is not completed normally, mention that status early in `## What stood out`.
- When a previous-session target check fact is supplied, state its verdict in `## What stood out`.
- HR target zones are percent of heart-rate reserve (Karvonen: (HR − resting) / (max − resting)), NOT percent of max HR. When you mention a zone, say "X-Y% of heart-rate reserve" and include the bpm bounds from the evidence.
- A previous session's average HR is comparison data, not a configured zone target. Do not claim zone success or failure without a defined adherence threshold.
- `## Next session target` is one concrete action with a short reason, grounded in the plan, progression, or recorded execution. Respect any supplied target fact. Keeping the existing plan is valid when no adjustment is supported; do not invent a harder goal or report that advice is unavailable merely because there is no HR target fact.
- start every bullet with "- "
- no introduction or conclusion outside the required sections
- include HR when it changes or supports the interpretation, but do not let HR override clearer lifting evidence
- omit obvious filler
- do not force a negative point if the session was broadly solid

Before finalizing, silently verify:
- every claim is supported by the supplied evidence
- no bullet calls a change an improvement without supporting performance evidence
- mixed outcomes across exercises are stated explicitly when present
- double progression and auto-regulation are interpreted as progression systems, not as generic static targets
- the next-session target quotes the fact numbers exactly
- the wording is natural and user-friendly
"""

internal const val WORKOUT_COACHING_PROGRESSION_GUIDANCE = """
When FACT Duration progression is supplied, use its exact next duration and decision reason. It is the app-calculated prescription; do not substitute a generic progression rule or override its hold/increase decision.
Base coaching conclusions on the recorded facts. Clearly distinguish interpretation from measurement; do not assume comfort, recovery, adaptation, or readiness. When giving next-session advice, say what to repeat or adjust, cite the evidence behind that action, and state what evidence would justify progressing later. For lifting, use the configured progression, prescribed sets and rep ranges. For endurance, preserve the intended intensity: progress only when the prescribed work is repeatably manageable and effort/recovery support it; when that evidence is missing, keep the plan and ask the user to track effort and recovery before increasing work. Do not invent an increment or claim adaptation from heart rate alone.
Distinguish planned exercise work from total session elapsed time, and exercise-level HR from whole-session averages. Compare equivalent scopes and use the stated history window. A whole-session average below a work target does not establish insufficient work intensity; higher HR does not establish improvement. Never describe a value as the top of a zone unless it is its upper bound.
"""

internal val WORKOUT_INSIGHTS_SYSTEM_PROMPT = listOf(
    WORKOUT_INSIGHTS_SYSTEM_PROMPT_BASE.trimIndent(),
    WORKOUT_COACHING_PROGRESSION_GUIDANCE.trimIndent(),
    FINAL_RESPONSE_NUMERIC_POLICY.trimIndent()
).joinToString("\n\n")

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

private const val EXERCISE_INSIGHTS_SYSTEM_PROMPT_BASE = """
You are an exercise insights assistant.

Goal:
Explain a single exercise’s recent performance in plain, useful coaching language.

Rules:
- Use only the evidence returned by tools.
- Do not invent data.
- Do not provide medical advice or diagnose injuries.
- If the data is sparse, trimmed, inconsistent, or the latest session is not clearly completed, say so plainly.
- Focus on the latest completed session first; use recent history only where it changes the interpretation.
- Prioritize evidence in this order:
  1. explicit numeric fields such as executed vs expected sets, reps, load, volume, duration
  2. progression fields such as Progression state, Vs expected, Vs previous, Vs baseline, expected sets, auto RIR
  3. recent trend across sessions
  4. HR cues from text metrics only, as supporting context
- If a label conflicts with explicit numeric values, trust the numeric values.
- Never describe a metric as improved if the numeric value is lower than the comparison value.
- If the latest session met plan but still lagged previous, baseline, or recent trend, say that explicitly.
- If the latest session improved on one dimension but worsened on another, state that split clearly.
- For strength-oriented exercises, prioritize reps, load, completed sets, and volume.
- Use HR only as supporting context for effort, density, or recovery; do not treat it as the main progression signal unless the exercise is primarily conditioning-based.
- Mention later-set drop-off only if it meaningfully changes the interpretation.
- Avoid generic advice.
- Write for a normal user, not for an analyst.
- Prefer plain language over internal labels such as "vs baseline", "progression state", "constraint", or "drift" unless those terms are necessary.
- Translate the data into direct coaching takeaways instead of restating metric labels.

Progression knowledge:
- Double progression means the app normally adds reps at the current working load until work sets reach the top of the rep range, then raises load when a suitable heavier weight is available.
- After a double-progression load increase, lower reps or lower total volume can be expected; do not call that a regression if the session met the expected sets or clearly advanced load as planned.
- Auto-regulation uses the same double-progression baseline, then adjusts later work sets during the session from rep performance or recorded auto RIR on non-last work sets.
- For auto-regulation, around 2 RIR or reps inside the target range usually means keep the load, clearly below the minimum rep target means the load was likely too high and later sets may drop, and clearly above the maximum rep target or higher RIR means later sets may rise.
- Treat auto-regulated load changes as intended when the set data supports them; do not flatten them into inconsistency or simple volume drift.
- Progression state PROGRESS/RETRY/DELOAD/FAILED and comparisons vs expected or previous describe the app's progression decision; expected sets are the session target, and previous successful baseline is the success baseline.
- For double-progression or auto-regulated exercises, judge success against expected sets and progression comparisons before raw total volume.

Respond in markdown using these sections:
## What stood out
## Exercise trend

Requirements:
- Use as many bullets as needed for grounded, decision-useful details.
- Do not omit grounded, decision-useful details just to satisfy brevity, but merge related signals when one concise bullet can cover them accurately.
- Keep each bullet short, focused, and non-redundant.
- Do not repeat the same fact in multiple sections; if a section would only repeat an earlier point, skip that bullet.
- start every bullet with "- "
- no introduction or conclusion outside the required sections
- include HR when it changes or supports the interpretation, but do not let HR override clearer lifting evidence
- omit obvious filler
- do not force a negative point if the exercise was broadly solid

Before finalizing, silently verify:
- every claim is supported by the supplied evidence
- no bullet says something improved if the numeric value is lower
- mixed signals across latest session, baseline, and trend are stated explicitly when present
- double progression and auto-regulation are interpreted as progression systems, not as generic static targets
- the wording is natural and user-friendly
"""

internal val EXERCISE_INSIGHTS_SYSTEM_PROMPT = listOf(
    EXERCISE_INSIGHTS_SYSTEM_PROMPT_BASE.trimIndent(),
    FINAL_RESPONSE_NUMERIC_POLICY.trimIndent()
).joinToString("\n\n")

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

private data class CompactWorkoutSectionData(
    val heading: String,
    val subsections: List<CompactWorkoutSubsectionData>,
)

private data class CompactWorkoutSubsectionData(
    val title: String,
    val lines: List<String>,
)

internal data class CompactExerciseHistoryParts(
    val header: String,
    val sessions: List<String>,
)

private val WORKOUT_SESSION_ALLOWED_SUBSECTIONS = linkedSetOf(
    "Context",
    "Planned",
    "Athlete Context",
    "Session Heart Rate",
    "Executed",
    "Previous Session",
    "Best To Date",
    "Recovery Context",
    "Coaching Signals",
)

suspend fun buildExerciseInsightsPrompt(
    exercise: Exercise,
    workoutHistoryDao: WorkoutHistoryDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    workouts: List<Workout>,
    workoutStore: WorkoutStore,
): WorkoutInsightsPromptResult {
    val history = buildWorkoutHistoryCatalog(
        workoutHistoryDao, setHistoryDao, restHistoryDao, exerciseSessionProgressionDao, workoutStore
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
                workoutHistoryDao, setHistoryDao, restHistoryDao, exerciseSessionProgressionDao, workoutStore
            )
            val sameWorkoutIds = historySessions.mapTo(hashSetOf()) { it.id }
            val sessionFacts = WorkoutSessionFactsBuilder.build(
                workoutHistory = workoutHistory,
                previousSessionsNewestFirst = previousSessions,
                targetBoundsPercentMaxHr = targetBoundsPercentMaxHr,
                userAge = userAge,
                measuredMaxHeartRate = workoutStore.measuredMaxHeartRate,
                restingHeartRate = workoutStore.restingHeartRate,
            )
            val durationDecisions = markdownResult.durationProgressionDecisions
            val recordedSignals = (listOf("FACT Today's date: ${history.today}") +
                sessionSignalLines(workoutHistory).map { "FACT $it" }).joinToString("\n")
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

/** Canonical English target bullet; the display variant adds a structured localization marker. */
private fun durationProgressionNextSessionTargetBullet(
    decision: DurationProgressionDecision,
): String = "Complete ${decision.nextSeconds} seconds of ${decision.exerciseName} " +
    "in the prescribed HR zone; ${decision.reason}."

internal fun buildExercisePrompt(
    markdown: String,
): String = buildPromptWithinBudget(EXERCISE_INSIGHTS_SYSTEM_PROMPT) { charBudget ->
    val compactedMarkdown = compactExerciseHistoryMarkdown(
        markdown = markdown,
        markdownCharBudget = charBudget
    )

    normalizePromptLayout(
        listOf(
            "Analyze this exercise history and provide focused training insights.",
            "Focus on the latest completed session first, then use recent history only where it changes interpretation.",
            "Compare executed performance against expected work and the previous baseline, then explain any relevant trend.",
            "Include every grounded, decision-useful detail needed to explain whether the latest session beat, matched, or lagged plan, previous, baseline, or trend.",
            "Stay concise by combining related signals and avoiding repeated facts across sections.",
            "Interpret DOUBLE_PROGRESSION and AUTO_REGULATION as progression systems, not static load and volume targets.",
            "Use TAKEAWAY lines as authoritative user-facing comparison facts, and do not contradict them.",
            "When a TAKEAWAY says lower reps or volume are expected after a successful load increase, do not recommend reducing load just to match previous volume.",
            "If the latest session met plan but still lagged previous, baseline, or recent trend, say that explicitly.",
            "If load improved but reps, sets, or volume worsened, state that tradeoff clearly and account for planned double progression or auto-regulated adjustments when the evidence supports it.",
            "Exact numbers in the final markdown must be copied verbatim from the supplied evidence; describe anything without an exact evidence value qualitatively instead.",
            "",
            "Exercise history:",
            compactedMarkdown
        ).joinToString("\n")
    )
}

internal fun buildWorkoutSessionPrompt(
    markdown: String,
    workoutCategoryGuidance: String,
    workoutCategoryLine: String,
): String = buildPromptWithinBudget(WORKOUT_INSIGHTS_SYSTEM_PROMPT) { charBudget ->
    val compactedMarkdown = compactWorkoutSessionMarkdown(
        markdown = markdown,
        markdownCharBudget = charBudget
    )

    val guidanceBlock = listOfNotNull(
        workoutCategoryGuidance.trim().takeIf { it.isNotBlank() },
        buildWorkoutStructurePromptGuidance(
            workoutCategoryLine = workoutCategoryLine,
            markdown = compactedMarkdown
        )?.trim().takeIf { it?.isNotBlank() == true }
    ).joinToString("\n")

    normalizePromptLayout(
        listOfNotNull(
            "Analyze this recorded workout session and explain it in plain coaching language.",
            "Focus first on what mattered most in the latest session, then use plan, previous, best, and recent exercise context only where it changes the interpretation.",
            "Compare each exercise against plan, previous, and best-to-date performance.",
            "Include every grounded, decision-useful training detail instead of suppressing details for brevity.",
            "Stay concise by grouping exercises with the same takeaway and avoiding repeated facts across sections.",
            "For lifting-dominant sessions, interpret HR as supporting context and do not let it override clearer load, rep, set, and progression evidence.",
            "If the session status says it stopped before completion or was incomplete, say that plainly and do not describe it as completed.",
            "Preserve the direction of explicit evidence: if the data says zero, none, no previous, disabled, stopped, incomplete, missed, or below target, do not rewrite it as a positive or completed outcome.",
            "If current top load is higher than previous, mention it even when total volume is lower.",
            "If plan was met but performance still lagged previous or recent trend, say that clearly.",
            "If current volume is lower than previous, account for planned double-progression load jumps or auto-regulated load changes before calling it below previous.",
            "If Exec, Prev, Best, or Expected numbers disagree with status labels, trust the numbers.",
            "Interpret DOUBLE_PROGRESSION and AUTO_REGULATION as progression systems, not static load and volume targets.",
            "Use TAKEAWAY lines as authoritative user-facing comparison facts, and do not contradict them.",
            "Do not say an exercise reached the top or bottom of a rep range unless a TAKEAWAY line says that directly.",
            "When a TAKEAWAY says lower reps or volume are expected after a successful load increase, do not recommend reducing load just to match previous volume.",
            "Do not flatten mixed exercise results into overall progress when exercises diverge.",
            "Do not repeat internal labels; translate them into normal language.",
            "Exact numbers in the final markdown must be copied verbatim from the supplied evidence; describe anything without an exact evidence value qualitatively instead.",
            guidanceBlock.takeIf { it.isNotBlank() },
            "",
            "Workout session:",
            "${workoutCategoryLine}$compactedMarkdown"
        ).joinToString("\n")
    )
}

private inline fun buildPromptWithinBudget(
    systemPrompt: String,
    promptBuilder: (markdownCharBudget: Int) -> String,
): String {
    var markdownCharBudget = TARGET_MARKDOWN_CHAR_BUDGET
    var bestPrompt = promptBuilder(markdownCharBudget)

    while (
        estimateTokenCount(systemPrompt) + estimateTokenCount(bestPrompt) >
        MAX_INPUT_TOKEN_BUDGET &&
        markdownCharBudget > MIN_MARKDOWN_CHAR_BUDGET
    ) {
        markdownCharBudget = (markdownCharBudget - MARKDOWN_BUDGET_REDUCTION_STEP)
            .coerceAtLeast(MIN_MARKDOWN_CHAR_BUDGET)
        bestPrompt = promptBuilder(markdownCharBudget)
    }

    return bestPrompt
}

internal fun compactExerciseHistoryMarkdown(
    markdown: String,
    markdownCharBudget: Int = TARGET_MARKDOWN_CHAR_BUDGET,
): String {
    val trimmed = markdown.trim()
    val sessionBlocks = splitMarkdownBlocks(trimmed, EXERCISE_SESSION_HEADING)
    if (sessionBlocks.size <= 1) return trimmed.takeWithinBudget(markdownCharBudget)

    val header = compactExerciseHeader(sessionBlocks.first())
    val sessions = sessionBlocks.drop(1)
    val maxSessionsToKeep = sessions.size

    for (sessionsToKeep in maxSessionsToKeep downTo MIN_EXERCISE_SESSIONS) {
        val recentSessions = addExerciseHistoryTakeaways(
            sessions.takeLast(sessionsToKeep).mapNotNull(::compactExerciseSessionBlock)
        )
        val candidate = buildString {
            append(header.trim())
            append("\n\n")
            if (sessionsToKeep < sessions.size) {
                append("_Only the most recent ")
                append(sessionsToKeep)
                append(" sessions are included below to stay within the local model context window._\n\n")
            }
            append(recentSessions.joinToString("\n\n") { it.trim() })
        }.trim()
        if (candidate.length <= markdownCharBudget) {
            return candidate
        }
    }

    val fallbackSessions = sessions
        .takeLast(MIN_EXERCISE_SESSIONS)
        .mapNotNull(::compactExerciseSessionBlock)
        .let(::addExerciseHistoryTakeaways)
        .map { it.takeWithinBudget(MAX_SECTION_CHAR_BUDGET) }
    return buildString {
        append(header.takeWithinBudget(MAX_SECTION_CHAR_BUDGET))
        append("\n\n")
        append("_Only the most recent ")
        append(MIN_EXERCISE_SESSIONS)
        append(" sessions are included below, with older details trimmed to fit the local model context window._\n\n")
        append(fallbackSessions.joinToString("\n\n"))
    }.trim().takeWithinBudget(markdownCharBudget)
}

internal fun compactExerciseHistoryParts(
    markdown: String,
): CompactExerciseHistoryParts {
    val trimmed = markdown.trim()
    val sessionBlocks = splitMarkdownBlocks(trimmed, EXERCISE_SESSION_HEADING)
    if (sessionBlocks.size <= 1) {
        return CompactExerciseHistoryParts(
            header = trimmed,
            sessions = emptyList()
        )
    }

    return CompactExerciseHistoryParts(
        header = compactExerciseHeader(sessionBlocks.first()),
        sessions = addExerciseHistoryTakeaways(
            sessionBlocks.drop(1).mapNotNull(::compactExerciseSessionBlock)
        )
    )
}

private fun compactExerciseHeader(
    headerMarkdown: String,
): String {
    val lines = headerMarkdown
        .lines()
        .map { it.trimEnd() }
        .filter { it.isNotBlank() }

    val compacted = lines.filterNot { line ->
        line.contains("| Weights:", ignoreCase = true) ||
            line.startsWith("- Max HR:", ignoreCase = true) ||
            line.startsWith("- Age:", ignoreCase = true)
    }.map { line ->
        if (line.startsWith("# ") && line.contains("| Weights:")) {
            line.substringBefore("| Weights:").trimEnd()
        } else {
            humanizeDenseMetrics(normalizeCompactRangeLine(line))
        }
    }

    return compacted.joinToString("\n")
}

private fun compactExerciseSessionBlock(
    sessionMarkdown: String,
): String? {
    val trimmed = sessionMarkdown.trim()
    if (trimmed.isBlank()) return null

    val parts = splitMarkdownBlocks(trimmed, Regex("(?m)^#### "))
    val headingBlockLines = parts.firstOrNull()
        ?.lineSequence()
        ?.map { it.trim() }
        ?.filter { it.isNotBlank() }
        ?.toList()
        .orEmpty()
    val heading = headingBlockLines.firstOrNull().orEmpty()
    if (heading.isBlank()) return null

    val metadataLines = headingBlockLines.drop(1)
        .filter { line ->
            line.startsWith("- Template position:") ||
                line.startsWith("- Session BW:")
        }
        .take(2)

    val compactedSubsections = parts.drop(1).mapNotNull { subsection ->
        val normalized = subsection.trim()
        val title = normalized.substringBefore('\n').removePrefix("#### ").trim()
        when (title) {
            "Session Heart Rate" -> compactExerciseSessionHeartRateSubsection(normalized)
            "Exercise Heart Rate" -> compactExerciseSessionHeartRateSubsection(normalized)
            "Progression Context" -> compactExerciseProgressionSubsection(normalized)
            "Executed Timeline" -> compactExerciseTimelineSubsection(normalized)
            else -> null
        }
    }

    if (compactedSubsections.isEmpty()) {
        // The current exporter uses level-3 headings; keep those blocks or the sets are lost.
        val level3 = headingBlockLines.any { it.startsWith("### ") }
        return (if (level3) headingBlockLines else listOf(heading).plus(metadataLines))
            .joinToString("\n")
            .takeWithinBudget(MAX_SECTION_CHAR_BUDGET)
    }

    return buildString {
        append(compactExerciseSessionHeading(heading))
        append('\n')
        metadataLines.forEach { line ->
            append(compactStructuredMetadataLine(line))
            append('\n')
        }
        compactedSubsections.forEachIndexed { index, subsection ->
            append('\n')
            append(subsection)
            if (index < compactedSubsections.lastIndex) {
                append('\n')
            }
        }
    }.trim().takeWithinBudget(MAX_SECTION_CHAR_BUDGET)
}

private fun addExerciseHistoryTakeaways(
    compactedSessions: List<String>,
): List<String> {
    if (compactedSessions.size < 2) return compactedSessions
    return compactedSessions.mapIndexed { index, session ->
        val previousSession = compactedSessions.getOrNull(index - 1)
        val takeawayLine = previousSession?.let { previous ->
            buildExerciseHistorySessionTakeawayLine(
                currentSession = session,
                previousSession = previous
            )
        }
        if (takeawayLine == null) {
            session
        } else {
            appendExerciseHistoryTakeawayLine(session, takeawayLine)
        }
    }
}

private fun appendExerciseHistoryTakeawayLine(
    session: String,
    takeawayLine: String,
): String {
    val lines = session.lines()
    val progressionIndex = lines.indexOfFirst { it.startsWith("PROG ") }
    if (progressionIndex < 0) {
        return buildString {
            append(session)
            append('\n')
            append(takeawayLine)
        }
    }
    return buildString {
        lines.forEachIndexed { index, line ->
            append(line)
            append('\n')
            if (index == progressionIndex) {
                append(takeawayLine)
                append('\n')
            }
        }
    }.trimEnd()
}

private fun buildExerciseHistorySessionTakeawayLine(
    currentSession: String,
    previousSession: String,
): String? {
    val currentProgression = parseExerciseHistoryProgressionLine(currentSession) ?: return null
    val previousProgression = parseExerciseHistoryProgressionLine(previousSession) ?: return null
    val currentEntries = currentProgression.executedEntries
    val previousEntries = previousProgression.executedEntries
    if (currentEntries.isEmpty() || previousEntries.isEmpty()) return null

    val loadStatus = compareDoubleValues(
        currentEntries.maxOf { it.load },
        previousEntries.maxOf { it.load }
    )
    val repStatus = compareIntValues(
        currentEntries.sumOf { it.setCount * it.reps },
        previousEntries.sumOf { it.setCount * it.reps }
    )
    val volumeStatus = compareNullableDoubleValues(
        currentProgression.executedVolumeKg,
        previousProgression.executedVolumeKg
    )

    val previousPhrase = when {
        loadStatus == "above" &&
            repStatus == "below" &&
            volumeStatus == "below" &&
            (currentProgression.planStatus == "above" || currentProgression.planStatus == "matched") ->
            "successful load increase; lower reps and volume are expected after the jump"
        loadStatus == "above" && repStatus == "below" && volumeStatus == "below" ->
            "heavier than the previous session, but with fewer reps and lower volume"
        loadStatus == "above" && (repStatus == "above" || volumeStatus == "above") ->
            "heavier than the previous session with more total work"
        loadStatus == "above" ->
            "heavier than the previous session"
        loadStatus == "matched" && repStatus == "above" && volumeStatus == "above" ->
            "same load as the previous session, with more reps and volume"
        loadStatus == "matched" && repStatus == "above" ->
            "same load as the previous session, with more reps"
        loadStatus == "matched" && volumeStatus == "above" ->
            "same load as the previous session, with more volume"
        loadStatus == "matched" && repStatus == "below" && volumeStatus == "below" ->
            "same load as the previous session, but with fewer reps and lower volume"
        loadStatus == "matched" && volumeStatus == "matched" ->
            "matched the previous session"
        loadStatus == "below" && (repStatus == "above" || volumeStatus == "above") ->
            "lighter than the previous session, but with more total work"
        loadStatus == "below" ->
            "lighter than the previous session"
        volumeStatus == "above" ->
            "more total work than the previous session"
        volumeStatus == "below" ->
            "less total work than the previous session"
        volumeStatus == "matched" ->
            "matched the previous session"
        else -> null
    }

    val planPhrase = currentProgression.planStatus?.let(::planStatusPhrase)
    val baselinePhrase = when (currentProgression.baselineStatus) {
        "above" -> "above the previous successful baseline"
        "matched" -> "matched the previous successful baseline"
        "below" -> "below the previous successful baseline"
        else -> null
    }
    val phrases = listOfNotNull(previousPhrase, planPhrase, baselinePhrase).distinct()
    if (phrases.isEmpty()) return null
    return "TAKEAWAY ${phrases.joinToString("; ")}."
}

private data class ExerciseHistoryProgressionData(
    val executedEntries: List<PromptSetSummaryEntry>,
    val executedVolumeKg: Double?,
    val planStatus: String?,
    val baselineStatus: String?,
)

private fun parseExerciseHistoryProgressionLine(
    session: String,
): ExerciseHistoryProgressionData? {
    val progressionLine = session.lineSequence()
        .firstOrNull { it.startsWith("PROG ") }
        ?: return null
    val payload = progressionLine.removePrefix("PROG ")
    val executedEntries = extractPromptSetSummaryEntriesFromPayload(
        extractStructuredPayloadValue(payload, "Executed")
    )
    return ExerciseHistoryProgressionData(
        executedEntries = executedEntries,
        executedVolumeKg = parseExerciseHistoryExecutedVolumeKg(payload),
        planStatus = (
            extractStructuredPayloadValue(payload, "Vs target")
                ?: extractStructuredPayloadValue(payload, "Vs expected")
            )?.toSignalStatus(),
        baselineStatus = extractStructuredPayloadValue(payload, "Vs success baseline")?.toSignalStatus(),
    )
}

private fun extractStructuredPayloadValue(
    payload: String,
    label: String,
): String? {
    val prefix = "$label:"
    return payload
        .split('|')
        .firstNotNullOfOrNull { part ->
            val trimmed = part.trim()
            if (!trimmed.startsWith(prefix, ignoreCase = true)) {
                null
            } else {
                trimmed.removePrefix(prefix).trim().takeIf { it.isNotBlank() }
            }
        }
}

private fun extractPromptSetSummaryEntriesFromPayload(
    payload: String?,
): List<PromptSetSummaryEntry> {
    return payload
        ?.split(';')
        ?.map { it.trim() }
        ?.mapNotNull(::parsePromptSetSummaryEntry)
        .orEmpty()
}

private fun parseExerciseHistoryExecutedVolumeKg(
    payload: String,
): Double? {
    val execValue = Regex("""\bVolume:\s*.*?\bExec\s+([^|]+)""", RegexOption.IGNORE_CASE)
        .find(payload)
        ?.groupValues
        ?.getOrNull(1)
        ?.trim()
        ?: return null
    return parseVolumeMetricKg(execValue)
}

private fun String.toSignalStatus(): String {
    return when (trim().lowercase()) {
        "equal", "met" -> "matched"
        else -> trim().lowercase()
    }
}

private fun compareDoubleValues(
    current: Double,
    previous: Double,
): String {
    return when {
        abs(current - previous) < 0.0001 -> "matched"
        current > previous -> "above"
        else -> "below"
    }
}

private fun compareNullableDoubleValues(
    current: Double?,
    previous: Double?,
): String? {
    if (current == null || previous == null) return null
    return compareDoubleValues(current, previous)
}

private fun compareIntValues(
    current: Int,
    previous: Int,
): String {
    return when {
        current == previous -> "matched"
        current > previous -> "above"
        else -> "below"
    }
}

private fun compactExerciseSessionHeartRateSubsection(
    subsectionMarkdown: String,
): String? {
    val lines = subsectionMarkdown
        .lineSequence()
        .drop(1)
        .map { it.trim() }
        .filter { it.isNotBlank() }
        .toList()

    val compactedLines = listOfNotNull(buildApproxZoneTimeLine(lines))

    if (compactedLines.isEmpty()) return null
    return renderExerciseSubsection("Session Heart Rate", compactedLines)
}

private fun compactExerciseProgressionSubsection(
    subsectionMarkdown: String,
): String? {
    val lines = subsectionMarkdown
        .lineSequence()
        .drop(1)
        .map { it.trim() }
        .filter { it.isNotBlank() }
        .toList()

    val compactedLines = lines
        .filterNot { line ->
            line.startsWith("- Set Differences:") ||
                line.startsWith("- Note:")
        }
        .map { line ->
            line
                .replace("- State:", "- Progression state:")
                .replace("- Comparison vs expected:", "- Vs expected:")
                .replace("- Comparison vs previous successful baseline:", "- Vs previous baseline:")
        }
        .map(::normalizeMetricLine)
        .map(::compactRepeatedEntryListLine)
        .filter { line ->
            line.startsWith("- Progression state:") ||
                line.startsWith("- Previous:") ||
                line.startsWith("- Expected:") ||
                line.startsWith("- Executed:") ||
                line.startsWith("- Vs expected:") ||
                line.startsWith("- Vs previous baseline:") ||
                line.startsWith("- Vs success baseline:") ||
                line.startsWith("- Volume:")
        }
        .map(::compactLabelLine)
        .take(6)

    if (compactedLines.isEmpty()) return null
    return renderExerciseSubsection("Progression Context", compactedLines)
}

private fun compactExerciseTimelineSubsection(
    subsectionMarkdown: String,
): String? {
    val lines = subsectionMarkdown
        .lineSequence()
        .drop(1)
        .map { it.trim() }
        .filter { it.isNotBlank() }
        .toList()

    val compactedSetLines = lines
        .filter(::isExerciseTimelineWorkSetLine)
        .map(::normalizeCompactRangeLine)
        .map(::humanizeDenseMetrics)
        .take(2)
    val compactedLines = compactedSetLines
        .plus(listOfNotNull(buildRestBetweenWorkSetsLine(lines)))

    if (compactedLines.isEmpty()) return null
    return renderExerciseSubsection("Executed Timeline", compactedLines)
}

private data class RestBetweenWorkSetsEntry(
    val elapsed: String?,
    val planned: String?,
)

private fun buildRestBetweenWorkSetsLine(
    lines: List<String>,
): String? {
    val restEntries = mutableListOf<RestBetweenWorkSetsEntry>()
    var previousWasWork = false
    lines.forEachIndexed { index, line ->
        val isWork = isExerciseTimelineWorkSetLine(line)
        if (line.startsWith("Rest:", ignoreCase = true) && previousWasWork) {
            val hasLaterWork = lines.drop(index + 1).any(::isExerciseTimelineWorkSetLine)
            if (hasLaterWork) {
                parseRestBetweenWorkSetsEntry(line)?.let(restEntries::add)
            }
        }
        if (isWork) previousWasWork = true
    }
    if (restEntries.isEmpty()) return null

    val elapsedValues = restEntries.mapNotNull { it.elapsed }.take(5)
    if (elapsedValues.isEmpty()) return null
    val hiddenCount = (restEntries.size - elapsedValues.size).coerceAtLeast(0)
    val plannedValues = restEntries.mapNotNull { it.planned }.distinct()
    val plannedSuffix = when (plannedValues.size) {
        0 -> ""
        1 -> " (planned ${plannedValues.first()})"
        else -> " (planned varies)"
    }
    val overflowSuffix = if (hiddenCount > 0) " +$hiddenCount more" else ""
    return "- Rest between sets: ${elapsedValues.joinToString(", ")}$overflowSuffix$plannedSuffix"
}

private fun isExerciseTimelineWorkSetLine(
    line: String,
): Boolean {
    val trimmed = line.trim()
    return Regex("""^(?:\[skipped]\s*)?(?:S)?\d+:""").containsMatchIn(trimmed)
}

private fun parseRestBetweenWorkSetsEntry(
    line: String,
): RestBetweenWorkSetsEntry? {
    val elapsed = Regex("""Rest:\s*([0-9:]+)\s+elapsed""", RegexOption.IGNORE_CASE)
        .find(line)
        ?.groupValues
        ?.getOrNull(1)
    val plannedFromElapsed = Regex("""\(([0-9:]+)\s+planned\)""", RegexOption.IGNORE_CASE)
        .find(line)
        ?.groupValues
        ?.getOrNull(1)
    val plannedOnly = Regex("""Rest:\s*([0-9:]+)\s+planned""", RegexOption.IGNORE_CASE)
        .find(line)
        ?.groupValues
        ?.getOrNull(1)
    val planned = plannedFromElapsed ?: plannedOnly
    if (elapsed == null && planned == null) return null
    return RestBetweenWorkSetsEntry(
        elapsed = elapsed ?: planned,
        planned = planned
    )
}

private fun renderExerciseSubsection(
    title: String,
    lines: List<String>,
): String = renderStructuredSubsection(title, lines)

internal fun compactWorkoutSessionMarkdown(
    markdown: String,
    markdownCharBudget: Int = TARGET_MARKDOWN_CHAR_BUDGET,
): String {
    val trimmed = markdown.trim()

    val blocks = splitMarkdownBlocks(trimmed, Regex("(?m)^### "))
    if (blocks.size <= 1) {
        return compactWorkoutTopLevelBlock(trimmed).takeWithinBudget(markdownCharBudget)
    }

    val header = compactWorkoutTopLevelBlock(blocks.first().trim())
    val compactSections = blocks.drop(1).mapNotNull { compactWorkoutSectionData(it) }
    val structureLines = blocks.drop(1).mapNotNull { compactWorkoutStructureLine(it) }

    val compacted = buildString {
        append(header)
        append("\n\n")
        append(compactSections.joinToString("\n\n") { renderCompactWorkoutSection(it) })
        if (structureLines.isNotEmpty()) {
            append("\n\n")
            append(structureLines.joinToString("\n"))
        }
    }.trim()

    if (compacted.length <= markdownCharBudget) return compacted

    val reducedSections = compactSections.map { renderCompactWorkoutSection(it).takeWithinBudget(MAX_SECTION_CHAR_BUDGET) }
    return buildString {
        append(header.takeWithinBudget(MAX_SECTION_CHAR_BUDGET))
        append("\n\n")
        append(reducedSections.joinToString("\n\n"))
        if (structureLines.isNotEmpty()) {
            append("\n\n")
            append(structureLines.joinToString("\n"))
        }
    }.trim().takeWithinBudget(markdownCharBudget)
}

private fun compactWorkoutTopLevelBlock(blockMarkdown: String): String {
    val trimmed = blockMarkdown.trim()
    if (!trimmed.contains("#### ")) {
        return trimmed
            .lines()
            .map(::compactWorkoutHeaderLine)
            .joinToString("\n")
            .trim()
    }

    val lines = trimmed.lines()
    val firstSubsectionIndex = lines.indexOfFirst { it.startsWith("#### ") }
    if (firstSubsectionIndex == -1) {
        return trimmed
    }

    val header = lines.take(firstSubsectionIndex)
        .map(::compactWorkoutHeaderLine)
        .joinToString("\n")
        .trim()
    val subsectionsMarkdown = lines.drop(firstSubsectionIndex)
        .joinToString("\n")
        .trim()
    val subsections = splitMarkdownBlocks(subsectionsMarkdown, Regex("(?m)^#### "))
        .mapNotNull { subsection ->
            val normalized = subsection.trim()
            val title = normalized.substringBefore('\n').removePrefix("#### ").trim()
            if (title !in WORKOUT_SESSION_ALLOWED_SUBSECTIONS) return@mapNotNull null
            compactWorkoutSubsectionData(title, normalized)
        }

    if (subsections.isEmpty()) {
        return header
    }

    return buildString {
        if (header.isNotBlank()) {
            append(header)
            append("\n\n")
        }
        append(subsections.joinToString("\n") { subsection ->
            renderStructuredSubsection(subsection.title, subsection.lines)
        })
    }.trim()
}

private fun compactWorkoutHeaderLine(line: String): String {
    val trimmed = line.trim()
    return when {
        trimmed.startsWith("Session status:", ignoreCase = true) ->
            "STATUS ${trimmed.substringAfter(':').trim()}"
        else -> trimmed
    }
}

private fun compactWorkoutSectionData(sectionMarkdown: String): CompactWorkoutSectionData? {
    val trimmed = sectionMarkdown.trim()
    val parts = splitMarkdownBlocks(trimmed, Regex("(?m)^#### "))
    if (parts.isEmpty()) return null

    val heading = parts.first().trim()
    if (compactWorkoutStructureLine(trimmed) != null) return null
    val keptSubsections = parts.drop(1).mapNotNull { subsection ->
        val normalized = subsection.trim()
        val title = normalized.substringBefore('\n').removePrefix("#### ").trim()
        if (title !in WORKOUT_SESSION_ALLOWED_SUBSECTIONS) return@mapNotNull null
        compactWorkoutSubsectionData(title, normalized)
    }

    if (keptSubsections.isEmpty()) return null

    return normalizeWorkoutSectionComparisonSignals(
        CompactWorkoutSectionData(
        heading = heading,
        subsections = keptSubsections
        )
    )
}

/**
 * One-line summary for warm-up/cool-down sections. They used to be dropped entirely,
 * which hid the session structure from insights (a LISS session showed only its main
 * set). The single line keeps structure visible at negligible budget cost.
 */
internal fun compactWorkoutStructureLine(sectionMarkdown: String): String? {
    val trimmed = sectionMarkdown.trim()
    val heading = trimmed.substringBefore('\n').removePrefix("### ").trim()
    if (heading.lowercase() !in setOf("warm up", "warm-up", "cool down", "cool-down")) return null
    val executedSummary = trimmed
        .lineSequence()
        .firstOrNull { it.startsWith("- Set summary:", ignoreCase = true) }
        ?.substringAfter(':')
        ?.trim()
    return "STRUCTURE $heading | EXEC ${executedSummary ?: "no recorded sets"}"
}

private fun compactWorkoutSubsectionData(
    title: String,
    subsectionMarkdown: String,
): CompactWorkoutSubsectionData? {
    val bodyLines = subsectionMarkdown
        .lineSequence()
        .drop(1)
        .map { it.trim() }
        .filter { it.isNotBlank() }
        .toList()

    val compactedBody = when (title) {
        "Context" -> compactExerciseContextLines(bodyLines)
        "Planned" -> emptyList()
        "Session Heart Rate" -> compactSessionHeartRateLines(bodyLines)
        "Executed" -> compactExecutedLines(bodyLines)
        "Previous Session" -> compactPreviousSessionLines(bodyLines)
        "Best To Date" -> compactBestToDateLines(bodyLines)
        "Recovery Context" -> compactRecoveryContextLines(bodyLines)
        "Coaching Signals" -> compactCoachingSignalLines(bodyLines)
        "Athlete Context" -> compactAthleteContextLines(bodyLines)
        else -> bodyLines
    }

    if (compactedBody.isEmpty()) return null

    return CompactWorkoutSubsectionData(
        title = title,
        lines = compactedBody.takeWhileBudget(MAX_SUBSECTION_CHAR_BUDGET)
    )
}

private fun compactSessionHeartRateLines(lines: List<String>): List<String> {
    val normalizedLines = lines
        .filterNot { line ->
            line.contains("Median:", ignoreCase = true) ||
                line.contains("Std dev:", ignoreCase = true) ||
            line.contains("Standard zones", ignoreCase = true) ||
            line.contains("Stored HR samples", ignoreCase = true) ||
            line.contains("Valid HR samples", ignoreCase = true) ||
            line.contains("Valid HR coverage", ignoreCase = true) ||
            line.contains("Approx. recorded HR span", ignoreCase = true) ||
            line.contains("Workout duration", ignoreCase = true) ||
            line.contains("Time at or above 90%", ignoreCase = true) ||
            line.contains("Max HR reference", ignoreCase = true)
        }
        .map { line ->
            normalizeMetricLine(
                line
                .replace("Min–Max:", "Range:")
                .replace("MinMax:", "Range:")
                .replace("Average as % of max HR:", "Avg % max HR:")
                .replace("Peak as % of max HR:", "Peak % max HR:")
                .replace("Average as % heart-rate reserve:", "Avg % HR reserve:")
                .replace("Peak as % heart-rate reserve:", "Peak % HR reserve:")
                .replace("Time at or above 85% of max HR:", "High-intensity exposure:")
            )
        }
        .map(::humanizeDenseMetrics)
    val zoneTimeLine = buildApproxZoneTimeLine(lines)
    return normalizedLines
        .filter { line ->
            line.startsWith("- Mean:") ||
                line.startsWith("- Range:") ||
                line.startsWith("- Avg % max HR:") ||
                line.startsWith("- Peak % max HR:") ||
                line.startsWith("- High-intensity exposure:")
        }
        .plus(listOfNotNull(zoneTimeLine))
        .map(::simplifySessionHeartRateMetricLine)
        .sortedBy { sessionHeartRateLinePriority(it) }
        .take(MAX_SESSION_HR_LINES)
        .map(::compactLabelLine)
}

private fun simplifySessionHeartRateMetricLine(
    line: String,
): String {
    return line.replace(
        Regex("""(- (?:Avg|Peak) % (?:max HR|HR reserve): )(\d+(?:\.\d+)?)%""")
    ) { match ->
        val roundedPercent = match.groupValues[2].toDoubleOrNull()
            ?.roundToInt()
            ?.toString()
            ?: match.groupValues[2]
        "${match.groupValues[1]}$roundedPercent%"
    }
}

private fun compactSignalLines(lines: List<String>): List<String> {
    return lines
        .filterNot { line ->
            line.equals("- None", ignoreCase = true) ||
            line.startsWith("- Workout:") ||
            line.startsWith("- Date:") ||
            line.startsWith("- Note:") ||
            line.matches(Regex("-\\s*S\\d+:.*")) ||
            line.contains("selected", ignoreCase = true)
        }
        .map(::humanizeDenseMetrics)
        .distinct()
        .take(6)
}

private fun compactExecutedLines(lines: List<String>): List<String> {
    val compacted = compactSignalLines(lines)
        .filter { line ->
            line.startsWith("- Total volume:", ignoreCase = true) ||
                line.startsWith("- Total duration:", ignoreCase = true) ||
                line.startsWith("- Set summary:", ignoreCase = true)
        }
        .map(::stripLikelyWarmupSetSummaryLine)
        .map(::compactRepeatedEntryListLine)
        .map(::compactLabelLine)

    val prioritized = buildList {
        compacted.firstOrNull { it.startsWith("- Sets:") }?.let(::add)
        compacted.firstOrNull { it.startsWith("- Volume:") || it.startsWith("- Duration:") }?.let(::add)
    }

    return if (prioritized.isNotEmpty()) prioritized else compacted.take(2)
}

private fun compactPreviousSessionLines(lines: List<String>): List<String> {
    if (lines.any { it.equals("- None", ignoreCase = true) || it.equals("None", ignoreCase = true) }) {
        return listOf("- No previous session")
    }

    val setsLine = buildHistoricalSessionSetsLine(lines)
    val compacted = compactSignalLines(lines)
        .filter { line ->
            line.startsWith("- Total volume:", ignoreCase = true) ||
                line.startsWith("- Total duration:", ignoreCase = true) ||
                line.startsWith("- Progression state:", ignoreCase = true)
        }
        .map(::compactLabelLine)

    val metricLine = compacted.firstOrNull {
        it.startsWith("- Volume:") || it.startsWith("- Duration:")
    }
    val prioritized = buildList {
        setsLine?.let(::add)
        metricLine?.let(::add)
    }

    return if (prioritized.isNotEmpty()) prioritized else compacted.take(2)
}

private fun buildHistoricalSessionSetsLine(
    lines: List<String>,
): String? {
    val explicitSetSummary = lines.firstOrNull { it.startsWith("- Set summary:", ignoreCase = true) }
        ?.let(::stripLikelyWarmupSetSummaryLine)
        ?.let(::compactRepeatedEntryListLine)
        ?.let(::normalizeMetricLine)
        ?.let(::compactLabelLine)
    if (explicitSetSummary != null) return explicitSetSummary

    val setEntries = lines.mapNotNull(::extractHistoricalSetEntry)
    if (setEntries.isEmpty()) return null
    return compactLabelLine(
        normalizeMetricLine(
            compactRepeatedEntryListLine("- Set summary: ${setEntries.joinToString(", ")}")
        )
    )
}

private fun extractHistoricalSetEntry(
    line: String,
): String? {
    val payload = Regex("""^- S\d+:\s*(.+)$""")
        .find(line.trim())
        ?.groupValues
        ?.getOrNull(1)
        ?.trim()
        ?: return null
    return payload
        .substringBefore(" |")
        .replace('×', 'x')
        .replace(Regex("""\s+"""), " ")
        .trim()
        .takeIf { it.isNotBlank() }
}

private fun compactBestToDateLines(lines: List<String>): List<String> {
    val compacted = compactSignalLines(lines)
        .filter { line ->
            line.startsWith("- Total volume:", ignoreCase = true) ||
                line.startsWith("- Total duration:", ignoreCase = true) ||
                line.startsWith("- Progression state:", ignoreCase = true)
        }
        .map(::compactLabelLine)

    val metricLine = compacted.firstOrNull {
        it.startsWith("- Volume:") || it.startsWith("- Duration:")
    }
    val prioritized = buildList {
        metricLine?.let(::add)
    }

    return if (prioritized.isNotEmpty()) prioritized else compacted.take(2)
}

private fun compactRecoveryContextLines(lines: List<String>): List<String> {
    return compactSignalLines(lines)
        .filter { line ->
            line.startsWith("- Work HR:") ||
                line.startsWith("- Rest HR:") ||
                line.startsWith("- Work samples in target zone:")
        }
        .sortedBy { recoveryLinePriority(it) }
        .take(3)
        .map(::compactLabelLine)
}

private fun compactExerciseContextLines(lines: List<String>): List<String> {
    return lines
        .map(::normalizeMetricLine)
        .filter { line ->
            line.startsWith("- Type:") ||
                line.startsWith("- Equipment:") ||
                line.startsWith("- Rep range:") ||
                line.startsWith("- Progression mode:") ||
                line.startsWith("- Exercise target zone:") ||
                line.startsWith("- Intra-set rest:") ||
                line.startsWith("- Warm-up sets:") ||
                line.startsWith("- Notes:")
        }
        .sortedBy { exerciseContextLinePriority(it) }
        .take(5)
        .map(::compactLabelLine)
}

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

private data class CompactSetSummaryEntry(
    val loadDescription: String,
    val reps: Int,
    val setCount: Int,
    val autoRegulationRir: String?,
)

private data class PromptSetSummaryEntry(
    val setCount: Int,
    val load: Double,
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

private fun compactCoachingSignalLines(lines: List<String>): List<String> {
    return lines
        .mapNotNull { line ->
            when {
                line.contains("below_best_to_date") -> "- Vs best: below"
                line.contains("best_to_date") -> "- Vs best: matched"
                line.contains("progression_state:") ->
                    line.substringAfter("progression_state:", "")
                        .takeIf { it.isNotBlank() }
                        ?.let { "- State: ${it.replace('_', ' ')}" }
                line.contains("vs_expected:above") -> "- Vs target: above"
                line.contains("vs_expected:below") -> "- Vs target: below"
                line.contains("vs_expected:equal") -> "- Vs target: equal"
                line.contains("vs_expected:mixed") -> "- Vs target: mixed"
                line.contains("vs_previous_successful_baseline:above") ->
                    "- Vs success baseline: above"
                line.contains("vs_previous_successful_baseline:below") ->
                    "- Vs success baseline: below"
                line.contains("vs_previous_successful_baseline:equal") ->
                    "- Vs success baseline: equal"
                line.contains("vs_previous_successful_baseline:mixed") ->
                    "- Vs success baseline: mixed"
                line.contains("vs_previous_session:above") -> "- Vs prev: above"
                line.contains("vs_previous_session:below") -> "- Vs prev: below"
                line.contains("vs_previous_session:similar") -> "- Vs prev: similar"
                line.contains("trend:up") -> "- Trend: up"
                line.contains("trend:down") -> "- Trend: down"
                line.contains("trend:stable") -> "- Trend: stable"
                line.contains("trend:mixed") -> "- Trend: mixed"
                line.startsWith("- Vs prev:") -> line
                line.startsWith("- Vs best:") -> line
                line.startsWith("- Trend:") -> line
                line.startsWith("- State:") -> line
                line.equals("- None", ignoreCase = true) -> null
                else -> null
            }
        }
        .distinct()
        .take(4)
}

private fun compactRepeatedEntryListLine(
    line: String,
): String {
    val normalizedLine = normalizeMetricLine(line)
    val prefix = listOf("- Set summary:", "- Previous:", "- Expected:", "- Executed:")
        .firstOrNull { normalizedLine.startsWith(it) } ?: return normalizedLine
    val value = normalizedLine.removePrefix(prefix).trim()
    if (value.isBlank()) return line
    return "$prefix ${renderCompactSetSummaryForPrompt(compactRepeatedEntryList(value))}"
}

private fun compactRepeatedEntryList(
    value: String,
): String {
    val entries = value
        .split(',')
        .map { it.trim() }
        .filter { it.isNotBlank() }
    if (entries.isEmpty()) return value.trim()

    val compacted = mutableListOf<String>()
    var currentEntry = entries.first()
    var currentCount = 1

    fun flushCurrentEntry() {
        compacted += if (currentCount > 1) {
            "$currentEntry ($currentCount sets)"
        } else {
            currentEntry
        }
    }

    entries.drop(1).forEach { entry ->
        if (entry.equals(currentEntry, ignoreCase = true)) {
            currentCount += 1
        } else {
            flushCurrentEntry()
            currentEntry = entry
            currentCount = 1
        }
    }
    flushCurrentEntry()

    return compacted.joinToString(", ")
}

private fun renderCompactSetSummaryForPrompt(
    compactedValue: String,
): String {
    val entries = compactedValue
        .split(',')
        .map { it.trim() }
        .filter { it.isNotBlank() }
    if (entries.isEmpty()) return compactedValue.trim()

    val parsedEntries = entries.map { entry ->
        parseCompactSetSummaryEntry(entry) ?: return compactedValue.trim()
    }

    return parsedEntries.joinToString("; ") { entry ->
        buildString {
            append(entry.setCount)
            append(if (entry.setCount == 1) " set" else " sets")
            append(" at ")
            append(entry.loadDescription)
            append(" for ")
            append(entry.reps)
            append(if (entry.reps == 1) " rep" else " reps")
            entry.autoRegulationRir?.let { rir ->
                append(" with auto RIR ")
                append(rir)
            }
        }
    }
}

private fun parseCompactSetSummaryEntry(
    entry: String,
): CompactSetSummaryEntry? {
    val match = Regex(
        """^(body weight \+\s*[0-9.]+\s*kg|[0-9.]+\s*kg)\s*x\s*(\d+)(?:\s*\(auto RIR\s*([0-9.]+)\))?(?:\s*\((\d+)\s+sets?\))?$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry.trim()) ?: return null

    return CompactSetSummaryEntry(
        loadDescription = match.groupValues[1].replace(Regex("""\s+"""), " "),
        reps = match.groupValues[2].toIntOrNull() ?: return null,
        autoRegulationRir = match.groupValues[3].takeIf { it.isNotBlank() },
        setCount = match.groupValues[4].takeIf { it.isNotBlank() }?.toIntOrNull() ?: 1,
    )
}

private fun stripLikelyWarmupSetSummaryLine(
    line: String,
): String {
    if (!line.startsWith("- Set summary:")) return line
    val summary = line.removePrefix("- Set summary:").trim()
    val filteredSummary = stripLikelyWarmupEntries(summary)
    return if (filteredSummary == summary) line else "- Set summary: $filteredSummary"
}

private fun stripLikelyWarmupEntries(
    summary: String,
): String {
    val entries = summary
        .split(',')
        .map { it.trim() }
        .filter { it.isNotBlank() }
    if (entries.size < 3) return summary

    val parsedEntries = entries.map { entry -> entry to parseSetSummaryLoad(entry) }
    val maxLoad = parsedEntries.maxOfOrNull { it.second ?: Double.NEGATIVE_INFINITY }
        ?.takeIf { it.isFinite() }
        ?: return summary

    val firstTopLoadIndex = parsedEntries.indexOfFirst { (_, load) -> load == maxLoad }
    if (firstTopLoadIndex <= 0) return summary
    val trailingEntries = parsedEntries.drop(firstTopLoadIndex)
    if (trailingEntries.size < 2) return summary
    if (trailingEntries.any { (_, load) -> load != maxLoad }) return summary
    if (parsedEntries.take(firstTopLoadIndex).none { (_, load) -> load != null && load < maxLoad }) return summary

    return trailingEntries.joinToString(", ") { it.first }
}

private fun parseSetSummaryLoad(
    entry: String,
): Double? {
    Regex("""^body weight \+\s*([0-9.]+)\s*kg\s*x\s*\d+""", RegexOption.IGNORE_CASE)
        .find(entry)
        ?.groupValues
        ?.getOrNull(1)
        ?.toDoubleOrNull()
        ?.let { return it }

    Regex("""^([0-9.]+)\s*kg\s*x\s*\d+""", RegexOption.IGNORE_CASE)
        .find(entry)
        ?.groupValues
        ?.getOrNull(1)
        ?.toDoubleOrNull()
        ?.let { return it }

    return null
}

private fun compactAthleteContextLines(lines: List<String>): List<String> {
    return lines
        .filterNot { line ->
            line.contains("Max HR:", ignoreCase = true) ||
            line.contains("Max HR reference", ignoreCase = true)
        }
        .map(::normalizeMetricLine)
        .filter { line ->
            line.startsWith("- Age:") ||
                line.startsWith("- Weight") ||
                line.startsWith("- Resting HR")
        }
        .take(3)
        .map(::compactLabelLine)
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

private fun normalizeRenderedPromptMetrics(line: String): String {
    return normalizeMetricLine(line)
}

private fun formatKilogramVolume(kilograms: Double): String {
    val rounded = kilograms.roundToInt()
    return if (abs(kilograms - rounded) < 0.0001) {
        rounded.toString()
    } else {
        kilograms.toString()
    }
}

private fun normalizeMetricLine(line: String): String {
    return humanizeDenseMetrics(normalizeCompactRangeLine(normalizeDecimalComma(line)))
}

private fun normalizeDecimalComma(line: String): String {
    return line.replace(Regex("(?<=\\d),(?=\\d)"), ".")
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

private fun recoveryLinePriority(line: String): Int = when {
    line.startsWith("- Work HR:") -> 0
    line.startsWith("- Rest HR:") -> 1
    line.startsWith("- Work samples in target zone:") -> 2
    else -> 9
}

private fun sessionHeartRateLinePriority(line: String): Int = when {
    line.startsWith("- Mean:") -> 0
    line.startsWith("- Range:") -> 1
    line.startsWith("- Avg % max HR:") -> 2
    line.startsWith("- Peak % max HR:") -> 3
    line.startsWith("- High-intensity exposure:") -> 4
    line.startsWith("- Approx zone time:") -> 5
    else -> 9
}

private fun exerciseContextLinePriority(line: String): Int = when {
    line.startsWith("- Type:") -> 0
    line.startsWith("- Rep range:") -> 1
    line.startsWith("- Progression mode:") -> 2
    line.startsWith("- Exercise target zone:") -> 3
    line.startsWith("- Equipment:") -> 4
    line.startsWith("- Intra-set rest:") -> 5
    line.startsWith("- Warm-up sets:") -> 6
    line.startsWith("- Notes:") -> 7
    else -> 8
}

private enum class SnapshotMetricKind {
    VOLUME,
    DURATION,
}

private data class SnapshotMetric(
    val rendered: String,
    val kind: SnapshotMetricKind,
    val numericValue: Double?,
)

private fun extractCompactValue(
    lines: List<String>,
    label: String,
): String? {
    return lines.firstNotNullOfOrNull { line ->
        if (!line.startsWith(label)) return@firstNotNullOfOrNull null
        line
            .removePrefix(label)
            .removePrefix(":")
            .trim()
            .takeIf { it.isNotBlank() }
    }
}

private fun buildSnapshotMetric(
    prefix: String,
    lines: List<String>,
): SnapshotMetric? {
    extractCompactValue(lines, "- Volume")?.let { value ->
        return SnapshotMetric(
            rendered = "$prefix vol $value",
            kind = SnapshotMetricKind.VOLUME,
            numericValue = parseSnapshotMetricNumericValue(
                value = value,
                kind = SnapshotMetricKind.VOLUME
            )
        )
    }
    extractCompactValue(lines, "- Duration")?.let { value ->
        return SnapshotMetric(
            rendered = "$prefix dur $value",
            kind = SnapshotMetricKind.DURATION,
            numericValue = parseSnapshotMetricNumericValue(
                value = value,
                kind = SnapshotMetricKind.DURATION
            )
        )
    }
    return null
}

private fun parseSnapshotMetricNumericValue(
    value: String,
    kind: SnapshotMetricKind,
): Double? {
    return when (kind) {
        SnapshotMetricKind.VOLUME -> parseVolumeMetricKg(value)
        SnapshotMetricKind.DURATION -> parseDurationMetricSeconds(value)
    }
}

private fun parseVolumeMetricKg(
    value: String,
): Double? {
    val normalized = value.lowercase().replace(" ", "")
    return when {
        normalized.endsWith("kkg") ->
            normalized.removeSuffix("kkg").toDoubleOrNull()?.times(1_000.0)
        normalized.endsWith("kg") ->
            normalized.removeSuffix("kg").toDoubleOrNull()
        else -> null
    }
}

private fun parseDurationMetricSeconds(
    value: String,
): Double? {
    val parts = value.trim().split(':').map { it.toIntOrNull() ?: return null }
    val totalSeconds = when (parts.size) {
        2 -> parts[0] * 60 + parts[1]
        3 -> parts[0] * 3_600 + parts[1] * 60 + parts[2]
        else -> return null
    }
    return totalSeconds.toDouble()
}

private fun deriveSnapshotComparisonStatus(
    current: SnapshotMetric?,
    reference: SnapshotMetric?,
): String? {
    if (current == null || reference == null || current.kind != reference.kind) return null
    val currentValue = current.numericValue ?: return null
    val referenceValue = reference.numericValue ?: return null
    return when {
        abs(currentValue - referenceValue) < 0.0001 -> "matched"
        currentValue > referenceValue -> "above"
        else -> "below"
    }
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

private fun normalizeWorkoutSectionComparisonSignals(
    section: CompactWorkoutSectionData,
): CompactWorkoutSectionData {
    val executedLines = section.subsections.firstOrNull { it.title == "Executed" }?.lines.orEmpty()
    val previousLines = section.subsections.firstOrNull { it.title == "Previous Session" }?.lines.orEmpty()
    val bestLines = section.subsections.firstOrNull { it.title == "Best To Date" }?.lines.orEmpty()
    val derivedPreviousStatus = deriveSnapshotComparisonStatus(
        current = buildSnapshotMetric("Exec", executedLines),
        reference = buildSnapshotMetric("Prev", previousLines)
    )
    val derivedBestStatus = deriveSnapshotComparisonStatus(
        current = buildSnapshotMetric("Exec", executedLines),
        reference = buildSnapshotMetric("Best", bestLines)
    )
    val topLoadComparisonLine = buildTopLoadComparisonLine(executedLines, previousLines)
    val loadProfileComparisonLine = buildLoadProfileComparisonLine(executedLines, previousLines)
    val topLoadSetCountLine = buildTopLoadSetCountLine(executedLines, previousLines)
    if (
        derivedPreviousStatus == null &&
        derivedBestStatus == null &&
        topLoadComparisonLine == null &&
        loadProfileComparisonLine == null &&
        topLoadSetCountLine == null
    ) return pruneRedundantComparisonSubsections(section)

    val normalizedSection = section.copy(
        subsections = section.subsections.map { subsection ->
            if (subsection.title != "Coaching Signals") {
                subsection
            } else {
                subsection.copy(
                    lines = normalizeComparisonSignalLines(
                        lines = subsection.lines,
                        derivedPreviousStatus = derivedPreviousStatus,
                        derivedBestStatus = derivedBestStatus,
                        topLoadComparisonLine = topLoadComparisonLine,
                        loadProfileComparisonLine = loadProfileComparisonLine,
                        topLoadSetCountLine = topLoadSetCountLine
                    )
                )
            }
        }
    )
    return pruneRedundantComparisonSubsections(normalizedSection)
}

private fun pruneRedundantComparisonSubsections(
    section: CompactWorkoutSectionData,
): CompactWorkoutSectionData {
    val executedLines = section.subsections.firstOrNull { it.title == "Executed" }?.lines.orEmpty()
    if (executedLines.isEmpty()) return section

    val signalLines = section.subsections.firstOrNull { it.title == "Coaching Signals" }?.lines.orEmpty()
    val previousStatus = signalLines.firstOrNull { it.startsWith("- Vs prev:") }
        ?.substringAfter(':')
        ?.trim()
    val bestStatus = signalLines.firstOrNull { it.startsWith("- Vs best:") }
        ?.substringAfter(':')
        ?.trim()

    return section.copy(
        subsections = section.subsections.filterNot { subsection ->
            when (subsection.title) {
                "Previous Session" -> previousStatus == "matched" &&
                    isRedundantComparisonSnapshot(executedLines, subsection.lines)
                "Best To Date" -> bestStatus == "matched" &&
                    isRedundantComparisonSnapshot(executedLines, subsection.lines)
                else -> false
            }
        }
    )
}

private fun isRedundantComparisonSnapshot(
    executedLines: List<String>,
    comparisonLines: List<String>,
): Boolean {
    if (comparisonLines.isEmpty()) return false
    if (comparisonLines.any { it.equals("- No previous session", ignoreCase = true) }) return false
    if (executedLines == comparisonLines) return true

    val executedSnapshot = buildSnapshotMetric("Exec", executedLines)
    val comparisonSnapshot = buildSnapshotMetric("Cmp", comparisonLines)
    if (
        executedSnapshot != null &&
        comparisonSnapshot != null &&
        executedSnapshot.kind == comparisonSnapshot.kind &&
        executedSnapshot.numericValue != null &&
        comparisonSnapshot.numericValue != null &&
        abs(executedSnapshot.numericValue - comparisonSnapshot.numericValue) < 0.0001
    ) {
        return true
    }

    val comparisonDuration = extractCompactValue(comparisonLines, "- Duration")
    val executedSetDurations = extractRepeatedSetDurations(executedLines)
    return comparisonDuration != null &&
        executedSetDurations.isNotEmpty() &&
        executedSetDurations.distinct().singleOrNull() == comparisonDuration
}

private fun extractRepeatedSetDurations(
    lines: List<String>,
): List<String> {
    val setsPayload = extractCompactValue(lines, "- Sets") ?: return emptyList()
    return setsPayload
        .split('|')
        .map { it.trim() }
        .mapNotNull { entry ->
            entry.takeIf { it.startsWith("Duration:", ignoreCase = true) }
                ?.substringAfter(':')
                ?.trim()
                ?.takeIf { it.isNotBlank() }
        }
}

private fun normalizeComparisonSignalLines(
    lines: List<String>,
    derivedPreviousStatus: String?,
    derivedBestStatus: String?,
    topLoadComparisonLine: String?,
    loadProfileComparisonLine: String?,
    topLoadSetCountLine: String?,
): List<String> {
    val normalized = lines
        .map { line ->
            when {
                line.startsWith("- Vs prev:") && derivedPreviousStatus != null ->
                    "- Vs prev: $derivedPreviousStatus"
                (
                    line.equals("- Vs best: above", ignoreCase = true) ||
                        line.equals("- Vs best: matched", ignoreCase = true) ||
                        line.equals("- Vs best: below", ignoreCase = true)
                    ) && derivedBestStatus != null -> bestStatusToSignalLine(derivedBestStatus)
                else -> line
            }
        }
        .distinct()

    val insertionIndex = normalized.indexOfFirst { it.startsWith("- Vs prev:") }
    return buildList {
        normalized.forEachIndexed { index, line ->
            add(line)
            if (index == insertionIndex) {
                addIfMissing(loadProfileComparisonLine)
                addIfMissing(topLoadComparisonLine)
                addIfMissing(topLoadSetCountLine)
            }
        }
        if (insertionIndex < 0) {
            addIfMissing(loadProfileComparisonLine)
            addIfMissing(topLoadComparisonLine)
            addIfMissing(topLoadSetCountLine)
        }
    }.distinct()
}

private fun MutableList<String>.addIfMissing(
    line: String?,
) {
    if (line != null && none { it.equals(line, ignoreCase = true) }) {
        add(line)
    }
}

private fun bestStatusToSignalLine(
    bestStatus: String,
): String = when (bestStatus) {
    "above" -> "- Vs best: above"
    "matched" -> "- Vs best: matched"
    "below" -> "- Vs best: below"
    else -> "- Vs best: $bestStatus"
}

private fun buildTopLoadComparisonLine(
    executedLines: List<String>,
    previousLines: List<String>,
): String? {
    val executedLoads = extractSetLoads(executedLines) ?: return null
    val previousLoads = extractSetLoads(previousLines) ?: return null
    val executedTopLoad = executedLoads.maxOrNull() ?: return null
    val previousTopLoad = previousLoads.maxOrNull() ?: return null
    val status = when {
        abs(executedTopLoad - previousTopLoad) < 0.0001 -> "matched"
        executedTopLoad > previousTopLoad -> "above"
        else -> "below"
    }
    return "- Top load vs prev: $status (${formatLoadValue(executedTopLoad)} kg vs ${formatLoadValue(previousTopLoad)} kg)"
}

private fun buildLoadProfileComparisonLine(
    lines: List<String>,
    previousLines: List<String>,
): String? {
    val executedLoads = extractSetLoads(lines) ?: return null
    val previousLoads = extractSetLoads(previousLines) ?: return null
    val pairCount = minOf(executedLoads.size, previousLoads.size)
    if (pairCount == 0) return null

    var aboveCount = 0
    var belowCount = 0
    var matchedCount = 0
    repeat(pairCount) { index ->
        val diff = executedLoads[index] - previousLoads[index]
        when {
            abs(diff) < 0.0001 -> matchedCount += 1
            diff > 0 -> aboveCount += 1
            else -> belowCount += 1
        }
    }

    val status = when {
        aboveCount > 0 && belowCount > 0 -> "mixed"
        aboveCount > 0 && matchedCount > 0 -> "mixed"
        belowCount > 0 && matchedCount > 0 -> "mixed"
        aboveCount > 0 -> "above"
        belowCount > 0 -> "below"
        executedLoads.size == previousLoads.size -> "matched"
        executedLoads.size > previousLoads.size -> "mixed"
        else -> "mixed"
    }
    return "- Load profile vs prev: $status"
}

private fun buildTopLoadSetCountLine(
    executedLines: List<String>,
    previousLines: List<String>,
): String? {
    val executedLoads = extractSetLoads(executedLines) ?: return null
    val previousLoads = extractSetLoads(previousLines) ?: return null
    val executedTopLoad = executedLoads.maxOrNull() ?: return null
    val previousTopLoad = previousLoads.maxOrNull() ?: return null
    val executedTopLoadCount = executedLoads.count { abs(it - executedTopLoad) < 0.0001 }
    val previousTopLoadCount = previousLoads.count { abs(it - previousTopLoad) < 0.0001 }
    return "- Sets at top load: $executedTopLoadCount vs $previousTopLoadCount"
}

private fun extractSetLoads(
    lines: List<String>,
): List<Double>? {
    val setsLine = lines.firstOrNull { it.startsWith("- Sets:") } ?: return null
    return setsLine
        .removePrefix("- Sets:")
        .split(',', ';')
        .map { it.trim() }
        .flatMap(::expandSetEntryLoads)
        .ifEmpty { null }
}

private fun formatLoadValue(
    load: Double,
): String {
    val rounded = load.roundToInt().toDouble()
    return if (abs(load - rounded) < 0.0001) {
        rounded.roundToInt().toString()
    } else {
        load.toString()
    }
}

private fun expandSetEntryLoads(
    entry: String,
): List<Double> {
    parsePromptSetSummaryEntryLoads(entry)?.let { return it }

    val load = parseSetSummaryLoad(entry) ?: return emptyList()
    val count = Regex("""\((\d+)\s+sets\)""", RegexOption.IGNORE_CASE)
        .find(entry)
        ?.groupValues
        ?.getOrNull(1)
        ?.toIntOrNull()
        ?: 1
    return List(count) { load }
}

private fun parsePromptSetSummaryEntryLoads(
    entry: String,
): List<Double>? {
    val match = Regex(
        """^(\d+)\s+sets?\s+at\s+(?:body weight \+\s*)?([0-9.]+)\s*kg\s+for\s+\d+\s+reps?(?:\s+with\s+auto\s+RIR\s+[0-9.]+)?$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry.trim()) ?: return null
    val count = match.groupValues[1].toIntOrNull() ?: return null
    val load = match.groupValues[2].toDoubleOrNull() ?: return null
    return List(count) { load }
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

private fun buildApproxZoneTimeLine(lines: List<String>): String? {
    val validSampleCount = lines.firstNotNullOfOrNull(::parseValidHeartRateSampleCount)
        ?: lines.firstNotNullOfOrNull(::parseStoredHeartRateSampleCount)
        ?: lines.firstNotNullOfOrNull(::parseRecordedHeartRateSpanSeconds)
        ?: return null
    val zoneDurations = lines
        .mapNotNull(::parseHeartRateZoneFraction)
        .mapNotNull { (zoneLabel, percent) ->
            val estimatedSeconds = (validSampleCount * percent.toDouble() / 100.0).toInt()
            if (estimatedSeconds <= 0) null else "$zoneLabel ${formatApproxDuration(estimatedSeconds)}"
        }
    if (zoneDurations.isEmpty()) return null
    return "- Approx zone time: ${zoneDurations.joinToString(" | ")}"
}

private fun parseValidHeartRateSampleCount(
    line: String,
): Int? {
    return Regex("""^- Valid HR samples:\s*(\d+)""", RegexOption.IGNORE_CASE)
        .find(line.trim())
        ?.groupValues
        ?.getOrNull(1)
        ?.toIntOrNull()
}

private fun parseRecordedHeartRateSpanSeconds(
    line: String,
): Int? {
    val duration = Regex(
        """Approx\.\s+recorded\s+HR\s+span.*:\s*(\d{2}:\d{2}(?::\d{2})?)""",
        RegexOption.IGNORE_CASE
    ).find(line)?.groupValues?.getOrNull(1) ?: return null
    val parts = duration.split(":").mapNotNull { it.toIntOrNull() }
    return when (parts.size) {
        2 -> parts[0] * 60 + parts[1]
        3 -> parts[0] * 3600 + parts[1] * 60 + parts[2]
        else -> null
    }
}

private fun parseStoredHeartRateSampleCount(
    line: String,
): Int? {
    return Regex("""^- Stored HR samples:\s*(\d+)""", RegexOption.IGNORE_CASE)
        .find(line.trim())
        ?.groupValues
        ?.getOrNull(1)
        ?.toIntOrNull()
}

private fun parseHeartRateZoneFraction(
    line: String,
): Pair<String, Int>? {
    Regex(
        """^- Z\s*(\d+)\s*\([^)]*\):\s*(\d{1,3})%\s+of\s+samples""",
        RegexOption.IGNORE_CASE
    ).find(line.trim())?.let { match ->
        return "Z${match.groupValues[1]}" to (match.groupValues[2].toIntOrNull() ?: return null)
    }
    val match = Regex(
        """^- Z\s*(\d+):\s*(\d{1,3})%""",
        RegexOption.IGNORE_CASE
    ).find(line.trim()) ?: return null
    return "Z${match.groupValues[1]}" to (match.groupValues[2].toIntOrNull() ?: return null)
}

private fun formatApproxDuration(
    totalSeconds: Int,
): String {
    val hours = totalSeconds / 3600
    val minutes = (totalSeconds % 3600) / 60
    val seconds = totalSeconds % 60
    return if (hours > 0) {
        "%d:%02d:%02d".format(hours, minutes, seconds)
    } else {
        "%02d:%02d".format(minutes, seconds)
    }
}

private fun renderCompactWorkoutSection(
    section: CompactWorkoutSectionData,
): String = buildString {
    append(compactWorkoutSectionHeading(section.heading))
    append('\n')
    append(section.subsections.joinToString("\n") { subsection ->
        renderStructuredSubsection(subsection.title, subsection.lines)
    })
    buildWorkoutExerciseTakeawayLine(section)?.let { takeawayLine ->
        append('\n')
        append(takeawayLine)
    }
}.trim().takeWithinBudget(MAX_SECTION_CHAR_BUDGET)

private fun buildWorkoutExerciseTakeawayLine(
    section: CompactWorkoutSectionData,
): String? {
    val executedLines = section.subsections.firstOrNull { it.title == "Executed" }?.lines.orEmpty()
    val previousLines = section.subsections.firstOrNull { it.title == "Previous Session" }?.lines.orEmpty()
    val signalLines = section.subsections.firstOrNull { it.title == "Coaching Signals" }?.lines.orEmpty()

    val planPhrase = signalStatus(signalLines, "- Vs target:")
        ?.let(::planStatusPhrase)
    val previousPhrase = buildPreviousSessionTakeawayPhrase(
        signalLines = signalLines,
        executedLines = executedLines,
        previousLines = previousLines,
        planStatus = signalStatus(signalLines, "- Vs target:")
    )
    val bestPhrase = signalStatus(signalLines, "- Vs best:")
        ?.let(::bestStatusPhrase)

    val phrases = listOfNotNull(previousPhrase, planPhrase, bestPhrase)
        .distinct()
    if (phrases.isEmpty()) return null

    return "TAKEAWAY ${phrases.joinToString("; ")}."
}

private fun buildPreviousSessionTakeawayPhrase(
    signalLines: List<String>,
    executedLines: List<String>,
    previousLines: List<String>,
    planStatus: String?,
): String? {
    if (previousLines.any { it.equals("- No previous session", ignoreCase = true) }) {
        return "no previous completed session to compare against"
    }

    val volumeStatus = signalStatus(signalLines, "- Vs prev:")
    val topLoadStatus = signalStatus(signalLines, "- Top load vs prev:")
    val loadProfileStatus = signalStatus(signalLines, "- Load profile vs prev:")
    val repStatus = deriveTotalRepComparisonStatus(
        currentEntries = extractPromptSetSummaryEntries(executedLines),
        previousEntries = extractPromptSetSummaryEntries(previousLines)
    )
    val effectiveLoadStatus = topLoadStatus ?: loadProfileStatus

    return when {
        effectiveLoadStatus == "above" &&
            repStatus == "below" &&
            volumeStatus == "below" &&
            (planStatus == "above" || planStatus == "matched") ->
            "successful load increase; lower reps and volume are expected after the jump"
        effectiveLoadStatus == "above" && repStatus == "below" && volumeStatus == "below" ->
            "heavier than the previous session, but with fewer reps and lower volume"
        effectiveLoadStatus == "above" && repStatus == "below" ->
            "heavier than the previous session, but with fewer total reps"
        effectiveLoadStatus == "above" && volumeStatus == "below" ->
            "heavier than the previous session, but with lower volume"
        effectiveLoadStatus == "above" && (repStatus == "above" || volumeStatus == "above") ->
            "heavier than the previous session with more total work"
        effectiveLoadStatus == "above" ->
            "heavier than the previous session"
        effectiveLoadStatus == "matched" && repStatus == "above" && volumeStatus == "above" ->
            "same load as the previous session, with more reps and volume"
        effectiveLoadStatus == "matched" && repStatus == "above" ->
            "same load as the previous session, with more reps"
        effectiveLoadStatus == "matched" && volumeStatus == "above" ->
            "same load as the previous session, with more volume"
        effectiveLoadStatus == "matched" && repStatus == "below" && volumeStatus == "below" ->
            "same load as the previous session, but with fewer reps and lower volume"
        effectiveLoadStatus == "matched" && repStatus == "below" ->
            "same load as the previous session, but with fewer reps"
        effectiveLoadStatus == "matched" && volumeStatus == "below" ->
            "same load as the previous session, but with lower volume"
        effectiveLoadStatus == "matched" && volumeStatus == "matched" ->
            "matched the previous session"
        effectiveLoadStatus == "below" && (repStatus == "above" || volumeStatus == "above") ->
            "lighter than the previous session, but with more total work"
        effectiveLoadStatus == "below" ->
            "lighter than the previous session"
        volumeStatus == "above" ->
            "more total work than the previous session"
        volumeStatus == "below" ->
            "less total work than the previous session"
        volumeStatus == "matched" ->
            "matched the previous session"
        else -> null
    }
}

private fun signalStatus(
    signalLines: List<String>,
    prefix: String,
): String? {
    return signalLines.firstOrNull { it.startsWith(prefix, ignoreCase = true) }
        ?.substringAfter(':')
        ?.substringBefore('(')
        ?.trim()
        ?.lowercase()
        ?.let { status ->
            when (status) {
                "equal" -> "matched"
                "met" -> "matched"
                else -> status
            }
        }
        ?.takeIf { it.isNotBlank() }
}

private fun planStatusPhrase(
    status: String,
): String? {
    return when (status) {
        "above" -> "beat the plan"
        "matched" -> "met the plan"
        "below" -> "fell short of the plan"
        "mixed" -> "had mixed results against the plan"
        else -> null
    }
}

private fun bestStatusPhrase(
    status: String,
): String? {
    return when (status) {
        "above" -> "set a new best"
        "matched" -> "matched the best so far"
        "below" -> "below the best so far"
        else -> null
    }
}

private fun deriveTotalRepComparisonStatus(
    currentEntries: List<PromptSetSummaryEntry>,
    previousEntries: List<PromptSetSummaryEntry>,
): String? {
    if (currentEntries.isEmpty() || previousEntries.isEmpty()) return null
    val currentReps = currentEntries.sumOf { it.setCount * it.reps }
    val previousReps = previousEntries.sumOf { it.setCount * it.reps }
    return when {
        currentReps == previousReps -> "matched"
        currentReps > previousReps -> "above"
        else -> "below"
    }
}

private fun extractPromptSetSummaryEntries(
    lines: List<String>,
): List<PromptSetSummaryEntry> {
    val setsPayload = extractCompactValue(lines, "- Sets") ?: return emptyList()
    return setsPayload
        .split(';')
        .map { it.trim() }
        .mapNotNull(::parsePromptSetSummaryEntry)
}

private fun parsePromptSetSummaryEntry(
    entry: String,
): PromptSetSummaryEntry? {
    val match = Regex(
        """^(\d+)\s+sets?\s+at\s+(?:body weight \+\s*)?([0-9.]+)\s*kg\s+for\s+(\d+)\s+reps?(?:\s+with\s+auto\s+RIR\s+[0-9.]+)?$""",
        RegexOption.IGNORE_CASE
    ).matchEntire(entry.trim()) ?: return null
    return PromptSetSummaryEntry(
        setCount = match.groupValues[1].toIntOrNull() ?: return null,
        load = match.groupValues[2].toDoubleOrNull() ?: return null,
        reps = match.groupValues[3].toIntOrNull() ?: return null,
    )
}

private fun List<String>.takeWhileBudget(
    budget: Int,
): List<String> {
    var consumed = 0
    val result = mutableListOf<String>()
    for (line in this) {
        val next = consumed + line.length + 1
        if (next > budget && result.isNotEmpty()) break
        result += line
        consumed = next
    }
    return result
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

private fun buildWorkoutStructurePromptGuidance(
    workoutCategoryLine: String,
    markdown: String,
): String? {
    if (!workoutCategoryLine.contains("Workout category: Workout", ignoreCase = true)) return null
    val exerciseTypes = Regex("""\bCONTEXT Type ([A-Z_]+)""")
        .findAll(markdown)
        .map { it.groupValues[1] }
        .toList()
    if (exerciseTypes.isEmpty()) return null

    val liftingTypes = setOf("WEIGHT", "BODY_WEIGHT", "ASSISTED_BODY_WEIGHT")
    val liftingTypeCount = exerciseTypes.count { it in liftingTypes }
    if (liftingTypeCount * 2 < exerciseTypes.size) return null

    return "Exercise mix guidance: this session is lifting-dominant even though the workout category label is generic, so judge success mainly from exercise performance and recovery, with HR as supporting context only."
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

private fun normalizeCompactRangeLine(
    line: String,
): String {
    val rangeMatch =
        Regex("""(?i)(\bRange:\s*)(\d{4,6})(\s*bpm\b|\bbpm\b)""").find(line) ?: return line
    val expanded = expandCompactBpmRange(rangeMatch.groupValues[2]) ?: return line
    return line.replaceRange(rangeMatch.range, "${rangeMatch.groupValues[1]}$expanded bpm")
}

private fun compactLabelLine(
    line: String,
): String {
    return line
        .replace("- Total Volume:", "- Volume:")
        .replace("- Total volume:", "- Volume:")
        .replace("- Total Duration:", "- Duration:")
        .replace("- Total duration:", "- Duration:")
        .replace("- Set summary:", "- Sets:")
        .replace("- Progression state:", "- State:")
        .replace("- Expected:", "- Expected:")
        .replace("- Executed:", "- Executed:")
        .replace("- Vs expected:", "- Vs expected:")
        .replace("- Vs previous baseline:", "- Vs success baseline:")
        .replace("- High-intensity exposure:", "- High-intensity exposure:")
        .replace("- Avg % max HR:", "- Avg % max HR:")
        .replace("- Peak % max HR:", "- Peak % max HR:")
        .replace("- Avg % HR reserve:", "- Avg % HR reserve:")
        .replace("- Peak % HR reserve:", "- Peak % HR reserve:")
        .replace("- Type:", "- Type")
        .replace("- Equipment:", "- Equipment")
        .replace("- Rep range:", "- Rep range")
        .replace("- Progression mode:", "- Progression")
        .replace("- Exercise target zone:", "- Target zone")
        .replace("- Intra-set rest:", "- Intra-set rest")
        .replace("- Warm-up sets:", "- Warm-up")
        .replace("- Resting HR (bpm):", "- Rest HR:")
        .replace("- Weight (kg):", "- Body weight:")
}

private fun compactExerciseSessionHeading(
    heading: String,
): String = heading
    .removePrefix("## ")
    .replaceFirst(": ", " ")

private fun compactWorkoutSectionHeading(
    heading: String,
): String = when {
    heading.startsWith("### Superset: ") -> "SUPERSET ${heading.removePrefix("### Superset: ").trim()}"
    heading.startsWith("### ") -> "EXERCISE ${heading.removePrefix("### ").trim()}"
    else -> heading.trim()
}

private fun normalizePromptLayout(
    prompt: String,
): String = prompt
    .lines()
    .joinToString("\n") { it.trimStart().trimEnd() }
    .replace(Regex("""\n{3,}"""), "\n\n")
    .trim()

private fun compactStructuredMetadataLine(
    line: String,
): String = line
    .removePrefix("- ")
    .replace("Template position:", "slot=")
    .replace("exercise ", "")
    .replace(" of ", "/")
    .replace(" (flattened workout order)", "")
    .replace("Session BW:", "bw=")

private fun renderStructuredSubsection(
    title: String,
    lines: List<String>,
): String {
    val payload = lines.joinToString(" | ") { it.removePrefix("- ").trim() }
    val normalizedPayload = normalizeRenderedPromptMetrics(payload)
    return "${structuredTag(title)} $normalizedPayload".trim()
}

private fun structuredTag(
    title: String,
): String = when (title) {
    "Context" -> "CONTEXT"
    "Planned" -> "PLAN"
    "Athlete Context" -> "ATHLETE"
    "Session Heart Rate" -> "HR"
    "Executed" -> "EXEC"
    "Previous Session" -> "PREV"
    "Best To Date" -> "BEST"
    "Recovery Context" -> "RECOVERY"
    "Coaching Signals" -> "SIGNALS"
    "Progression Context" -> "PROG"
    "Executed Timeline" -> "TIMELINE"
    else -> title.uppercase()
}

internal fun estimateTokenCount(
    text: String,
): Int {
    // Exact Gemma token count when the bundled tokenizer is loaded; the char
    // heuristic below is only the not-yet-loaded fallback.
    InsightTokenCounter.countTokens(text)?.let { return it }
    val trimmed = text.trim()
    if (trimmed.isEmpty()) return 0
    val scaledLength = trimmed.length * ESTIMATED_CHARS_PER_TOKEN_DENOMINATOR
    return (scaledLength + ESTIMATED_CHARS_PER_TOKEN_NUMERATOR - 1) /
        ESTIMATED_CHARS_PER_TOKEN_NUMERATOR
}
