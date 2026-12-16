package com.gabstra.myworkoutassistant.composables


import android.os.SystemClock
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Replay
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.data.FormatTime
import com.gabstra.myworkoutassistant.presentation.theme.numeralMicro
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.buildTimedSetGoalLabel
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.timer.WorkoutTimerService
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.LocalDateTime


// The set-detail page is the only page wrapped by ExerciseScreen's circular mask
// (radiusOffset = 16.dp, fadeWidth = 5.dp). This screen's root fills that masked node, so its
// own bounds identify both the circle centre and the radius. Keeping the fit two dp inside the
// opaque core leaves room for rounding/anti-aliasing instead of letting glyphs touch the ramp.
private val TimedSetPageCircleRadiusOffset = 16.dp
private val TimedSetPageCircleFadeWidth = 5.dp
private val TimedSetCircleContentInset = 2.dp
// The action is a 40dp circular button centred in an invisible 48dp accessible hit box and is
// stacked below the timer so the value can use the full width of the round page.
private val TimedSetInlineActionVisualSize = WearSecondaryIconButtonSize
private val TimedSetInlineActionNodeSize = WearSecondaryIconButtonHitBoxSize
private val TimedSetInlineActionGap = 5.dp
private const val MinTimerTextScale = 0.45f


/**
 * Largest scale <= 1 for the timer text such that the vertically stacked timer+action content
 * stays inside the opaque core of the round set-detail page.
 *
 * Only the text rectangle and the action's circular face are visible: the 48dp hit box around the
 * 40dp button overhangs by 4dp on each side and must not be used as a fit rectangle, otherwise a
 * perfectly visible button is rejected near the narrowing bottom chord. The page mask is centred
 * on this screen's root, so its bounds identify the circle. The timer sits at the top of the
 * measured content column and the action directly below it, which is why only the content's top
 * edge is used as the vertical anchor: shrinking the text pulls the action upward into space that
 * the single-line exercise title freed above.
 */
private fun stackedTimerTextScaleForPageCircle(
    pageBounds: Rect?,
    contentBounds: Rect?,
    naturalTextWidthPx: Float,
    naturalTextHeightPx: Float,
    naturalLineBoxHeightPx: Float,
    hasAction: Boolean,
    density: Density,
    roundScreen: Boolean,
): Float {
    if (!roundScreen || pageBounds == null || contentBounds == null ||
        naturalTextWidthPx <= 0f || naturalTextHeightPx <= 0f
    ) {
        return 1f
    }
    val maskInsetPx = with(density) {
        (TimedSetPageCircleRadiusOffset + TimedSetPageCircleFadeWidth).toPx()
    }
    val fitRadiusPx = pageBounds.width / 2f - maskInsetPx -
        with(density) { TimedSetCircleContentInset.toPx() }
    if (fitRadiusPx <= 0f) return 1f

    val centerX = pageBounds.center.x
    val pageCenterY = pageBounds.center.y
    val contentTopPx = contentBounds.top
    val gapPx = with(density) { TimedSetInlineActionGap.toPx() }
    val actionNodePx = if (hasAction) {
        with(density) { TimedSetInlineActionNodeSize.toPx() }
    } else {
        0f
    }
    val actionVisualRadiusPx = if (hasAction) {
        with(density) { TimedSetInlineActionVisualSize.toPx() } / 2f
    } else {
        0f
    }
    // The mask also ramps the node's top/bottom edges, independent of the radial core.
    val fitTopPx = pageBounds.top + with(density) { TimedSetPageCircleFadeWidth.toPx() }
    val fitBottomPx = pageBounds.bottom - with(density) { TimedSetPageCircleFadeWidth.toPx() }

    fun isInside(scale: Float): Boolean {
        val textWidthPx = naturalTextWidthPx * scale
        val textHeightPx = naturalTextHeightPx * scale
        // TimeViewer clamps its Box to the numeral line box and paints the taller measured text
        // centred inside it, so the glyphs overhang the content column's top edge slightly.
        val lineBoxHeightPx = naturalLineBoxHeightPx * scale
        val textTopPx = contentTopPx + (lineBoxHeightPx - textHeightPx) / 2f
        val textBottomPx = textTopPx + textHeightPx
        // Both children are centred by the enclosing full-width Column, so the text and the
        // action share the page's horizontal centre.
        val textLeftPx = centerX - textWidthPx / 2f
        val textRightPx = textLeftPx + textWidthPx
        if (textTopPx < fitTopPx || textBottomPx > fitBottomPx) return false
        val corners = arrayOf(
            textLeftPx to textTopPx,
            textLeftPx to textBottomPx,
            textRightPx to textTopPx,
            textRightPx to textBottomPx,
        )
        for ((x, y) in corners) {
            val dx = x - centerX
            val dy = y - pageCenterY
            if (dx * dx + dy * dy > fitRadiusPx * fitRadiusPx) return false
        }
        if (hasAction) {
            val actionCenterY = contentTopPx + lineBoxHeightPx + gapPx + actionNodePx / 2f
            if (actionCenterY - actionVisualRadiusPx < fitTopPx ||
                actionCenterY + actionVisualRadiusPx > fitBottomPx
            ) {
                return false
            }
            val dy = actionCenterY - pageCenterY
            // The action shares the page's horizontal centre, so its radial distance is |dy|.
            if (kotlin.math.abs(dy) + actionVisualRadiusPx > fitRadiusPx) return false
        }
        return true
    }

    if (isInside(1f)) return 1f
    if (!isInside(MinTimerTextScale)) return MinTimerTextScale
    var low = MinTimerTextScale
    var high = 1f
    repeat(18) {
        val mid = (low + high) / 2f
        if (isInside(mid)) low = mid else high = mid
    }
    return low
}


@OptIn(ExperimentalFoundationApi::class)
@Composable
fun TimedDurationSetScreen(
    viewModel: AppViewModel,
    hapticsViewModel: HapticsViewModel,
    modifier: Modifier,
    state: WorkoutState.Set,
    onTimerEnd: () -> Unit,
    onTimerEnabled: () -> Unit,
    onTimerDisabled: () -> Unit,
    extraInfo: (@Composable (WorkoutState.Set) -> Unit)? = null,
    exerciseTitleComposable: @Composable () -> Unit,
    customComponentWrapper: @Composable (@Composable () -> Unit) -> Unit,
) {
    val context = LocalContext.current
    val timedDurationValueDescription = stringResource(R.string.components_semantics_timed_duration_value)
    val timedDurationScreenDescription = stringResource(R.string.components_semantics_timed_duration_set_screen)
    val scope = rememberWearCoroutineScope()
    val equipment = remember(state.equipmentId) { state.equipmentId?.let(viewModel::getEquipmentById) }
    var autoStartJob by remember(state.set.id) { mutableStateOf<Job?>(null) }
    val topOverlayController = LocalTopOverlayController.current

    DisposableEffect(state.set.id) {
        onDispose {
            // Clean up auto-start job when composable is disposed
            // Timer service continues running in background and will unregister when timer completes
            autoStartJob?.cancel()
            viewModel.closeSetStopControlsDialog()
            topOverlayController.clear("timed_duration_countdown_${state.set.id}")
        }
    }

    val set = state.set as TimedDurationSet

    val exercise = remember(state.exerciseId) {
        viewModel.exercisesById[state.exerciseId]!!
    }

    val restoredTimedData = state.currentSetData as? TimedDurationSetData
    val hasRecoveredProgress = restoredTimedData != null &&
        restoredTimedData.endTimer > 0 &&
        restoredTimedData.endTimer < restoredTimedData.startTimer
    var showStartButton by remember(set.id) {
        mutableStateOf(!set.autoStart && state.startTime == null && !hasRecoveredProgress)
    }

    var hasBeenStartedOnce by remember { mutableStateOf(false) }
    var showRepeatButton by remember(set.id) { mutableStateOf(false) }

    fun clampTimedDurationData(data: TimedDurationSetData): TimedDurationSetData {
        val normalizedStart = data.startTimer.coerceAtLeast(0)
        val normalizedEnd = data.endTimer.coerceIn(0, normalizedStart)
        return if (normalizedStart == data.startTimer && normalizedEnd == data.endTimer) {
            data
        } else {
            data.copy(startTimer = normalizedStart, endTimer = normalizedEnd)
        }
    }

    fun markSetExecuted() {
        val setData = state.currentSetData as? TimedDurationSetData ?: return
        state.currentSetData = clampTimedDurationData(setData.copy(hasBeenExecuted = true))
        state.hasBeenExecuted = true
    }

    fun clearExecutedFlag() {
        val setData = state.currentSetData as? TimedDurationSetData ?: return
        state.currentSetData = clampTimedDurationData(setData.copy(hasBeenExecuted = false))
        state.hasBeenExecuted = false
    }

    var displayStartingDialog by remember(set.id) { mutableStateOf(false) }
    var countdownValue by remember(set.id) { mutableIntStateOf(3) }
    var countdownInitiated by remember(set.id) { mutableStateOf(false) }
    var hasAutoStartBeenInitiated by remember(set.id) { mutableStateOf(false) }

    val previousSetStartTimer = remember(state.previousSetData) {
        (state.previousSetData as? TimedDurationSetData)?.startTimer
    }
    val historicalSetStartTimer = remember(state.historicalSetData) {
        (state.historicalSetData as? TimedDurationSetData)?.startTimer
    }
    val timerUiState by viewModel.workoutTimerService.timerUiState(set.id).collectAsState(initial = null)
    var currentSet by remember(set.id) {
        val setData = state.currentSetData as? TimedDurationSetData
        mutableStateOf(setData ?: TimedDurationSetData(0, 0, false, false))
    }
    val initialActualWeight = remember(set.id) { currentSet.actualWeight }
    val availableWeights = remember(equipment) { viewModel.getWeightByEquipment(equipment).sorted() }
    var isWeightInEditMode by remember(set.id) { mutableStateOf(false) }

    fun changeWeight(offset: Int) {
        val currentWeight = currentSet.actualWeight ?: return
        if (availableWeights.isEmpty()) return
        val currentIndex = availableWeights.indices.minByOrNull {
            kotlin.math.abs(availableWeights[it] - currentWeight)
        } ?: return
        val nextIndex = (currentIndex + offset).coerceIn(availableWeights.indices)
        currentSet = currentSet.copy(actualWeight = availableWeights[nextIndex])
        state.currentSetData = currentSet
        hapticsViewModel.doGentleVibration()
    }
    val initialStartTimer = (state.previousSetData as? TimedDurationSetData)?.startTimer
        ?: currentSet.startTimer
    var lastLiveDisplayMillis by remember(set.id) { mutableIntStateOf(currentSet.startTimer) }

    val isPaused by viewModel.isPaused
    val showSetStopControlsDialog by viewModel.isSetStopControlsDialogOpen.collectAsState()
    val timerEditModeController = remember(set.id) {
        ServiceBackedTimerEditModeController(
            isWorkoutPaused = { isPaused },
            isTimerRegistered = { viewModel.workoutTimerService.isTimerRegistered(set.id) },
            readProgressMillis = {
                (state.currentSetData as? TimedDurationSetData)?.endTimer ?: currentSet.startTimer
            },
            readMaxMillis = {
                (state.currentSetData as? TimedDurationSetData)?.startTimer ?: currentSet.startTimer
            },
            isProgressRunning = { progressMillis, _ -> progressMillis > 0 },
            toElapsedMillis = { progressMillis, maxMillis -> (maxMillis - progressMillis).coerceAtLeast(0) },
            applyFrozenProgressMillis = { progressMillis ->
                val setData = state.currentSetData as? TimedDurationSetData
                if (setData != null) {
                    state.currentSetData = clampTimedDurationData(setData.copy(endTimer = progressMillis))
                }
            },
            applyStartTimeFromElapsedMillis = { elapsedMillis ->
                state.startTime = LocalDateTime.now().minusNanos(elapsedMillis.toLong() * 1_000_000L)
            },
            registerTimer = {
                viewModel.workoutTimerService.registerTimer(
                    state = state,
                    callbacks = WorkoutTimerService.TimerCallbacks(
                        onTimerEnd = {
                            markSetExecuted()
                            hapticsViewModel.doHardVibrationTwiceWithBeep()
                            onTimerEnd()
                        },
                        onTimerEnabled = onTimerEnabled,
                        onTimerDisabled = onTimerDisabled
                    )
                )
            },
            unregisterTimer = { viewModel.workoutTimerService.unregisterTimer(set.id) },
            nowMillis = { SystemClock.elapsedRealtime() }
        )
    }
    val isTimerInEditMode = timerEditModeController.isEditMode
    val updateInteractionTime = { timerEditModeController.recordInteraction() }

    val headerStyle = MaterialTheme.typography.bodyExtraSmall
    val compactScreen = LocalConfiguration.current.screenWidthDp <= 200
    val roundScreen = LocalConfiguration.current.isScreenRound
    val typography = MaterialTheme.typography
    val itemStyle = remember(typography) {
        typography.numeralSmall
    }
    val density = LocalDensity.current
    val textMeasurer = rememberTextMeasurer()
    var timedPageBounds by remember { mutableStateOf<Rect?>(null) }
    var timerContentBounds by remember { mutableStateOf<Rect?>(null) }
    val baseTimerStyle = remember(itemStyle, compactScreen) {
        if (compactScreen) itemStyle.copy(fontSize = itemStyle.fontSize * 0.85f) else itemStyle
    }
    val timerDisplayText = remember(currentSet.startTimer) {
        FormatTime(currentSet.startTimer / 1000)
    }
    val naturalTimerTextSize = remember(timerDisplayText, baseTimerStyle, textMeasurer, density) {
        textMeasurer.measure(
            text = timerDisplayText,
            style = baseTimerStyle,
            maxLines = 1,
            softWrap = false,
        ).size
    }
    val naturalTimerTextWidthPx = naturalTimerTextSize.width.toFloat()
    val naturalTimerTextHeightPx = naturalTimerTextSize.height.toFloat()
    // Must match TightNumericText/TimeViewer's clamped numeral line box that holds the text.
    val naturalTimerLineBoxHeightPx = with(density) {
        (baseTimerStyle.fontSize * NumericLineHeightScale).toPx()
    }

    LaunchedEffect(isTimerInEditMode) {
        while (isTimerInEditMode) {
            if (timerEditModeController.shouldAutoClose(
                    timeoutMillis = WEAR_CONTROL_EDIT_INACTIVITY_TIMEOUT_MILLIS
                )
            ) {
                timerEditModeController.updateEditMode(false)
            }
            delay(1000) // Check every second
        }
    }

    LaunchedEffect(currentSet.startTimer) {
        val setData = state.currentSetData as? TimedDurationSetData ?: return@LaunchedEffect
        if (setData.startTimer != currentSet.startTimer) {
            state.currentSetData = clampTimedDurationData(setData.copy(startTimer = currentSet.startTimer))
        }
    }

    LaunchedEffect(timerUiState?.displayMillis) {
        timerUiState?.displayMillis?.let { displayMillis ->
            lastLiveDisplayMillis = displayMillis.coerceIn(0, currentSet.startTimer.coerceAtLeast(0))
        }
    }

    var currentMillis by remember(set.id) { mutableIntStateOf(currentSet.startTimer) }
    fun requestStop() {
        hapticsViewModel.doGentleVibration()
        viewModel.workoutTimerService.unregisterTimer(set.id)
        markSetExecuted()
        onTimerDisabled()
        onTimerEnd()
    }


    suspend fun showCountDownIfEnabled() {
        if (!exercise.showCountDownTimer) return
        // Prevent multiple simultaneous countdowns
        if (displayStartingDialog || countdownInitiated) return

        // Set guard flags first to prevent race conditions
        countdownInitiated = true
        displayStartingDialog = true
        // Ensure countdownValue is set to 3 after dialog is shown to prevent brief flash
        countdownValue = 3
        try {
            delay(500)
            hapticsViewModel.doHardVibration()
            delay(1000)
            countdownValue = 2
            hapticsViewModel.doHardVibration()
            delay(1000)
            countdownValue = 1
            hapticsViewModel.doHardVibration()
            delay(1000)
            hapticsViewModel.doHardVibrationTwice()
        } finally {
            displayStartingDialog = false
            countdownInitiated = false
        }
    }

    LaunchedEffect(displayStartingDialog) {
        if (displayStartingDialog) {
            viewModel.setDimming(false)
        } else {
            viewModel.reEvaluateDimmingForCurrentState()
        }
    }

    LaunchedEffect(displayStartingDialog, countdownValue, state.set.id) {
        val owner = "timed_duration_countdown_${state.set.id}"
        if (displayStartingDialog) {
            topOverlayController.show(owner = owner) {
                CountdownOverlayBox(
                    show = true,
                    time = countdownValue
                )
            }
        } else {
            topOverlayController.clear(owner)
        }
    }

    fun changeTimerBy(deltaMillis: Int) {
        val newTimerValue = timedDurationMillisAfterDelta(currentSet.startTimer, deltaMillis)
        if (newTimerValue == currentSet.startTimer) {
            updateInteractionTime()
            return
        }
        currentSet = currentSet.copy(startTimer = newTimerValue)
        currentMillis = newTimerValue
        hapticsViewModel.doGentleVibration()
        updateInteractionTime()
    }

    fun onMinusClick() = changeTimerBy(-5000)

    fun onPlusClick() = changeTimerBy(5000)

    fun startTimer() {
        viewModel.resetLiveCalorieAccumulator()
        // Ensure startTime is set
        if (state.startTime == null) {
            state.startTime = LocalDateTime.now()
        }
        
        // Register timer with service - it will handle updates
        viewModel.workoutTimerService.registerTimer(
            state = state,
            callbacks = WorkoutTimerService.TimerCallbacks(
                onTimerEnd = {
                    markSetExecuted()
                    hapticsViewModel.doHardVibrationTwiceWithBeep()
                    onTimerEnd()
                },
                onTimerEnabled = onTimerEnabled,
                onTimerDisabled = onTimerDisabled
            )
        )

        if (!hasBeenStartedOnce) {
            hasBeenStartedOnce = true
        }
        showRepeatButton = false
    }

    fun resolveTimedDurationDisplayMillis(): Int {
        val maxMillis = currentSet.startTimer.coerceAtLeast(0)
        return when {
            timerUiState != null -> timerUiState!!.displayMillis.coerceIn(0, maxMillis)
            state.hasBeenExecuted -> 0
            state.startTime == null -> maxMillis
            else -> lastLiveDisplayMillis.coerceIn(0, maxMillis)
        }
    }

    LaunchedEffect(set.id, set.autoStart, isPaused) {
        val setData = state.currentSetData as? TimedDurationSetData
        state.hasBeenExecuted = setData?.hasBeenExecuted == true
        val isRegistered = viewModel.workoutTimerService.isTimerRegistered(set.id)

        // Check if timer has already started (e.g., resuming workout)
        // Note: state.startTime check is inside the effect, not a dependency, to prevent
        // double-triggering when state.startTime changes from null to a value
        if (state.startTime != null) {
            // Re-anchor once after recovery so resumed value matches what user last saw
            // before process death, even if recovery navigation took time.
            viewModel.applyPostRecoveryTimerReanchorIfNeeded()
            if (!isRegistered && state.hasBeenExecuted) {
                // Set has already been executed and user navigated back to it.
                // Do not auto-start here; show explicit repeat action.
                showStartButton = false
                showRepeatButton = true
                autoStartJob?.cancel()
                return@LaunchedEffect
            }
            if (!isPaused && !isRegistered && !state.hasBeenExecuted) {
                startTimer()
            }
            showStartButton = false
            showRepeatButton = false
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        // Handle completed timed sets that were reconstructed from history (e.g. after recovery)
        // and navigated back to later. These sets have hasBeenExecuted = true, no active timer,
        // and typically startTime == null, so treat them as repeatable instead of a fresh 0 timer.
        if (state.hasBeenExecuted && !isRegistered) {
            val timedData = state.currentSetData as? TimedDurationSetData
            if (timedData != null) {
                val normalizedData = if (timedData.endTimer == 0 && timedData.startTimer > 0) {
                    timedData.copy(endTimer = timedData.startTimer)
                } else {
                    timedData
                }
                state.currentSetData = clampTimedDurationData(normalizedData)
                currentSet = normalizedData
                currentMillis = normalizedData.startTimer
            }
            showStartButton = false
            showRepeatButton = true
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        val recoveredSetData = state.currentSetData as? TimedDurationSetData
        val hasRecoverableProgress = recoveredSetData != null &&
            recoveredSetData.endTimer > 0 &&
            recoveredSetData.endTimer < recoveredSetData.startTimer
        if (hasRecoverableProgress) {
            val elapsedMillis = (recoveredSetData.startTimer - recoveredSetData.endTimer).coerceAtLeast(0)
            state.startTime = LocalDateTime.now().minusNanos(elapsedMillis.toLong() * 1_000_000L)
            showStartButton = false
            showRepeatButton = false
            if (!isPaused && !viewModel.workoutTimerService.isTimerRegistered(set.id)) {
                startTimer()
            }
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        if (!set.autoStart) {
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        if (isPaused) {
            autoStartJob?.cancel()
            return@LaunchedEffect
        }

        // Prevent duplicate auto-start initiation
        if (hasAutoStartBeenInitiated) {
            return@LaunchedEffect
        }

        if (autoStartJob?.isActive != true) {
            // Set flag immediately before any async operations to prevent race conditions
            hasAutoStartBeenInitiated = true
            autoStartJob = scope.launch {
                delay(500)
                showCountDownIfEnabled()

                state.startTime = LocalDateTime.now()
                hapticsViewModel.doHardVibrationTwice()
                startTimer()
            }
        }
    }

    @Composable
    fun TimedDurationRunningDisplay(
        initialMillis: Int,
        timerStyle: TextStyle,
        action: (@Composable () -> Unit)? = null,
        modifier: Modifier = Modifier,
    ) {
        val displayMillis = resolveTimedDurationDisplayMillis()
        val showCalories by viewModel.calorieDisplayEnabled
        val latestHeartRate by viewModel.latestHeartRateBpm
        val liveCaloriesKcal by viewModel.liveCaloriesKcal
        val liveCaloriesPerMinute by viewModel.liveCaloriesPerMinute

        // Feed the per-set calorie integral on every clock tick and HR update;
        // the accumulator charges each interval at the previous sample's rate.
        LaunchedEffect(displayMillis, latestHeartRate) {
            if (showCalories) {
                val elapsedMillis = (currentSet.startTimer - displayMillis).coerceAtLeast(0)
                viewModel.feedLiveCalorieSample(latestHeartRate, elapsedMillis.toLong())
            }
        }
        Column(
            modifier = modifier,
            verticalArrangement = Arrangement.spacedBy(TimedSetInlineActionGap),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center
            ) {
                TimeViewer(
                    modifier = Modifier
                        .combinedClickable(
                            onClick = {},
                            onLongClick = {
                                if (showStartButton) {
                                    timerEditModeController.toggleEditMode()
                                    updateInteractionTime()
                                    hapticsViewModel.doGentleVibration()
                                }
                            },
                            onDoubleClick = {}
                        )
                        .semantics { contentDescription = timedDurationValueDescription },
                    seconds = displayMillis / 1000,
                    style = timerStyle,
                    color = MaterialTheme.colorScheme.onBackground
                )
            }
            action?.invoke()
            if (showCalories && liveCaloriesKcal > 0) {
                SetValueSection(
                    label = stringResource(R.string.set_label_calories),
                    headerStyle = MaterialTheme.typography.bodyExtraSmall,
                ) {
                    TightNumericText(
                        text = styledMetricSuffixes(
                            stringResource(R.string.set_calories_value, liveCaloriesKcal, liveCaloriesPerMinute),
                            MaterialTheme.colorScheme.tertiaryContent, "kcal", "/min",
                        ),
                        style = MaterialTheme.typography.numeralMicro,
                        textAlign = TextAlign.Center,
                        color = MaterialTheme.colorScheme.onBackground
                    )
                }
            }
        }
    }

    val textComposable = @Composable {
        val previousTimer = previousSetStartTimer ?: currentSet.startTimer
        val comparisonTimer = historicalSetStartTimer ?: previousTimer
        val isDifferent = currentSet.startTimer != comparisonTimer
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center
        ) {
            TimeViewer(
                modifier = Modifier
                    .combinedClickable(
                        onClick = {},
                        onLongClick = {
                            if (showStartButton) {
                                timerEditModeController.toggleEditMode()
                                updateInteractionTime()
                                hapticsViewModel.doGentleVibration()
                            }
                        },
                        onDoubleClick = {
                            if (isTimerInEditMode) {
                                val newTimerValue = previousTimer
                                currentSet = currentSet.copy(startTimer = newTimerValue)
                                currentMillis = newTimerValue
                                hapticsViewModel.doHardVibrationTwice()
                            }
                        }
                    )
                    .semantics { contentDescription = timedDurationValueDescription },
                seconds = currentMillis / 1000,
                style = itemStyle,
                color = if (isDifferent) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onBackground
            )
        }
    }

    @Composable
    fun SetScreen(customModifier: Modifier) {
        val startDescription = stringResource(R.string.set_cd_start)
        val repeatSetDescription = stringResource(R.string.set_cd_repeat_set)
        val timerAction: (@Composable () -> Unit)? = when {
            showStartButton -> {
                {
                    EnhancedIconButton(
                        modifier = Modifier
                            .size(TimedSetInlineActionNodeSize)
                            .semantics { contentDescription = startDescription },
                        buttonSize = WearSecondaryIconButtonSize,
                        hitBoxScale = 1.2f,
                        onClick = {
                            autoStartJob?.cancel()
                            scope.launch {
                                showCountDownIfEnabled()

                                if (state.startTime == null) {
                                    state.startTime = LocalDateTime.now()
                                }

                                hapticsViewModel.doHardVibrationTwice()
                                startTimer()

                                showStartButton = false
                                showRepeatButton = false
                                autoStartJob?.cancel()
                            }
                        },
                        colors = wearColoredIconButtonColors(containerColor = Green),
                    ) {
                        Icon(
                            modifier = Modifier.size(WearSecondaryIconButtonIconSize),
                            imageVector = Icons.Default.PlayArrow,
                            contentDescription = null,
                            tint = androidx.wear.compose.material3.LocalContentColor.current
                        )
                    }
                }
            }
            showRepeatButton -> {
                {
                    EnhancedIconButton(
                        modifier = Modifier
                            .size(TimedSetInlineActionNodeSize)
                            .semantics { contentDescription = repeatSetDescription },
                        buttonSize = WearSecondaryIconButtonSize,
                        hitBoxScale = 1.2f,
                        colors = wearColoredIconButtonColors(containerColor = MaterialTheme.colorScheme.primary),
                        onClick = {
                            autoStartJob?.cancel()
                            viewModel.workoutTimerService.unregisterTimer(set.id)
                            val setData = state.currentSetData as? TimedDurationSetData
                            if (setData != null) {
                                val resetStartTimer = currentSet.startTimer.coerceAtLeast(0)
                                state.currentSetData = clampTimedDurationData(setData.copy(
                                    startTimer = resetStartTimer,
                                    endTimer = resetStartTimer,
                                    hasBeenExecuted = false
                                ))
                                currentSet = state.currentSetData as TimedDurationSetData
                                currentMillis = currentSet.startTimer
                                state.startTime = null
                                clearExecutedFlag()
                                showStartButton = false
                                showRepeatButton = false

                                scope.launch {
                                    showCountDownIfEnabled()
                                    state.startTime = LocalDateTime.now()
                                    hapticsViewModel.doHardVibrationTwice()
                                    startTimer()
                                }
                            }
                        }
                    ) {
                        Icon(
                            modifier = Modifier.size(WearSecondaryIconButtonIconSize),
                            imageVector = Icons.Default.Replay,
                            contentDescription = null,
                            tint = androidx.wear.compose.material3.LocalContentColor.current
                        )
                    }
                }
            }
            else -> null
        }

        Column(
            modifier = customModifier,
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(2.5.dp, alignment = Alignment.Top)
        ) {
            SetValueSection(label = stringResource(R.string.set_label_timer), headerStyle = headerStyle) {
                if (isTimerInEditMode) {
                    textComposable()
                } else {
                    // The action sits below the value, so the timer can use the full page width
                    // instead of sharing it with the button. Size the value from the visible
                    // content's actual position inside the page circle. The action's 48dp hit box
                    // is only an accessibility affordance; its painted 40dp face is what has to
                    // stay clear of the circular fade.
                    val timerTextScale = remember(
                        timedPageBounds,
                        timerContentBounds,
                        naturalTimerTextWidthPx,
                        naturalTimerTextHeightPx,
                        naturalTimerLineBoxHeightPx,
                        timerAction != null,
                        density,
                        roundScreen,
                    ) {
                        stackedTimerTextScaleForPageCircle(
                            pageBounds = timedPageBounds,
                            contentBounds = timerContentBounds,
                            naturalTextWidthPx = naturalTimerTextWidthPx,
                            naturalTextHeightPx = naturalTimerTextHeightPx,
                            naturalLineBoxHeightPx = naturalTimerLineBoxHeightPx,
                            hasAction = timerAction != null,
                            density = density,
                            roundScreen = roundScreen,
                        )
                    }
                    val fittedTimerStyle = remember(baseTimerStyle, timerTextScale) {
                        if (timerTextScale >= 0.999f) {
                            baseTimerStyle
                        } else {
                            baseTimerStyle.copy(
                                fontSize = baseTimerStyle.fontSize * timerTextScale,
                                lineHeight = baseTimerStyle.lineHeight * timerTextScale,
                            )
                        }
                    }
                    TimedDurationRunningDisplay(
                        initialMillis = currentSet.startTimer,
                        timerStyle = fittedTimerStyle,
                        action = timerAction,
                        modifier = Modifier.onGloballyPositioned { coordinates ->
                            val bounds = coordinates.boundsInRoot()
                            if (bounds != timerContentBounds) {
                                timerContentBounds = bounds
                            }
                        },
                    )
                }
            }

            val timedSetGoalLabel = buildTimedSetGoalLabel(state.set)
            if (timedSetGoalLabel != null) {
                SetValueSection(label = stringResource(R.string.set_label_goal), headerStyle = headerStyle) {
                    SeparatedText(
                        text = timedSetGoalLabel,
                        style = itemStyle,
                    )
                }
            }
        }
    }

    customComponentWrapper {
        Box(
            modifier = modifier
                .fillMaxSize()
                .onGloballyPositioned { coordinates ->
                    val bounds = coordinates.boundsInRoot()
                    if (bounds != timedPageBounds) {
                        timedPageBounds = bounds
                    }
                }
                .semantics {
                contentDescription = timedDurationScreenDescription
            }
        ) {
            if (isWeightInEditMode) {
                val currentWeight = currentSet.actualWeight
                val currentIndex = currentWeight?.let { weight ->
                    availableWeights.indices.minByOrNull { kotlin.math.abs(availableWeights[it] - weight) }
                }
                ControlButtonsVertical(
                    modifier = Modifier.fillMaxSize(),
                    onMinusTap = { changeWeight(-1) },
                    onMinusLongPress = { changeWeight(-1) },
                    onPlusTap = { changeWeight(1) },
                    onPlusLongPress = { changeWeight(1) },
                    isMinusEnabled = currentIndex?.let { it > 0 } == true,
                    isPlusEnabled = currentIndex?.let { it < availableWeights.lastIndex } == true,
                    isResetEnabled = currentSet.actualWeight != initialActualWeight,
                    onCloseClick = { isWeightInEditMode = false },
                    onResetClick = {
                        currentSet = currentSet.copy(actualWeight = initialActualWeight)
                        state.currentSetData = currentSet
                    },
                    content = {
                        SetValueSection(label = stringResource(R.string.set_label_load), headerStyle = headerStyle) {
                            TightNumericText(
                                text = currentSet.actualWeight?.let {
                                    equipment?.formatWeight(it)
                                        ?: stringResource(R.string.components_weight_kg, it)
                                } ?: "-",
                                style = itemStyle,
                            )
                        }
                    },
                )
            } else if (isTimerInEditMode) {
                ControlButtonsVertical(
                    modifier = Modifier
                        .fillMaxSize()
                        .clickable(
                            interactionSource = null,
                            indication = null
                        ) {
                            updateInteractionTime()
                        },
                    onMinusTap = { onMinusClick() },
                    onMinusLongPress = { onMinusClick() },
                    onMinusCoarse = { changeTimerBy(-15000) },
                    onPlusTap = { onPlusClick() },
                    onPlusLongPress = { onPlusClick() },
                    onPlusCoarse = { changeTimerBy(15000) },
                    isResetEnabled = currentSet.startTimer != initialStartTimer,
                    onCloseClick = {
                        timerEditModeController.updateEditMode(false)
                    },
                    onResetClick = {
                        currentSet = currentSet.copy(startTimer = initialStartTimer)
                        currentMillis = initialStartTimer
                        updateInteractionTime()
                        hapticsViewModel.doGentleVibration()
                    },
                    content = {
                        SetValueSection(label = stringResource(R.string.set_label_timer), headerStyle = headerStyle) {
                            textComposable()
                        }
                    }
                )
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(rememberScrollState()),
                    horizontalAlignment = Alignment.CenterHorizontally,

                ) {
                    Column(
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        exerciseTitleComposable()
                        currentSet.actualWeight?.let { weight ->
                            LabeledNumericValue(
                                label = stringResource(R.string.set_load_label),
                                value = equipment?.formatWeight(weight)
                                    ?: stringResource(R.string.components_weight_kg, weight),
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.combinedClickable(
                                    onClick = {},
                                    onLongClick = {
                                        if (!set.autoStart && state.startTime == null && !state.hasBeenExecuted && availableWeights.isNotEmpty()) {
                                            isWeightInEditMode = true
                                            hapticsViewModel.doGentleVibration()
                                        }
                                    },
                                ),
                            )
                        }
                        if (extraInfo != null) {
                            //HorizontalDivider(modifier = Modifier.fillMaxWidth(), thickness = 1.dp)
                            extraInfo(state)
                        }
                    }
                    Spacer(modifier = Modifier.height(5.dp))
                    SetScreen(customModifier = Modifier.fillMaxWidth())
                }
            }
        }

        if (showSetStopControlsDialog && viewModel.workoutTimerService.isTimerRegistered(set.id)) {
            SetStopControlsDialog(
                isSingleSetExercise = viewModel.getAllExerciseWorkoutStates(state.exerciseId).size == 1,
                onStop = {
                    viewModel.closeSetStopControlsDialog()
                    requestStop()
                },
                onDismiss = viewModel::closeSetStopControlsDialog,
            )
        }

    }
}
