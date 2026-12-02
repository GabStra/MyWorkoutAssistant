package com.gabstra.myworkoutassistant.screens

import android.annotation.SuppressLint
import android.content.Context
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.navigation.NavController
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.ProgressionInfo
import com.gabstra.myworkoutassistant.composables.calculateWorkoutProgression
import com.gabstra.myworkoutassistant.composables.ProgressionSectionContent
import com.gabstra.myworkoutassistant.composables.WearPrimaryButton
import com.gabstra.myworkoutassistant.composables.WorkoutPagerHeaderReservedHeight
import com.gabstra.myworkoutassistant.composables.rememberWearCoroutineScope
import com.gabstra.myworkoutassistant.data.AppViewModel
import com.gabstra.myworkoutassistant.data.ExternalHeartRateDeviceController
import com.gabstra.myworkoutassistant.data.HapticsViewModel
import com.gabstra.myworkoutassistant.data.Screen
import com.gabstra.myworkoutassistant.data.SensorDataViewModel
import com.gabstra.myworkoutassistant.data.cancelWorkoutInProgressNotification
import com.gabstra.myworkoutassistant.data.verticalColumnScrollbar
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.asNumeral
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.workout.state.WorkoutState
import com.gabstra.myworkoutassistant.shared.workout.completion.CompletionPushState
import com.gabstra.myworkoutassistant.shared.workout.completion.matchesSession
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Duration
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.util.Calendar
import java.util.UUID

@SuppressLint("DefaultLocale")
@OptIn(ExperimentalFoundationApi::class)
@Composable
fun WorkoutCompleteScreen(
    navController: NavController,
    viewModel: AppViewModel,
    state : WorkoutState.Completed,
    hrViewModel: SensorDataViewModel,
    hapticsViewModel: HapticsViewModel,
    externalHeartRateControllers: List<ExternalHeartRateDeviceController>
){
    val showNextDialog by viewModel.isCustomDialogOpen.collectAsState()
    val workout by viewModel.selectedWorkout
    val context = LocalContext.current

    var progressionDataCalculated by remember { mutableStateOf(false) }
    var progressionIsEmpty by remember { mutableStateOf<Boolean?>(null) }
    var progressionFallbackAvailable by remember { mutableStateOf(false) }
    var progressionInfos by remember { mutableStateOf<List<ProgressionInfo>?>(null) }
    var completionSyncInitiated by remember { mutableStateOf(false) }
    // True only once this session's exact completion row is confirmed in durable storage.
    var completionDurablyPersisted by remember { mutableStateOf(false) }
    var completionCleanupDone by remember { mutableStateOf(false) }
    var recap by remember { mutableStateOf<StructuredWorkoutRecap?>(null) }
    // Anchor the recap to the session's completion timestamp, not to whenever this
    // screen first composes. The fallback duration then matches the workout duration.
    val completionTime = remember(state.startWorkoutTime, state.endWorkoutTime) {
        state.endWorkoutTime
    }
    val provisionalElapsedSeconds = remember(state.startWorkoutTime, completionTime) {
        Duration.between(state.startWorkoutTime, completionTime).seconds.coerceAtLeast(0L).toInt()
    }
    val distanceUnit = viewModel.workoutStore.distanceUnit

    val scope = rememberWearCoroutineScope()

    // The shared view model owns the single completion attempt for this session. The
    // screen never infers "settled" from its own callback: an older attempt cannot mark a
    // newer one settled, and a duplicate request while one is running is dropped there.
    val completionPushState by viewModel.completionPushState.collectAsState()
    val completionStateForSession = completionPushState
        .takeIf { it.matchesSession(state.startWorkoutTime) }
    val completionPushSettled = completionStateForSession is CompletionPushState.Succeeded
    val completionPushFailed = completionStateForSession is CompletionPushState.Failed
    val succeededHistoryId = (completionStateForSession as? CompletionPushState.Succeeded)?.historyId

    fun completionExitIsSafe(): Boolean = workoutCompletionExitIsSafe(
        persistenceVerified = completionDurablyPersisted,
        pushSettled = completionPushSettled,
    )

    fun applyCompletionRecap(history: WorkoutHistory) {
        if (recap == null) {
            recap = buildCompletionRecap(
                viewModel = viewModel,
                state = state,
                history = history,
                now = completionTime,
            )
        }
    }

    fun markCompletionDurablyPersisted() {
        if (completionDurablyPersisted) return
        completionDurablyPersisted = true
        if (!completionCleanupDone) {
            completionCleanupDone = true
            // The shared push already removed the recoverable record on success. These
            // calls are idempotent and also clear the in-memory record/checkpoint when the
            // row was persisted before this screen composed.
            viewModel.clearRecoveryCheckpoint()
            viewModel.deleteWorkoutRecord()
            viewModel.flushWorkoutSync()
        }
    }

    fun verifyDurableCompletion(expectedHistoryId: UUID) {
        if (completionDurablyPersisted) return
        scope.launch {
            // The push already committed before publishing success; the readback is an
            // independent durability check. Retry a few times so a transient DB error does
            // not strand the user, but never treat a missing row as success.
            repeat(COMPLETION_VERIFY_ATTEMPTS) { attempt ->
                val persisted = try {
                    withContext(Dispatchers.IO) {
                        findDurablyPersistedCompletion(
                            context = context,
                            startWorkoutTime = state.startWorkoutTime,
                            workoutGlobalId = workout.globalId,
                            expectedHistoryId = expectedHistoryId,
                        )
                    }
                } catch (exception: Exception) {
                    android.util.Log.e(
                        "WorkoutSync",
                        "SYNC_TRACE event=completion_verify side=wear result=error",
                        exception,
                    )
                    null
                }
                if (persisted != null) {
                    applyCompletionRecap(persisted)
                    markCompletionDurablyPersisted()
                    return@launch
                }
                if (attempt < COMPLETION_VERIFY_ATTEMPTS - 1) {
                    delay(COMPLETION_VERIFY_RETRY_DELAY_MS)
                }
            }
        }
    }

    fun requestCompletionPush(preferredHistoryId: UUID? = null) {
        // Single-flight in the shared view model: this call attaches to an active attempt,
        // reuses the session row for a retry, and is a no-op once this session succeeded.
        viewModel.pushAndStoreWorkoutData(
            isDone = true,
            context = context,
            forceNotSend = false,
            endReason = viewModel.resolveCompletionEndReasonForPersistence(),
            preferredHistoryId = preferredHistoryId,
        )
    }

    fun returnToWorkoutSelection() {
        // Never navigate while the completion push may still be running or before the
        // session row is confirmed durable: either condition makes the exit unsafe.
        if (!completionExitIsSafe()) return
        hapticsViewModel.doGentleVibration()
        // The push has settled, so clearing the process-wide completion signal can no
        // longer be overwritten by a job that outlives this navigation.
        viewModel.clearCompletionPushCompleted()
        scope.launch { viewModel.flushWorkoutSync() }
        navController.navigate(Screen.WorkoutSelection.route) {
            popUpTo(0) { inclusive = true }
        }
        viewModel.closeCustomDialog()
    }

    // Run completion persistence immediately so next app launch does not show recovery.
    LaunchedEffect(Unit) {
        if (!completionSyncInitiated) {
            completionSyncInitiated = true

            hrViewModel.stopMeasuringHeartRate()
            if (workout.usesExternalHeartRateDevice) {
                externalHeartRateControllers.forEach { it.disconnectFromDevice() }
            }
            cancelWorkoutInProgressNotification(context)

            val prefs = context.getSharedPreferences("workout_state", Context.MODE_PRIVATE)
            prefs.edit { putBoolean("isWorkoutInProgress", false) }

            // The final-set caller starts the completion push before this screen composes.
            // When a row already exists, adopt its id for any defensive push so a retry
            // upserts the same session instead of creating a second completed row.
            val localCompletion = viewModel.completedWorkoutHistoryForRecap()
                ?.takeIf { it.knownStartTimeOrNull() == state.startWorkoutTime }
            localCompletion?.let(::applyCompletionRecap)

            val persistedAtEntry = try {
                withContext(Dispatchers.IO) {
                    findDurablyPersistedCompletion(
                        context = context,
                        startWorkoutTime = state.startWorkoutTime,
                        workoutGlobalId = workout.globalId,
                    )
                }
            } catch (exception: Exception) {
                android.util.Log.e(
                    "WorkoutSync",
                    "SYNC_TRACE event=completion_verify side=wear result=error",
                    exception,
                )
                null
            }
            persistedAtEntry?.let(::applyCompletionRecap)

            if (completionStateForSession == null) {
                // No attempt has been registered for this session yet (defensive path).
                // Only the row bound to this session in memory is a trusted identity; the
                // second-based durable lookup above is proof of recap content only.
                requestCompletionPush(preferredHistoryId = localCompletion?.id)
            }
        }
    }

    // Defer UX-only side effects (haptics, sensors, notification) so they don't run on first frame.
    LaunchedEffect(Unit) {
        viewModel.setDimming(false)
        delay(500)
        hapticsViewModel.doShortImpulseWithBeep()
    }

    // Verify the exact row this session's successful attempt wrote. The push only reports
    // success after its DB transaction returns, so this readback guards against trusting
    // an unrelated or partial row: the id must be the one the attempt allocated.
    LaunchedEffect(succeededHistoryId, completionDurablyPersisted) {
        val historyId = succeededHistoryId ?: return@LaunchedEffect
        if (!completionDurablyPersisted) {
            viewModel.completedWorkoutHistoryForRecap()
                ?.takeIf { it.knownStartTimeOrNull() == state.startWorkoutTime }
                ?.let(::applyCompletionRecap)
            verifyDurableCompletion(historyId)
        }
    }

    // Progression is local but asynchronous. Keep the exit behind a short fallback timer so an
    // early tap cannot silently discard a comparison that is still being calculated. This timer
    // only starts once persistence is confirmed; an unconfirmed save has its own retry path.
    LaunchedEffect(completionDurablyPersisted, recap, progressionDataCalculated) {
        if (completionDurablyPersisted && recap != null && !progressionDataCalculated) {
            delay(PROGRESSION_FALLBACK_DELAY_MS)
            progressionFallbackAvailable = true
        }
    }

    // The comparison must keep calculating while the recap occupies the visible slot.
    // Previously the calculator lived in the progression display branch, so the recap
    // appearing disposed it and left the primary action stuck on the 4s "skip" fallback.
    LaunchedEffect(Unit) {
        viewModel.completionPushCompleted.first { it }
        val infos = calculateWorkoutProgression(viewModel)
        progressionInfos = infos
        if (!progressionDataCalculated) {
            progressionDataCalculated = true
            progressionIsEmpty = infos.isEmpty()
        }
    }

    val completionExitSafe = completionExitIsSafe()

    WorkoutCompleteScreenContent(
        workoutName = workout.name,
        progressionDataCalculated = progressionDataCalculated,
        progressionIsEmpty = progressionIsEmpty == true,
        progressionFallbackAvailable = progressionFallbackAvailable,
        recap = recap,
        distanceUnit = distanceUnit,
        persistenceSettledAndVerified = completionExitSafe,
        // Retry is only honest after a conclusively failed, settled attempt. While the
        // push is running (or succeeded but not yet read back) no second write is offered.
        retrySaveAvailable = completionPushFailed,
        provisionalElapsedSeconds = provisionalElapsedSeconds,
        onDoneClick = ::returnToWorkoutSelection,
        onRetrySaveClick = { requestCompletionPush() },
        progressionContent = {
            ProgressionSectionContent(
                modifier = Modifier.weight(1f),
                progressionData = progressionInfos,
                showLoading = progressionInfos == null,
            )
        }
    )

    CustomDialogYesOnLongPress(
        // While the save is unconfirmed the only honest action is to keep trying, so the
        // return prompt is not surfaced. The initial prompt request stays queued and appears
        // once the exit is safe.
        show = showNextDialog && completionExitSafe,
        title = stringResource(R.string.wear_workout_complete),
        message = stringResource(R.string.wear_workout_complete_return_prompt),
        handleYesClick = ::returnToWorkoutSelection,
        handleNoClick = {
            viewModel.closeCustomDialog()
            hapticsViewModel.doGentleVibration()
        },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = {
            viewModel.closeCustomDialog()
        },
        onVisibilityChange = { isVisible ->
            if (isVisible) {
                viewModel.setDimming(false)
            } else {
                viewModel.reEvaluateDimmingForCurrentState()
            }
        }
    )
}

/**
 * Reads the completion row back from the active profile database.
 *
 * Room stores [LocalDateTime] as UTC epoch seconds, so the persisted start time is
 * truncated to whole seconds; the comparison therefore uses epoch seconds and not
 * [LocalDateTime.equals]. A row counts only when it is already marked done, belongs to the
 * same workout, and starts in the expected second. Without the workout check a different
 * workout's session that started in the same second could be adopted as this one.
 */
private suspend fun findDurablyPersistedCompletion(
    context: Context,
    startWorkoutTime: LocalDateTime,
    workoutGlobalId: UUID,
    expectedHistoryId: UUID? = null,
): WorkoutHistory? {
    val dao = AppDatabase.getDatabase(context).workoutHistoryDao()
    val expectedStartEpochSecond = startWorkoutTime.toEpochSecond(ZoneOffset.UTC)
    if (expectedHistoryId != null) {
        // The successful attempt allocated this exact id; any other done row (for example a
        // sync from another device) must not be accepted as proof of this session's save.
        val exact = dao.getWorkoutHistoryById(expectedHistoryId) ?: return null
        return exact.takeIf {
            isDurableCompletionRow(it, workoutGlobalId, expectedStartEpochSecond)
        }
    }
    for (entry in dao.getWorkoutHistoryIndex()) {
        if (!entry.isDone) continue
        if (entry.startTime.toEpochSecond(ZoneOffset.UTC) != expectedStartEpochSecond) continue
        val candidate = dao.getWorkoutHistoryById(entry.id) ?: continue
        if (isDurableCompletionRow(candidate, workoutGlobalId, expectedStartEpochSecond)) {
            return candidate
        }
    }
    return null
}

/**
 * True when [candidate] is the durable completion of the session described by
 * [workoutGlobalId] and [expectedStartEpochSecond].
 */
internal fun isDurableCompletionRow(
    candidate: WorkoutHistory,
    workoutGlobalId: UUID,
    expectedStartEpochSecond: Long,
): Boolean =
    candidate.isDone &&
        candidate.globalId == workoutGlobalId &&
        candidate.startTime.toEpochSecond(ZoneOffset.UTC) == expectedStartEpochSecond

/** Builds the recap from the session row the completion push just stored. */
private fun buildCompletionRecap(
    viewModel: AppViewModel,
    state: WorkoutState.Completed,
    history: WorkoutHistory?,
    now: LocalDateTime,
): StructuredWorkoutRecap {
    val store = viewModel.workoutStore
    return buildStructuredWorkoutRecap(
        history = history,
        startWorkoutTime = state.startWorkoutTime,
        weightKg = store.weightKg,
        ageYears = Calendar.getInstance().get(Calendar.YEAR) - store.birthDateYear,
        female = store.sex,
        vo2MaxMlKgMin = store.estimatedVo2MaxMlKgMin,
        measuredMaxHeartRate = store.measuredMaxHeartRate,
        restingHeartRate = store.restingHeartRate,
        now = now,
    ).copy(totalSessionKcal = viewModel.structuredSessionCaloriesOrNull())
}

@Composable
internal fun WorkoutCompleteScreenContent(
    workoutName: String,
    progressionDataCalculated: Boolean,
    progressionIsEmpty: Boolean,
    progressionFallbackAvailable: Boolean = false,
    recap: StructuredWorkoutRecap? = null,
    distanceUnit: DistanceUnit = DistanceUnit.KILOMETERS,
    persistenceSettledAndVerified: Boolean = false,
    retrySaveAvailable: Boolean = false,
    provisionalElapsedSeconds: Int? = null,
    onDoneClick: () -> Unit,
    onRetrySaveClick: () -> Unit = {},
    progressionContent: @Composable ColumnScope.() -> Unit
) {
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        // Watch 4-class round displays report ~198dp. Drive compact layout from the real
        // constraints (not only the window configuration) so previews, tests and split
        // layouts all use the same safe geometry.
        val compact = maxWidth <= 210.dp || maxHeight <= 210.dp ||
            LocalDensity.current.fontScale > 1.1f
        val headerStyle = MaterialTheme.typography.bodyExtraSmall
        var recapAcknowledged by remember { mutableStateOf(false) }
        val showingRecap = recap != null && (progressionIsEmpty || !recapAcknowledged)
        val primaryAction = resolveWorkoutCompletionPrimaryAction(
            persistenceSettledAndVerified = persistenceSettledAndVerified,
            retrySaveAvailable = retrySaveAvailable,
            recapAvailable = recap != null,
            progressionDataCalculated = progressionDataCalculated,
            progressionIsEmpty = progressionIsEmpty,
            showingRecap = showingRecap,
            progressionFallbackAvailable = progressionFallbackAvailable,
        )

        Column(
            verticalArrangement = Arrangement.SpaceBetween,
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 6.dp)
                .padding(
                    top = WorkoutPagerHeaderReservedHeight + 2.5.dp,
                    bottom = 12.dp,
                )
        ) {
            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    text = stringResource(R.string.wear_completed_label),
                    textAlign = TextAlign.Center,
                    style = headerStyle,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )

                // Until the persisted recap arrives, keep a compact, immediately useful
                // header instead of leaving the page looking empty behind a spinner.
                if (recap == null) {
                    provisionalElapsedSeconds?.let { elapsedSeconds ->
                        Text(
                            text = formatRecapElapsedSeconds(elapsedSeconds),
                            style = MaterialTheme.typography.titleMedium,
                            textAlign = TextAlign.Center,
                        )
                    }
                    Text(
                        text = workoutName,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 20.dp, vertical = 1.dp),
                        style = MaterialTheme.typography.bodySmall,
                        textAlign = TextAlign.Center,
                        maxLines = if (compact) 1 else 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                if (recap == null && !persistenceSettledAndVerified) {
                    // Honest, non-success status while the completion row is not confirmed
                    // durable. The pinned action below is the accessible retry when needed.
                    // (A verified session always builds a recap; this branch never hides it.)
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            modifier = Modifier.testTag("workoutCompletionStatus"),
                            text = stringResource(
                                if (retrySaveAvailable) {
                                    R.string.wear_completion_save_pending
                                } else {
                                    R.string.wear_completion_saving
                                }
                            ),
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                } else if (recap != null && (progressionIsEmpty || showingRecap)) {
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        contentAlignment = Alignment.Center,
                    ) {
                        WorkoutRecapStatsBlock(
                            workoutName = workoutName,
                            recap = recap,
                            distanceUnit = distanceUnit,
                            compact = compact,
                            modifier = Modifier.fillMaxSize(),
                        )
                    }
                } else {
                    // Kept as a direct Column child so the progression section's weight
                    // modifier still owns the remaining height.
                    progressionContent()
                }
            }

            // Keep the single primary action pinned outside scrollable content: on a
            // 198dp round display the old in-column button was clipped by the bottom
            // curve or pushed off-screen by a long workout name.
            WearPrimaryButton(
                modifier = Modifier
                    .align(Alignment.CenterHorizontally)
                    // Cap the width first so the button stays inside the round bottom curve;
                    // 198dp round screens get a slightly narrower pill so its lower
                    // shoulders stay inside the mask; larger screens use the full cap.
                    .widthIn(max = 150.dp)
                    .fillMaxWidth(if (compact) 0.86f else 1f)
                    .testTag("workoutCompletionPrimaryAction"),
                text = stringResource(
                    when (primaryAction.action) {
                        WorkoutCompletionPrimaryAction.Saving ->
                            R.string.wear_completion_saving
                        WorkoutCompletionPrimaryAction.RetrySave ->
                            R.string.wear_completion_retry_save
                        WorkoutCompletionPrimaryAction.LoadingComparison ->
                            R.string.wear_completion_loading_comparison
                        WorkoutCompletionPrimaryAction.SkipComparison ->
                            R.string.wear_completion_skip_comparison
                        WorkoutCompletionPrimaryAction.Next -> R.string.page_nav_cd_next
                        WorkoutCompletionPrimaryAction.Done -> R.string.wear_done
                    }
                ),
                enabled = primaryAction.enabled,
                onClick = {
                    when (primaryAction.action) {
                        WorkoutCompletionPrimaryAction.Next -> recapAcknowledged = true
                        WorkoutCompletionPrimaryAction.RetrySave -> onRetrySaveClick()
                        WorkoutCompletionPrimaryAction.SkipComparison,
                        WorkoutCompletionPrimaryAction.Done -> onDoneClick()
                        WorkoutCompletionPrimaryAction.Saving,
                        WorkoutCompletionPrimaryAction.LoadingComparison -> Unit
                    }
                },
            )
        }
    }
}

internal const val PROGRESSION_FALLBACK_DELAY_MS = 4_000L

/** Bounded readback attempts after a successful completion push. */
private const val COMPLETION_VERIFY_ATTEMPTS = 5
private const val COMPLETION_VERIFY_RETRY_DELAY_MS = 300L

@Preview(
    name = "Completed - no progression [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - no progression [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun EmptyWorkoutCompleteScreenPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            WorkoutCompleteScreenContent(
                workoutName = "Push Day",
                progressionDataCalculated = true,
                progressionIsEmpty = true,
                persistenceSettledAndVerified = true,
                onDoneClick = {},
                progressionContent = {},
            )
        }
    }
}

@Preview(
    name = "Completed - recap stats [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - recap stats [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun RecapWorkoutCompleteScreenPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            WorkoutCompleteScreenContent(
                workoutName = "Push Day",
                progressionDataCalculated = true,
                progressionIsEmpty = true,
                recap = StructuredWorkoutRecap(
                    elapsedSeconds = 3_134,
                    estimatedKcal = 286,
                    totalDistanceMeters = 4_320.0,
                    averageHeartRateBpm = 128,
                ),
                distanceUnit = DistanceUnit.KILOMETERS,
                persistenceSettledAndVerified = true,
                onDoneClick = {},
                progressionContent = {},
            )
        }
    }
}

/**
 * Preview-only rendering of the real [WorkoutCompleteScreenContent] for the completion
 * action states that the recap/progression previews do not exercise.
 *
 * Every state is selected exclusively through the production state arguments; this wrapper
 * never redraws the screen. [previewCompletionRecap] keeps the recap-bearing loading and skip
 * states on the same fixed fixture values as the existing recap preview.
 */
@Composable
private fun CompletionActionPreviewScaffold(
    progressionDataCalculated: Boolean,
    progressionIsEmpty: Boolean,
    recap: StructuredWorkoutRecap?,
    persistenceSettledAndVerified: Boolean,
    retrySaveAvailable: Boolean = false,
    progressionFallbackAvailable: Boolean = false,
    provisionalElapsedSeconds: Int? = null,
    progressionContent: @Composable ColumnScope.() -> Unit = {},
) {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            WorkoutCompleteScreenContent(
                workoutName = "Push Day",
                progressionDataCalculated = progressionDataCalculated,
                progressionIsEmpty = progressionIsEmpty,
                progressionFallbackAvailable = progressionFallbackAvailable,
                recap = recap,
                distanceUnit = DistanceUnit.KILOMETERS,
                persistenceSettledAndVerified = persistenceSettledAndVerified,
                retrySaveAvailable = retrySaveAvailable,
                provisionalElapsedSeconds = provisionalElapsedSeconds,
                onDoneClick = {},
                onRetrySaveClick = {},
                progressionContent = progressionContent,
            )
        }
    }
}

private fun previewCompletionRecap() = StructuredWorkoutRecap(
    elapsedSeconds = 3_134,
    estimatedKcal = 286,
    totalDistanceMeters = 4_320.0,
    averageHeartRateBpm = 128,
)

private fun previewProgressionData() = listOf(
    ProgressionInfo("Bench Press", Ternary.ABOVE),
    ProgressionInfo("Shoulder Press", Ternary.EQUAL),
    ProgressionInfo("Triceps Extension", Ternary.BELOW),
)

@Preview(
    name = "Completed - saving [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - saving [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun SavingWorkoutCompleteScreenPreview() {
    CompletionActionPreviewScaffold(
        progressionDataCalculated = false,
        progressionIsEmpty = false,
        recap = null,
        persistenceSettledAndVerified = false,
        provisionalElapsedSeconds = 3_134,
    )
}

@Preview(
    name = "Completed - retry save [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - retry save [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun RetrySaveWorkoutCompleteScreenPreview() {
    CompletionActionPreviewScaffold(
        progressionDataCalculated = false,
        progressionIsEmpty = false,
        recap = null,
        persistenceSettledAndVerified = false,
        retrySaveAvailable = true,
        provisionalElapsedSeconds = 3_134,
    )
}

@Preview(
    name = "Completed - loading comparison [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - loading comparison [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun LoadingComparisonWorkoutCompleteScreenPreview() {
    CompletionActionPreviewScaffold(
        progressionDataCalculated = false,
        progressionIsEmpty = false,
        recap = previewCompletionRecap(),
        persistenceSettledAndVerified = true,
    )
}

@Preview(
    name = "Completed - skip comparison [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - skip comparison [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun SkipComparisonWorkoutCompleteScreenPreview() {
    CompletionActionPreviewScaffold(
        progressionDataCalculated = false,
        progressionIsEmpty = false,
        recap = previewCompletionRecap(),
        persistenceSettledAndVerified = true,
        progressionFallbackAvailable = true,
    )
}

@Preview(
    name = "Completed - next [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - next [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun NextWorkoutCompleteScreenPreview() {
    // Verified, settled, recap-bearing session with a populated comparison: the production
    // resolver exposes Next until the recap is acknowledged. Supplying the real progression
    // content keeps the follow-up view (after Next) faithful to the live screen.
    CompletionActionPreviewScaffold(
        progressionDataCalculated = true,
        progressionIsEmpty = false,
        recap = previewCompletionRecap(),
        persistenceSettledAndVerified = true,
        progressionContent = {
            ProgressionSectionContent(
                modifier = Modifier.weight(1f),
                progressionData = previewProgressionData(),
            )
        },
    )
}

/**
 * Recap shown in the center slot when there is no progression data.
 *
 * The whole block scrolls inside its weighted slot, so a long workout name and up
 * to five stat rows stay readable on a 198dp Watch 4 while the primary button
 * remains pinned below.
 */
@Composable
private fun WorkoutRecapStatsBlock(
    workoutName: String,
    recap: StructuredWorkoutRecap,
    distanceUnit: DistanceUnit,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val scrollState = rememberScrollState()
    val labelStyle = MaterialTheme.typography.bodyExtraSmall
    // The stats block is full-width, but on 198dp round displays its right edge falls
    // outside the visible circle near the top of the block. Inset the scrollbar so the
    // whole track/thumb stays inside the round mask instead of being clipped.
    val scrollbarEndPaddingPx = with(LocalDensity.current) { 14.dp.toPx() }
    Column(
        modifier = modifier
            .verticalColumnScrollbar(
                scrollState = scrollState,
                endPadding = scrollbarEndPaddingPx,
            )
            .verticalScroll(scrollState)
            .testTag("workoutRecapStats"),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(if (compact) 1.dp else 2.dp),
    ) {
        Text(
            text = workoutName,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp),
            style = if (compact) {
                MaterialTheme.typography.titleMedium
            } else {
                MaterialTheme.typography.titleLarge
            },
            textAlign = TextAlign.Center,
            maxLines = if (compact) 2 else 3,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = stringResource(R.string.wear_recap_time),
            style = labelStyle,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Text(
            modifier = Modifier.testTag("workoutRecapTime"),
            text = formatRecapElapsedSeconds(recap.elapsedSeconds),
            style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
            color = MaterialTheme.colorScheme.primary,
        )
        recap.estimatedKcal?.let { kcal ->
            WorkoutRecapStatRow(
                label = stringResource(R.string.wear_recap_active_calories),
                value = stringResource(R.string.wear_recap_calories_value, kcal),
                compact = compact,
            )
        }
        recap.totalSessionKcal?.let { kcal ->
            WorkoutRecapStatRow(
                label = stringResource(R.string.wear_recap_total_calories),
                value = stringResource(R.string.wear_recap_calories_value, kcal),
                compact = compact,
            )
        }
        recap.totalDistanceMeters?.let { meters ->
            WorkoutRecapStatRow(
                label = stringResource(R.string.wear_recap_distance),
                value = formatRecapDistance(meters, distanceUnit),
                compact = compact,
            )
        }
        recap.averageHeartRateBpm?.let { bpm ->
            WorkoutRecapStatRow(
                label = stringResource(R.string.wear_recap_average_heart_rate),
                value = "$bpm bpm",
                compact = compact,
            )
        }
    }
}

/** One label/value row with a stable value column; never stacks and never clips. */
@Composable
private fun WorkoutRecapStatRow(
    label: String,
    value: String,
    compact: Boolean,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(
                horizontal = if (compact) 18.dp else 34.dp,
                vertical = if (compact) 0.5.dp else 1.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            modifier = Modifier.weight(1f),
            text = label,
            style = MaterialTheme.typography.bodyExtraSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            // One line fits every current locale on the compact 40mm row; wrapping is a
            // readable fallback for longer translations instead of truncating the label.
            maxLines = if (compact) 2 else 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = value,
            style = MaterialTheme.typography.bodySmall.asNumeral(),
            textAlign = TextAlign.End,
            maxLines = 1,
        )
    }
}

@Preview(
    name = "Completed - with progression [Watch4 40mm]",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Preview(
    name = "Completed - with progression [Watch7 44mm]",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
    backgroundColor = 0xFF000000,
)
@Composable
private fun PopulatedWorkoutCompleteScreenPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            WorkoutCompleteScreenContent(
                workoutName = "Push Day",
                progressionDataCalculated = true,
                progressionIsEmpty = false,
                persistenceSettledAndVerified = true,
                onDoneClick = {},
                progressionContent = {
                    ProgressionSectionContent(
                        modifier = Modifier.weight(1f),
                        progressionData = previewProgressionData(),
                    )
                }
            )
        }
    }
}
