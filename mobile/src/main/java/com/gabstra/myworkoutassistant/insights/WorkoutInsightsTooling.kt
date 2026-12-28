package com.gabstra.myworkoutassistant.insights

import android.util.Log
import com.google.ai.edge.litertlm.OpenApiTool
import com.google.ai.edge.litertlm.ToolProvider
import com.google.ai.edge.litertlm.tool
import com.openai.core.JsonValue
import com.openai.models.FunctionDefinition
import com.openai.models.FunctionParameters
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

internal const val MAX_INSIGHTS_TOOL_ROUNDS = 6
internal const val TOOL_BUDGET_EXHAUSTED_PAYLOAD =
    """{"ok":false,"error":"Tool budget used up. Answer now from the data already retrieved and say what was not examined."}"""
// One page of tool text, about 1K tokens: several results must fit the on-device context together.
internal const val TOOL_PAGE_CHARS = 3_500
private const val INSIGHT_LOG_PREVIEW_CHARS = 240
private const val INSIGHT_LOG_CHUNK_CHARS = 1_800
private val WORKOUT_SESSION_SECTION_DELIMITER = Regex("(?m)^(?:EXERCISE|SUPERSET) ")

data class WorkoutInsightsChartTimelineSegment(
    val startSeconds: Int,
    val endSeconds: Int,
    val label: String,
)

data class WorkoutInsightsChartTimelineContext(
    val durationSeconds: Int,
    val segments: List<WorkoutInsightsChartTimelineSegment>,
)

internal class WorkoutInsightsChartTimelineToolExecutor(
    private val timeline: WorkoutInsightsChartTimelineContext,
) {
    private val spec = WorkoutInsightsToolSpec(
        name = "get_session_timeline_for_time_range",
        description = """
            Returns workout blocks (exercises, rests, lead-in, wrap-up) overlapping an elapsed-time window.
            Times are seconds from workout start (inclusive window endpoints).
            Request windows that need session block labels for a visible heart-rate pattern; chart-only analysis remains valid with zero calls.
        """.trimIndent().replace("\n", " "),
        parametersSchema = mapOf(
            "type" to "object",
            "properties" to mapOf(
                "start_seconds" to mapOf(
                    "type" to "integer",
                    "description" to "Window start in seconds since workout start (inclusive)."
                ),
                "end_seconds" to mapOf(
                    "type" to "integer",
                    "description" to "Window end in seconds since workout start (inclusive)."
                ),
                "max_chars" to mapOf(
                    "type" to "integer",
                    "description" to "Maximum characters for the returned block list. Default: 1800."
                )
            ),
            "required" to listOf("start_seconds", "end_seconds")
        ),
        handler = { args ->
            buildChartTimelineRangeResult(
                timeline = timeline,
                startSecondsArg = args.intOrDefault("start_seconds", 0),
                endSecondsArg = args.intOrDefault("end_seconds", timeline.durationSeconds),
                maxChars = args.maxCharsOrDefault(1800),
            )
        }
    )

    fun liteRtTools(): List<ToolProvider> = listOf(tool(InsightsOpenApiTool(spec)))

    fun toolSpecsJson(): List<String> = listOf(toolSpecJson(spec))

    fun openAiFunctionDefinitions(): List<FunctionDefinition> = listOf(
        FunctionDefinition.builder()
            .name(spec.name)
            .description(spec.description)
            .parameters(
                requireNotNull(
                    JsonValue.from(spec.parametersSchema)
                        .convert(FunctionParameters::class.java)
                )
            )
            .strict(false)
            .build()
    )

    fun describeToolsForLog(): String = buildString {
        append("Tool: ")
        append(spec.name)
        append("\nDescription: ")
        append(spec.description)
        append("\nParameters:\n")
        append(renderForInsightLog(spec.parametersSchema))
    }

    fun executeToJsonString(
        name: String,
        arguments: Map<String, Any?>,
    ): String {
        if (name != spec.name) {
            return JSONObject(
                mapOf(
                    "ok" to false,
                    "error" to "Unknown tool: $name"
                )
            ).toString()
        }
        val result = runCatching { spec.handler(arguments) }
            .getOrElse { error ->
                mapOf(
                    "ok" to false,
                    "error" to (error.message ?: "Tool execution failed")
                )
            }
        return renderToolResult(result)
    }
}

internal fun buildChartTimelineRangeResult(
    timeline: WorkoutInsightsChartTimelineContext,
    startSecondsArg: Int,
    endSecondsArg: Int,
    maxChars: Int,
): Map<String, Any?> {
    val duration = timeline.durationSeconds.coerceAtLeast(0)
    var start = startSecondsArg.coerceIn(0, duration)
    var end = endSecondsArg.coerceIn(0, duration)
    if (start > end) {
        val tmp = start
        start = end
        end = tmp
    }
    val overlapping = timeline.segments.filter { seg ->
        seg.startSeconds <= end && seg.endSeconds >= start
    }
    val lines = overlapping.map { seg ->
        "- ${formatChartTimelineSeconds(seg.startSeconds)}-${formatChartTimelineSeconds(seg.endSeconds)} ${seg.label}"
    }
    val text = lines.joinToString("\n").takeWithinBudget(maxChars.coerceIn(200, 4000))
    return mapOf(
        "ok" to true,
        "sessionDurationSeconds" to duration,
        "requestedStartSeconds" to start,
        "requestedEndSeconds" to end,
        "blockCount" to overlapping.size,
        "blocks" to text,
    )
}

private fun formatChartTimelineSeconds(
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

sealed class WorkoutInsightsToolContext {
    abstract val title: String
    abstract val markdown: String

    /** Every tool result shown to the model. Its numbers may be quoted in replies. */
    val retrievedEvidence: MutableList<String> = mutableListOf()

    data class Exercise(
        override val title: String,
        val exerciseName: String,
        override val markdown: String,
        val history: WorkoutHistoryCatalog = WorkoutHistoryCatalog.EMPTY,
        /** Sessions of this movement in any workout, newest first. */
        val subjectHistory: List<Pair<HistorySession, List<HistoryExercise>>> = emptyList(),
        val header: String = "",
        val crossWorkoutTools: Boolean = false,
    ) : WorkoutInsightsToolContext()

    data class WorkoutSession(
        override val title: String,
        val workoutLabel: String,
        override val markdown: String,
        /** History up to and including this session. */
        val history: WorkoutHistoryCatalog = WorkoutHistoryCatalog.EMPTY,
        /** Earlier sessions of this same workout, newest first. */
        val previousSessions: List<HistorySession> = emptyList(),
        /** Full export of one exercise in an earlier session, for set-by-set detail. */
        val loadSessionMarkdown: ((UUID) -> String)? = null,
        val crossWorkoutTools: Boolean = false,
        /**
         * App-composed next-session-target bullet (see WorkoutSessionFacts); when set, the
         * insight pipeline renders this section deterministically instead of model text.
         */
        val nextSessionTargetBullet: String? = null,
        /**
         * Display-only variant of [nextSessionTargetBullet] carrying app provenance markers
         * for localized rendering. Never included in canonical or model-facing text.
         */
        val nextSessionTargetDisplayBullet: String? = null,
    ) : WorkoutInsightsToolContext()
}

internal data class WorkoutInsightsToolSpec(
    val name: String,
    val description: String,
    val parametersSchema: Map<String, Any?>,
    val handler: (Map<String, Any?>) -> Any,
)

internal fun toolSpecJson(spec: WorkoutInsightsToolSpec): String = JSONObject(
    mapOf(
        "name" to spec.name,
        "description" to spec.description,
        "parametersSchema" to spec.parametersSchema
    )
).toString()

internal class WorkoutInsightsToolExecutor(
    private val toolContext: WorkoutInsightsToolContext,
) {
    private val specs: Map<String, WorkoutInsightsToolSpec> = buildSpecs(toolContext).associateBy { it.name }

    fun liteRtTools(): List<ToolProvider> = specs.values.map { spec ->
        tool(InsightsOpenApiTool(spec))
    }

    fun toolSpecsJson(): List<String> = specs.values.map(::toolSpecJson)

    fun openAiFunctionDefinitions(): List<FunctionDefinition> = specs.values.map { spec ->
        FunctionDefinition.builder()
            .name(spec.name)
            .description(spec.description)
            .parameters(
                requireNotNull(
                    JsonValue.from(spec.parametersSchema)
                        .convert(FunctionParameters::class.java)
                )
            )
            .strict(false)
            .build()
    }

    fun describeToolsForLog(): String = specs.values.joinToString("\n\n") { spec ->
        buildString {
            append("Tool: ")
            append(spec.name)
            append("\nDescription: ")
            append(spec.description)
            append("\nParameters:\n")
            append(renderForInsightLog(spec.parametersSchema))
        }
    }

    fun executeToJsonString(
        name: String,
        arguments: Map<String, Any?>,
    ): String {
        val spec = specs[name] ?: return JSONObject(
            mapOf(
                "ok" to false,
                "error" to "Unknown tool: $name"
            )
        ).toString()

        val result = runCatching { spec.handler(arguments) }
            .getOrElse { error ->
                mapOf(
                    "ok" to false,
                    "error" to (error.message ?: "Tool execution failed")
                )
            }
        return renderToolResult(result).also { rendered ->
            (result as? Map<*, *>)?.values?.filterIsInstance<String>()?.let { texts ->
                toolContext.retrievedEvidence += texts.joinToString("\n")
            }
        }
    }

    private fun buildSpecs(
        toolContext: WorkoutInsightsToolContext,
    ): List<WorkoutInsightsToolSpec> {
        return when (toolContext) {
            is WorkoutInsightsToolContext.Exercise -> buildExerciseSpecs(toolContext)
            is WorkoutInsightsToolContext.WorkoutSession -> buildWorkoutSessionSpecs(toolContext)
        }
    }
}

internal fun buildToolEnabledSystemPrompt(
    basePrompt: String,
): String = """
${basePrompt.trim()}

Retrieval policy:
- You have tools for scoped workout-history retrieval and compression.
- Start with the smallest useful retrieval.
- Treat the first overview as scouting context, not final evidence, unless it already covers the needed exercises and comparisons explicitly.
- Prefer latest explicit metrics first, then recent trend context.
- Investigate further whenever the current evidence is mixed, truncated, generic, or missing exercise-level detail needed for final synthesis.
- If a workout has multiple main exercises, verify the relevant lagging or improving exercise with a narrower retrieval before concluding.
- Stop calling tools once you have enough evidence to answer confidently.
- Do not ask for data outside the available tools.

Final synthesis policy:
- Base the final answer only on retrieved tool outputs.
- If evidence is partial, say so plainly instead of overreaching.
- If a tool payload says `hasMore: true`, fetch with nextOffset before concluding about what is missing.
- Do not write a workout-level risk from a generic overview alone when an exercise section is available.
""".trimIndent()

internal fun buildExerciseToolCallingPrompt(
    exerciseName: String,
): String = """
Task: produce focused training insights for $exerciseName.

Workflow:
1. Call get_context_overview first; it holds the latest sessions.
2. Call get_exercise_history only if a longer trend is needed.
3. Stop tool use and write the final answer once you can explain latest performance, recent trend, and the clearest risk or constraint.
""".trimIndent()

internal fun buildWorkoutSessionToolCallingPrompt(
    workoutLabel: String,
    sessionStatusSummary: String,
): String = """
Task: analyze the workout session "$workoutLabel" and produce focused coaching insights.
Session status: $sessionStatusSummary.

Workflow:
1. Call get_context_overview first.
2. Treat that overview as a first pass only; if it is mixed, incomplete, truncated, generic, or missing one of the main exercises, fetch specific sections before concluding.
3. When a result says hasMore, fetch the next page before concluding about what it holds.
4. If the session was not completed normally, treat that as an important constraint on interpretation.
5. For lifting-dominant sessions, do not use modest session HR or 0% high-intensity exposure as the main risk by itself.
6. Before writing final synthesis, verify the clearest lagging or improving exercise with a narrower retrieval when available.
7. Before writing ANY claim about previous sessions or trends — including "no previous sessions" — call get_previous_sessions; per-exercise PREV lines are not workout history.
8. Stop tool use and write the final answer once you can explain execution against the plan, meaningful comparisons, and any important constraint.
""".trimIndent()

internal class InsightsOpenApiTool(
    private val spec: WorkoutInsightsToolSpec,
) : OpenApiTool {
    override fun getToolDescriptionJsonString(): String {
        return JSONObject(
            mapOf(
                "name" to spec.name,
                "description" to spec.description,
                "parameters" to spec.parametersSchema
            )
        ).toString()
    }

    override fun execute(
        paramsJsonString: String,
    ): String {
        val params = if (paramsJsonString.isBlank()) {
            emptyMap()
        } else {
            jsonObjectToMap(JSONObject(paramsJsonString))
        }
        val result = runCatching { spec.handler(params) }
            .getOrElse { error ->
                mapOf(
                    "ok" to false,
                    "error" to (error.message ?: "Tool execution failed")
                )
            }
        return JSONObject.wrap(result)?.toString()
            ?: JSONObject(mapOf("ok" to true, "result" to result.toString())).toString()
    }
}

private fun buildExerciseSpecs(
    context: WorkoutInsightsToolContext.Exercise,
): List<WorkoutInsightsToolSpec> = buildList {
    val target = context.exerciseName
    add(textTool(
        name = "get_context_overview",
        description = "Setup, best values and the three latest sessions of this exercise. Call this first.",
    ) {
        buildString {
            append(context.header)
            context.history.records(context.subjectHistory).takeIf { it.isNotBlank() }
                ?.let { append("\nBest recorded: ").append(it) }
            append("\nSessions recorded: ").append(context.subjectHistory.size)
            context.subjectHistory.take(3).forEach { append("\n\n").append(it.renderMovement()) }
        }.trim()
    })
    add(listTool(
        name = "get_exercise_history",
        description = "Sessions of an exercise in any workout, newest first. Omit exercise_name for this chat's exercise. Use nextOffset for older ones.",
        extraProperties = mapOf("exercise_name" to stringProperty("Exercise name; optional.")),
    ) { args ->
        val name = args.stringValue("exercise_name").trim()
        val history = if (name.isBlank() || name.equals(target, ignoreCase = true)) {
            context.subjectHistory
        } else {
            context.history.sessionsForName(name).ifEmpty { unknownExercise(context.history, name) }
        }
        history.map { it.renderMovement() }
    })
    if (context.crossWorkoutTools) {
        addAll(crossWorkoutSpecs(context.history))
        add(textTool(
            name = "get_history_session",
            description = "Everything done in one session, by session id from a history result.",
            extraProperties = mapOf("session_id" to stringProperty("Session id.")),
            required = listOf("session_id"),
        ) { args ->
            val id = args.stringValue("session_id").trim()
            context.history.sessions.firstOrNull { it.id.toString() == id }?.render()
                ?: error("Session is outside this chat's available history")
        })
    }
}

private fun buildWorkoutSessionSpecs(
    context: WorkoutInsightsToolContext.WorkoutSession,
): List<WorkoutInsightsToolSpec> = buildList {
    val export = splitSessionExport(context.markdown)
    add(textTool(
        name = "get_context_overview",
        description = "This session: planned, done, previous and signals for every exercise. Call this first.",
    ) { export.overview() })
    add(textTool(
        name = "get_session_section",
        description = "Everything recorded about one exercise of this session, including set-by-set timeline, heart rate and trend.",
        extraProperties = mapOf("section_title" to stringProperty("Exercise name.")),
        required = listOf("section_title"),
    ) { args ->
        val requested = args.stringValue("section_title").trim()
        export.section(requested)
            ?: "No section found for \"$requested\". Sections: ${export.sections.joinToString { it.first }}"
    })
    add(listTool(
        name = "get_previous_sessions",
        description = "Earlier sessions of this same workout, newest first, with what was done. Use nextOffset for older ones.",
    ) { context.previousSessions.map { it.render() } })
    add(textTool(
        name = "get_history_session",
        description = "One earlier session by session id. Add section_title for set-by-set detail of one exercise.",
        extraProperties = mapOf(
            "session_id" to stringProperty("Session id from a history result."),
            "section_title" to stringProperty("Exercise name; optional."),
        ),
        required = listOf("session_id"),
    ) { args ->
        val id = args.stringValue("session_id").trim()
        val session = context.history.sessions.firstOrNull { it.id.toString() == id }
            ?: error("Session is outside this chat's available history")
        val section = args.stringValue("section_title").trim()
        if (section.isBlank()) {
            session.render()
        } else {
            val markdown = context.loadSessionMarkdown?.invoke(session.id)
                ?: error("Historical session details are unavailable")
            splitSessionExport(markdown).section(section) ?: error("No section found for $section")
        }
    })
    if (context.crossWorkoutTools) {
        add(listTool(
            name = "get_exercise_history",
            description = "Sessions of one exercise in any workout, newest first.",
            extraProperties = mapOf("exercise_name" to stringProperty("Exercise name.")),
            required = listOf("exercise_name"),
        ) { args ->
            val name = args.stringValue("exercise_name").trim()
            context.history.sessionsForName(name)
                .ifEmpty { unknownExercise(context.history, name) }
                .map { it.renderMovement() }
        })
        addAll(crossWorkoutSpecs(context.history))
    }
}

private fun crossWorkoutSpecs(history: WorkoutHistoryCatalog): List<WorkoutInsightsToolSpec> = listOf(
    textTool(
        name = "get_training_summary",
        description = "Weekly session counts, plan adherence and work sets per muscle across all workouts, newest week first.",
        extraProperties = mapOf("weeks" to integerProperty("Weeks to include, default 4, maximum 26.")),
    ) { args -> history.trainingSummary(args.intOrDefault("weeks", 4).coerceIn(1, 26)) },
    textTool(
        name = "get_personal_records",
        description = "Best recorded values per exercise. Omit exercise_name for all exercises.",
        extraProperties = mapOf("exercise_name" to stringProperty("Exercise name; optional.")),
    ) { args ->
        val requested = args.stringValue("exercise_name").trim()
        val names = if (requested.isBlank()) history.exerciseNames() else listOf(requested)
        names.mapNotNull { name ->
            history.records(history.sessionsForName(name)).takeIf { it.isNotBlank() }?.let { "$name: $it" }
        }.joinToString("\n").ifBlank { "No records found. Exercises: ${history.exerciseNames().joinToString()}" }
    },
    listTool(
        name = "get_workout_history",
        description = "All recorded sessions of every workout, newest first, with session ids.",
    ) {
        history.sessions.map { session ->
            "${session.headline()} | ${session.exercises.joinToString { it.name }} | session id ${session.id}"
        }
    },
)

private fun unknownExercise(
    history: WorkoutHistoryCatalog,
    name: String,
): Nothing = error("No history for \"$name\". Recorded exercises: ${history.exerciseNames().joinToString()}")

private fun Pair<HistorySession, List<HistoryExercise>>.renderMovement(): String = buildString {
    append(first.headline()).append(" | session id ").append(first.id)
    second.forEach { append('\n').append(it.render()) }
}

/** A tool returning one long text, delivered in pages cut on line boundaries. */
private fun textTool(
    name: String,
    description: String,
    extraProperties: Map<String, Any?> = emptyMap(),
    required: List<String> = emptyList(),
    text: (Map<String, Any?>) -> String,
): WorkoutInsightsToolSpec = WorkoutInsightsToolSpec(
    name = name,
    description = description,
    parametersSchema = objectSchema(
        extraProperties + ("offset" to integerProperty("Character position from nextOffset.")),
        required,
    ),
    handler = { args ->
        val full = text(args)
        val start = args.intOrDefault("offset", 0).coerceIn(0, full.length)
        var end = (start + TOOL_PAGE_CHARS).coerceAtMost(full.length)
        if (end < full.length) {
            full.lastIndexOf('\n', end).takeIf { it > start }?.let { end = it + 1 }
        }
        mapOf(
            "ok" to true,
            "text" to full.substring(start, end),
            "hasMore" to (end < full.length),
            "nextOffset" to end.takeIf { it < full.length },
        )
    },
)

/** A tool returning newest-first entries; whole entries are paged so none is silently lost. */
private fun listTool(
    name: String,
    description: String,
    extraProperties: Map<String, Any?> = emptyMap(),
    required: List<String> = emptyList(),
    entries: (Map<String, Any?>) -> List<String>,
): WorkoutInsightsToolSpec = WorkoutInsightsToolSpec(
    name = name,
    description = description,
    parametersSchema = objectSchema(
        extraProperties + mapOf(
            "offset" to integerProperty("Entries to skip, default 0."),
            "page_size" to integerProperty("Entries per page, default 6, maximum 20."),
        ),
        required,
    ),
    handler = { args ->
        val all = entries(args)
        val offset = args.intOrDefault("offset", 0).coerceIn(0, all.size)
        val page = mutableListOf<String>()
        var used = 0
        for (entry in all.drop(offset).take(args.intOrDefault("page_size", 6).coerceIn(1, 20))) {
            if (page.isNotEmpty() && used + entry.length > TOOL_PAGE_CHARS) break
            page += entry.takeWithinBudget(TOOL_PAGE_CHARS)
            used += entry.length
        }
        val next = (offset + page.size).takeIf { it < all.size }
        mapOf(
            "ok" to true,
            "total" to all.size,
            "nextOffset" to next,
            "hasMore" to (next != null),
            "entries" to page.joinToString("\n\n").ifBlank { "No entries in this page." },
        )
    },
)

private fun objectSchema(
    properties: Map<String, Any?>,
    required: List<String>,
): Map<String, Any?> = mapOf("type" to "object", "properties" to properties, "required" to required)

private fun stringProperty(description: String) = mapOf("type" to "string", "description" to description)

private fun integerProperty(description: String) = mapOf("type" to "integer", "description" to description)

/** The session export split into its header and one block per exercise or superset. */
internal data class SessionExport(
    val header: String,
    val sections: List<Pair<String, String>>,
) {
    fun section(requested: String): String? = (
        sections.firstOrNull { it.first.equals(requested, ignoreCase = true) }
            // A superset block is titled with all of its members.
            ?: sections.firstOrNull { (title, _) ->
                title.startsWith("Superset: ") &&
                    title.removePrefix("Superset: ").split(" ↔ ").any { it.equals(requested, ignoreCase = true) }
            }
        )?.second

    /** Header plus the decision-relevant subsections of every exercise, nothing cut. */
    fun overview(): String = buildString {
        append(header)
        sections.forEach { (title, body) ->
            append("\n\nEXERCISE ").append(title)
            var keep = false
            body.lineSequence().drop(1).forEach { line ->
                if (line.startsWith("#### ")) {
                    val name = line.removePrefix("#### ").trim()
                    keep = name in OVERVIEW_SUBSECTIONS
                    // Superset members are level-4 headings too; keep them so sets stay attributed.
                    if (keep || name !in SESSION_EXPORT_SUBSECTIONS && !name.startsWith("Trend")) {
                        append('\n').append(name).append(':')
                    }
                } else if (keep && line.isNotBlank()) {
                    append('\n').append(line)
                }
            }
        }
    }
}

private val OVERVIEW_SUBSECTIONS = setOf("Planned", "Executed", "Previous Session", "Coaching Signals")
private val SESSION_EXPORT_SUBSECTIONS = OVERVIEW_SUBSECTIONS + setOf(
    "Context", "Best To Date", "Progression Context", "Recovery Context", "Executed Timeline",
)

internal fun splitSessionExport(markdown: String): SessionExport {
    val body = markdown.substringBefore("\n\nPrecomputed session facts").trim()
    val blocks = splitMarkdownBlocks(body, Regex("(?m)^### "))
    val header = blocks.firstOrNull().orEmpty().takeUnless { it.startsWith("### ") }.orEmpty()
    return SessionExport(
        header = header.trim(),
        sections = blocks.filter { it.startsWith("### ") }.map { block ->
            block.lineSequence().first().removePrefix("### ").trim() to block.trim()
        },
    )
}

internal fun splitWorkoutSessionOverviewAndSections(
    compactMarkdown: String,
): Pair<String, Map<String, String>> {
    val blocks = splitMarkdownBlocks(compactMarkdown.trim(), WORKOUT_SESSION_SECTION_DELIMITER)
    val topLevelOverview = blocks.firstOrNull().orEmpty().trim()
    val sections = blocks.drop(1).associateBy { block ->
        block.lineSequence()
            .firstOrNull()
            ?.removePrefix("EXERCISE ")
            ?.removePrefix("SUPERSET ")
            ?.trim()
            .orEmpty()
    }
    return topLevelOverview to sections
}

internal fun buildWorkoutSessionOverview(
    topLevelOverview: String,
    sectionBlocks: List<String>,
): String {
    val prioritizedHeaderLines = topLevelOverview
        .lineSequence()
        .map(String::trim)
        .filter { it.isNotBlank() }
        .filterNot { it.startsWith("EXERCISE ", ignoreCase = true) || it.startsWith("SUPERSET ", ignoreCase = true) }
        .toList()

    val sectionSummaryLines = sectionBlocks.mapNotNull(::buildWorkoutSectionOverviewLine)

    return buildString {
        append(
            prioritizedHeaderLines.joinToString("\n")
        )
        if (sectionSummaryLines.isNotEmpty()) {
            if (isNotEmpty()) {
                append("\n\n")
            }
            append(sectionSummaryLines.joinToString("\n"))
        }
    }.trim()
}

internal fun buildWorkoutSectionOverviewLine(
    sectionBlock: String,
): String? {
    val lines = sectionBlock
        .lineSequence()
        .map(String::trim)
        .filter { it.isNotBlank() }
        .toList()
    val heading = lines.firstOrNull() ?: return null
    val title = heading
        .removePrefix("EXERCISE ")
        .removePrefix("SUPERSET ")
        .trim()
        .takeIf { it.isNotBlank() }
        ?: return null
    val summaryParts = buildList {
        add("EXERCISE $title")
        lines.firstOrNull { it.startsWith("EXEC ") }?.let(::add)
        lines.firstOrNull { it.startsWith("CONTEXT ") && it.contains("Target zone") }?.let(::add)
        lines.firstOrNull { it.startsWith("RECOVERY ") && it.contains("Work samples in target zone") }?.let(::add)
        lines.firstOrNull { it.startsWith("PREV ") }?.let(::add)
        lines.firstOrNull { it.startsWith("SIGNALS ") }?.let(::add)
    }
    return summaryParts.joinToString(" | ").takeWithinBudget(480)
}

private fun Map<String, Any?>.intOrDefault(
    key: String,
    default: Int,
): Int = when (val value = this[key]) {
    is Number -> value.toInt()
    is String -> value.toIntOrNull() ?: default
    else -> default
}

private fun Map<String, Any?>.maxCharsOrDefault(default: Int): Int =
    intOrDefault("max_chars", default).coerceIn(200, TOOL_PAGE_CHARS)

private fun Map<String, Any?>.stringValue(
    key: String,
): String = when (val value = this[key]) {
    null -> ""
    is String -> value
    else -> value.toString()
}

private fun splitMarkdownBlocks(
    markdown: String,
    delimiter: Regex,
): List<String> {
    val matches = delimiter.findAll(markdown).toList()
    if (matches.isEmpty()) return listOf(markdown)

    val blocks = mutableListOf<String>()
    var cursor = 0
    for (match in matches) {
        val start = match.range.first
        if (start > cursor) {
            blocks += markdown.substring(cursor, start)
        }
        cursor = start
    }
    if (cursor < markdown.length) {
        blocks += markdown.substring(cursor)
    }
    return blocks.filter { it.isNotBlank() }
}

private fun String.takeWithinBudget(
    maxChars: Int,
): String {
    val normalized = trim()
    if (normalized.length <= maxChars) return normalized
    if (maxChars <= 3) return normalized.take(maxChars)
    return normalized.take(maxChars - 3).trimEnd() + "..."
}

internal fun jsonObjectToMap(
    jsonObject: JSONObject,
): Map<String, Any?> = buildMap {
    val keys = jsonObject.keys()
    while (keys.hasNext()) {
        val key = keys.next()
        put(key, jsonValueToAny(jsonObject.get(key)))
    }
}

private fun jsonArrayToList(
    jsonArray: JSONArray,
): List<Any?> = buildList {
    for (index in 0 until jsonArray.length()) {
        add(jsonValueToAny(jsonArray.get(index)))
    }
}

private fun jsonValueToAny(
    value: Any?,
): Any? = when (value) {
    JSONObject.NULL -> null
    is JSONObject -> jsonObjectToMap(value)
    is JSONArray -> jsonArrayToList(value)
    else -> value
}

internal fun renderForInsightLog(
    value: Any?,
): String = when (value) {
    null -> "null"
    is JSONObject -> value.toString(2)
    is JSONArray -> value.toString(2)
    is Map<*, *> -> JSONObject(value).toString(2)
    is List<*> -> JSONArray(value).toString(2)
    else -> value.toString()
}

private fun renderToolResult(
    result: Any,
): String {
    return when (val wrapped = JSONObject.wrap(result)) {
        is JSONObject -> wrapped
        is JSONArray -> JSONObject(mapOf("ok" to true, "result" to wrapped))
        else -> JSONObject(mapOf("ok" to true, "result" to wrapped))
    }.toString()
}

internal fun logWorkoutInsightsBlock(
    logTag: String,
    label: String,
    body: String,
    debugRecorder: WorkoutInsightsDebugDumpRecorder? = null,
) {
    debugRecorder?.recordBlock(label, body)
    if (Log.isLoggable(logTag, Log.VERBOSE)) {
        logWorkoutInsightsBlockChunks(Log.VERBOSE, logTag, label, body)
        return
    }

    if (INSIGHTS_FULL_DEBUG_LOGS_ENABLED) {
        logWorkoutInsightsBlockChunks(Log.DEBUG, logTag, label, body)
        return
    }

    Log.d(
        logTag,
        "$label chars=${body.length} lines=${body.lines().size} preview=${body.logPreview()}"
    )
}

private fun logWorkoutInsightsBlockChunks(
    priority: Int,
    logTag: String,
    label: String,
    body: String,
) {
    buildWorkoutInsightsBlockLogLines(label, body).forEach { line ->
        Log.println(priority, logTag, line)
    }
}

internal fun buildWorkoutInsightsBlockLogLines(
    label: String,
    body: String,
): List<String> {
    val normalizedBody = body
        .replace("\r\n", "\n")
        .replace('\r', '\n')
    val chunkCount = ((normalizedBody.length + INSIGHT_LOG_CHUNK_CHARS - 1) / INSIGHT_LOG_CHUNK_CHARS)
        .coerceAtLeast(1)

    return buildList {
        add("$label full_start chars=${normalizedBody.length} lines=${normalizedBody.lines().size} chunks=$chunkCount")

        for (chunkIndex in 0 until chunkCount) {
            val startIndex = chunkIndex * INSIGHT_LOG_CHUNK_CHARS
            val endIndex = (startIndex + INSIGHT_LOG_CHUNK_CHARS).coerceAtMost(normalizedBody.length)
            val chunk = normalizedBody.substring(startIndex, endIndex)
            val chunkLines = chunk.split('\n')
            chunkLines.forEachIndexed { lineIndex, line ->
                add(
                    "${label}_part_${chunkIndex + 1}_of_${chunkCount}" +
                        "_line_${lineIndex + 1}_of_${chunkLines.size} $line"
                )
            }
        }

        add("$label full_end")
    }
}

private fun String.logPreview(): String {
    return replace(Regex("\\s+"), " ")
        .trim()
        .takeWithinBudget(INSIGHT_LOG_PREVIEW_CHARS)
}

internal fun logConversationSummary(
    logTag: String,
    phase: String,
    turns: Int,
    toolNames: List<String>,
    exitReason: String,
    responseChars: Int,
) {
    val tools = if (toolNames.isEmpty()) "[]" else toolNames.joinToString(",", "[", "]")
    Log.d(logTag, "$phase turns=$turns tools=$tools exit=$exitReason chars=$responseChars")
}
