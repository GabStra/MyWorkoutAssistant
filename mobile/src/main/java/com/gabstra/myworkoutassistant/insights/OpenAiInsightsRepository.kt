package com.gabstra.myworkoutassistant.insights

import android.content.Context
import android.util.Base64
import android.util.Log
import com.gabstra.myworkoutassistant.R
import com.openai.client.okhttp.OpenAIOkHttpClient
import com.openai.client.OpenAIClient
import com.openai.core.http.StreamResponse
import com.openai.models.chat.completions.ChatCompletionChunk
import com.openai.models.chat.completions.ChatCompletionAssistantMessageParam
import com.openai.models.chat.completions.ChatCompletionContentPart
import com.openai.models.chat.completions.ChatCompletionContentPartImage
import com.openai.models.chat.completions.ChatCompletionContentPartText
import com.openai.models.chat.completions.ChatCompletionCreateParams
import com.openai.models.chat.completions.ChatCompletionFunctionTool
import com.openai.models.chat.completions.ChatCompletionMessageFunctionToolCall
import com.openai.models.chat.completions.ChatCompletionMessageParam
import com.openai.models.chat.completions.ChatCompletionMessageToolCall
import com.openai.models.chat.completions.ChatCompletionSystemMessageParam
import com.openai.models.chat.completions.ChatCompletionToolMessageParam
import com.openai.models.chat.completions.ChatCompletionUserMessageParam
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.Flow
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import org.json.JSONObject

class OpenAiInsightsRepository(
    private val context: Context,
) : WorkoutInsightsEngine {
    override fun generateInsights(
        request: WorkoutInsightsRequest,
    ): Flow<WorkoutInsightsChunk> = flow {
        val config = WorkoutInsightsSettingsStore.getRemoteConfig(context)
        require(config.isComplete()) {
            context.getString(R.string.loc_remote_insights_not_configured)
        }
        val client = createClient(config)
        runWorkoutInsightsGeneration(
            request = request,
            logTag = LiteRtLmInsightsRepository.LOG_TAG,
            transportLabel = "remote",
            emitChunk = { emit(it) },
            generateText = { transportRequest ->
                generateResponse(
                    client = client,
                    config = config,
                    transportRequest = transportRequest,
                )
            },
            streamText = { transportRequest, onChunk, onProgress ->
                generateResponseStream(
                    client = client,
                    config = config,
                    transportRequest = transportRequest,
                    onChunk = onChunk,
                    onProgress = onProgress,
                )
            },
            labels = workoutInsightsGenerationLabels(context),
        )
    }.flowOn(Dispatchers.IO)

    private fun createClient(config: RemoteOpenAiConfig): OpenAIClient {
        return OpenAIOkHttpClient.builder()
            .apiKey(config.apiKey.trim().ifBlank { REMOTE_OPENAI_KEY_PLACEHOLDER })
            .baseUrl(normalizeOpenAiBaseUrl(config.baseUrl))
            .build()
    }

    private suspend fun generateResponse(
        client: OpenAIClient,
        config: RemoteOpenAiConfig,
        transportRequest: WorkoutInsightsTransportRequest,
    ): String {
        val accumulated = StringBuilder()
        generateResponseStream(
            client = client,
            config = config,
            transportRequest = transportRequest,
            onChunk = { chunk -> accumulated.append(chunk) },
            onProgress = { _, _ -> },
        )
        val finalText = accumulated.toString()
            .ifBlank { context.getString(R.string.loc_no_insights_generated) }
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            transportRequest.responseLogLabel,
            finalText,
            transportRequest.debugRecorder,
        )
        return finalText
    }

    private suspend fun generateResponseStream(
        client: OpenAIClient,
        config: RemoteOpenAiConfig,
        transportRequest: WorkoutInsightsTransportRequest,
        onChunk: suspend (String) -> Unit,
        onProgress: suspend (WorkoutInsightsPhase, String) -> Unit,
    ) {
        if (transportRequest.imagePngBytes != null && transportRequest.chartTimelineToolContext != null) {
            val finalText = generateChartAnalysisWithTimelineToolsResponse(
                client = client,
                config = config,
                transportRequest = transportRequest,
                onProgress = onProgress,
            )
            if (finalText.isNotBlank()) {
                onChunk(finalText)
            }
            return
        }
        if (transportRequest.imagePngBytes == null && transportRequest.toolContext != null) {
            val finalText = generateToolCallingResponse(
                client = client,
                config = config,
                transportRequest = transportRequest,
                onProgress = onProgress,
            )
            if (finalText.isNotBlank()) {
                onChunk(finalText)
            }
            return
        }

        Log.d(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}" +
                "_start mode=${if (transportRequest.imagePngBytes != null) "image_text" else "text_only"} endpoint=${config.baseUrl.trim()} prompt_chars=${transportRequest.prompt.length} image_bytes=${transportRequest.imagePngBytes?.size ?: 0}"
        )
        transportRequest.debugRecorder?.recordTransportRequest(
            transportRequest = transportRequest,
            backendMetadata = mapOf(
                "base_url" to config.baseUrl.trim(),
                "model" to config.model.trim(),
                "mode" to if (transportRequest.imagePngBytes != null) "image_text" else "text_only",
            ),
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_system_prompt",
            transportRequest.systemPrompt,
            transportRequest.debugRecorder,
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_user_prompt",
            transportRequest.prompt,
            transportRequest.debugRecorder,
        )

        val params = buildChatCompletionParams(
            config = config,
            transportRequest = transportRequest,
        )

        client.chat().completions().createStreaming(params).use { streamResponse ->
            consumeChatCompletionStream(streamResponse, onChunk)
        }
    }

    private suspend fun generateChartAnalysisWithTimelineToolsResponse(
        client: OpenAIClient,
        config: RemoteOpenAiConfig,
        transportRequest: WorkoutInsightsTransportRequest,
        onProgress: suspend (WorkoutInsightsPhase, String) -> Unit,
    ): String {
        val toolExecutor = WorkoutInsightsChartTimelineToolExecutor(
            requireNotNull(transportRequest.chartTimelineToolContext)
        )
        val messages = mutableListOf<ChatCompletionMessageParam>()
        val imageDataUrl =
            "data:image/png;base64," + Base64.encodeToString(
                requireNotNull(transportRequest.imagePngBytes),
                Base64.NO_WRAP
            )
        messages.add(systemMessage(transportRequest.systemPrompt))
        messages.add(userMessageOfTextAndImageParts(transportRequest.prompt, imageDataUrl))

        onProgress(
            WorkoutInsightsPhase.CHART_ANALYSIS,
            context.getString(R.string.loc_analyzing_heart_rate_chart),
        )
        transportRequest.debugRecorder?.recordTransportRequest(
            transportRequest = transportRequest,
            backendMetadata = mapOf(
                "base_url" to config.baseUrl.trim(),
                "model" to config.model.trim(),
                "mode" to "image_text_tool_loop",
            ),
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_system_prompt",
            transportRequest.systemPrompt,
            transportRequest.debugRecorder,
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_tool_definitions",
            toolExecutor.describeToolsForLog(),
            transportRequest.debugRecorder,
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_turn_1_user_message",
            transportRequest.prompt,
            transportRequest.debugRecorder,
        )

        for (round in 0 until MAX_INSIGHTS_TOOL_ROUNDS) {
            coroutineContext.ensureActive()
            val builder = applyMaxOutputTokensIfSet(
                ChatCompletionCreateParams.builder()
                    .model(config.model.trim())
                    .messages(messages)
                    .parallelToolCalls(false),
                transportRequest,
            )

            toolExecutor.openAiFunctionDefinitions().forEach { definition ->
                builder.addTool(ChatCompletionFunctionTool.builder().function(definition).build())
            }

            val completion = client.chat().completions().create(builder.build())
            val message = completion.choices().orElse(emptyList()).firstOrNull()?.message()?.orElse(null)
                ?: return context.getString(R.string.loc_no_insights_generated)
            val assistantContent = message.content().orElse("<empty>")
            val toolCalls = message.toolCalls().orElse(emptyList())
            logOpenAiAssistantMessage(
                requestLogLabel = transportRequest.requestLogLabel,
                turnNumber = round + 1,
                assistantContent = assistantContent,
                toolCalls = toolCalls,
                debugRecorder = transportRequest.debugRecorder,
            )

            if (toolCalls.isEmpty()) {
                Log.d(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_loop_exit reason=no_tool_calls turn=${round + 1}"
                )
                return assistantContent.ifBlank {
                    context.getString(R.string.loc_no_insights_generated)
                }
            }

            Log.d(
                LiteRtLmInsightsRepository.LOG_TAG,
                "${transportRequest.requestLogLabel}_tool_round_${round + 1}_calls=${toolCalls.joinToString { it.toolName() }}"
            )
            onProgress(
                WorkoutInsightsPhase.CHART_ANALYSIS,
                context.getString(
                    R.string.loc_chart_analysis_progress,
                    toolCalls.joinToString { it.toolName() }.lowercase(),
                )
            )

            messages.add(ChatCompletionMessageParam.ofAssistant(message.toParam()))
            toolCalls.forEach { toolCall ->
                val functionCall = toolCall.asFunction()
                val arguments = parseToolArguments(functionCall)
                logWorkoutInsightsBlock(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_round_${round + 1}_${functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") }}_arguments",
                    renderForInsightLog(arguments),
                    transportRequest.debugRecorder,
                )
                val result = toolExecutor.executeToJsonString(
                    name = functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") },
                    arguments = arguments
                )
                logWorkoutInsightsBlock(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_round_${round + 1}_${functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") }}_result",
                    result,
                    transportRequest.debugRecorder,
                )
                messages.add(
                    ChatCompletionMessageParam.ofTool(
                        ChatCompletionToolMessageParam.builder()
                            .toolCallId(functionCall.id().orElseThrow { IllegalStateException("Tool call is missing an id") })
                            .content(result)
                            .build()
                    )
                )
            }
        }

        Log.d(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_tool_loop_exit reason=tool_budget_exhausted rounds=$MAX_INSIGHTS_TOOL_ROUNDS"
        )
        return context.getString(R.string.loc_unable_chart_analysis_budget)
    }

    private suspend fun generateToolCallingResponse(
        client: OpenAIClient,
        config: RemoteOpenAiConfig,
        transportRequest: WorkoutInsightsTransportRequest,
        onProgress: suspend (WorkoutInsightsPhase, String) -> Unit,
    ): String {
        val toolExecutor = WorkoutInsightsToolExecutor(requireNotNull(transportRequest.toolContext))
        val messages = mutableListOf<ChatCompletionMessageParam>()

        messages.add(systemMessage(transportRequest.systemPrompt))
        if (transportRequest.conversationMessages.isNotEmpty()) {
            messages.addAll(
                transportRequest.conversationMessages.map { message ->
                    when (message.role) {
                        HistoryChatMessageRole.User -> userMessage(message.content)
                        HistoryChatMessageRole.Assistant -> assistantMessage(message.content)
                    }
                }
            )
        } else {
            messages.add(userMessage(transportRequest.prompt))
        }

        onProgress(
            WorkoutInsightsPhase.PREPARING_TOOLS,
            context.getString(R.string.loc_preparing_insight_tools),
        )
        transportRequest.debugRecorder?.recordTransportRequest(
            transportRequest = transportRequest,
            backendMetadata = mapOf(
                "base_url" to config.baseUrl.trim(),
                "model" to config.model.trim(),
                "mode" to "text_tool_loop",
            ),
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_system_prompt",
            transportRequest.systemPrompt,
            transportRequest.debugRecorder,
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_tool_definitions",
            toolExecutor.describeToolsForLog(),
            transportRequest.debugRecorder,
        )
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_turn_1_user_message",
            transportRequest.prompt,
            transportRequest.debugRecorder,
        )
        // The extra round offers no tools so the turn still ends in an answer.
        for (round in 0..MAX_INSIGHTS_TOOL_ROUNDS) {
            coroutineContext.ensureActive()
            val builder = applyMaxOutputTokensIfSet(
                ChatCompletionCreateParams.builder()
                    .model(config.model.trim())
                    .messages(messages)
                    .parallelToolCalls(false),
                transportRequest,
            )

            toolExecutor.openAiFunctionDefinitions().takeIf { round < MAX_INSIGHTS_TOOL_ROUNDS }.orEmpty().forEach { definition ->
                builder.addTool(ChatCompletionFunctionTool.builder().function(definition).build())
            }

            val completion = client.chat().completions().create(builder.build())
            val message = completion.choices().orElse(emptyList()).firstOrNull()?.message()?.orElse(null)
                ?: return context.getString(R.string.loc_no_insights_generated)
            val assistantContent = message.content().orElse("<empty>")
            val toolCalls = message.toolCalls().orElse(emptyList())
            logOpenAiAssistantMessage(
                requestLogLabel = transportRequest.requestLogLabel,
                turnNumber = round + 1,
                assistantContent = assistantContent,
                toolCalls = toolCalls,
                debugRecorder = transportRequest.debugRecorder,
            )

            if (toolCalls.isEmpty()) {
                Log.d(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_loop_exit reason=no_tool_calls turn=${round + 1}"
                )
                return assistantContent.ifBlank {
                    context.getString(R.string.loc_no_insights_generated)
                }
            }

            Log.d(
                LiteRtLmInsightsRepository.LOG_TAG,
                "${transportRequest.requestLogLabel}_tool_round_${round + 1}_calls=${toolCalls.joinToString { it.toolName() }}"
            )
            onProgress(
                phaseForToolCalls(toolCalls.map { it.toolName() }),
                context.getString(R.string.loc_reading_workout_data_step, round + 1),
            )

            messages.add(ChatCompletionMessageParam.ofAssistant(message.toParam()))
            toolCalls.forEach { toolCall ->
                val functionCall = toolCall.asFunction()
                val arguments = parseToolArguments(functionCall)
                logWorkoutInsightsBlock(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_round_${round + 1}_${functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") }}_arguments",
                    renderForInsightLog(arguments),
                    transportRequest.debugRecorder,
                )
                val result = toolExecutor.executeToJsonString(
                    name = functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") },
                    arguments = arguments
                )
                logWorkoutInsightsBlock(
                    LiteRtLmInsightsRepository.LOG_TAG,
                    "${transportRequest.requestLogLabel}_tool_round_${round + 1}_${functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") }}_result",
                    result,
                    transportRequest.debugRecorder,
                )
                messages.add(
                    ChatCompletionMessageParam.ofTool(
                        ChatCompletionToolMessageParam.builder()
                            .toolCallId(functionCall.id().orElseThrow { IllegalStateException("Tool call is missing an id") })
                            .content(result)
                            .build()
                    )
                )
            }
        }

        Log.d(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${transportRequest.requestLogLabel}_tool_loop_exit reason=tool_budget_exhausted rounds=$MAX_INSIGHTS_TOOL_ROUNDS"
        )
        return context.getString(R.string.loc_tool_budget_exhausted)
    }

    private fun buildChatCompletionParams(
        config: RemoteOpenAiConfig,
        transportRequest: WorkoutInsightsTransportRequest,
    ): ChatCompletionCreateParams {
        val builder = applyMaxOutputTokensIfSet(
            ChatCompletionCreateParams.builder()
                .model(config.model.trim()),
            transportRequest,
        )

        if (transportRequest.conversationMessages.isNotEmpty()) {
            val messages = mutableListOf<ChatCompletionMessageParam>()
            messages.add(systemMessage(transportRequest.systemPrompt))
            messages.addAll(
                transportRequest.conversationMessages.map { message ->
                    when (message.role) {
                        HistoryChatMessageRole.User -> userMessage(message.content)
                        HistoryChatMessageRole.Assistant -> assistantMessage(message.content)
                    }
                }
            )
            builder.messages(messages)
            return builder.build()
        }

        builder.addSystemMessage(transportRequest.systemPrompt)

        if (transportRequest.imagePngBytes != null) {
            val imageDataUrl = "data:image/png;base64," + Base64.encodeToString(transportRequest.imagePngBytes, Base64.NO_WRAP)
            builder.addUserMessageOfArrayOfContentParts(
                listOf(
                    ChatCompletionContentPart.ofText(
                        ChatCompletionContentPartText.builder()
                            .text(transportRequest.prompt)
                            .build()
                    ),
                    ChatCompletionContentPart.ofImageUrl(
                        ChatCompletionContentPartImage.builder()
                            .imageUrl(
                                ChatCompletionContentPartImage.ImageUrl.builder()
                                    .url(imageDataUrl)
                                    .build()
                            )
                            .build()
                    ),
                )
            )
        } else {
            builder.addUserMessage(transportRequest.prompt)
        }

        return builder.build()
    }

    private suspend fun consumeChatCompletionStream(
        streamResponse: StreamResponse<ChatCompletionChunk>,
        onChunk: suspend (String) -> Unit,
    ) {
        collectChatCompletionContent(streamResponse.stream().iterator(), onChunk)
    }

    private fun applyMaxOutputTokensIfSet(
        builder: ChatCompletionCreateParams.Builder,
        transportRequest: WorkoutInsightsTransportRequest,
    ): ChatCompletionCreateParams.Builder {
        transportRequest.maxOutputTokens?.let { cap ->
            builder.maxCompletionTokens(cap.toLong())
        }
        return builder
    }

    private fun ChatCompletionMessageFunctionToolCall.requiredFunction() =
        function().orElseThrow { IllegalStateException("Tool call is missing a function") }

    private fun ChatCompletionMessageToolCall.toolName(): String {
        return if (isFunction()) {
            asFunction().requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") }
        } else {
            "custom"
        }
    }

    private fun parseToolArguments(
        toolCall: ChatCompletionMessageFunctionToolCall,
    ): Map<String, Any?> {
        val rawArguments = toolCall.requiredFunction().arguments().orElseThrow { IllegalStateException("Tool call is missing arguments") }
        return if (rawArguments.isBlank()) {
            emptyMap()
        } else {
            jsonObjectToMap(JSONObject(rawArguments))
        }
    }

    private fun logOpenAiAssistantMessage(
        requestLogLabel: String,
        turnNumber: Int,
        assistantContent: String,
        toolCalls: List<ChatCompletionMessageToolCall>,
        debugRecorder: WorkoutInsightsDebugDumpRecorder? = null,
    ) {
        val rendered = buildString {
            append("Text:\n")
            append(assistantContent)
            if (toolCalls.isNotEmpty()) {
                append("\n\nTool calls:\n")
                append(
                    toolCalls.joinToString("\n\n") { toolCall ->
                        val functionCall = toolCall.asFunction()
                        buildString {
                            append("Tool: ")
                            append(functionCall.requiredFunction().name().orElseThrow { IllegalStateException("Tool call is missing a function name") })
                            append("\nArguments:\n")
                            append(functionCall.requiredFunction().arguments().orElseThrow { IllegalStateException("Tool call is missing arguments") }.ifBlank { "{}" })
                        }
                    }
                )
            }
        }
        logWorkoutInsightsBlock(
            LiteRtLmInsightsRepository.LOG_TAG,
            "${requestLogLabel}_turn_${turnNumber}_assistant_message",
            rendered,
            debugRecorder,
        )
    }
}

/** Sent when the user leaves the API key empty; unauthenticated servers ignore it, hosted ones reject it with a clear 401. */
private const val REMOTE_OPENAI_KEY_PLACEHOLDER = "none"

/** Accepts base URLs with or without the `/v1` suffix (and a trailing slash) and returns the SDK's expected form. */
internal fun normalizeOpenAiBaseUrl(baseUrl: String): String {
    val trimmed = baseUrl.trim().trimEnd('/')
    return if (trimmed.endsWith("/v1", ignoreCase = true)) trimmed else "$trimmed/v1"
}

/**
 * Message-param factories for assembling tool-loop conversation turns directly. Building a
 * full [ChatCompletionCreateParams] just to read its `.messages()` is not possible: the SDK
 * validates required fields when the params are used, and these intermediate builders carry
 * no `model` (only the request that is actually sent does).
 */
private fun systemMessage(content: String): ChatCompletionMessageParam =
    ChatCompletionMessageParam.ofSystem(
        ChatCompletionSystemMessageParam.builder().content(content.trim()).build()
    )

private fun userMessage(content: String): ChatCompletionMessageParam =
    ChatCompletionMessageParam.ofUser(
        ChatCompletionUserMessageParam.builder().content(content.trim()).build()
    )

private fun assistantMessage(content: String): ChatCompletionMessageParam =
    ChatCompletionMessageParam.ofAssistant(
        ChatCompletionAssistantMessageParam.builder().content(content.trim()).build()
    )

private fun userMessageOfTextAndImageParts(
    text: String,
    imageDataUrl: String,
): ChatCompletionMessageParam = ChatCompletionMessageParam.ofUser(
    ChatCompletionUserMessageParam.builder()
        .contentOfArrayOfContentParts(
            listOf(
                ChatCompletionContentPart.ofText(
                    ChatCompletionContentPartText.builder().text(text).build()
                ),
                ChatCompletionContentPart.ofImageUrl(
                    ChatCompletionContentPartImage.builder()
                        .imageUrl(
                            ChatCompletionContentPartImage.ImageUrl.builder()
                                .url(imageDataUrl)
                                .build()
                        )
                        .build()
                ),
            )
        )
        .build()
)

/**
 * Streams content deltas to [onChunk]. Some OpenAI-compatible servers emit one
 * token per chunk, so whitespace-only deltas (newlines, spaces) are significant
 * markdown content and must be kept; only null or empty content is skipped.
 */
internal suspend fun collectChatCompletionContent(
    chunks: Iterator<ChatCompletionChunk>,
    onChunk: suspend (String) -> Unit,
) {
    while (chunks.hasNext()) {
        val chunk = chunks.next()
        for (choice in chunk.choices().orElse(emptyList())) {
            val contentDelta = choice.delta().orElse(null)?.content()?.orElse(null)
            if (!contentDelta.isNullOrEmpty()) {
                onChunk(contentDelta)
            }
        }
    }
}
