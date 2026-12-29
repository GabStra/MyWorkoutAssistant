package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.SeparatedText
import android.annotation.SuppressLint
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent
import com.gabstra.myworkoutassistant.ui.theme.errorContent
import com.gabstra.myworkoutassistant.composables.styledMetricSuffixes
import android.util.Log
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import androidx.compose.ui.tooling.preview.Preview
import androidx.health.connect.client.HealthConnectClient
import androidx.lifecycle.viewModelScope
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.calculateKiloCaloriesBurned
import com.gabstra.myworkoutassistant.composables.AppDropdownMenu
import com.gabstra.myworkoutassistant.composables.AppDropdownMenuItem
import com.gabstra.myworkoutassistant.composables.ContentTitle
import com.gabstra.myworkoutassistant.composables.ExpandableContainer
import com.gabstra.myworkoutassistant.composables.ExerciseHistoryRenderer
import com.gabstra.myworkoutassistant.composables.HeartRateSessionCard
import com.gabstra.myworkoutassistant.composables.CyclingPowerHistoryCard
import com.gabstra.myworkoutassistant.shared.cycling.ftpAssessment
import com.gabstra.myworkoutassistant.cycling.cyclingPowerExerciseAverages
import com.gabstra.myworkoutassistant.composables.HistoryGraphEmptyState
import com.gabstra.myworkoutassistant.composables.HistoryGraphTabColumn
import com.gabstra.myworkoutassistant.composables.HistoryFiltersBlock
import com.gabstra.myworkoutassistant.composables.HistoryNavigationCard
import com.gabstra.myworkoutassistant.composables.HistorySetsTabColumn
import com.gabstra.myworkoutassistant.composables.historyExerciseDisplayName
import com.gabstra.myworkoutassistant.composables.workoutHistoryDateTimeLabel
import com.gabstra.myworkoutassistant.composables.PrimarySurface
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.RangeDropdown
import com.gabstra.myworkoutassistant.composables.RunningRouteMap
import com.gabstra.myworkoutassistant.composables.ScrollableTextColumn
import com.gabstra.myworkoutassistant.composables.StandardChart
import com.gabstra.myworkoutassistant.composables.SupersetRenderer
import com.gabstra.myworkoutassistant.composables.SupersetSetHistoriesRenderer
import com.gabstra.myworkoutassistant.composables.TargetHrProgressSection
import com.gabstra.myworkoutassistant.composables.formatRestHistoryDisplayLine
import com.gabstra.myworkoutassistant.composables.historyExerciseNameTextStyle
import com.gabstra.myworkoutassistant.composables.historyDisplayLabel
import com.gabstra.myworkoutassistant.composables.labelRes
import com.gabstra.myworkoutassistant.composables.rememberHistoryFilterRangeSelection
import com.gabstra.myworkoutassistant.composables.rememberMinimumLoadingVisibility
import com.gabstra.myworkoutassistant.heart_rate.HeartRateSessionAnalysis
import com.gabstra.myworkoutassistant.heart_rate.analyzeHeartRateSession
import kotlin.math.roundToInt
import com.gabstra.myworkoutassistant.heart_rate.alignedHeartRateTimes
import com.gabstra.myworkoutassistant.heart_rate.buildExtraHeartRateSeries
import com.gabstra.myworkoutassistant.heart_rate.heartRateTimesForOfRecord
import com.gabstra.myworkoutassistant.heart_rate.secondsInHeartRateRange
import com.gabstra.myworkoutassistant.heart_rate.timeWeightedAverage
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.ui.theme.inactiveItemContent
import com.gabstra.myworkoutassistant.shared.FilterRange
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.utils.HydrationEstimation
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.RestHistoryDao
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.workout.presentation.prescriptionDisplayLabel
import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import com.gabstra.myworkoutassistant.shared.historiesForSession
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.workout.history.WorkoutHistoryDateCorrectionService
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutRecord
import com.gabstra.myworkoutassistant.shared.WorkoutRecordDao
import com.gabstra.myworkoutassistant.shared.running.DistanceUnit
import com.gabstra.myworkoutassistant.shared.running.RunningResult
import com.gabstra.myworkoutassistant.shared.running.RunningRoutePoint
import com.gabstra.myworkoutassistant.shared.filterBy
import com.gabstra.myworkoutassistant.shared.formatNumber
import com.gabstra.myworkoutassistant.shared.getHeartRateFromPercentage
import com.gabstra.myworkoutassistant.shared.getNewSetFromRestHistory
import com.gabstra.myworkoutassistant.shared.getNewSetFromSetHistory
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.utils.averageValidHeartRateOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.SessionTimelineItem
import com.gabstra.myworkoutassistant.shared.workout.history.WorkoutHistoryLayoutItem
import com.gabstra.myworkoutassistant.shared.workout.history.buildWorkoutHistoryLayout
import com.gabstra.myworkoutassistant.shared.workout.history.mergeSessionTimeline
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.completedWorkoutEndDisplayLabel
import com.gabstra.myworkoutassistant.shared.workout.model.resolveWorkoutSessionStatus
import com.gabstra.myworkoutassistant.shared.workout.model.workoutSessionDisplayLabel
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.patrykandpatrick.vico.compose.cartesian.data.CartesianChartModel
import com.patrykandpatrick.vico.compose.cartesian.data.CartesianValueFormatter
import com.patrykandpatrick.vico.compose.cartesian.data.LineCartesianLayerModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import android.widget.Toast
import java.time.Instant
import java.time.Duration
import java.time.format.DateTimeFormatter
import java.time.ZoneId
import java.time.LocalDate
import java.time.ZoneOffset
import java.util.Calendar
import java.util.UUID

private const val WORKOUT_HISTORY_SCREEN_LOG_TAG = "WorkoutHistoryScreen"

private data class LoadedWorkoutHistoryContent(
    val heartRateAnalysis: HeartRateSessionAnalysis?,
    val setHistoriesByExerciseId: Map<UUID, List<SetHistory>>,
    val restHistories: List<RestHistory>,
    val kiloCaloriesBurned: Double,
)

private data class TargetHeartRateProgress(
    val counter: Int,
    val total: Int,
)

private fun WorkoutHistoryLayoutItem.setsTabHistoryItemKey(): Any = when (this) {
    is WorkoutHistoryLayoutItem.ExerciseSection -> "exercise:$exerciseId"
    is WorkoutHistoryLayoutItem.SupersetSection -> "superset:$supersetId"
    is WorkoutHistoryLayoutItem.RestSection -> "rest:$restComponentId:${history.id}"
}

@Composable
private fun RestBetweenWorkoutComponentsBlock(
    history: RestHistory
) {
    PrimarySurface {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = formatRestHistoryDisplayLine(
                    history = history,
                    resources = LocalContext.current.resources,
                ),
                style = MaterialTheme.typography.bodyLarge,
                color = MaterialTheme.colorScheme.onSurface
            )
        }
    }
}

@Composable
fun Menu(
    modifier: Modifier,
    onDeleteHistory: () -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }

    Box(
        modifier = modifier.wrapContentSize(Alignment.TopEnd)
    ) {
        IconButton(onClick = { expanded = !expanded }) {
            Icon(
                imageVector = Icons.Default.MoreVert,
                contentDescription = stringResource(R.string.history_more_cd)
            )
        }

        AppDropdownMenu(
            expanded = expanded,
            onDismissRequest = { expanded = false }
        ) {
            AppDropdownMenuItem(
                text = { Text(stringResource(R.string.history_delete_selected)) },
                onClick = {
                    onDeleteHistory()
                    expanded = false
                }
            )
        }
    }
}

@SuppressLint("UnusedMaterial3ScaffoldPaddingParameter")
@OptIn(
    ExperimentalMaterial3Api::class,
    ExperimentalFoundationApi::class
)
@Composable
fun WorkoutHistoryScreen(
    appViewModel: AppViewModel,
    healthConnectClient: HealthConnectClient,
    workoutHistoryDao: WorkoutHistoryDao,
    workoutRecordDao: WorkoutRecordDao,
    workoutHistoryId: UUID? = null,
    setHistoryDao: SetHistoryDao,
    restHistoryDao: RestHistoryDao,
    workout: Workout,
    selectedHistoryMode: Int = 0,
    historyFilterRange: FilterRange? = null,
    prescriptionFilter: UUID? = null,
    onPrescriptionFilterChange: (UUID?) -> Unit = {},
    onHistoryFilterRangeChange: ((FilterRange) -> Unit)? = null,
    isHistoryFiltersExpanded: Boolean,
    onHistoryFiltersExpandedChange: (Boolean) -> Unit,
    onGoBack: () -> Unit,
    isActive: Boolean = true,
    onSelectedWorkoutHistoryIdChanged: (UUID?) -> Unit = {},
    onVisibleWorkoutHistoryIdsChanged: (Set<UUID>) -> Unit = {},
) {

    val context = LocalContext.current
    val resources = LocalResources.current
    var isChartInteractionActive by remember { mutableStateOf(false) }

    val currentLocale = LocalLocale.current.platformLocale
    val userAge by appViewModel.userAge
    val measuredMaxHeartRate = appViewModel.workoutStore.measuredMaxHeartRate
    val restingHeartRate = appViewModel.workoutStore.restingHeartRate

    val dateFormatter = remember(currentLocale) {
        DateTimeFormatter.ofPattern("dd/MM/yy", currentLocale)
    }

    val timeFormatter = remember(currentLocale) {
        DateTimeFormatter.ofPattern("HH:mm", currentLocale)
    }

    val (selectedRange, onHistoryRangeSelected) = rememberHistoryFilterRangeSelection(
        historyFilterRange = historyFilterRange,
        onHistoryFilterRangeChange = onHistoryFilterRangeChange,
    )

    var workoutHistories by remember { mutableStateOf(listOf<WorkoutHistory>()) }
    var workoutSessionStatuses by remember { mutableStateOf<Map<UUID, WorkoutSessionStatus>>(emptyMap()) }
    var workoutRecordsByHistoryId by remember { mutableStateOf<Map<UUID, WorkoutRecord>>(emptyMap()) }
    var hasLoadedWorkoutHistories by remember { mutableStateOf(false) }

    val historiesToShow = remember(workoutHistories, selectedRange, prescriptionFilter) {
        workoutHistories.filterBy(selectedRange)
            .filter { prescriptionFilter == null || it.globalId == prescriptionFilter }
    }

    LaunchedEffect(workoutHistories, prescriptionFilter, isActive, hasLoadedWorkoutHistories) {
        if (isActive && hasLoadedWorkoutHistories && prescriptionFilter != null &&
            workoutHistories.none { it.globalId == prescriptionFilter }) {
            onPrescriptionFilterChange(null)
        }
    }

    LaunchedEffect(historiesToShow, hasLoadedWorkoutHistories, isActive) {
        if (hasLoadedWorkoutHistories && isActive) {
            onVisibleWorkoutHistoryIdsChanged(historiesToShow.mapTo(linkedSetOf()) { it.id })
        }
    }

    var selectedWorkoutHistory by remember { mutableStateOf<WorkoutHistory?>(null) }
    var showImportedDateCorrectionPicker by remember { mutableStateOf(false) }
    var importedDateCorrectionProfileId by remember { mutableStateOf<String?>(null) }

    var setHistoriesByExerciseId by remember { mutableStateOf<Map<UUID, List<SetHistory>>>(emptyMap()) }

    var sessionRestHistories by remember { mutableStateOf<List<RestHistory>>(emptyList()) }

    var volumeEntryModel by remember { mutableStateOf<CartesianChartModel?>(null) }
    var durationEntryModel by remember { mutableStateOf<CartesianChartModel?>(null) }
    var workoutDurationEntryModel by remember { mutableStateOf<CartesianChartModel?>(null) }
    var heartRateAnalysis by remember { mutableStateOf<HeartRateSessionAnalysis?>(null) }

    var volumeMarkerTarget by remember { mutableStateOf<Pair<Int, Double>?>(null) }
    var durationMarkerTarget by remember { mutableStateOf<Pair<Int, Float>?>(null) }
    var workoutDurationMarkerTarget by remember { mutableStateOf<Pair<Int, Float>?>(null) }

    val horizontalAxisValueFormatter = remember(historiesToShow) {
        CartesianValueFormatter { _, value, _ ->
            if (value.toInt() < 0 || value.toInt() >= historiesToShow.size) return@CartesianValueFormatter "-"
            val currentWorkoutHistory = historiesToShow[value.toInt()]
            currentWorkoutHistory.date.format(dateFormatter)
        }
    }

    val volumeAxisValueFormatter = CartesianValueFormatter { _, value, _ ->
        formatNumber(value)
    }

    val durationAxisValueFormatter = CartesianValueFormatter { _, value, _ ->
        formatTime(value.toInt() / 1000)
    }

    val workoutDurationAxisValueFormatter = CartesianValueFormatter { _, value, _ ->
        formatTime(value.toInt())
    }

    var loadedSelectedWorkoutHistoryId by remember { mutableStateOf<UUID?>(null) }

    val workouts by appViewModel.workoutsFlow.collectAsState()
    val updateMessage by appViewModel.updateNotificationFlow.collectAsState(initial = null)
    val selectedHistoryWorkout = selectedWorkoutHistory?.let { history ->
        workouts.firstOrNull { it.id == history.workoutId && it.globalId == history.globalId }
    }
    val selectedWorkout = selectedHistoryWorkout ?: workout
    val supersetsById = remember(selectedWorkout) {
        selectedWorkout.workoutComponents.filterIsInstance<Superset>().associateBy { it.id }
    }

    val exerciseById = remember(workouts) {
        workouts.flatMap { workout ->
            workout.workoutComponents.filterIsInstance<Exercise>() +
                    workout.workoutComponents.filterIsInstance<Superset>().flatMap { it.exercises }
        }.associateBy { it.id }
    }

    var kiloCaloriesBurned by remember { mutableDoubleStateOf(0.0) }

    val volumes = remember { mutableListOf<Pair<Int, Double>>() }
    val durations = remember { mutableListOf<Pair<Int, Float>>() }
    val workoutDurations = remember { mutableListOf<Pair<Int, Float>>() }

    suspend fun setCharts(workoutHistories: List<WorkoutHistory>) {
        volumes.clear()
        durations.clear()
        workoutDurations.clear()

        volumeMarkerTarget = null
        durationMarkerTarget = null
        workoutDurationMarkerTarget = null

        if (workoutHistories.isEmpty()) return

        for (workoutHistory in workoutHistories) {
            val setHistories =
                setHistoryDao.getSetHistoriesByWorkoutHistoryId(workoutHistory.id)

            val validSetHistories = setHistories.filter { it.exerciseId != null }

            var volume = 0.0
            var duration = 0f

            for (setHistory in validSetHistories) {
                if (!exerciseById.containsKey(setHistory.exerciseId!!)) {
                    continue
                }

                val selectedExercise = exerciseById[setHistory.exerciseId!!]!!
                val equipment =
                    selectedExercise.equipmentId?.let { appViewModel.getEquipmentById(it) }

                if (setHistory.setData is WeightSetData) {
                    val setData = setHistory.setData as WeightSetData
                    volume += setData.calculateVolume()
                }

                if (setHistory.setData is BodyWeightSetData) {
                    val setData = setHistory.setData as BodyWeightSetData
                    volume += setData.calculateVolume()
                }

                if (setHistory.setData is TimedDurationSetData) {
                    val setData = setHistory.setData as TimedDurationSetData
                    duration += setData.startTimer - setData.endTimer
                }

                if (setHistory.setData is EnduranceSetData) {
                    val setData = setHistory.setData as EnduranceSetData
                    duration += setData.endTimer
                }
            }
            volumes.add(Pair(workoutHistories.indexOf(workoutHistory), volume))
            durations.add(Pair(workoutHistories.indexOf(workoutHistory), duration))
            workoutHistory.knownDurationSecondsOrNull()?.let { durationSeconds ->
                workoutDurations.add(
                    Pair(workoutHistories.indexOf(workoutHistory), durationSeconds.toFloat())
                )
            }
        }

        if (volumes.any { it.second != 0.0 }) {
            volumeEntryModel =
                CartesianChartModel(LineCartesianLayerModel.build {
                    series(volumes.map { it.first }, volumes.map { it.second })
                })
        }

        if (durations.any { it.second != 0f }) {
            durationEntryModel =
                CartesianChartModel(LineCartesianLayerModel.build {
                    series(durations.map { it.first }, durations.map { it.second })
                })
        }

        workoutDurationEntryModel = workoutDurations.takeIf { it.isNotEmpty() }?.let { knownDurations ->
            CartesianChartModel(LineCartesianLayerModel.build {
                series(knownDurations.map { it.first }, knownDurations.map { it.second })
            })
        }
    }

    LaunchedEffect(workout, workouts, updateMessage) {
        val wasLoaded = hasLoadedWorkoutHistories
        withContext(Dispatchers.IO) {
            val recordsByHistoryId = workoutRecordDao.getAll()
                .associateBy { workoutRecord -> workoutRecord.workoutHistoryId }
            workoutRecordsByHistoryId = recordsByHistoryId
            workoutHistories = workoutHistoryDao.historiesForSession(workout, workouts)
            workoutSessionStatuses = workoutHistories.mapNotNull { history ->
                runCatching {
                    history.id to resolveWorkoutSessionStatus(
                        workoutHistory = history,
                        workoutRecord = recordsByHistoryId[history.id]
                    )
                }.onFailure { e ->
                    Log.e(
                        WORKOUT_HISTORY_SCREEN_LOG_TAG,
                        "Invalid session state for history ${history.id}",
                        e
                    )
                }.getOrNull()
            }.toMap()

            if (workoutHistories.isEmpty()) {
                selectedWorkoutHistory = null
                loadedSelectedWorkoutHistoryId = null
                if (!wasLoaded) {
                    delay(500)
                }
                hasLoadedWorkoutHistories = true
                return@withContext
            }

            if (!wasLoaded) {
                delay(500)
            }
            hasLoadedWorkoutHistories = true
        }
    }

    LaunchedEffect(workoutHistoryId, historiesToShow, hasLoadedWorkoutHistories, isActive) {
        if (!hasLoadedWorkoutHistories || !isActive) return@LaunchedEffect
        selectedWorkoutHistory = historiesToShow.firstOrNull { it.id == workoutHistoryId }
            ?: historiesToShow.lastOrNull()
    }

    LaunchedEffect(
        showImportedDateCorrectionPicker,
        selectedWorkoutHistory?.id,
        selectedWorkoutHistory?.origin,
        selectedWorkoutHistory?.startTimeKnown,
    ) {
        if (showImportedDateCorrectionPicker &&
            (selectedWorkoutHistory?.origin != WorkoutHistoryOrigin.USER_IMPORTED ||
                selectedWorkoutHistory?.startTimeKnown != false)
        ) {
            showImportedDateCorrectionPicker = false
        }
    }

    LaunchedEffect(selectedWorkoutHistory, isActive) {
        if (!isActive) return@LaunchedEffect
        onSelectedWorkoutHistoryIdChanged(selectedWorkoutHistory?.id)
        val workoutHistory = selectedWorkoutHistory ?: run {
            loadedSelectedWorkoutHistoryId = null
            heartRateAnalysis = null
            return@LaunchedEffect
        }
        val selectedWorkoutHistoryId = workoutHistory.id

        val loadedContent = withContext(Dispatchers.IO) {
            val loadedHeartRateAnalysis = analyzeHeartRateSession(
                heartRateSeries = workoutHistory.heartBeatRecords,
                durationSeconds = workoutHistory.knownDurationSecondsOrNull() ?: 0,
                userAge = userAge,
                measuredMaxHeartRate = measuredMaxHeartRate,
                restingHeartRate = restingHeartRate,
                heartRateTimesMs = workoutHistory.heartRateTimesForOfRecord(),
                extraSeries = buildExtraHeartRateSeries(
                    streams = workoutHistory.heartRateStreams,
                    times = workoutHistory.heartRateStreamTimes,
                    activeSource = HeartRateSource.fromName(workoutHistory.heartRateSource),
                    labelForSource = { source -> source.localizedLabel(context) },
                ),
            )

            val setHistories =
                setHistoryDao.getSetHistoriesByWorkoutHistoryIdOrdered(selectedWorkoutHistoryId)
            val loadedRestHistories = restHistoryDao.getByWorkoutHistoryIdOrdered(selectedWorkoutHistoryId)
            val sectionMap = linkedMapOf<UUID, List<SetHistory>>()
            val consumedHistoryIds = mutableSetOf<UUID>()

            for (superset in selectedWorkout.workoutComponents.filterIsInstance<Superset>()) {
                val supersetSetHistories = setHistories
                    .filter { it.supersetId == superset.id }
                    .sortedWith(
                        compareBy<SetHistory>(
                            { it.executionSequence == null },
                            { it.executionSequence ?: UInt.MAX_VALUE },
                            { it.startTime },
                            { it.order }
                        )
                    )
                if (supersetSetHistories.isNotEmpty()) {
                    sectionMap[superset.id] = supersetSetHistories
                    consumedHistoryIds.addAll(supersetSetHistories.map { it.id })
                }
            }

            val remainingByExerciseId = setHistories
                .filter { it.exerciseId != null && it.id !in consumedHistoryIds }
                .groupBy { it.exerciseId!! }
            sectionMap.putAll(remainingByExerciseId)
            val avgHeartRate = timeWeightedAverage(
                samples = workoutHistory.heartBeatRecords,
                timesMs = alignedHeartRateTimes(
                    workoutHistory.heartRateTimesForOfRecord(),
                    workoutHistory.heartBeatRecords.size,
                ),
            )?.toDouble() ?: (workoutHistory.heartBeatRecords.averageValidHeartRateOrNull() ?: 0.0)

            val currentYear = Calendar.getInstance().get(Calendar.YEAR)
            val age = currentYear - appViewModel.workoutStore.birthDateYear
            val weightForKcal = setHistories
                .mapNotNull { it.setData as? BodyWeightSetData }
                .firstOrNull()
                ?.let { bw ->
                    val pct = bw.bodyWeightPercentageSnapshot
                    if (pct != null && pct > 0) bw.relativeBodyWeightInKg / (pct / 100) else null
                }
                ?: appViewModel.workoutStore.weightKg
            val loadedKiloCaloriesBurned = workoutHistory.knownDurationSecondsOrNull()?.let { durationSeconds ->
                calculateKiloCaloriesBurned(
                    age = age,
                    weightKg = weightForKcal,
                    averageHeartRate = avgHeartRate,
                    durationMinutes = durationSeconds.toDouble() / 60,
                    female = appViewModel.workoutStore.sex,
                    vo2MaxMlKgMin = appViewModel.workoutStore.estimatedVo2MaxMlKgMin
                )
            } ?: 0.0

            LoadedWorkoutHistoryContent(
                heartRateAnalysis = loadedHeartRateAnalysis,
                setHistoriesByExerciseId = sectionMap,
                restHistories = loadedRestHistories,
                kiloCaloriesBurned = loadedKiloCaloriesBurned,
            )
        }

        heartRateAnalysis = loadedContent.heartRateAnalysis
        setHistoriesByExerciseId = loadedContent.setHistoriesByExerciseId
        sessionRestHistories = loadedContent.restHistories
        kiloCaloriesBurned = loadedContent.kiloCaloriesBurned
        loadedSelectedWorkoutHistoryId = selectedWorkoutHistoryId
    }

    LaunchedEffect(historiesToShow, hasLoadedWorkoutHistories) {
        if (!hasLoadedWorkoutHistories) {
            return@LaunchedEffect
        }
        if (historiesToShow.isEmpty()) {
            volumeEntryModel = null
            durationEntryModel = null
            workoutDurationEntryModel = null
            volumeMarkerTarget = null
            durationMarkerTarget = null
            workoutDurationMarkerTarget = null
            return@LaunchedEffect
        }
        setCharts(historiesToShow)
    }

    LaunchedEffect(
        selectedWorkoutHistory?.id,
        historiesToShow,
        volumeEntryModel,
        durationEntryModel,
        workoutDurationEntryModel,
        hasLoadedWorkoutHistories,
    ) {
        if (!hasLoadedWorkoutHistories) return@LaunchedEffect
        val history = selectedWorkoutHistory ?: run {
            volumeMarkerTarget = null
            durationMarkerTarget = null
            workoutDurationMarkerTarget = null
            return@LaunchedEffect
        }
        val idx = historiesToShow.indexOfFirst { it.id == history.id }
        if (idx < 0) {
            volumeMarkerTarget = null
            durationMarkerTarget = null
            workoutDurationMarkerTarget = null
            return@LaunchedEffect
        }
        volumeMarkerTarget = volumes.find { it.first == idx }
        durationMarkerTarget = durations.find { it.first == idx }
        workoutDurationMarkerTarget = workoutDurations.find { it.first == idx }
    }

    val scrollState = rememberScrollState()
    val setHistoryLazyListState = rememberLazyListState()

    val graphsTabContent: @Composable ColumnScope.() -> Unit = {
        HistoryGraphTabColumn(
            scrollState = scrollState,
            isScrollEnabled = !isChartInteractionActive,
        ) {
            if (historiesToShow.isEmpty()) {
                HistoryGraphEmptyState(text = stringResource(R.string.history_no_history_in_range))
            }

            if (volumeEntryModel != null) {
                StandardChart(
                    isZoomEnabled = true,
                    modifier = Modifier,
                    cartesianChartModel = volumeEntryModel!!,
                    title = stringResource(R.string.history_total_volume),
                    markerTextFormatter = { formatNumber(it) },
                    startAxisValueFormatter = volumeAxisValueFormatter,
                    bottomAxisValueFormatter = horizontalAxisValueFormatter,
                    xAxisTickValues = volumes.map { it.first.toDouble() },
                    markerPosition = volumeMarkerTarget?.first?.toDouble(),
                    onInteractionChange = { isChartInteractionActive = it },
                )
            }
            if (durationEntryModel != null) {
                StandardChart(
                    modifier = Modifier,
                    cartesianChartModel = durationEntryModel!!,
                    title = stringResource(R.string.history_total_duration),
                    markerTextFormatter = { formatTime(it.toInt() / 1000) },
                    startAxisValueFormatter = durationAxisValueFormatter,
                    bottomAxisValueFormatter = horizontalAxisValueFormatter,
                    xAxisTickValues = durations.map { it.first.toDouble() },
                    markerPosition = durationMarkerTarget?.first?.toDouble(),
                    onInteractionChange = { isChartInteractionActive = it },
                )
            }
            if (workoutDurationEntryModel != null) {
                StandardChart(
                    isZoomEnabled = true,
                    modifier = Modifier,
                    cartesianChartModel = workoutDurationEntryModel!!,
                    title = stringResource(R.string.history_workout_duration),
                    markerTextFormatter = { formatTime(it.toInt()) },
                    startAxisValueFormatter = workoutDurationAxisValueFormatter,
                    bottomAxisValueFormatter = horizontalAxisValueFormatter,
                    xAxisTickValues = workoutDurations.map { it.first.toDouble() },
                    markerPosition = workoutDurationMarkerTarget?.first?.toDouble(),
                    onInteractionChange = { isChartInteractionActive = it },
                )
            }
        }
    }

    val workoutSelector = @Composable {
        val selectableWorkoutHistories = historiesToShow
        val canGoBack = selectableWorkoutHistories.size > 1 &&
                selectedWorkoutHistory != selectableWorkoutHistories.first()
        val canGoForward = selectableWorkoutHistories.size > 1 &&
                selectedWorkoutHistory != selectableWorkoutHistories.last()

        HistoryNavigationCard(
            canGoBack = canGoBack,
            onGoBack = {
                val index = selectableWorkoutHistories.indexOf(selectedWorkoutHistory)
                if (index > 0) selectedWorkoutHistory = selectableWorkoutHistories[index - 1]
            },
            canGoForward = canGoForward,
            onGoForward = {
                val index = selectableWorkoutHistories.indexOf(selectedWorkoutHistory)
                if (index < selectableWorkoutHistories.lastIndex) {
                    selectedWorkoutHistory = selectableWorkoutHistories[index + 1]
                }
            },
            contentPadding = PaddingValues(horizontal = Spacing.xs),
        ) {
                    val history = selectedWorkoutHistory!!
                    Text(
                        text = workoutHistoryDateTimeLabel(history, dateFormatter, timeFormatter),
                        textAlign = TextAlign.Center,
                        color = MaterialTheme.colorScheme.onBackground,
                        style = MaterialTheme.typography.titleMedium,
                    )
                    workoutSessionDisplayLabel(
                        workoutSessionStatuses[history.id]
                    )?.let { statusLabel ->
                        Text(
                            text = stringResource(statusLabel.labelRes()),
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.labelMedium,
                        )
                    }
                    completedWorkoutEndDisplayLabel(history)?.let { endLabel ->
                        Text(
                            text = stringResource(endLabel.labelRes()),
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.labelMedium,
                        )
                    }
        }
    }

    val setsTabContent: @Composable ColumnScope.() -> Unit = {
        val selectedWorkoutRecord = remember(
            selectedWorkoutHistory?.id,
            workoutRecordsByHistoryId
        ) {
            selectedWorkoutHistory?.id?.let { historyId ->
                workoutRecordsByHistoryId[historyId]
            }
        }
        val selectedWorkoutSessionStatus = remember(
            selectedWorkoutHistory?.id,
            workoutSessionStatuses
        ) {
            selectedWorkoutHistory?.id?.let { historyId ->
                workoutSessionStatuses[historyId]
            }
        }
        val activeExerciseId = remember(
            selectedWorkoutRecord,
            selectedWorkoutSessionStatus
        ) {
            when (selectedWorkoutSessionStatus) {
                WorkoutSessionStatus.IN_PROGRESS_ON_PHONE,
                WorkoutSessionStatus.IN_PROGRESS_ON_WEAR,
                WorkoutSessionStatus.STOPPED_ON_WEAR,
                WorkoutSessionStatus.STALE_ON_WEAR -> selectedWorkoutRecord?.exerciseId
                WorkoutSessionStatus.INTERRUPTED -> null

                else -> null
            }
        }
        val historyLayout = remember(
            selectedWorkout,
            setHistoriesByExerciseId,
            sessionRestHistories,
            activeExerciseId
        ) {
            buildWorkoutHistoryLayout(
                selectedWorkout,
                setHistoriesByExerciseId,
                sessionRestHistories,
                activeExerciseId = activeExerciseId
            )
        }
        val exerciseSectionIds = remember(historyLayout) {
            historyLayout.mapNotNull { layoutItem ->
                (layoutItem as? WorkoutHistoryLayoutItem.ExerciseSection)?.exerciseId
            }.toSet()
        }
        val restHistoriesByExerciseId = remember(sessionRestHistories) {
            sessionRestHistories
                .filter { it.exerciseId != null }
                .groupBy { it.exerciseId!! }
        }
        val supersetExerciseIdsBySupersetId = remember(selectedWorkout) {
            supersetsById.mapValues { (_, superset) ->
                superset.exercises.map { it.id }.toSet()
            }
        }
        val restHistoriesBySupersetId = remember(
            sessionRestHistories,
            supersetExerciseIdsBySupersetId
        ) {
            supersetExerciseIdsBySupersetId.mapValues { (_, exerciseIds) ->
                sessionRestHistories.filter { restHistory ->
                    restHistory.exerciseId != null && restHistory.exerciseId in exerciseIds
                }
            }
        }
        val exerciseTimelineById = remember(
            exerciseSectionIds,
            setHistoriesByExerciseId,
            restHistoriesByExerciseId
        ) {
            exerciseSectionIds.associateWith { exerciseId ->
                mergeSessionTimeline(
                    setHistoriesByExerciseId[exerciseId].orEmpty(),
                    restHistoriesByExerciseId[exerciseId].orEmpty()
                )
            }
        }
        val orderedSetsByExerciseId = remember(exerciseTimelineById) {
            exerciseTimelineById.mapValues { (_, timeline) ->
                timeline.map { item ->
                    when (item) {
                        is SessionTimelineItem.SetStep -> getNewSetFromSetHistory(item.history)
                        is SessionTimelineItem.RestStep -> getNewSetFromRestHistory(item.history)
                    }
                }
            }
        }
        val setHistoriesForRendererByExerciseId = remember(exerciseTimelineById) {
            exerciseTimelineById.mapValues { (_, timeline) ->
                timeline.mapNotNull { item ->
                    (item as? SessionTimelineItem.SetStep)?.history
                }
            }
        }
        val targetProgressByExerciseId = remember(
            setHistoriesForRendererByExerciseId,
            selectedWorkoutHistory?.id,
            selectedWorkoutHistory?.heartBeatRecords,
            exerciseById,
            userAge,
            measuredMaxHeartRate,
            restingHeartRate
        ) {
            val history = selectedWorkoutHistory ?: return@remember emptyMap()
            if (history.knownStartTimeOrNull() == null) return@remember emptyMap()
            setHistoriesForRendererByExerciseId.mapValues { (exerciseId, histories) ->
                val exercise = exerciseById[exerciseId]
                val hasTarget =
                    exercise?.lowerBoundMaxHRPercent != null && exercise.upperBoundMaxHRPercent != null
                if (!hasTarget) {
                    TargetHeartRateProgress(counter = 0, total = 0)
                } else {
                    val lowHr = getHeartRateFromPercentage(
                        exercise.lowerBoundMaxHRPercent!!,
                        userAge,
                        measuredMaxHeartRate,
                        restingHeartRate
                    )
                    val highHr = getHeartRateFromPercentage(
                        exercise.upperBoundMaxHRPercent!!,
                        userAge,
                        measuredMaxHeartRate,
                        restingHeartRate
                    )
                    val sampleTimes = alignedHeartRateTimes(
                        history.heartRateTimesForOfRecord(),
                        history.heartBeatRecords.size,
                    )
                    var counter = 0.0
                    var total = 0
                    histories
                        .filter { it.setData !is RestSetData && it.startTime != null && it.endTime != null }
                        .forEach { setHistory ->
                            val startOffsetMs = Duration.between(
                                history.startTime,
                                setHistory.startTime,
                            ).toMillis().coerceAtLeast(0)
                            val setDuration = Duration.between(
                                setHistory.startTime,
                                setHistory.endTime
                            ).seconds.toInt().coerceAtLeast(0)
                            val endOffsetMs = startOffsetMs + setDuration * 1000L
                            counter += secondsInHeartRateRange(
                                samples = history.heartBeatRecords,
                                timesMs = sampleTimes,
                                fromMs = startOffsetMs,
                                toMs = endOffsetMs,
                                lowHr = lowHr,
                                highHr = highHr,
                            )
                            total += setDuration
                        }
                    TargetHeartRateProgress(
                        counter = counter.roundToInt(),
                        total = total,
                    )
                }
            }
        }

        val ftp = remember(selectedHistoryWorkout, selectedWorkoutHistory) {
            selectedHistoryWorkout?.ftpAssessment(selectedWorkoutHistory)
        }
        val cyclingExerciseAverages = remember(selectedWorkoutHistory?.cyclingPowerSamples) {
            cyclingPowerExerciseAverages(selectedWorkoutHistory?.cyclingPowerSamples.orEmpty())
        }
        HistorySetsTabColumn(
            state = setHistoryLazyListState,
        ) {
            val powerSamples = selectedWorkoutHistory?.cyclingPowerSamples.orEmpty()
            ftp?.let { assessment ->
                item(key = "ftp-assessment") {
                    Text(
                        text = assessment.ftpWatts?.let { stringResource(R.string.ftp_estimate, it) }
                            ?: stringResource(R.string.ftp_incomplete),
                        style = MaterialTheme.typography.titleMedium,
                    )
                    assessment.averageWatts?.let { Text(stringResource(R.string.ftp_power_average, it)) }
                }
            }
            if (powerSamples.isNotEmpty()) {
                item(key = "cycling-power") {
                    CyclingPowerHistoryCard(powerSamples, onInteractionChange = { isChartInteractionActive = it })
                }
            }
            selectedWorkoutHistory?.runningResults.orEmpty().forEach { result ->
                item(key = "running-${result.exerciseId}") {
                    RunningHistoryCard(
                        exerciseName = result.exerciseId
                            .let { runCatching { UUID.fromString(it) }.getOrNull() }
                            ?.let(exerciseById::get)
                            ?.let { it.nameOverride ?: it.name }
                            ?: stringResource(R.string.history_running_fallback),
                        result = result,
                        distanceUnit = appViewModel.workoutStore.distanceUnit
                    )
                }
            }
            if (heartRateAnalysis != null && selectedWorkoutHistory != null && selectedWorkoutHistory!!.heartBeatRecords.isNotEmpty()) {
                item {
                    HeartRateSessionCard(
                        title = stringResource(R.string.history_hr_during_workout),
                        analysis = heartRateAnalysis!!,
                        userAge = userAge,
                        measuredMaxHeartRate = measuredMaxHeartRate,
                        restingHeartRate = restingHeartRate,
                        caloriesBurned = kiloCaloriesBurned
                            .takeIf { it != 0.0 && !it.isNaN() }
                            ?.toInt(),
                        sweatLossMl = selectedWorkoutHistory!!.sweatLossMl,
                        fluidsToReplaceMl = selectedWorkoutHistory!!.sweatLossMl
                            ?.let(HydrationEstimation::replacementTargetMl),
                        hrvRmssdMs = selectedWorkoutHistory!!.restRmssdMs,
                        skinTempStartC = selectedWorkoutHistory!!.skinTempStartC,
                        skinTempMaxC = selectedWorkoutHistory!!.skinTempMaxC,
                        primarySourceLabel = HeartRateSource
                            .fromName(selectedWorkoutHistory!!.heartRateSource)
                            ?.localizedLabel(context),
                        showDuration = selectedWorkoutHistory!!.knownDurationSecondsOrNull() != null,
                        onInteractionChange = { isChartInteractionActive = it },
                    )
                }
            }
            item {
                ContentTitle(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 10.dp),
                    text = stringResource(R.string.history_exercise_superset_history),
                )
            }
            items(
                items = historyLayout,
                key = { it.setsTabHistoryItemKey() },
            ) { layoutItem ->
                when (layoutItem) {
                    is WorkoutHistoryLayoutItem.SupersetSection -> {
                        val key = layoutItem.supersetId
                        val setHistories = setHistoriesByExerciseId[key].orEmpty()
                        val superset = supersetsById[key] ?: return@items
                        val supersetExerciseIds = supersetExerciseIdsBySupersetId[key].orEmpty()
                        val restsForSuperset = restHistoriesBySupersetId[key].orEmpty()
                        val isActiveSupersetWithoutHistory =
                            setHistories.isEmpty() &&
                                    activeExerciseId != null &&
                                    supersetExerciseIds.contains(activeExerciseId)
                        if (isActiveSupersetWithoutHistory) {
                            SupersetRenderer(
                                superset = superset,
                                showRest = true,
                                appViewModel = appViewModel,
                                initiallyExpanded = true,
                                onExerciseClick = { exerciseId ->
                                    appViewModel.setScreenData(
                                        ScreenData.ExerciseHistory(
                                            selectedWorkoutHistory?.workoutId ?: workout.id,
                                            exerciseId,
                                            1,
                                            workoutHistoryId = selectedWorkoutHistory?.id,
                                        )
                                    )
                                }
                            )
                        } else {
                            PrimarySurface {
                                val completedSetHistories = setHistories.filterNot(SetHistory::skipped)
                                val completedExerciseIds = completedSetHistories
                                    .filter { it.setData !is RestSetData }
                                    .mapNotNull(SetHistory::exerciseId)
                                    .toSet()
                                val completedExercises = superset.exercises.filter { it.id in completedExerciseIds }
                                val completedSetCount = completedSetHistories.count { it.setData !is RestSetData }
                                ExpandableContainer(
                                    isOpen = true,
                                    modifier = Modifier.fillMaxWidth(),
                                    title = { modifier ->
                                        Row(
                                            modifier = modifier.padding(horizontal = 16.dp, vertical = 10.dp),
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            Text(
                                                text = stringResource(R.string.loc_superset),
                                                modifier = Modifier.weight(1f),
                                                maxLines = 2,
                                                style = historyExerciseNameTextStyle(),
                                                fontWeight = FontWeight.SemiBold,
                                                color = MaterialTheme.colorScheme.onSurface,
                                            )
                                        }
                                    },
                                    collapsedContent = {
                                        SeparatedText(
                                            text = stringResource(
                                                R.string.history_superset_summary,
                                                pluralStringResource(
                                                    R.plurals.history_exercise_count,
                                                    completedExercises.size,
                                                    completedExercises.size,
                                                ),
                                                pluralStringResource(
                                                    R.plurals.history_completed_sets,
                                                    completedSetCount,
                                                    completedSetCount,
                                                ),
                                            ),
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .padding(start = 16.dp, end = 48.dp, bottom = 14.dp),
                                            style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.tertiaryContent,
                                        )
                                    },
                                    content = {
                                        Column(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .padding(start = 16.dp, end = 16.dp, bottom = 16.dp, top = 8.dp),
                                            verticalArrangement = Arrangement.spacedBy(Spacing.lg),
                                        ) {
                                            selectedHistoryWorkout?.workoutComponents
                                                ?.filterIsInstance<Superset>()?.firstOrNull { it.id == key }
                                                ?.exercises?.filter { it.id in completedExerciseIds }
                                                ?.forEach { historicalExercise ->
                                                    cyclingExerciseAverages[historicalExercise.id]?.let { average ->
                                                        Text("${historicalExercise.nameOverride ?: historicalExercise.name}: " +
                                                            stringResource(R.string.cycling_power_exercise_average, average.watts, formatTime(average.observedSeconds.toInt())))
                                                    }
                                                    historicalExercise.cyclingPowerTarget?.let { target ->
                                                        Text("${historicalExercise.nameOverride ?: historicalExercise.name}: " +
                                                            stringResource(R.string.cycling_power_target_range, target.minimumWatts, target.maximumWatts))
                                                    }
                                                }
                                            SupersetSetHistoriesRenderer(
                                                setHistories = setHistories,
                                                restHistories = restsForSuperset,
                                                workout = selectedWorkout,
                                                getEquipmentById = { appViewModel.getEquipmentById(it) },
                                                contentPadding = PaddingValues(0.dp),
                                            )
                                        }
                                    },
                                )
                            }
                        }
                    }

                    is WorkoutHistoryLayoutItem.ExerciseSection -> {
                        val key = layoutItem.exerciseId
                        val exercise = exerciseById[key] ?: return@items
                        val historicalPowerTarget = selectedHistoryWorkout?.workoutComponents
                            ?.flatMap { component ->
                                when (component) {
                                    is Exercise -> listOf(component)
                                    is Superset -> component.exercises
                                    else -> emptyList()
                                }
                            }?.firstOrNull { it.id == key }?.cyclingPowerTarget
                        val cyclingAverage = cyclingExerciseAverages[key]

                        val restsForExercise = restHistoriesByExerciseId[key].orEmpty()
                        val setHistoriesForRenderer = setHistoriesForRendererByExerciseId[key].orEmpty()
                        val orderedSets = orderedSetsByExerciseId[key].orEmpty()
                        val performedExerciseName = historyExerciseDisplayName(
                            exercise.name,
                            setHistoriesForRenderer,
                        )

                        val hasTarget =
                            selectedWorkoutHistory?.knownStartTimeOrNull() != null &&
                                exercise.lowerBoundMaxHRPercent != null && exercise.upperBoundMaxHRPercent != null
                        val targetProgress = targetProgressByExerciseId[key]
                            ?: TargetHeartRateProgress(counter = 0, total = 0)

                        val exerciseWithHistorySets = exercise.copy(
                            sets = orderedSets,
                            requiredAccessoryEquipmentIds = exercise.requiredAccessoryEquipmentIds
                                ?: emptyList()
                        )

                        PrimarySurface {
                            val completedSetCount = setHistoriesForRenderer.count {
                                it.setData !is RestSetData
                            }
                            val collapsedSummary = pluralStringResource(
                                R.plurals.history_completed_sets,
                                completedSetCount,
                                completedSetCount,
                            )
                            ExerciseHistoryRenderer(
                                exercise = exerciseWithHistorySets,
                                showRest = true,
                                appViewModel = appViewModel,
                                setHistories = setHistoriesForRenderer,
                                intraExerciseRestHistories = restsForExercise,
                                contentBeforeMetadata = if (hasTarget || historicalPowerTarget != null || cyclingAverage != null) {
                                    {
                                    cyclingAverage?.let { average ->
                                        Text(stringResource(R.string.cycling_power_exercise_average, average.watts, formatTime(average.observedSeconds.toInt())))
                                    }
                                    historicalPowerTarget?.let { target ->
                                        Text(stringResource(R.string.cycling_power_target_range, target.minimumWatts, target.maximumWatts))
                                    }
                                    if (hasTarget) {
                                    val lowHr = getHeartRateFromPercentage(
                                        exercise.lowerBoundMaxHRPercent!!,
                                        userAge,
                                        measuredMaxHeartRate,
                                        restingHeartRate
                                    )
                                    val highHr = getHeartRateFromPercentage(
                                        exercise.upperBoundMaxHRPercent!!,
                                        userAge,
                                        measuredMaxHeartRate,
                                        restingHeartRate
                                    )
                                    TargetHrProgressSection(
                                        targetCounter = targetProgress.counter,
                                        targetTotal = targetProgress.total,
                                        lowHrBpm = lowHr,
                                        highHrBpm = highHr,
                                        contentPadding = PaddingValues(0.dp),
                                    )
                                    }
                                    }
                                } else {
                                    null
                                },
                                showHistorySections = true,
                                collapsedSummary = collapsedSummary,
                                customTitle = { m ->
                                        Row(
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                            modifier = m.padding(start = 4.dp, end = 16.dp),
                                            verticalAlignment = Alignment.CenterVertically
                                        ) {
                                            if (exerciseById.containsKey(key)) {
                                                IconButton(
                                                    onClick = {
                                                        appViewModel.setScreenData(
                                                            ScreenData.ExerciseHistory(
                                                                selectedWorkoutHistory?.workoutId
                                                                    ?: workout.id,
                                                                exercise.id,
                                                                1,
                                                                workoutHistoryId = selectedWorkoutHistory?.id,
                                                            )
                                                        )
                                                    }) {
                                                    Icon(
                                                        imageVector = Icons.Filled.Info,
                                                        contentDescription = stringResource(R.string.history_view_details_cd),
                                                        tint = MaterialTheme.colorScheme.onBackground
                                                    )
                                                }
                                            }
                                            ScrollableTextColumn(
                                                text = performedExerciseName,
                                                modifier = Modifier.weight(1f),
                                                maxLines = 2,
                                                style = historyExerciseNameTextStyle(),
                                                color = if (exercise.enabled) MaterialTheme.colorScheme.onBackground else MaterialTheme.colorScheme.inactiveItemContent,
                                            )
                                        }
                                    },
                            )
                        }
                    }
                    is WorkoutHistoryLayoutItem.RestSection -> {
                        RestBetweenWorkoutComponentsBlock(
                            history = layoutItem.history,
                        )
                    }
                }
            }
        }
    }

    val isInitialSelectedWorkoutHistoryLoading =
        hasLoadedWorkoutHistories &&
                selectedWorkoutHistory != null &&
                loadedSelectedWorkoutHistoryId == null &&
                loadedSelectedWorkoutHistoryId != selectedWorkoutHistory?.id
    val showSelectedWorkoutHistoryLoading = rememberMinimumLoadingVisibility(
        isLoading = isInitialSelectedWorkoutHistoryLoading,
        showDelayMs = 150L,
        minVisibleMs = 300L,
    )
    val isInitialHistorySelectionPending =
        hasLoadedWorkoutHistories && historiesToShow.isNotEmpty() && selectedWorkoutHistory == null
    val isHistoryHeaderReady = hasLoadedWorkoutHistories && !isInitialHistorySelectionPending

    Column(
        modifier = Modifier.fillMaxSize(),
        verticalArrangement = Arrangement.Top,
    ) {
        if (isHistoryHeaderReady) {
            Column(
                modifier = Modifier
                    .zIndex(1f)
                    .fillMaxWidth(),
            ) {
                Spacer(modifier = Modifier.height(Spacing.md))
                if (workoutHistories.isNotEmpty()) {
                    Column(modifier = Modifier.padding(horizontal = Spacing.md)) {
                        val history = selectedWorkoutHistory
                        val sessionLabel = history?.let { workoutHistoryDateTimeLabel(it, dateFormatter, timeFormatter) }.orEmpty()
                        val options = remember(workoutHistories) { workoutHistories.asReversed().distinctBy { it.globalId } }
                        val word = stringResource(R.string.prescription)
                        fun label(row: WorkoutHistory): String = row.prescriptionDisplayLabel(
                            workouts.find { it.id == row.workoutId }, word
                        ) ?: word
                        if (history != null && (history.recurringSessionId != null || workout.recurringSessionId != null)) {
                            SeparatedText(
                                text = stringResource(R.string.history_prescription_line,
                                    history.recordedWorkoutName ?: selectedWorkout.sessionDisplayName(), label(history)),
                                style = MaterialTheme.typography.labelLarge,
                            )
                        }
                        HistoryFiltersBlock(
                            isExpanded = isHistoryFiltersExpanded,
                            onExpandedChange = onHistoryFiltersExpandedChange,
                            collapsedSummary = listOfNotNull(
                                selectedRange.historyDisplayLabel(),
                                options.find { it.globalId == prescriptionFilter }?.let { label(it) },
                                sessionLabel.takeIf { it.isNotEmpty() },
                            ).joinToString(" · "),
                        ) {
                            RangeDropdown(selectedRange, onHistoryRangeSelected)
                            Spacer(modifier = Modifier.height(Spacing.xs))
                            if (workout.recurringSessionId != null && options.size > 1) {
                                var expanded by remember { mutableStateOf(false) }
                                Box {
                                    TextButton(onClick = { expanded = true }) {
                                        Text(options.find { it.globalId == prescriptionFilter }?.let { label(it) }
                                            ?: stringResource(R.string.all_prescriptions))
                                    }
                                    androidx.compose.material3.DropdownMenu(expanded, { expanded = false }) {
                                        androidx.compose.material3.DropdownMenuItem(
                                            text = { Text(stringResource(R.string.all_prescriptions)) },
                                            onClick = { expanded = false; onPrescriptionFilterChange(null) },
                                        )
                                        options.forEach { option ->
                                            androidx.compose.material3.DropdownMenuItem(
                                                text = { Text(label(option)) },
                                                onClick = { expanded = false; onPrescriptionFilterChange(option.globalId) },
                                            )
                                        }
                                    }
                                }
                            }
                            if (history != null) workoutSelector()
                        }
                        if (history != null && history.origin == WorkoutHistoryOrigin.USER_IMPORTED && !history.startTimeKnown) {
                            TextButton(
                                modifier = Modifier
                                    .align(Alignment.End)
                                    .testTag("correct_imported_history_date"),
                                onClick = {
                                    importedDateCorrectionProfileId = Profiles.activeProfileId(context)
                                    showImportedDateCorrectionPicker = true
                                },
                            ) {
                                Text(stringResource(R.string.history_correct_date))
                            }
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                }
            }
        }

        when {
            !isHistoryHeaderReady -> {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(32.dp),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                }
            }
            showSelectedWorkoutHistoryLoading -> {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(32.dp),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                }
            }
            selectedWorkoutHistory == null -> {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f),
                    contentAlignment = Alignment.Center,
                ) {
                    PrimarySurface(modifier = Modifier.padding(Spacing.md)) {
                        Text(
                            modifier = Modifier.padding(Spacing.md),
                            text = stringResource(
                                if (workoutHistories.isEmpty()) R.string.history_no_history_yet
                                else R.string.history_no_history_in_range
                            ),
                            textAlign = TextAlign.Center,
                            color = MaterialTheme.colorScheme.onSurface.copy(alpha = .87f),
                        )
                    }
                }
            }
            else -> {
                when (selectedHistoryMode.coerceIn(0, 1)) {
                    0 -> {
                        graphsTabContent()
                    }
                    1 -> {
                        setsTabContent()
                    }
                }
            }
        }
    }

    if (showImportedDateCorrectionPicker &&
        selectedWorkoutHistory?.origin == WorkoutHistoryOrigin.USER_IMPORTED &&
        selectedWorkoutHistory?.startTimeKnown == false
    ) {
        val history = selectedWorkoutHistory!!
        val datePickerState = rememberDatePickerState(
            initialSelectedDateMillis = importedHistoryDatePickerMillis(history.date),
        )
        DatePickerDialog(
            onDismissRequest = { showImportedDateCorrectionPicker = false },
            confirmButton = {
                TextButton(
                    modifier = Modifier.testTag("save_imported_history_date"),
                    onClick = {
                        val selectedDate = datePickerState.selectedDateMillis?.let { millis ->
                            importedHistoryDateFromPickerMillis(millis)
                        } ?: history.date
                        val targetProfileId = importedDateCorrectionProfileId
                        if (targetProfileId == null) {
                            Toast.makeText(
                                context,
                                resources.getString(R.string.history_error_no_profile),
                                Toast.LENGTH_LONG,
                            ).show()
                            showImportedDateCorrectionPicker = false
                        } else {
                            appViewModel.viewModelScope.launch {
                                runCatching {
                                    WorkoutHistoryDateCorrectionService.correctImportedDate(
                                        context = context,
                                        profileId = targetProfileId,
                                        historyId = history.id,
                                        correctedDate = selectedDate,
                                    )
                                }.onSuccess { corrected ->
                                    workoutHistories = workoutHistories
                                        .map { current -> if (current.id == corrected.id) corrected else current }
                                        .sortedWith(
                                            compareBy<WorkoutHistory>(
                                                { it.date },
                                                { it.time },
                                                { it.version.toLong() },
                                            )
                                        )
                                    if (selectedWorkoutHistory?.id == corrected.id) {
                                        selectedWorkoutHistory = corrected
                                    }
                                    appViewModel.loadWorkoutHistories(appViewModel.workouts)
                                    showImportedDateCorrectionPicker = false
                                }.onFailure { error ->
                                    Toast.makeText(
                                        context,
                                        error.message
                                            ?: resources.getString(R.string.history_error_correct_date),
                                        Toast.LENGTH_LONG,
                                    ).show()
                                }
                            }
                        }
                    },
                ) {
                    Text(stringResource(R.string.history_save_date))
                }
            },
            dismissButton = {
                TextButton(onClick = { showImportedDateCorrectionPicker = false }) {
                    Text(stringResource(R.string.workout_cancel))
                }
            },
        ) {
            DatePicker(state = datePickerState)
        }
    }
}

internal fun importedHistoryDatePickerMillis(date: LocalDate): Long =
    date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()

internal fun importedHistoryDateFromPickerMillis(millis: Long): LocalDate =
    Instant.ofEpochMilli(millis).atZone(ZoneOffset.UTC).toLocalDate()

@Composable
private fun RunningHistoryCard(
    exerciseName: String,
    result: RunningResult,
    distanceUnit: DistanceUnit,
) {
    val unitDistance = result.distanceMeters?.let { meters ->
        when (distanceUnit) {
            DistanceUnit.KILOMETERS -> meters / 1000.0
            DistanceUnit.MILES -> meters / 1609.344
        }
    }
    val unitLabel = stringResource(
        if (distanceUnit == DistanceUnit.KILOMETERS) R.string.loc_scr_unit_km else R.string.loc_scr_unit_mi
    ).uppercase()
    val averagePace = result.averagePaceSecondsPerKilometer?.let {
        val secondsPerUnit = if (distanceUnit == DistanceUnit.KILOMETERS) it else it * 1.609344
        formatTime(secondsPerUnit.toInt())
    }

    StyledCard(modifier = Modifier.fillMaxWidth().padding(bottom = Spacing.sm)) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(Spacing.md),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            ContentTitle(text = exerciseName)
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            ) {
                RunningHistoryMetric(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.history_running_elapsed),
                    value = formatTime((result.elapsedTimeMillis / 1000).toInt()),
                )
                RunningHistoryMetric(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.history_running_distance, unitLabel),
                    value = unitDistance?.let { "%.2f".format(it) } ?: stringResource(R.string.loc_scr_none_dash),
                )
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            ) {
                RunningHistoryMetric(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.history_running_avg_pace, unitLabel),
                    value = averagePace ?: stringResource(R.string.loc_scr_none_dash),
                )
                RunningHistoryMetric(
                    modifier = Modifier.weight(1f),
                    label = stringResource(R.string.history_running_heart_rate),
                    value = result.averageHeartRateBpm?.let { average ->
                        "$average ${stringResource(R.string.loc_scr_avg)}${result.minHeartRateBpm?.let { " · $it–${result.maxHeartRateBpm ?: it}" }.orEmpty()}"
                    } ?: stringResource(R.string.loc_scr_none_dash),
                    suffixes = listOf(stringResource(R.string.loc_scr_avg)),
                )
            }
            Text(stringResource(R.string.history_route_map), style = MaterialTheme.typography.titleSmall)
            if (result.route.size >= 2) {
                val routeColor = MaterialTheme.colorScheme.primary
                val startColor = MaterialTheme.colorScheme.tertiary
                val finishColor = MaterialTheme.colorScheme.error
                RunningRouteMap(
                    route = result.route,
                    backgroundColor = MaterialTheme.colorScheme.surfaceVariant,
                    gridColor = MaterialTheme.colorScheme.outline.copy(alpha = 0.45f),
                    routeColor = routeColor,
                    startColor = startColor,
                    finishColor = finishColor,
                    labelColor = MaterialTheme.colorScheme.onSurface,
                )
                SeparatedText(
                    text = stringResource(R.string.history_map_gesture_hint),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(stringResource(R.string.history_map_start), style = MaterialTheme.typography.labelSmall, color = startColor)
                    Text(stringResource(R.string.history_map_finish), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.errorContent)
                }
            } else {
                Text(
                    text = if (result.route.isEmpty()) {
                        stringResource(R.string.history_no_gps_route)
                    } else {
                        stringResource(R.string.history_gps_one_point)
                    },
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                )
            }
        }
    }
}

@Composable
private fun RunningHistoryMetric(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    suffixes: List<String> = emptyList(),
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 2,
        )
        SeparatedText(
            text = styledMetricSuffixes(value, MaterialTheme.colorScheme.tertiaryContent, *suffixes.toTypedArray()),
            style = MaterialTheme.typography.bodyLarge,
            maxLines = 2,
        )
    }
}

@Preview(
    name = "Running history details",
    showBackground = true,
    widthDp = 412,
    heightDp = 720,
)
@Composable
private fun RunningHistoryCardPreview() {
    MyWorkoutAssistantTheme {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .padding(16.dp),
        ) {
            RunningHistoryCard(
                exerciseName = "Outdoor run",
                result = RunningResult(
                    exerciseId = "preview-running",
                    elapsedTimeMillis = 1_847_000,
                    distanceMeters = 4_320.0,
                    averagePaceSecondsPerKilometer = 427.5,
                    averageHeartRateBpm = 148,
                    minHeartRateBpm = 112,
                    maxHeartRateBpm = 171,
                    route = listOf(
                        RunningRoutePoint(41.9028, 12.4964, 0),
                        RunningRoutePoint(41.9033, 12.4972, 40_000),
                        RunningRoutePoint(41.9038, 12.4980, 90_000),
                        RunningRoutePoint(41.9045, 12.4976, 150_000),
                        RunningRoutePoint(41.9048, 12.4967, 210_000),
                        RunningRoutePoint(41.9041, 12.4959, 275_000),
                        RunningRoutePoint(41.9034, 12.4960, 340_000),
                        RunningRoutePoint(41.9028, 12.4964, 420_000),
                    ),
                ),
                distanceUnit = DistanceUnit.KILOMETERS,
            )
        }
    }
}
