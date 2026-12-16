package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.ui.theme.errorContent
import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold

import android.content.Context
import android.content.pm.ApplicationInfo
import android.util.Log
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.insights.ConfigurableWorkoutInsightsEngine
import com.gabstra.myworkoutassistant.insights.InsightTokenCounter
import com.gabstra.myworkoutassistant.insights.HistoryChatLimits
import com.gabstra.myworkoutassistant.insights.HistoryChatMessage
import com.gabstra.myworkoutassistant.insights.HistoryChatMessageRole
import com.gabstra.myworkoutassistant.insights.WorkoutHistoryChatFailureReason
import com.gabstra.myworkoutassistant.insights.WorkoutHistoryChatPrepareResult
import com.gabstra.myworkoutassistant.insights.WorkoutHistoryChatTitle
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsRequest
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsToolContext
import com.gabstra.myworkoutassistant.insights.prepareExerciseHistoryChatContext
import com.gabstra.myworkoutassistant.insights.prepareWorkoutSessionHistoryChatContext
import com.gabstra.myworkoutassistant.insights.WorkoutInsightMarkdown
import com.gabstra.myworkoutassistant.insights.selectConversationWindowMessages
import com.gabstra.myworkoutassistant.insights.settledMarkdownPrefix
import com.gabstra.myworkoutassistant.insights.stripAppGeneratedInsightMarkup
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

/**
 * Debug logs for history chat LLM I/O. Filter: `adb logcat -s HistoryChatScreen`.
 * Only runs when the app is debuggable (typical `debug` install; not Play release).
 * Prepare failures are diagnostics-only and are also logged in release builds.
 *
 * Each send uses an `id=` short UUID so request chunks and assistant output lines match in logcat.
 */
private object HistoryChatScreenLog {
    private const val TAG = "HistoryChatScreen"
    private const val CHUNK_SIZE = 3500

    private fun isDebuggable(appContext: Context): Boolean =
        (appContext.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0

    fun llmInteractionRequest(
        appContext: Context,
        interactionId: String,
        mode: HistoryChatScreenMode,
        request: WorkoutInsightsRequest,
    ) {
        if (!isDebuggable(appContext)) return
        val toolSummary = when (val tc = request.toolContext) {
            null -> "toolContext=null"
            is WorkoutInsightsToolContext.Exercise ->
                "tool=Exercise exerciseName=${tc.exerciseName} exportChars=${tc.markdown.length}"
            is WorkoutInsightsToolContext.WorkoutSession ->
                "tool=WorkoutSession workoutLabel=${tc.workoutLabel} exportChars=${tc.markdown.length}"
        }
        Log.d(
            TAG,
            "llm_request id=$interactionId mode=$mode requestTitle=${request.title} " +
                "systemChars=${request.systemPrompt.length} userChars=${request.prompt.length} " +
                "conversationMessages=${request.conversationMessages.size} " +
                "historyChatSystemIncludesData=${request.historyChatSystemIncludesData} " +
                "useTransportToolCalling=${request.useTransportToolCalling} $toolSummary",
        )
        if (request.customInstructions.isNotBlank()) {
            logChunked("llm_request_custom_instructions", interactionId, request.customInstructions)
        }
        logChunked("llm_request_system", interactionId, request.systemPrompt)
        logChunked("llm_request_user", interactionId, request.prompt)
    }

    fun llmInteractionFailure(appContext: Context, interactionId: String, e: Exception) {
        if (!isDebuggable(appContext)) return
        Log.e(TAG, "llm_failure id=$interactionId ${e.javaClass.simpleName}: ${e.message}", e)
    }

    fun prepareFailure(
        mode: HistoryChatScreenMode,
        reason: WorkoutHistoryChatFailureReason,
        diagnostic: String,
    ) {
        // Diagnostics-only content (reason plus app-generated detail), safe to keep in
        // release logs while the user-facing text stays localized.
        Log.e(TAG, "prepare_failure mode=$mode reason=$reason diagnostic=$diagnostic")
    }

    fun assistantMarkdown(
        appContext: Context,
        interactionId: String,
        turn: String,
        mode: HistoryChatScreenMode,
        rawMarkdown: String,
    ) {
        if (!isDebuggable(appContext)) return
        // Logs must stay marker-free even if a display variant ever reaches this boundary.
        val markdown = rawMarkdown.stripAppGeneratedInsightMarkup()
        Log.d(
            TAG,
            "assistant_markdown id=$interactionId turn=$turn mode=$mode length=${markdown.length}",
        )
        logChunked("assistant_markdown_raw", interactionId, markdown)
    }

    private fun logChunked(label: String, interactionId: String, text: String) {
        if (text.isEmpty()) {
            Log.d(TAG, "$label id=$interactionId <empty>")
            return
        }
        val totalParts = (text.length + CHUNK_SIZE - 1) / CHUNK_SIZE
        var start = 0
        var partIndex = 1
        while (start < text.length) {
            val end = (start + CHUNK_SIZE).coerceAtMost(text.length)
            Log.d(TAG, "$label id=$interactionId part $partIndex/$totalParts: ${text.substring(start, end)}")
            start = end
            partIndex++
        }
    }
}

sealed class HistoryChatScreenMode {
    data class Exercise(
        val workoutId: UUID,
        val exerciseId: UUID,
    ) : HistoryChatScreenMode()

    data class WorkoutSession(
        val workoutId: UUID,
        val workoutHistoryId: UUID,
    ) : HistoryChatScreenMode()
}

private sealed class HistoryChatPrepareUi {
    data object Loading : HistoryChatPrepareUi()
    data class Ready(
        val title: String,
        val requestBase: WorkoutInsightsRequest,
    ) : HistoryChatPrepareUi()

    data class Error(val message: String) : HistoryChatPrepareUi()
}

private fun WorkoutHistoryChatTitle.localized(context: Context): String = when (this) {
    is WorkoutHistoryChatTitle.Exercise ->
        context.getString(R.string.loc_chat_title_exercise, exerciseName)
    WorkoutHistoryChatTitle.WorkoutSession ->
        context.getString(R.string.loc_chat_title_workout_session)
}

private fun WorkoutHistoryChatFailureReason.localized(context: Context): String = when (this) {
    WorkoutHistoryChatFailureReason.WORKOUT_NOT_FOUND ->
        context.getString(R.string.history_workout_not_found)
    WorkoutHistoryChatFailureReason.EXERCISE_NOT_FOUND ->
        context.getString(R.string.history_exercise_not_found)
    WorkoutHistoryChatFailureReason.EXERCISE_HISTORY_UNAVAILABLE ->
        context.getString(R.string.loc_chat_error_exercise_history_unavailable)
    WorkoutHistoryChatFailureReason.WORKOUT_SESSION_UNAVAILABLE ->
        context.getString(R.string.loc_chat_error_workout_session_unavailable)
    WorkoutHistoryChatFailureReason.CHAT_PREPARATION_FAILED ->
        context.getString(R.string.loc_chat_error_preparation_failed)
}

private fun buildHistoryChatIntroMessage(context: Context): HistoryChatMessage =
    HistoryChatMessage(
        role = HistoryChatMessageRole.Assistant,
        content = context.getString(R.string.history_intro_message),
        isUiOnly = true,
    )

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HistoryChatScreen(
    mode: HistoryChatScreenMode,
    appViewModel: AppViewModel,
    workoutHistoryDao: WorkoutHistoryDao,
    workoutRecordDao: WorkoutRecordDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    onGoBack: () -> Unit,
) {
    val workouts by appViewModel.workoutsFlow.collectAsState()
    val workoutStore = appViewModel.workoutStore
    val context = LocalContext.current
    val resources = LocalResources.current
    val scope = rememberCoroutineScope()
    val insightsEngine = remember(context) {
        ConfigurableWorkoutInsightsEngine(context.applicationContext)
    }

    var prepareUi by remember(mode) { mutableStateOf<HistoryChatPrepareUi>(HistoryChatPrepareUi.Loading) }
    var messages by remember(mode) { mutableStateOf(listOf(buildHistoryChatIntroMessage(context))) }
    var composerText by remember(mode) { mutableStateOf("") }
    var sendError by remember(mode) { mutableStateOf<String?>(null) }
    var isSending by remember(mode) { mutableStateOf(false) }
    var generationJob by remember { mutableStateOf<Job?>(null) }
    // Settled markdown blocks of the in-flight assistant reply (see settledMarkdownPrefix);
    // null when no reply is streaming.
    var streamedReply by remember(mode) { mutableStateOf<String?>(null) }
    val listState = rememberLazyListState()
    // Keeps the viewport on the newest content while the user is already at the bottom so the
    // streaming reply stays visible; scrolling up releases the pin until they return to it.
    val pinnedToBottom = remember { mutableStateOf(true) }

    LaunchedEffect(listState) {
        snapshotFlow { listState.canScrollForward to listState.isScrollInProgress }
            .collect { (canScrollForward, isScrolling) ->
                when {
                    isScrolling && canScrollForward -> pinnedToBottom.value = false
                    !canScrollForward -> pinnedToBottom.value = true
                }
            }
    }

    LaunchedEffect(streamedReply, messages.size) {
        if (pinnedToBottom.value) {
            val lastIndex = listState.layoutInfo.totalItemsCount - 1
            if (lastIndex >= 0) {
                // Anchor the last item, then jump to the true end so a reply taller than the
                // viewport shows its newest lines instead of its first ones.
                listState.scrollToItem(lastIndex)
                listState.scrollBy(listState.layoutInfo.viewportEndOffset.toFloat())
            }
        }
    }

    LaunchedEffect(mode) {
        generationJob?.cancel()
        generationJob = null
        messages = listOf(buildHistoryChatIntroMessage(context))
    }

    DisposableEffect(Unit) {
        onDispose {
            generationJob?.cancel()
        }
    }

    LaunchedEffect(mode, workouts, workoutStore) {
        prepareUi = HistoryChatPrepareUi.Loading
        val result = withContext(Dispatchers.IO) {
            InsightTokenCounter.loadNow(context)
            when (mode) {
                is HistoryChatScreenMode.Exercise -> {
                    val workout = workouts.find { it.id == mode.workoutId }
                        ?: return@withContext WorkoutHistoryChatPrepareResult.Failure(
                            reason = WorkoutHistoryChatFailureReason.WORKOUT_NOT_FOUND,
                            diagnostic = "Workout ${mode.workoutId} not found",
                        )
                    val exercise = appViewModel.getExerciseById(workout, mode.exerciseId)
                        ?: return@withContext WorkoutHistoryChatPrepareResult.Failure(
                            reason = WorkoutHistoryChatFailureReason.EXERCISE_NOT_FOUND,
                            diagnostic = "Exercise ${mode.exerciseId} not found in workout ${mode.workoutId}",
                        )
                    prepareExerciseHistoryChatContext(
                        exercise = exercise,
                        workoutHistoryDao = workoutHistoryDao,
                        setHistoryDao = setHistoryDao,
                        restHistoryDao = restHistoryDao,
                        exerciseSessionProgressionDao = exerciseSessionProgressionDao,
                        workouts = workouts,
                        workoutStore = workoutStore,
                    )
                }
                is HistoryChatScreenMode.WorkoutSession -> {
                    prepareWorkoutSessionHistoryChatContext(
                        workoutHistoryId = mode.workoutHistoryId,
                        workoutHistoryDao = workoutHistoryDao,
                        workoutRecordDao = workoutRecordDao,
                        setHistoryDao = setHistoryDao,
                        restHistoryDao = restHistoryDao,
                        exerciseSessionProgressionDao = exerciseSessionProgressionDao,
                        workoutStore = workoutStore,
                    )
                }
            }
        }
        prepareUi = when (result) {
            is WorkoutHistoryChatPrepareResult.Failure -> {
                HistoryChatScreenLog.prepareFailure(
                    mode = mode,
                    reason = result.reason,
                    diagnostic = result.diagnostic,
                )
                HistoryChatPrepareUi.Error(result.reason.localized(context))
            }
            is WorkoutHistoryChatPrepareResult.Ready -> {
                val localizedTitle = result.title.localized(context)
                HistoryChatPrepareUi.Ready(
                    title = localizedTitle,
                    requestBase = WorkoutInsightsRequest(
                        title = localizedTitle,
                        prompt = "",
                        systemPrompt = result.systemPrompt,
                        toolContext = result.toolContext,
                        useTransportToolCalling = true,
                    ),
                )
            }
        }
    }

    fun stopGeneration() {
        generationJob?.cancel()
        generationJob = null
    }

    fun submitCurrentUserTurn(ready: HistoryChatPrepareUi.Ready) {
        val trimmed = composerText.trim()
        if (trimmed.isBlank() || isSending) return
        sendError = null
        composerText = ""
        val userMessage = HistoryChatMessage(role = HistoryChatMessageRole.User, content = trimmed)
        val updatedThread = messages + userMessage
        messages = updatedThread
        isSending = true
        generationJob?.cancel()
        generationJob = scope.launch {
            val conversationWindow = selectConversationWindowMessages(
                messages = updatedThread,
                maxTurns = HistoryChatLimits.MAX_PRIOR_TURNS + 1,
                maxChars = HistoryChatLimits.MAX_CONVERSATION_HISTORY_CHARS,
                includeAssistantMessages = true,
                tokenCounter = { text -> InsightTokenCounter.countTokens(text) },
                maxTokens = HistoryChatLimits.MAX_CONVERSATION_HISTORY_TOKENS,
            )
            val request = ready.requestBase.copy(
                prompt = userMessage.content,
                conversationMessages = conversationWindow,
            )
            val interactionId = UUID.randomUUID().toString().take(8)
            HistoryChatScreenLog.llmInteractionRequest(
                appContext = context.applicationContext,
                interactionId = interactionId,
                mode = mode,
                request = request,
            )
            var lastText = ""
            var lastDisplayText = ""
            try {
                insightsEngine.generateInsights(request).collect { chunk ->
                    lastText = chunk.text
                    lastDisplayText = chunk.displayText ?: chunk.text
                    // Reveal only complete markdown lines while streaming; the finished
                    // reply below replaces this with the full post-processed text.
                    streamedReply = settledMarkdownPrefix(lastDisplayText)
                }
                val reply = lastText.ifBlank { resources.getString(R.string.history_no_reply) }
                HistoryChatScreenLog.assistantMarkdown(
                    appContext = context.applicationContext,
                    interactionId = interactionId,
                    turn = "complete",
                    mode = mode,
                    rawMarkdown = reply,
                )
                // Store the marker-free canonical text for the model boundary; keep the tagged
                // variant only as an in-memory display hint for this bubble.
                messages = messages + HistoryChatMessage(
                    role = HistoryChatMessageRole.Assistant,
                    content = reply,
                    displayContent = lastDisplayText.takeIf {
                        it.isNotBlank() && it != reply
                    },
                )
            } catch (e: CancellationException) {
                val partial = lastText.trim()
                val stoppedContent = if (partial.isNotBlank()) {
                    partial + "\n\n" + resources.getString(R.string.history_stopped)
                } else {
                    resources.getString(R.string.history_stopped)
                }
                HistoryChatScreenLog.assistantMarkdown(
                    appContext = context.applicationContext,
                    interactionId = interactionId,
                    turn = "stopped",
                    mode = mode,
                    rawMarkdown = stoppedContent,
                )
                messages = messages + HistoryChatMessage(
                    role = HistoryChatMessageRole.Assistant,
                    content = stoppedContent,
                )
                throw e
            } catch (e: Exception) {
                HistoryChatScreenLog.llmInteractionFailure(
                    appContext = context.applicationContext,
                    interactionId = interactionId,
                    e = e,
                )
                sendError = resources.getString(R.string.history_unable_to_reply)
            } finally {
                isSending = false
                generationJob = null
                streamedReply = null
            }
        }
    }

    BreadcrumbScaffold(
        modifier = Modifier.imePadding(),
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                    titleContentColor = MaterialTheme.colorScheme.onBackground,
                    navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                ),
                title = {
                    Text(
                        text = stringResource(R.string.history_title),
                        style = MaterialTheme.typography.titleLarge,
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onGoBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(R.string.common_back))
                    }
                },
            )
        },
    ) { padding ->
        when (val p = prepareUi) {
            HistoryChatPrepareUi.Loading -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator()
                }
            }
            is HistoryChatPrepareUi.Error -> {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding)
                        .padding(24.dp),
                    verticalArrangement = Arrangement.Center,
                ) {
                    Text(text = p.message, style = MaterialTheme.typography.bodyLarge)
                    TextButton(onClick = onGoBack, modifier = Modifier.padding(top = 16.dp)) {
                        Text(stringResource(R.string.history_go_back))
                    }
                }
            }
            is HistoryChatPrepareUi.Ready -> {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding),
                ) {
                    Text(
                        text = p.title,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
                        style = MaterialTheme.typography.titleMedium,
                        textAlign = TextAlign.Center,
                    )
                    LazyColumn(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        state = listState,
                        contentPadding = PaddingValues(Spacing.md),
                        verticalArrangement = Arrangement.spacedBy(Spacing.md),
                    ) {
                        items(messages, key = { it.id }) { message ->
                            HistoryChatBubble(message = message)
                        }
                        val streaming = streamedReply
                        if (!streaming.isNullOrBlank()) {
                            item(key = "streaming-reply") {
                                HistoryChatBubble(
                                    message = HistoryChatMessage(
                                        role = HistoryChatMessageRole.Assistant,
                                        content = streaming,
                                    )
                                )
                            }
                        }
                    }
                    if (isSending) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = Spacing.md),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            LinearProgressIndicator(modifier = Modifier.weight(1f))
                            TextButton(onClick = { stopGeneration() }) {
                            Icon(
                                Icons.Default.Stop,
                                contentDescription = stringResource(R.string.history_stop_generating),
                                modifier = Modifier.padding(end = 4.dp),
                            )
                            Text(stringResource(R.string.history_stop))
                            }
                        }
                    }
                    sendError?.let { err ->
                        Text(
                            text = err,
                            color = MaterialTheme.colorScheme.errorContent,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.padding(horizontal = Spacing.md, vertical = 4.dp),
                        )
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = Spacing.md),
                            horizontalArrangement = Arrangement.End,
                        ) {
                            TextButton(
                                onClick = {
                                    sendError = null
                                    if (messages.lastOrNull()?.role == HistoryChatMessageRole.User) {
                                        submitCurrentUserTurn(p)
                                    }
                                },
                                enabled = !isSending && messages.lastOrNull()?.role == HistoryChatMessageRole.User,
                            ) {
                                Text(stringResource(R.string.history_retry))
                            }
                        }
                    }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = Spacing.md, vertical = Spacing.sm),
                        verticalAlignment = Alignment.Bottom,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        OutlinedTextField(
                            value = composerText,
                            onValueChange = { composerText = it },
                            modifier = Modifier.weight(1f),
                            enabled = !isSending,
                            placeholder = { Text(stringResource(R.string.history_composer_placeholder)) },
                            minLines = 1,
                            maxLines = 5,
                        )
                        IconButton(
                            onClick = { submitCurrentUserTurn(p) },
                            enabled = !isSending && composerText.isNotBlank(),
                        ) {
                            Icon(Icons.AutoMirrored.Filled.Send, contentDescription = stringResource(R.string.history_send))
                        }
                    }
                }
            }
        }
    }
}

private val HistoryChatTurnShape = RoundedCornerShape(12.dp)

@Composable
private fun HistoryChatBubble(
    message: HistoryChatMessage,
) {
    val isUser = message.role == HistoryChatMessageRole.User
    val scheme = MaterialTheme.colorScheme
    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = if (isUser) Alignment.End else Alignment.Start,
    ) {
        Text(
            text = if (isUser) stringResource(R.string.history_role_user) else stringResource(R.string.history_role_assistant),
            style = MaterialTheme.typography.labelSmall,
            fontWeight = FontWeight.Medium,
            color = scheme.primary,
            modifier = Modifier.padding(bottom = 6.dp, start = 2.dp, end = 2.dp),
        )
        val bubbleColor = scheme.surfaceContainerHighest.copy(alpha = 0.55f)
        Surface(
            modifier = Modifier.fillMaxWidth(0.92f),
            shape = HistoryChatTurnShape,
            color = bubbleColor,
            border = BorderStroke(
                width = 1.dp,
                color = scheme.outline.copy(alpha = 0.55f),
            ),
        ) {
            Column(Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
                if (isUser) {
                    Text(
                        text = message.content,
                        style = MaterialTheme.typography.bodyLarge,
                        color = scheme.onSurface,
                    )
                } else {
                    WorkoutInsightMarkdown(
                        markdown = message.displayContent ?: message.content,
                        modifier = Modifier.fillMaxWidth(),
                        baseTypographyStyle = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        }
    }
}
