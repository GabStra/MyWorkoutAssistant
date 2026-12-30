package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.insights.loadRepTimings
import com.gabstra.myworkoutassistant.composables.SeparatedText
import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import android.util.Log
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentSize
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ArrowDownward
import androidx.compose.material.icons.filled.ArrowUpward
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.CheckBox
import androidx.compose.material.icons.filled.CheckBoxOutlineBlank
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ChevronLeft
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.MoveDown
import androidx.compose.material.icons.filled.QuestionAnswer
import androidx.compose.material3.BottomAppBar
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.VerticalDivider
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.lifecycle.viewModelScope
import androidx.health.connect.client.HealthConnectClient
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.MobileLlmFeatureFlags
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.composables.AppDropdownMenu
import com.gabstra.myworkoutassistant.composables.AppDropdownMenuItem
import com.gabstra.myworkoutassistant.composables.ConfirmationDialog
import com.gabstra.myworkoutassistant.composables.ExerciseTemplateRenderer
import com.gabstra.myworkoutassistant.composables.LoadingOverlay
import com.gabstra.myworkoutassistant.composables.MoveExercisesToWorkoutDialog
import com.gabstra.myworkoutassistant.composables.SetRestRowCard
import com.gabstra.myworkoutassistant.composables.StableHeaderIconButton
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.SupersetRenderer
import com.gabstra.myworkoutassistant.composables.SwipeableTabs
import com.gabstra.myworkoutassistant.composables.rememberDebouncedSavingVisible
import com.gabstra.myworkoutassistant.deleteWorkoutHistoriesFromHealthConnect
import com.gabstra.myworkoutassistant.ensureRestSeparatedByExercises
import com.gabstra.myworkoutassistant.exportWorkoutSessionToMarkdown
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.getEnabledStatusOfWorkoutComponent
import com.gabstra.myworkoutassistant.insights.ConfigurableWorkoutInsightsEngine
import com.gabstra.myworkoutassistant.insights.InsightTokenCounter
import com.gabstra.myworkoutassistant.insights.LiteRtLmModelHealth
import com.gabstra.myworkoutassistant.insights.LiteRtLmModelStore
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsDialog
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsPromptResult
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsRequest
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsSettingsStore
import com.gabstra.myworkoutassistant.insights.WorkoutInsightsUiState
import com.gabstra.myworkoutassistant.insights.buildWorkoutSessionInsightsPrompt
import com.gabstra.myworkoutassistant.insights.settledMarkdownPrefix
import com.gabstra.myworkoutassistant.shared.DisabledContentGray
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.FilterRange
import com.gabstra.myworkoutassistant.shared.R as SharedR
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.historiesForSession
import com.gabstra.myworkoutassistant.shared.WorkoutSchedule
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutManager.Companion.cloneWorkoutComponent
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.viewmodels.WorkoutViewModel
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartBlocker
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartReadiness
import com.gabstra.myworkoutassistant.shared.workout.session.WorkoutStartReadinessEvaluator
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

@Composable
private fun FilterRange.displayLabel(): String = when (this) {
    FilterRange.LAST_WEEK -> stringResource(R.string.loc_scr_filter_last_week)
    FilterRange.LAST_7_DAYS -> stringResource(R.string.loc_scr_filter_last_7_days)
    FilterRange.LAST_30_DAYS -> stringResource(R.string.loc_scr_filter_last_30_days)
    FilterRange.THIS_MONTH -> stringResource(R.string.loc_scr_filter_this_month)
    FilterRange.LAST_3_MONTHS -> stringResource(R.string.loc_scr_filter_last_3_months)
    FilterRange.ALL -> stringResource(R.string.loc_scr_filter_full_history)
}

@Composable
fun Menu(
    onEditWorkout: (() -> Unit)?,
    onStartRecurring: (() -> Unit)?,
    onDeleteSelectedSession: () -> Unit,
    deleteSelectedSessionEnabled: Boolean,
    onExportSessionAsMarkdown: () -> Unit,
    exportSessionAsMarkdownEnabled: Boolean,
    onDeleteSelectedInterval: () -> Unit,
    deleteSelectedIntervalEnabled: Boolean,
    onClearAllHistories: () -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }

    Box(
        modifier = Modifier.wrapContentSize(Alignment.TopEnd)
    ) {
        IconButton(onClick = { expanded = !expanded }) {
            Icon(
                imageVector = Icons.Default.MoreVert,
                contentDescription = stringResource(R.string.loc_scr_more_cd)
            )
        }

        AppDropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false }
        ) {
            onStartRecurring?.let { startRecurring ->
                AppDropdownMenuItem(
                    modifier = Modifier.testTag("start_recurring_session"),
                    text = { Text(text = stringResource(R.string.loc_scr_start_recurring_session), fontWeight = FontWeight.Normal) },
                    onClick = {
                        startRecurring()
                        expanded = false
                    },
                )
                HorizontalDivider(
                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)
                )
            }
            if (onEditWorkout != null) {
                AppDropdownMenuItem(
                    text = { Text(text = stringResource(R.string.workout_form_edit_title), fontWeight = FontWeight.Normal) },
                    onClick = {
                        onEditWorkout()
                        expanded = false
                    }
                )
                HorizontalDivider(
                    color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)
                )
            }
            AppDropdownMenuItem(
                text = { Text(text = stringResource(R.string.loc_scr_delete_selected_session), fontWeight = FontWeight.Normal) },
                onClick = {
                    onDeleteSelectedSession()
                    expanded = false
                },
                enabled = deleteSelectedSessionEnabled
            )
            AppDropdownMenuItem(
                text = { Text(text = stringResource(R.string.loc_scr_export_session_md), fontWeight = FontWeight.Normal) },
                onClick = {
                    onExportSessionAsMarkdown()
                    expanded = false
                },
                enabled = exportSessionAsMarkdownEnabled
            )
            AppDropdownMenuItem(
                text = { Text(text = stringResource(R.string.loc_scr_delete_histories_interval), fontWeight = FontWeight.Normal) },
                onClick = {
                    onDeleteSelectedInterval()
                    expanded = false
                },
                enabled = deleteSelectedIntervalEnabled,
            )
            AppDropdownMenuItem(
                text = { Text(text = stringResource(R.string.loc_scr_clear_all_histories), fontWeight = FontWeight.Normal) },
                onClick = {
                    onClearAllHistories()
                    expanded = false
                }
            )
        }
    }
}

@Composable
private fun workoutStartBlockedMessage(readiness: WorkoutStartReadiness): String {
    return when (readiness.blocker) {
        is WorkoutStartBlocker.ExercisesWithoutSets -> {
            val names = readiness.blockedExercises
                .map { it.exerciseName }
                .distinct()
                .joinToString(", ")
            stringResource(SharedR.string.workout_start_blocked_empty_sets, names)
        }
        WorkoutStartBlocker.NoExecutableExercises ->
            stringResource(SharedR.string.workout_start_blocked_no_exercises)
        WorkoutStartBlocker.WorkoutUnavailable ->
            stringResource(SharedR.string.workout_start_blocked_unavailable)
        null -> stringResource(SharedR.string.workout_start_blocked_no_exercises)
    }
}


@Composable
fun WorkoutComponentRenderer(
    workout: Workout,
    workoutComponent: WorkoutComponent,
    showRest: Boolean,
    appViewModel: AppViewModel,
    modifier: Modifier = Modifier,
    titleModifier: Modifier = Modifier,
    workoutHistoryIdForExerciseNavigation: UUID? = null,
) {
    when (workoutComponent) {
        is Exercise -> {
            StyledCard(enabled = workoutComponent.enabled) {
                ExerciseTemplateRenderer(
                    modifier = modifier,
                    exercise = workoutComponent,
                    showRest = showRest,
                    appViewModel = appViewModel,
                    titleModifier = titleModifier
                )
            }
        }

        is Rest -> {
            SetRestRowCard(
                modifier = modifier.fillMaxWidth().then(titleModifier),
                enabled = workoutComponent.enabled,
                restText = stringResource(R.string.loc_scr_rest_row, formatTime(workoutComponent.timeInSeconds))
            )
        }

        is Superset -> {
            val superSet = workoutComponent

            SupersetRenderer(
                superset = superSet,
                modifier = modifier,
                showRest = showRest,
                appViewModel = appViewModel,
                titleModifier = titleModifier,
                onExerciseClick = { exerciseId ->
                    appViewModel.setScreenData(
                        ScreenData.ExerciseDetail(
                            workout.id,
                            exerciseId,
                            workoutHistoryId = workoutHistoryIdForExerciseNavigation,
                        )
                    )
                }
            )
        }
    }
}

private const val TAG = "WorkoutDetailScreen"
/** Returns whether this workout has any stored session across all of its versions. */
private suspend fun hasSelectableWorkoutHistoriesRemaining(
    workout: Workout,
    allWorkouts: List<Workout>,
    workoutHistoryDao: WorkoutHistoryDao,
): Boolean {
    val workoutHistories = workoutHistoryDao.historiesForSession(workout, allWorkouts)
    return workoutHistories.isNotEmpty()
}

@SuppressLint("UnusedMaterial3ScaffoldPaddingParameter")
@OptIn(ExperimentalMaterial3Api::class, ExperimentalFoundationApi::class)
@Composable
fun WorkoutDetailScreen(
    appViewModel: AppViewModel,
    healthConnectClient: HealthConnectClient,
    workoutViewModel: WorkoutViewModel,
    workoutHistoryDao: WorkoutHistoryDao,
    workoutRecordDao: WorkoutRecordDao,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    exerciseSessionProgressionDao: ExerciseSessionProgressionDao,
    exerciseInfoDao: ExerciseInfoDao,
    workoutScheduleDao: com.gabstra.myworkoutassistant.shared.WorkoutScheduleDao,
    workout: Workout,
    initialSelectedTabIndex: Int = 0,
    initialWorkoutHistoryId: UUID? = null,
    sessionHistoryOnly: Boolean = false,
    onClearAllIncompleteSessions: () -> Unit,
    onGoBack: () -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val userAge by appViewModel.userAge
    val measuredMaxHeartRate = appViewModel.workoutStore.measuredMaxHeartRate
    val restingHeartRate = appViewModel.workoutStore.restingHeartRate

    val isCheckingWorkoutRecord by workoutViewModel.isCheckingWorkoutRecord.collectAsState()
    val currentSelectedWorkoutId by workoutViewModel.selectedWorkoutId
    val hasWorkoutRecordFlow by workoutViewModel.hasWorkoutRecord.collectAsState()
    val workoutResumeInfoFlow by workoutViewModel.workoutResumeInfo.collectAsState()

    val hasWorkoutRecord = hasWorkoutRecordFlow && currentSelectedWorkoutId == workout.id
    val workoutResumeInfo = workoutResumeInfoFlow.takeIf { hasWorkoutRecord }

    var showDeleteDialog by remember { mutableStateOf(false) }
    var showStartConfirmationDialog by remember { mutableStateOf(false) }
    var showStartBlockedDialog by remember { mutableStateOf(false) }
    var showClearAllIncompleteSessionsDialog by remember { mutableStateOf(false) }
    var showClearAllHistoriesDialog by remember { mutableStateOf(false) }
    var showDeleteSelectedIntervalDialog by remember { mutableStateOf(false) }
    var showDeleteSelectedSessionDialog by remember { mutableStateOf(false) }
    var showInsightsDialog by remember { mutableStateOf(false) }
    val startReadiness = remember(workout) {
        WorkoutStartReadinessEvaluator.evaluate(workout)
    }
    var insightsState by remember { mutableStateOf<WorkoutInsightsUiState>(WorkoutInsightsUiState.Idle) }
    var insightsConfigurationVersion by remember { mutableIntStateOf(0) }
    val insightsConfigurationState = remember(showInsightsDialog, insightsState, insightsConfigurationVersion) {
        WorkoutInsightsSettingsStore.getConfigurationState(context)
    }

    val prescriptionOnly = workout.recurringSessionId != null && !sessionHistoryOnly && initialSelectedTabIndex == 0
    val firstTab = if (sessionHistoryOnly) 1 else 0
    fun detailDestination(workoutId: UUID, selectedTabIndex: Int, workoutHistoryId: UUID?): ScreenData =
        if (sessionHistoryOnly) ScreenData.WorkoutHistory(workoutId, workoutHistoryId, selectedTabIndex)
        else ScreenData.WorkoutDetail(workoutId, selectedTabIndex, workoutHistoryId)

    var selectedTopTab by remember(workout.id, initialSelectedTabIndex) {
        mutableIntStateOf(initialSelectedTabIndex.coerceIn(firstTab, 2))
    }
    var displayedWorkoutHistoryId by remember(workout.id) {
        mutableStateOf(initialWorkoutHistoryId)
    }
    var historyActionsLoading by remember(workout.id, initialSelectedTabIndex) {
        mutableStateOf(initialSelectedTabIndex in 1..2)
    }
    var historyFilterRange by remember(workout.id) { mutableStateOf(FilterRange.ALL) }
    var isHistoryFiltersExpanded by rememberSaveable(workout.id) { mutableStateOf(false) }
    var selectedIntervalWorkoutHistoryIds by remember(workout.id) {
        mutableStateOf<Set<UUID>>(emptySet())
    }

    // Helper function to start workout directly (bypasses permission launcher when permissions disabled)
    val startWorkoutDirectly = {
        if (!startReadiness.isReady) {
            showStartBlockedDialog = true
        } else {
            if (hasWorkoutRecord) workoutViewModel.deleteWorkoutRecord()
            val started = workoutViewModel.startWorkout()
            if (!started) {
                showStartBlockedDialog = true
            } else {
                val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
                prefs.edit { putBoolean("isWorkoutInProgress", true) }
                appViewModel.updateScreenData(ScreenData.Workout(workout.id))
            }
        }
    }

    // Helper function to resume workout directly
    val resumeWorkoutDirectly = {
        if (!startReadiness.isReady) {
            showStartBlockedDialog = true
        } else {
            workoutViewModel.resumeWorkoutFromRecord(
                onRejected = {
                    val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
                    prefs.edit { putBoolean("isWorkoutInProgress", false) }
                    appViewModel.updateScreenData(ScreenData.WorkoutDetail(workout.id))
                }
            )
            val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
            prefs.edit { putBoolean("isWorkoutInProgress", true) }
            appViewModel.updateScreenData(ScreenData.Workout(workout.id))
        }
    }

    LaunchedEffect(workout.id) {
        // Only set if different to avoid unnecessary state updates and recompositions
        if (!sessionHistoryOnly && currentSelectedWorkoutId != workout.id) {
            workoutViewModel.setSelectedWorkoutId(workout.id)
        }
    }

    LaunchedEffect(initialWorkoutHistoryId) {
        if (displayedWorkoutHistoryId != initialWorkoutHistoryId) {
            displayedWorkoutHistoryId = initialWorkoutHistoryId
        }
    }

    LaunchedEffect(selectedTopTab) {
        if (selectedTopTab !in 1..2) {
            historyActionsLoading = false
        }
    }

    LaunchedEffect(hasWorkoutRecord) {
        // Fix: Clear stale isWorkoutInProgress flag if there's no workout record
        // This prevents auto-starting workouts when the flag persisted from a previous session
        if (!sessionHistoryOnly && !hasWorkoutRecord) {
            val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
            val isWorkoutInProgress = prefs.getBoolean("isWorkoutInProgress", false)
            if (isWorkoutInProgress) {
                prefs.edit { putBoolean("isWorkoutInProgress", false) }
            }
        }
    }

    var workoutSchedules by remember(workout.id) { mutableStateOf<List<WorkoutSchedule>?>(null) }

    LaunchedEffect(workout.id, workout.globalId) {
        if (sessionHistoryOnly) return@LaunchedEffect
        workoutSchedules = null
        workoutSchedules = withContext(Dispatchers.IO) {
            runCatching { workoutScheduleDao.getSchedulesByWorkoutId(workout.globalId) }
                .onFailure { error ->
                    Log.e("WorkoutDetailScreen", "Unable to load workout schedules", error)
                }
                .getOrDefault(emptyList())
        }
    }

    val isOverviewReady =
        currentSelectedWorkoutId == workout.id && !isCheckingWorkoutRecord && workoutSchedules != null


    var selectedComponentIds by remember { mutableStateOf(setOf<UUID>()) }
    val selectedWorkoutComponents = remember(workout.workoutComponents, selectedComponentIds) {
        workout.workoutComponents.filter { it.id in selectedComponentIds }
    }
    var isSelectionModeActive by remember { mutableStateOf(false) }
    var pendingComponentBringIntoViewId by remember { mutableStateOf<UUID?>(null) }

    var showRest by remember { mutableStateOf(true) }
    var hideDisabledWorkoutComponents by rememberSaveable(workout.id) { mutableStateOf(true) }

    var showMoveWorkoutDialog by remember { mutableStateOf(false) }
    val allWorkouts by appViewModel.workoutsFlow.collectAsState()
    val allWorkoutPlans by appViewModel.workoutPlansFlow.collectAsState()

    var prescriptionFilter by remember(workout.id) { mutableStateOf<UUID?>(null) }

    val scope = rememberCoroutineScope()
    var isSaving by remember { mutableStateOf(false) }
    val insightsRepository = remember(context) { ConfigurableWorkoutInsightsEngine(context.applicationContext) }
    val modelPickerLauncher =
        rememberLauncherForActivityResult(contract = ActivityResultContracts.OpenDocument()) { uri: Uri? ->
            uri ?: return@rememberLauncherForActivityResult
            scope.launch {
                insightsState = WorkoutInsightsUiState.ImportingModel
                runCatching {
                    withContext(Dispatchers.IO) {
                        LiteRtLmModelStore.importModel(context, uri)
                    }
                }.onSuccess {
                    insightsConfigurationVersion++
                    insightsState = WorkoutInsightsUiState.Idle
                }.onFailure { error ->
                    insightsState = WorkoutInsightsUiState.Error(
                        error.message ?: "Unable to import the selected LiteRT-LM model."
                    )
                }
            }
        }

    fun updateWorkoutWithHistory(updatedWorkout: Workout) {
        if (isSaving) return
        isSaving = true
        scope.launch {
            try {
                val hasHistory = withContext(Dispatchers.IO) {
                    workoutHistoryDao.workoutHistoryExistsByWorkoutId(workout.id)
                }
                withContext(Dispatchers.Main) {
                    appViewModel.updateWorkoutVersioned(workout, updatedWorkout, hasHistory)
                }
                appViewModel.scheduleWorkoutSave(context)
            } finally {
                isSaving = false
            }
        }
    }

    fun generateWorkoutInsights() {
        if (!MobileLlmFeatureFlags.isEnabled(context)) return
        val historyId = displayedWorkoutHistoryId
        if (historyId == null) {
            insightsState = WorkoutInsightsUiState.Error(
                resources.getString(R.string.loc_scr_select_completed_session)
            )
            showInsightsDialog = true
            return
        }
        showInsightsDialog = true
        scope.launch {
            insightsState = WorkoutInsightsUiState.PreparingModel
            when (
                val promptResult = withContext(Dispatchers.IO) {
                    InsightTokenCounter.loadNow(context)
                    buildWorkoutSessionInsightsPrompt(
                        workoutHistoryId = historyId,
                        workoutHistoryDao = workoutHistoryDao,
                        workoutRecordDao = workoutRecordDao,
                        setHistoryDao = setHistoryDao,
                        restHistoryDao = restHistoryDao,
                        exerciseSessionProgressionDao = exerciseSessionProgressionDao,
                        workoutStore = appViewModel.workoutStore,
                        repTimings = loadRepTimings(context),
                    )
                }
            ) {
                is WorkoutInsightsPromptResult.Failure -> {
                    insightsState = WorkoutInsightsUiState.Error(promptResult.message)
                }
                is WorkoutInsightsPromptResult.Success -> {
                    // Holds the full final chunk text (post-processed); Generating.partialText
                    // carries only settled markdown blocks for the streaming reveal.
                    var finalDisplayText = ""
                    runCatching {
                        insightsRepository.generateInsights(
                            WorkoutInsightsRequest(
                                title = promptResult.title,
                                prompt = promptResult.prompt,
                                systemPrompt = promptResult.systemPrompt,
                                toolContext = promptResult.toolContext,
                            )
                        ).collectLatest { chunk ->
                            val displayText = chunk.displayText ?: chunk.text
                            finalDisplayText = displayText
                            insightsState = WorkoutInsightsUiState.Generating(
                                partialText = settledMarkdownPrefix(displayText),
                                phase = chunk.phase,
                                statusText = chunk.statusText
                            )
                        }
                    }.onSuccess {
                        insightsState = WorkoutInsightsUiState.Success(
                            title = promptResult.title,
                            text = finalDisplayText.ifBlank {
                                resources.getString(R.string.loc_scr_no_insights_generated)
                            }
                        )
                    }.onFailure { error ->
                        insightsState = WorkoutInsightsUiState.Error(
                            error.message ?: resources.getString(R.string.loc_scr_unable_generate_insights)
                        )
                    }
                }
            }
        }
    }

    LaunchedEffect(showRest, hideDisabledWorkoutComponents) {
        selectedComponentIds = emptySet()
    }

    val editModeBottomBar = @Composable {
        BottomAppBar(
            contentPadding = PaddingValues(0.dp),
            containerColor = Color.Transparent,
            actions = {
                val selectionIconColors = IconButtonDefaults.iconButtonColors(
                    contentColor = MaterialTheme.colorScheme.onBackground,
                    disabledContentColor = DisabledContentGray
                )
                val scrollState = rememberScrollState()
                val canScrollForward by remember {
                    derivedStateOf { scrollState.canScrollForward }
                }
                val canScrollBackward by remember {
                    derivedStateOf { scrollState.canScrollBackward }
                }
                val density = LocalDensity.current
                
                Box(modifier = Modifier.fillMaxSize()) {
                    Row(
                        modifier = Modifier
                            .fillMaxSize()
                            .horizontalScroll(scrollState),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalAlignment = Alignment.Top
                    ) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(onClick = {
                            selectedComponentIds = emptySet()
                            isSelectionModeActive = false
                        }) {
                            Icon(
                                imageVector = Icons.Default.Close,
                                contentDescription = stringResource(R.string.common_close),
                                tint = Red
                            )
                        }
                        Text(
                            stringResource(R.string.common_close),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(onClick = {
                            val filteredItems = workout.workoutComponents.filter { component ->
                                (showRest || component !is Rest) &&
                                    (!hideDisabledWorkoutComponents || getEnabledStatusOfWorkoutComponent(component))
                            }
                            selectedComponentIds = filteredItems.map { it.id }.toSet()
                        }) {
                            Icon(
                                imageVector = Icons.Filled.CheckBox,
                                contentDescription = stringResource(R.string.loc_select_all),
                                tint = MaterialTheme.colorScheme.onBackground
                            )
                        }
                        Text(
                            stringResource(R.string.loc_select_all),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(onClick = {
                            selectedComponentIds = emptySet()
                        }) {
                            Icon(
                                imageVector = Icons.Filled.CheckBoxOutlineBlank,
                                contentDescription = stringResource(R.string.loc_deselect_all),
                                tint = MaterialTheme.colorScheme.onBackground
                            )
                        }
                        Text(
                            stringResource(R.string.loc_deselect_all),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    // Show move buttons only if not all selected items are Rests
                    val showMoveButtons = if (selectedWorkoutComponents.isEmpty()) {
                        false
                    } else if (selectedWorkoutComponents.size == 1) {
                        selectedWorkoutComponents.first() !is Rest
                    } else {
                        selectedWorkoutComponents.any { it !is Rest }
                    }
                    
                    // Determine if we need to show enable/disable buttons
                    val showEnableDisableButtons = selectedWorkoutComponents.isNotEmpty()
                    val needDividerBeforeEnableDisable = showEnableDisableButtons && !showMoveButtons
                    
                    // Show divider before move buttons (if shown) or before enable/disable (if no move buttons)
                    if (showMoveButtons || needDividerBeforeEnableDisable) {
                        Box(
                            modifier = Modifier.fillMaxHeight(),
                            contentAlignment = Alignment.Center
                        ) {
                            VerticalDivider(
                                modifier = Modifier.height(48.dp),
                                color = MaterialTheme.colorScheme.outlineVariant
                            )
                        }
                    }
                    
                    if (showMoveButtons) {
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier
                                .width(56.dp)
                        ) {
                            IconButton(
                                enabled = selectedWorkoutComponents.size == 1 &&
                                        workout.workoutComponents.indexOfFirst { it.id == selectedWorkoutComponents.first().id } != 0,
                                onClick = {
                                    val currentWorkoutComponents = workout.workoutComponents
                                    val selectedComponent = selectedWorkoutComponents.first()

                                    val selectedIndex =
                                        currentWorkoutComponents.indexOfFirst { it.id == selectedComponent.id }

                                    if (selectedIndex <= 0) {
                                        return@IconButton
                                    }

                                    val previousIndex = selectedIndex - 1

                                    val newWorkoutComponents =
                                        currentWorkoutComponents.toMutableList().apply {
                                            val componentToMoveToPreviousSlot = this[selectedIndex]
                                            val componentToMoveToSelectedSlot = this[previousIndex]

                                            this[selectedIndex] = componentToMoveToSelectedSlot
                                            this[previousIndex] = componentToMoveToPreviousSlot
                                        }


                                    val adjustedComponents =
                                        ensureRestSeparatedByExercises(newWorkoutComponents)
                                    val updatedWorkout =
                                        workout.copy(workoutComponents = adjustedComponents)
                                    updateWorkoutWithHistory(updatedWorkout)
                                    pendingComponentBringIntoViewId = selectedComponent.id
                                },
                                colors = selectionIconColors
                            ) {
                                Icon(
                                    imageVector = Icons.Filled.ArrowUpward,
                                    contentDescription = stringResource(R.string.workout_move_up_cd),
                                )
                            }
                            Text(
                                stringResource(R.string.workout_move_up_cd),
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center,
                                maxLines = 2,
                                modifier = Modifier.heightIn(min = 0.dp)
                            )
                        }
                        Column(
                            horizontalAlignment = Alignment.CenterHorizontally,
                            modifier = Modifier
                                .width(56.dp)
                        ) {
                            IconButton(
                                enabled = selectedWorkoutComponents.size == 1 &&
                                        workout.workoutComponents.indexOfFirst { it.id == selectedWorkoutComponents.first().id } != workout.workoutComponents.size - 1,
                                onClick = {
                                    val currentWorkoutComponents = workout.workoutComponents
                                    val selectedComponent = selectedWorkoutComponents.first()

                                    val selectedIndex =
                                        currentWorkoutComponents.indexOfFirst { it.id == selectedComponent.id }

                                    if (selectedIndex < 0 || selectedIndex + 1 >= currentWorkoutComponents.size) {
                                        return@IconButton
                                    }

                                    val nextIndex = selectedIndex + 1

                                    val newWorkoutComponents =
                                        currentWorkoutComponents.toMutableList().apply {
                                            val componentToMoveToPreviousSlot = this[selectedIndex]
                                            val componentToMoveToSelectedSlot = this[nextIndex]

                                            this[selectedIndex] = componentToMoveToSelectedSlot
                                            this[nextIndex] = componentToMoveToPreviousSlot
                                        }

                                    val adjustedComponents =
                                        ensureRestSeparatedByExercises(newWorkoutComponents)
                                    val updatedWorkout =
                                        workout.copy(workoutComponents = adjustedComponents)
                                    updateWorkoutWithHistory(updatedWorkout)
                                    pendingComponentBringIntoViewId = selectedComponent.id
                                },
                                colors = selectionIconColors
                            ) {
                                Icon(
                                    imageVector = Icons.Filled.ArrowDownward,
                                    contentDescription = stringResource(R.string.workout_move_down_cd)
                                )
                            }
                            Text(
                                stringResource(R.string.workout_move_down_cd),
                                style = MaterialTheme.typography.labelSmall,
                                textAlign = TextAlign.Center,
                                maxLines = 2,
                                modifier = Modifier.heightIn(min = 0.dp)
                            )
                        }
                    }
                    // Enable/Disable logic: single selection shows one button, multi-selection shows both
                    if (selectedWorkoutComponents.size == 1) {
                        // Single selection: show one button based on current state
                        val isEnabled = getEnabledStatusOfWorkoutComponent(selectedWorkoutComponents.first())
                        if (!isEnabled) {
                            // Show Enable button
                            Column(
                                horizontalAlignment = Alignment.CenterHorizontally,
                                modifier = Modifier
                                    .width(56.dp)
                            ) {
                                IconButton(
                                    onClick = {
                                        val updatedWorkoutComponents =
                                            workout.workoutComponents.map { workoutComponent ->
                                                if (selectedWorkoutComponents.any { it.id == workoutComponent.id }) {
                                                    when (workoutComponent) {
                                                        is Exercise -> workoutComponent.copy(enabled = true)
                                                        is Rest -> workoutComponent.copy(enabled = true)
                                                        is Superset -> workoutComponent.copy(enabled = true)
                                                    }
                                                } else {
                                                    workoutComponent
                                                }
                                            }

                                        val adjustedComponents =
                                            ensureRestSeparatedByExercises(updatedWorkoutComponents)

                                        val updatedWorkout =
                                            workout.copy(workoutComponents = adjustedComponents)
                                        updateWorkoutWithHistory(updatedWorkout)

                                        selectedComponentIds = emptySet()
                                        isSelectionModeActive = false
                                    },
                                    colors = selectionIconColors
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.CheckCircle,
                                        contentDescription = stringResource(R.string.loc_enable),
                                    )
                                }
                                Text(
                                    stringResource(R.string.loc_enable),
                                    style = MaterialTheme.typography.labelSmall,
                                    textAlign = TextAlign.Center,
                                    maxLines = 2,
                                    modifier = Modifier.heightIn(min = 0.dp)
                                )
                            }
                        } else {
                            // Show Disable button
                            Column(
                                horizontalAlignment = Alignment.CenterHorizontally,
                                modifier = Modifier
                                    .width(56.dp)
                            ) {
                                IconButton(
                                    onClick = {
                                        val updatedWorkoutComponents =
                                            workout.workoutComponents.map { workoutComponent ->
                                                if (selectedWorkoutComponents.any { it.id == workoutComponent.id }) {
                                                    when (workoutComponent) {
                                                        is Exercise -> workoutComponent.copy(enabled = false)
                                                        is Rest -> workoutComponent.copy(enabled = false)
                                                        is Superset -> workoutComponent.copy(enabled = false)
                                                    }
                                                } else {
                                                    workoutComponent
                                                }
                                            }

                                        val adjustedComponents =
                                            ensureRestSeparatedByExercises(updatedWorkoutComponents)

                                        val updatedWorkout =
                                            workout.copy(workoutComponents = adjustedComponents)
                                        updateWorkoutWithHistory(updatedWorkout)
                                        selectedComponentIds = emptySet()
                                        isSelectionModeActive = false
                                    },
                                    colors = selectionIconColors
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.Block,
                                        contentDescription = stringResource(R.string.loc_disable),
                                    )
                                }
                                Text(
                                    stringResource(R.string.loc_disable),
                                    style = MaterialTheme.typography.labelSmall,
                                    textAlign = TextAlign.Center,
                                    maxLines = 2,
                                    modifier = Modifier.heightIn(min = 0.dp)
                                )
                            }
                        }
                    } else if (selectedWorkoutComponents.size > 1) {
                        // Multi-selection: show both Enable and Disable buttons
                        val hasDisabledItems = selectedWorkoutComponents.any { !getEnabledStatusOfWorkoutComponent(it) }
                        val hasEnabledItems = selectedWorkoutComponents.any { getEnabledStatusOfWorkoutComponent(it) }
                        
                        if (hasDisabledItems) {
                            Column(
                                horizontalAlignment = Alignment.CenterHorizontally,
                                modifier = Modifier
                                    .width(56.dp)
                            ) {
                                IconButton(
                                    onClick = {
                                        val updatedWorkoutComponents =
                                            workout.workoutComponents.map { workoutComponent ->
                                                if (selectedWorkoutComponents.any { it.id == workoutComponent.id }) {
                                                    when (workoutComponent) {
                                                        is Exercise -> workoutComponent.copy(enabled = true)
                                                        is Rest -> workoutComponent.copy(enabled = true)
                                                        is Superset -> workoutComponent.copy(enabled = true)
                                                    }
                                                } else {
                                                    workoutComponent
                                                }
                                            }

                                        val adjustedComponents =
                                            ensureRestSeparatedByExercises(updatedWorkoutComponents)

                                        val updatedWorkout =
                                            workout.copy(workoutComponents = adjustedComponents)
                                        updateWorkoutWithHistory(updatedWorkout)

                                        selectedComponentIds = emptySet()
                                        isSelectionModeActive = false
                                    },
                                    colors = selectionIconColors
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.CheckCircle,
                                        contentDescription = stringResource(R.string.loc_enable),
                                    )
                                }
                                Text(
                                    stringResource(R.string.loc_enable),
                                    style = MaterialTheme.typography.labelSmall,
                                    textAlign = TextAlign.Center,
                                    maxLines = 2,
                                    modifier = Modifier.heightIn(min = 0.dp)
                                )
                            }
                        }
                        if (hasEnabledItems) {
                            Column(
                                horizontalAlignment = Alignment.CenterHorizontally,
                                modifier = Modifier
                                    .width(56.dp)
                            ) {
                                IconButton(
                                    onClick = {
                                        val updatedWorkoutComponents =
                                            workout.workoutComponents.map { workoutComponent ->
                                                if (selectedWorkoutComponents.any { it.id == workoutComponent.id }) {
                                                    when (workoutComponent) {
                                                        is Exercise -> workoutComponent.copy(enabled = false)
                                                        is Rest -> workoutComponent.copy(enabled = false)
                                                        is Superset -> workoutComponent.copy(enabled = false)
                                                    }
                                                } else {
                                                    workoutComponent
                                                }
                                            }

                                        val adjustedComponents =
                                            ensureRestSeparatedByExercises(updatedWorkoutComponents)

                                        val updatedWorkout =
                                            workout.copy(workoutComponents = adjustedComponents)
                                        updateWorkoutWithHistory(updatedWorkout)
                                        selectedComponentIds = emptySet()
                                        isSelectionModeActive = false
                                    },
                                    colors = selectionIconColors
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.Block,
                                        contentDescription = stringResource(R.string.loc_disable),
                                    )
                                }
                                Text(
                                    stringResource(R.string.loc_disable),
                                    style = MaterialTheme.typography.labelSmall,
                                    textAlign = TextAlign.Center,
                                    maxLines = 2,
                                    modifier = Modifier.heightIn(min = 0.dp)
                                )
                            }
                        }
                    }

                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(
                            enabled = selectedWorkoutComponents.isNotEmpty(),
                            onClick = {
                                val newWorkoutComponents = selectedWorkoutComponents.map {
                                    cloneWorkoutComponent(it)
                                }

                                val updatedWorkout =
                                    workout.copy(workoutComponents = workout.workoutComponents + newWorkoutComponents)
                                updateWorkoutWithHistory(updatedWorkout)
                                selectedComponentIds = emptySet()

                            },
                            colors = selectionIconColors
                        ) {
                            Icon(
                                imageVector = Icons.Default.ContentCopy,
                                contentDescription = stringResource(R.string.loc_copy),
                            )
                        }
                        Text(
                            stringResource(R.string.loc_copy),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(
                            enabled = selectedWorkoutComponents.isNotEmpty(),
                            onClick = { showMoveWorkoutDialog = true },
                            colors = selectionIconColors
                        ) {
                            Icon(
                                imageVector = Icons.Default.MoveDown,
                                contentDescription = stringResource(R.string.loc_move),
                            )
                        }
                        Text(
                            stringResource(R.string.loc_move),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        modifier = Modifier
                            .width(56.dp)
                    ) {
                        IconButton(onClick = {
                            val superSetExercises =
                                selectedWorkoutComponents.filterIsInstance<Superset>()
                                    .flatMap { it.exercises }

                            val newWorkoutComponents = workout.workoutComponents.filter { item ->
                                selectedWorkoutComponents.none { it.id == item.id }
                            } + superSetExercises

                            val adjustedComponents =
                                ensureRestSeparatedByExercises(newWorkoutComponents)

                            val updatedWorkout =
                                workout.copy(workoutComponents = adjustedComponents)
                            val selectedExerciseIds =
                                selectedWorkoutComponents.filterIsInstance<Exercise>()
                                    .map { it.id }
                            updateWorkoutWithHistory(updatedWorkout)
                            selectedComponentIds = emptySet()
                            isSelectionModeActive = false

                            if (selectedExerciseIds.isNotEmpty()) {
                                scope.launch {
                                    withContext(Dispatchers.IO) {
                                        selectedExerciseIds.forEach {
                                            setHistoryDao.deleteByExerciseId(it)
                                            exerciseInfoDao.deleteById(it)
                                        }
                                    }
                                }
                            }
                        }) {
                            Icon(
                                imageVector = Icons.Default.Delete,
                                contentDescription = stringResource(R.string.common_delete),
                                tint = MaterialTheme.colorScheme.onBackground
                            )
                        }
                        Text(
                            stringResource(R.string.common_delete),
                            style = MaterialTheme.typography.labelSmall,
                            textAlign = TextAlign.Center,
                            maxLines = 2,
                            modifier = Modifier.heightIn(min = 0.dp)
                        )
                    }
                    }
                    
                    // Right side chevron
                    if (canScrollForward) {
                        Box(
                            modifier = Modifier
                                .fillMaxHeight()
                                .background(
                                    brush = Brush.horizontalGradient(
                                        colors = listOf(Color.Transparent, Color.Black),
                                        startX = 0f,
                                        endX = with(density) { 32.dp.toPx() }
                                    )
                                )
                                .padding(horizontal = 4.dp)
                                .align(Alignment.CenterEnd),
                            contentAlignment = Alignment.Center
                        ) {
                            Icon(
                                imageVector = Icons.Filled.ChevronRight,
                                contentDescription = stringResource(R.string.loc_scroll_right),
                                tint = MaterialTheme.colorScheme.onBackground
                            )
                        }
                    }
                    
                    // Left side chevron
                    if (canScrollBackward) {
                        Box(
                            modifier = Modifier
                                .fillMaxHeight()
                                .background(
                                    brush = Brush.horizontalGradient(
                                        colors = listOf(Color.Black, Color.Transparent),
                                        startX = 0f,
                                        endX = with(density) { 32.dp.toPx() }
                                    )
                                )
                                .padding(horizontal = 4.dp)
                                .align(Alignment.CenterStart),
                            contentAlignment = Alignment.Center
                        ) {
                            Icon(
                                imageVector = Icons.Filled.ChevronLeft,
                                contentDescription = stringResource(R.string.loc_scroll_left),
                                tint = MaterialTheme.colorScheme.onBackground
                            )
                        }
                    }
                }
            }
        )
    }


    Box(modifier = Modifier.fillMaxSize()) {
        val showHistoryActions = MobileLlmFeatureFlags.isEnabled(context) && selectedTopTab in 1..2
        val hasSelectedHistorySession = displayedWorkoutHistoryId != null
        val enableHistoryActions = showHistoryActions && !historyActionsLoading && hasSelectedHistorySession
        BreadcrumbScaffold(
            showTopBarDivider = false,
            topBar = {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = MaterialTheme.colorScheme.background,
                        titleContentColor = MaterialTheme.colorScheme.onBackground,
                        navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                        actionIconContentColor = MaterialTheme.colorScheme.onBackground
                    ),
                    title = {
                        SeparatedText(
                            modifier = Modifier.fillMaxWidth(),
                            textAlign = TextAlign.Center,
                            text = if (workout.recurringSessionId == null) {
                                workout.name
                            } else if (selectedTopTab in 1..2) {
                                workout.sessionDisplayName()
                            } else {
                                "${workout.sessionDisplayName()} · ${recurringPrescriptionDisplayLabel(workout, resources.getString(R.string.prescription))}"
                            },
                            maxLines = 2,
                            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleLarge,
                            color = MaterialTheme.colorScheme.onBackground
                        )
                    },
                    navigationIcon = {
                        IconButton(onClick = onGoBack) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = stringResource(R.string.common_back)
                            )
                        }
                    },
                    actions = {
                        StableHeaderIconButton(
                            visible = showHistoryActions,
                            enabled = enableHistoryActions,
                            onClick = {
                                displayedWorkoutHistoryId?.let { historyId ->
                                    appViewModel.setScreenData(
                                        ScreenData.HistoryChatWorkoutSession(
                                            workoutId = workout.id,
                                            workoutHistoryId = historyId,
                                        )
                                    )
                                }
                            }
                        ) {
                            Icon(
                                imageVector = Icons.Default.QuestionAnswer,
                                contentDescription = stringResource(R.string.loc_scr_chat_session_history_cd)
                            )
                        }
                        StableHeaderIconButton(
                            visible = showHistoryActions,
                            enabled = enableHistoryActions,
                            onClick = {
                                showInsightsDialog = true
                                insightsState = WorkoutInsightsUiState.Idle
                            }
                        ) {
                            Icon(
                                imageVector = Icons.Default.AutoAwesome,
                                contentDescription = stringResource(R.string.loc_scr_insights_cd)
                            )
                        }
                        if (prescriptionOnly) {
                            IconButton(onClick = { appViewModel.setScreenData(ScreenData.EditWorkout(workout.id)) }) {
                                Icon(Icons.Default.Edit, contentDescription = stringResource(R.string.loc_scr_edit_prescription))
                            }
                        } else Menu(
                            onEditWorkout = if (sessionHistoryOnly || selectedTopTab != 0) null else {
                                { appViewModel.setScreenData(ScreenData.EditWorkout(workout.id)) }
                            },
                            onStartRecurring = if (
                                workout.recurringSessionId == null && initialWorkoutHistoryId == null
                            ) {
                                {
                                    appViewModel.viewModelScope.launch {
                                        runCatching { appViewModel.startRecurringSession(workout.id) }
                                            .onFailure { error ->
                                                Log.e(
                                                    "WorkoutDetailScreen",
                                                    "Could not start recurring session for workout ${workout.id}.",
                                                    error,
                                                )
                                                Toast.makeText(
                                                    context,
                                                    recurringAuthoringErrorMessage(
                                                        context,
                                                        error,
                                                        R.string.loc_scr_could_not_start_recurring,
                                                    ),
                                                    Toast.LENGTH_LONG,
                                                ).show()
                                            }
                                    }
                                }
                            } else null,
                            onDeleteSelectedSession = {
                                showDeleteSelectedSessionDialog = true
                            },
                            deleteSelectedSessionEnabled = !historyActionsLoading &&
                                displayedWorkoutHistoryId != null &&
                                selectedTopTab in 1..2,
                            onExportSessionAsMarkdown = {
                                displayedWorkoutHistoryId?.let { historyId ->
                                    scope.launch {
                                        withContext(Dispatchers.IO) {
                                            exportWorkoutSessionToMarkdown(
                                                context = context,
                                                workoutHistoryId = historyId,
                                                workoutHistoryDao = workoutHistoryDao,
                                                setHistoryDao = setHistoryDao,
                                                restHistoryDao = restHistoryDao,
                                                exerciseSessionProgressionDao = exerciseSessionProgressionDao,
                                                workoutStore = appViewModel.workoutStore
                                            )
                                        }
                                    }
                                }
                            },
                            exportSessionAsMarkdownEnabled = !historyActionsLoading &&
                                displayedWorkoutHistoryId != null &&
                                selectedTopTab in 1..2,
                            onDeleteSelectedInterval = {
                                showDeleteSelectedIntervalDialog = true
                            },
                            deleteSelectedIntervalEnabled = selectedIntervalWorkoutHistoryIds.isNotEmpty() &&
                                selectedTopTab in 1..2,
                            onClearAllHistories = {
                                showClearAllHistoriesDialog = true
                            }
                        )
                    }
                )
            },
            bottomBar = {
                if (isSelectionModeActive) {
                    Column {
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                        editModeBottomBar()
                    }
                }
            },
        ) { paddingValues ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .background(MaterialTheme.colorScheme.background)
                    .padding(paddingValues),
                verticalArrangement = Arrangement.Top,
            ) {
                val detailPage: @Composable (Int) -> Unit = { pageIndex ->
                    when (pageIndex) {
                        0 -> if (isOverviewReady) WorkoutOverviewTab(
                            appViewModel = appViewModel,
                            workout = workout,
                            hasWorkoutRecord = hasWorkoutRecord,
                            isCheckingWorkoutRecord = false,
                            workoutResumeInfo = workoutResumeInfo,
                            currentSelectedWorkoutId = currentSelectedWorkoutId,
                            showRest = showRest,
                            onShowRestChange = { showRest = it },
                            hideDisabledWorkoutComponents = hideDisabledWorkoutComponents,
                            onHideDisabledWorkoutComponentsChange = {
                                hideDisabledWorkoutComponents = it
                            },
                            selectedWorkoutComponents = selectedWorkoutComponents,
                            isSelectionModeActive = isSelectionModeActive,
                            onEnableSelection = { isSelectionModeActive = true },
                            onDisableSelection = { isSelectionModeActive = false },
                            onSelectedComponentIdsChange = { selectedComponentIds = it },
                            pendingComponentBringIntoViewId = pendingComponentBringIntoViewId,
                            onPendingComponentBringIntoViewConsumed = {
                                pendingComponentBringIntoViewId = null
                            },
                            onRequestStartWorkout = {
                                if (hasWorkoutRecord) {
                                    showStartConfirmationDialog = true
                                } else {
                                    startWorkoutDirectly()
                                }
                            },
                            onResumeWorkout = { resumeWorkoutDirectly() },
                            onRequestDeleteIncompleteWorkout = { showDeleteDialog = true },
                            onRequestClearAllIncompleteSessions = {
                                showClearAllIncompleteSessionsDialog = true
                            },
                            onSetWatchMotionCaptureEnabled = { enabled ->
                                appViewModel.setWatchMotionCaptureEnabled(workout.id, enabled)
                            },
                            onWorkoutComponentsReordered = { adjustedComponents ->
                                val updatedWorkout = workout.copy(workoutComponents = adjustedComponents)
                                updateWorkoutWithHistory(updatedWorkout)
                            },
                            workoutSchedules = workoutSchedules.orEmpty(),
                            workoutHistoryIdForExerciseNavigation = displayedWorkoutHistoryId,
                        ) else Box(
                            modifier = Modifier.fillMaxSize(),
                            contentAlignment = Alignment.Center,
                        ) {
                            CircularProgressIndicator()
                        }
                        1, 2 -> WorkoutHistoryScreen(
                            appViewModel = appViewModel,
                            healthConnectClient = healthConnectClient,
                            workoutHistoryDao = workoutHistoryDao,
                            workoutRecordDao = workoutRecordDao,
                            workoutHistoryId = displayedWorkoutHistoryId ?: initialWorkoutHistoryId,
                            setHistoryDao = setHistoryDao,
                            restHistoryDao = restHistoryDao,
                            workout = workout,
                            selectedHistoryMode = pageIndex - 1,
                            historyFilterRange = historyFilterRange,
                            prescriptionFilter = prescriptionFilter,
                            onPrescriptionFilterChange = { prescriptionFilter = it },
                            onVisibleWorkoutHistoryIdsChanged = { selectedIntervalWorkoutHistoryIds = it },
                            onHistoryFilterRangeChange = { historyFilterRange = it },
                            isHistoryFiltersExpanded = isHistoryFiltersExpanded,
                            onHistoryFiltersExpandedChange = { isHistoryFiltersExpanded = it },
                            onGoBack = onGoBack,
                            isActive = pageIndex == selectedTopTab,
                            onSelectedWorkoutHistoryIdChanged = { id ->
                                if (id != null) {
                                    displayedWorkoutHistoryId = id
                                    historyActionsLoading = false
                                } else {
                                    historyActionsLoading = true
                                }
                            },
                        )
                    }
                }

                if (prescriptionOnly) {
                    detailPage(0)
                } else {
                    SwipeableTabs(
                        tabTitles = listOf(
                            stringResource(R.string.loc_scr_tab_overview),
                            stringResource(R.string.loc_scr_tab_charts),
                            stringResource(R.string.loc_scr_history),
                        ).drop(firstTab),
                        selectedTabIndex = selectedTopTab - firstTab,
                        onTabSelected = { position ->
                            val index = position + firstTab
                            selectedTopTab = index
                            historyActionsLoading = index in 1..2
                            val persistedHistoryId =
                                if (index in 1..2) displayedWorkoutHistoryId ?: initialWorkoutHistoryId
                                else initialWorkoutHistoryId
                            val targetScreenData = detailDestination(
                                workoutId = workout.id,
                                selectedTabIndex = index,
                                workoutHistoryId = persistedHistoryId,
                            )
                            appViewModel.updateScreenDataIfChanged(targetScreenData)
                        },
                        modifier = Modifier.fillMaxSize(),
                        pagerModifier = Modifier.fillMaxSize(),
                        compactNavigation = true,
                    ) { position -> detailPage(position + firstTab) }
                }

                LaunchedEffect(
                    selectedTopTab,
                    workout.id,
                    initialWorkoutHistoryId,
                    displayedWorkoutHistoryId,
                ) {
                    val persistedHistoryId =
                        if (selectedTopTab in 1..2) displayedWorkoutHistoryId ?: initialWorkoutHistoryId
                        else initialWorkoutHistoryId
                    val targetScreenData = detailDestination(
                        workoutId = workout.id,
                        selectedTabIndex = selectedTopTab,
                        workoutHistoryId = persistedHistoryId,
                    )
                    appViewModel.updateScreenDataIfChanged(targetScreenData)
                }


                MoveExercisesToWorkoutDialog(
                    show = showMoveWorkoutDialog,
                    onDismiss = { showMoveWorkoutDialog = false },
                    workouts = allWorkouts,
                    workoutPlans = allWorkoutPlans,
                    currentWorkout = workout,
                    onMove = { targetWorkout ->
                        scope.launch {
                            val (sourceHasHistory, targetHasHistory) = withContext(Dispatchers.IO) {
                                workoutHistoryDao.workoutHistoryExistsByWorkoutId(workout.id) to
                                        workoutHistoryDao.workoutHistoryExistsByWorkoutId(
                                            targetWorkout.id
                                        )
                            }
                            withContext(Dispatchers.Main) {
                                appViewModel.moveComponentsVersioned(
                                    workout,
                                    selectedWorkoutComponents,
                                    targetWorkout,
                                    sourceHasHistory,
                                    targetHasHistory
                                )

                                selectedComponentIds = emptySet()
                                isSelectionModeActive = false
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_moved_items_to, targetWorkout.name),
                                    Toast.LENGTH_SHORT
                                ).show()

                                appViewModel.setScreenData(ScreenData.WorkoutDetail(targetWorkout.id))
                            }
                        }
                    }
                )
            }

            ConfirmationDialog(
                show = showDeleteDialog,
                title = stringResource(SharedR.string.incomplete_workout_delete_title),
                message = stringResource(SharedR.string.incomplete_workout_delete_message),
                confirmText = stringResource(SharedR.string.incomplete_workout_discard),
                isDestructive = true,
                onConfirm = {
                    workoutViewModel.discardIncompleteWorkout()
                    showDeleteDialog = false
                },
                onDismiss = {
                    showDeleteDialog = false
                }
            )

            ConfirmationDialog(
                show = showStartConfirmationDialog,
                title = stringResource(R.string.loc_scr_start_beginning_title),
                message = stringResource(R.string.loc_scr_start_beginning_message),
                confirmText = stringResource(R.string.loc_scr_start_over),
                isDestructive = true,
                onConfirm = {
                    showStartConfirmationDialog = false
                    startWorkoutDirectly()
                },
                onDismiss = {
                    showStartConfirmationDialog = false
                }
            )
            if (showStartBlockedDialog) StandardDialog(
                onDismissRequest = { showStartBlockedDialog = false },
                title = stringResource(SharedR.string.workout_start_blocked_title),
                body = {
                    Text(
                        text = workoutStartBlockedMessage(startReadiness),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                },
                confirmText = stringResource(SharedR.string.workout_start_blocked_ok),
                onConfirm = { showStartBlockedDialog = false },
                showDismiss = false,
            )
            ConfirmationDialog(
                show = showClearAllIncompleteSessionsDialog,
                title = stringResource(SharedR.string.incomplete_workout_clear_title),
                message = stringResource(SharedR.string.incomplete_workout_clear_message),
                confirmText = stringResource(R.string.loc_scr_clear),
                isDestructive = true,
                onConfirm = {
                    onClearAllIncompleteSessions()
                    showClearAllIncompleteSessionsDialog = false
                },
                onDismiss = {
                    showClearAllIncompleteSessionsDialog = false
                }
            )
            ConfirmationDialog(
                show = showDeleteSelectedIntervalDialog,
                title = stringResource(R.string.loc_scr_delete_interval_title),
                message = stringResource(
                    R.string.loc_scr_delete_interval_message,
                    historyFilterRange.displayLabel(),
                ),
                confirmText = stringResource(R.string.common_delete),
                isDestructive = true,
                onConfirm = {
                    scope.launch {
                        try {
                            val (deletedCount, hasRemaining) = withContext(Dispatchers.IO) {
                                val histories = workoutHistoryDao.historiesForSession(workout, allWorkouts)
                                    .filter { it.id in selectedIntervalWorkoutHistoryIds }

                                try {
                                    deleteWorkoutHistoriesFromHealthConnect(context, histories, healthConnectClient)
                                } catch (_: Exception) {
                                    withContext(Dispatchers.Main) {
                                        Toast.makeText(
                                            context,
                                            resources.getString(R.string.loc_scr_health_connect_remove_some_error),
                                            Toast.LENGTH_SHORT,
                                        ).show()
                                    }
                                }

                                workoutHistoryDao.deleteCompletedHistoriesWithTombstones(
                                    histories.filter { it.isDone }.map { it.id }
                                )
                                histories.forEach { history ->
                                    setHistoryDao.deleteByWorkoutHistoryId(history.id)
                                    restHistoryDao.deleteByWorkoutHistoryId(history.id)
                                    exerciseSessionProgressionDao.deleteByWorkoutHistoryId(history.id)
                                    workoutRecordDao.deleteByWorkoutHistoryId(history.id)
                                    if (!history.isDone) workoutHistoryDao.deleteById(history.id)
                                }

                                histories.size to hasSelectableWorkoutHistoriesRemaining(
                                    workout = workout,
                                    allWorkouts = allWorkouts,
                                    workoutHistoryDao = workoutHistoryDao,
                                )
                            }

                            withContext(Dispatchers.Main) {
                                if (!hasRemaining) selectedTopTab = firstTab
                                appViewModel.updateScreenData(
                                    detailDestination(
                                        workoutId = workout.id,
                                        selectedTabIndex = selectedTopTab,
                                        workoutHistoryId = null,
                                    )
                                )
                                appViewModel.triggerUpdate()
                                appViewModel.scheduleHistorySync(context)
                                if (!sessionHistoryOnly) workoutViewModel.setSelectedWorkoutId(workout.id)
                                displayedWorkoutHistoryId = null
                                selectedIntervalWorkoutHistoryIds = emptySet()
                                Toast.makeText(
                                    context,
                                    if (deletedCount == 0) {
                                        resources.getString(R.string.loc_scr_no_histories_interval)
                                    } else {
                                        context.resources.getQuantityString(
                                            R.plurals.loc_scr_histories_deleted,
                                            deletedCount,
                                            deletedCount,
                                        )
                                    },
                                    Toast.LENGTH_SHORT,
                                ).show()
                                showDeleteSelectedIntervalDialog = false
                            }
                        } catch (_: Exception) {
                            withContext(Dispatchers.Main) {
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_delete_interval_error),
                                    Toast.LENGTH_SHORT,
                                ).show()
                                showDeleteSelectedIntervalDialog = false
                            }
                        }
                    }
                },
                onDismiss = { showDeleteSelectedIntervalDialog = false },
            )
            ConfirmationDialog(
                show = showClearAllHistoriesDialog,
                title = stringResource(R.string.loc_scr_clear_all_histories_title),
                message = stringResource(
                    if (workout.recurringSessionId != null) R.string.clear_session_history_message
                    else R.string.loc_scr_clear_all_histories_message
                ),
                confirmText = stringResource(R.string.common_delete),
                isDestructive = true,
                onConfirm = {
                    scope.launch {
                        try {
                            val hasRemaining = withContext(Dispatchers.IO) {
                                val histories = workoutHistoryDao.historiesForSession(workout, allWorkouts)
                                try {
                                    deleteWorkoutHistoriesFromHealthConnect(
                                        context,
                                        histories,
                                        healthConnectClient
                                    )
                                } catch (_: Exception) {
                                    withContext(Dispatchers.Main) {
                                        Toast.makeText(
                                            context,
                                            resources.getString(R.string.loc_scr_health_connect_remove_history_error),
                                            Toast.LENGTH_SHORT
                                        ).show()
                                    }
                                }
                                workoutHistoryDao.deleteCompletedHistoriesWithTombstones(
                                    histories.filter { it.isDone }.map { it.id }
                                )
                                val incompleteHistoryIds = histories.filterNot { it.isDone }.map { it.id }
                                if (incompleteHistoryIds.isNotEmpty()) {
                                    workoutHistoryDao.deleteHistoriesByIds(incompleteHistoryIds)
                                }
                                for (h in histories) {
                                    setHistoryDao.deleteByWorkoutHistoryId(h.id)
                                    restHistoryDao.deleteByWorkoutHistoryId(h.id)
                                    exerciseSessionProgressionDao.deleteByWorkoutHistoryId(h.id)
                                    workoutRecordDao.deleteByWorkoutHistoryId(h.id)
                                }
                                hasSelectableWorkoutHistoriesRemaining(
                                    workout = workout,
                                    allWorkouts = allWorkouts,
                                    workoutHistoryDao = workoutHistoryDao,
                                )
                            }
                            withContext(Dispatchers.Main) {
                                if (!hasRemaining) {
                                    selectedTopTab = firstTab
                                }
                                appViewModel.updateScreenData(
                                    detailDestination(
                                        workoutId = workout.id,
                                        selectedTabIndex = selectedTopTab,
                                        workoutHistoryId = null,
                                    )
                                )
                                appViewModel.triggerUpdate()
                                appViewModel.scheduleHistorySync(context)
                                if (!sessionHistoryOnly) workoutViewModel.setSelectedWorkoutId(workout.id)
                                displayedWorkoutHistoryId = null
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_all_histories_cleared),
                                    Toast.LENGTH_SHORT
                                ).show()
                                showClearAllHistoriesDialog = false
                            }
                        } catch (_: Exception) {
                            withContext(Dispatchers.Main) {
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_clear_histories_error),
                                    Toast.LENGTH_SHORT
                                ).show()
                                showClearAllHistoriesDialog = false
                            }
                        }
                    }
                },
                onDismiss = {
                    showClearAllHistoriesDialog = false
                }
            )
            ConfirmationDialog(
                show = showDeleteSelectedSessionDialog,
                title = stringResource(R.string.loc_scr_delete_session_title),
                message = stringResource(R.string.loc_scr_delete_session_message),
                confirmText = stringResource(R.string.common_delete),
                isDestructive = true,
                onConfirm = {
                    val historyId = displayedWorkoutHistoryId
                    if (historyId == null) {
                        showDeleteSelectedSessionDialog = false
                        return@ConfirmationDialog
                    }
                    scope.launch {
                        try {
                            val hasRemaining = withContext(Dispatchers.IO) {
                                val history = workoutHistoryDao.getWorkoutHistoryById(historyId)
                                if (history != null) {
                                    try {
                                        deleteWorkoutHistoriesFromHealthConnect(
                                            context,
                                            listOf(history),
                                            healthConnectClient
                                        )
                                    } catch (_: Exception) {
                                        withContext(Dispatchers.Main) {
                                            Toast.makeText(
                                                context,
                                                resources.getString(R.string.loc_scr_health_connect_remove_session_error),
                                                Toast.LENGTH_SHORT
                                            ).show()
                                        }
                                    }
                                }
                                if (history?.isDone == true) {
                                    workoutHistoryDao.deleteCompletedHistoriesWithTombstones(listOf(historyId))
                                }
                                setHistoryDao.deleteByWorkoutHistoryId(historyId)
                                restHistoryDao.deleteByWorkoutHistoryId(historyId)
                                exerciseSessionProgressionDao.deleteByWorkoutHistoryId(historyId)
                                workoutRecordDao.deleteByWorkoutHistoryId(historyId)
                                if (history?.isDone != true) workoutHistoryDao.deleteById(historyId)
                                hasSelectableWorkoutHistoriesRemaining(
                                    workout = workout,
                                    allWorkouts = allWorkouts,
                                    workoutHistoryDao = workoutHistoryDao,
                                )
                            }
                            withContext(Dispatchers.Main) {
                                if (!hasRemaining) {
                                    selectedTopTab = firstTab
                                }
                                appViewModel.updateScreenData(
                                    detailDestination(
                                        workoutId = workout.id,
                                        selectedTabIndex = selectedTopTab,
                                        workoutHistoryId = null,
                                    )
                                )
                                appViewModel.triggerUpdate()
                                appViewModel.scheduleHistorySync(context)
                                if (!sessionHistoryOnly) workoutViewModel.setSelectedWorkoutId(workout.id)
                                displayedWorkoutHistoryId = null
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_session_deleted),
                                    Toast.LENGTH_SHORT
                                ).show()
                                showDeleteSelectedSessionDialog = false
                            }
                        } catch (_: Exception) {
                            withContext(Dispatchers.Main) {
                                Toast.makeText(
                                    context,
                                    resources.getString(R.string.loc_scr_delete_session_error),
                                    Toast.LENGTH_SHORT
                                ).show()
                                showDeleteSelectedSessionDialog = false
                            }
                        }
                    }
                },
                onDismiss = {
                    showDeleteSelectedSessionDialog = false
                }
            )
            LoadingOverlay(
                isVisible = rememberDebouncedSavingVisible(isSaving),
                text = stringResource(R.string.workout_form_saving),
            )
            if (MobileLlmFeatureFlags.isEnabled(context)) {
                WorkoutInsightsDialog(
                    show = showInsightsDialog,
                    title = stringResource(R.string.loc_scr_workout_insights),
                    state = insightsState,
                    configurationState = insightsConfigurationState,
                    onDismiss = { showInsightsDialog = false },
                    onConfigure = when (insightsConfigurationState.mode) {
                        com.gabstra.myworkoutassistant.insights.WorkoutInsightsMode.LOCAL -> {
                            { modelPickerLauncher.launch(LiteRtLmModelStore.pickerMimeTypes) }
                        }
                        com.gabstra.myworkoutassistant.insights.WorkoutInsightsMode.REMOTE -> {
                            {
                                showInsightsDialog = false
                                appViewModel.setScreenData(ScreenData.Settings())
                            }
                        }
                    },
                    onGenerate = { generateWorkoutInsights() },
                )
            }
        }
    }
}
