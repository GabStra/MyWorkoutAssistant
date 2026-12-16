package com.gabstra.myworkoutassistant

import android.annotation.SuppressLint
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.WeeklyProgressOverride
import android.os.Environment
import android.provider.MediaStore
import android.util.Log
import android.widget.Toast
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeightRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.Vo2MaxRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.units.Energy
import com.gabstra.myworkoutassistant.heart_rate.alignedHeartRateTimes
import com.gabstra.myworkoutassistant.heart_rate.heartRateTimesForOfRecord
import com.gabstra.myworkoutassistant.heart_rate.timeWeightedAverage
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.ExerciseInfo
import com.gabstra.myworkoutassistant.shared.ExerciseInfoDao
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgressionDao
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.SetHistoryDao
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryOrigin
import com.gabstra.myworkoutassistant.shared.getEffectiveMaxHeartRate
import com.gabstra.myworkoutassistant.shared.getEffectiveRestingHeartRate
import com.gabstra.myworkoutassistant.shared.utils.estimateCaloriesKcal
import com.gabstra.myworkoutassistant.shared.utils.estimateVo2MaxFromRestingHr
import com.gabstra.myworkoutassistant.shared.utils.estimateVo2MaxFromRun
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDao
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.history.knownStartTimeOrNull
import com.gabstra.myworkoutassistant.shared.export.equipmentToJSON
import com.gabstra.myworkoutassistant.shared.export.extractEquipmentFromWorkoutPlan
import com.gabstra.myworkoutassistant.shared.export.ExerciseHistoryMarkdownResult
import com.gabstra.myworkoutassistant.shared.export.buildExerciseHistoryMarkdown
import com.gabstra.myworkoutassistant.shared.export.buildWorkoutPlanMarkdown
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSONPrettyPrint
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.utils.DoubleProgressionHelper
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.utils.Ternary
import com.gabstra.myworkoutassistant.shared.utils.averageValidHeartRateOrNull
import com.gabstra.myworkoutassistant.shared.utils.compareSetListsUnordered
import com.gabstra.myworkoutassistant.shared.viewmodels.ProgressionState
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.selects.select
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.CancellationException
import java.text.SimpleDateFormat
import java.time.DayOfWeek
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.YearMonth
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.temporal.TemporalAdjusters
import java.util.Date
import java.util.Locale
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.pow
import kotlin.math.roundToInt
import java.security.MessageDigest

fun Modifier.optionalClip(shape:RoundedCornerShape?): Modifier {
    return if (shape != null) {
        clip(shape)
    } else {
        this
    }
}

fun formatTime(seconds: Int): String {
    val hours = seconds / 3600
    val minutes = (seconds % 3600) / 60
    val remainingSeconds = seconds % 60
    return if (hours > 0) {
        String.format(Locale.US, "%02d:%02d:%02d", hours, minutes, remainingSeconds)
    } else {
        String.format(Locale.US, "%02d:%02d", minutes, remainingSeconds)
    }
}

fun formatTimeHourMinutes(seconds: Int): String {
    val hours = seconds / 3600
    val minutes = (seconds % 3600) / 60

    return String.format(Locale.US, "%02d:%02d", hours, minutes)
}

fun getEnabledStatusOfWorkoutComponent(workoutComponent: WorkoutComponent): Boolean {
    return when (workoutComponent) {
        is Exercise -> workoutComponent.enabled
        is Rest -> workoutComponent.enabled
        is Superset -> workoutComponent.enabled
    }
}

fun getStartOfWeek(date: LocalDate, firstDayOfWeek: DayOfWeek = DayOfWeek.MONDAY): LocalDate {
    return date.with(TemporalAdjusters.previousOrSame(firstDayOfWeek))
}

fun getEndOfWeek(date: LocalDate, firstDayOfWeek: DayOfWeek = DayOfWeek.MONDAY): LocalDate {
    return getStartOfWeek(date, firstDayOfWeek).plusDays(6)
}

/** Interpret stored effective dates in the currently displayed week without rewriting them. */
fun weeklyOverridesForLocale(
    overrides: List<WeeklyProgressOverride>,
    firstDayOfWeek: DayOfWeek,
): List<WeeklyProgressOverride> = overrides
    .groupBy { getStartOfWeek(it.weekStart, firstDayOfWeek) }
    .map { (weekStart, entries) -> entries.maxBy { it.weekStart }.copy(weekStart = weekStart) }
    .sortedBy { it.weekStart }

fun withoutWeeklyOverridesInWeek(
    overrides: List<WeeklyProgressOverride>,
    weekStart: LocalDate,
    firstDayOfWeek: DayOfWeek,
): List<WeeklyProgressOverride> {
    val target = getStartOfWeek(weekStart, firstDayOfWeek)
    return overrides.filterNot { getStartOfWeek(it.weekStart, firstDayOfWeek) == target }
}

fun getOneRepMax(weight: Double, reps: Int): Double {
    return weight / (1.0278f - (0.0278f * reps))
}

/**
 * Per-workout calorie estimate in kcal. Delegates to the shared VO2max-aware engine
 * (estimateCaloriesKcal): Keytel coefficients when no VO2max is available, the
 * oxygen-cost method when it is.
 */
fun calculateKiloCaloriesBurned(
    age: Int,
    weightKg: Double,
    averageHeartRate: Double,
    durationMinutes: Double,
    female: Boolean?,
    vo2MaxMlKgMin: Double? = null,
    maxHeartRateBpm: Int? = null,
    restingHeartRateBpm: Int? = null,
): Double {
    if (age <= 0 || weightKg <= 0 || averageHeartRate <= 0 || durationMinutes <= 0) {
        return 0.0
    }

    return estimateCaloriesKcal(
        heartRateBpm = averageHeartRate.roundToInt(),
        durationMillis = (durationMinutes * 60_000).toLong(),
        weightKg = weightKg,
        ageYears = age,
        female = female,
        vo2MaxMlKgMin = vo2MaxMlKgMin,
        maxHeartRateBpm = maxHeartRateBpm,
        restingHeartRateBpm = restingHeartRateBpm,
    ).toDouble()
}

@SuppressLint("RestrictedApi")
suspend fun sendWorkoutsToHealthConnect(
    context: Context,
    workouts: List<Workout>,
    healthConnectClient: HealthConnectClient,
    workoutHistoryDao: WorkoutHistoryDao,
    updateAll: Boolean = false,
    age: Int,
    weightKg: Double,
    female: Boolean? = null,
    vo2MaxMlKgMin: Double? = null,
) {
    // Health Connect is bound to one profile; other profiles must not write there.
    if (!Profiles.isHealthConnectProfile(context)) return
    if (workouts.isEmpty()) return

    val requiredPermissions = setOf(
        HealthPermission.getReadPermission(ExerciseSessionRecord::class),
        HealthPermission.getWritePermission(ExerciseSessionRecord::class),
        HealthPermission.getReadPermission(HeartRateRecord::class),
        HealthPermission.getWritePermission(HeartRateRecord::class)
    )

    val grantedPermissions = healthConnectClient.permissionController.getGrantedPermissions()
    val missingPermissions = requiredPermissions - grantedPermissions

    if (missingPermissions.isNotEmpty()) {
        throw IllegalStateException(
            context.getString(R.string.loc_missing_permissions, missingPermissions.toString())
        )
    }

    val workoutsById = workouts.associateBy { it.id }

    val workoutHistories = (if(updateAll){
        workoutHistoryDao.getAllWorkoutHistoriesByIsDone()
    }else {
        workoutHistoryDao.getWorkoutHistoriesByHasBeenSentToHealth(false)
    }).filter { workoutsById.containsKey(it.workoutId) }
        // A Health Connect activity/calorie record needs a real start and end.
        // User-imported sessions may only have a calendar date and no duration;
        // their placeholder midnight/zero values must never become measured records.
        .filter { it.hasHealthConnectTiming() }

    if (workoutHistories.isEmpty()) return

    // Process workout histories in batches of 5 to avoid exceeding Health Connect's 5MB chunk limit
    val batchSize = 5
    workoutHistories.chunked(batchSize).forEach { batch ->
        // Delete existing records for this batch
        healthConnectClient.deleteRecords(
            ExerciseSessionRecord::class,
            clientRecordIdsList = batch.map { it.id.toString() },
            recordIdsList = emptyList()
        )

        healthConnectClient.deleteRecords(
            HeartRateRecord::class,
            clientRecordIdsList = batch.map { it.id.toString() },
            recordIdsList = emptyList()
        )

        healthConnectClient.deleteRecords(
            TotalCaloriesBurnedRecord::class,
            clientRecordIdsList = batch.map { it.id.toString() },
            recordIdsList = emptyList()
        )

        // Create records for this batch
        val exerciseSessionRecords = batch.map {
            ExerciseSessionRecord(
                startTime = it.startTime.atZone(ZoneId.systemDefault()).toInstant(),
                startZoneOffset = ZoneOffset.systemDefault().rules.getOffset(Instant.now()),
                endTime = it.startTime.plusSeconds(it.duration.toLong())
                    .atZone(ZoneId.systemDefault()).toInstant(),

                endZoneOffset = ZoneOffset.systemDefault().rules.getOffset(Instant.now()),
                exerciseType = workoutsById[it.workoutId]!!.type,
                title = workoutsById[it.workoutId]!!.name,
                metadata = it.toHealthConnectMetadata(),
            )
        }

        val heartRateRecords = batch
            .filter { it.heartBeatRecords.isNotEmpty() }
            .mapNotNull { workoutHistory ->
                val startTime = workoutHistory.startTime.atZone(ZoneId.systemDefault()).toInstant()
                val endTime = workoutHistory.startTime.plusSeconds(workoutHistory.duration.toLong()).atZone(ZoneId.systemDefault()).toInstant()
                val zoneOffset = ZoneOffset.systemDefault().rules.getOffset(Instant.now())

                val streamTimes = alignedHeartRateTimes(
                    workoutHistory.heartRateTimesForOfRecord(),
                    workoutHistory.heartBeatRecords.size,
                )
                val samples = workoutHistory.heartBeatRecords.mapIndexedNotNull { index, bpm ->
                    val sampleTime = startTime.plus(Duration.ofMillis(streamTimes[index]))
                    if (sampleTime.isAfter(endTime) || bpm <= 0) {
                        null
                    } else {
                        HeartRateRecord.Sample(
                            time = sampleTime,
                            beatsPerMinute = bpm.toLong()
                        )
                    }
                }

                if(samples.isEmpty()) {
                    return@mapNotNull null
                }

                HeartRateRecord(
                    startTime = startTime,
                    endTime = endTime,
                    startZoneOffset = zoneOffset,
                    endZoneOffset = zoneOffset,
                    samples = samples,
                    metadata = workoutHistory.toHealthConnectMetadata()
                )
            }

        val totalCaloriesBurnedRecords = batch
            .filter { it.heartBeatRecords.isNotEmpty() }
            .mapNotNull { workoutHistory ->
                val avgHeartRate = timeWeightedAverage(
                    samples = workoutHistory.heartBeatRecords,
                    timesMs = alignedHeartRateTimes(
                        workoutHistory.heartRateTimesForOfRecord(),
                        workoutHistory.heartBeatRecords.size,
                    ),
                )?.toDouble() ?: workoutHistory.heartBeatRecords.averageValidHeartRateOrNull()
                    ?: return@mapNotNull null

                val durationMinutes = workoutHistory.duration.toDouble() / 60
                val kiloCaloriesBurned = calculateKiloCaloriesBurned(
                    age = age,
                    weightKg = weightKg,
                    averageHeartRate = avgHeartRate,
                    durationMinutes = durationMinutes,
                    female = female,
                    vo2MaxMlKgMin = vo2MaxMlKgMin,
                )

                if(kiloCaloriesBurned <= 0) {
                    return@mapNotNull null
                }

                val startTime = workoutHistory.startTime.atZone(ZoneId.systemDefault()).toInstant()
                val endTime = workoutHistory.startTime.plusSeconds(workoutHistory.duration.toLong()).atZone(ZoneId.systemDefault()).toInstant()
                val zoneOffset = ZoneOffset.systemDefault().rules.getOffset(Instant.now())

                androidx.health.connect.client.records.TotalCaloriesBurnedRecord(
                    startTime= startTime,
                    startZoneOffset = zoneOffset,
                    endTime = endTime,
                    endZoneOffset = zoneOffset,
                    energy = Energy.kilocalories(kiloCaloriesBurned),
                    metadata = workoutHistory.toHealthConnectMetadata()
                )
            }

        // Insert records for this batch
        healthConnectClient.insertRecords(exerciseSessionRecords)
        healthConnectClient.insertRecords(heartRateRecords)
        healthConnectClient.insertRecords(totalCaloriesBurnedRecords)

        // Update hasBeenSentToHealth flag for this batch
        for (workoutHistory in batch) {
            workoutHistoryDao.updateHasBeenSentToHealth(workoutHistory.id, true)
        }
    }
}

/**
 * True when this session has the measured timing Health Connect activity and
 * calorie records require. Imported sessions with unknown start/duration are
 * excluded at the write boundary, not merely hidden in the UI.
 */
internal fun WorkoutHistory.hasHealthConnectTiming(): Boolean {
    val start = knownStartTimeOrNull() ?: return false
    val durationSeconds = knownDurationSecondsOrNull() ?: return false
    return durationSeconds > 0 && start.plusSeconds(durationSeconds.toLong()).isAfter(start)
}

internal fun WorkoutHistory.toHealthConnectMetadata(): Metadata = when (origin) {
    WorkoutHistoryOrigin.RECORDED -> Metadata.activelyRecorded(
        Device(type = Device.TYPE_WATCH),
        clientRecordId = id.toString(),
    )
    WorkoutHistoryOrigin.USER_IMPORTED -> Metadata.manualEntry(clientRecordId = id.toString())
}

@SuppressLint("RestrictedApi")
suspend fun deleteWorkoutHistoriesFromHealthConnect(
    context: Context,
    workoutHistories: List<WorkoutHistory>,
    healthConnectClient: HealthConnectClient
) {
    if (!Profiles.isHealthConnectProfile(context)) return
    if (workoutHistories.isEmpty()) return

    val requiredPermissions = setOf(
        HealthPermission.getReadPermission(ExerciseSessionRecord::class),
        HealthPermission.getWritePermission(ExerciseSessionRecord::class),
        HealthPermission.getReadPermission(HeartRateRecord::class),
        HealthPermission.getWritePermission(HeartRateRecord::class)
    )

    val grantedPermissions = healthConnectClient.permissionController.getGrantedPermissions()
    val missingPermissions = requiredPermissions - grantedPermissions

    if (missingPermissions.isNotEmpty()) {
        throw IllegalStateException(
            context.getString(R.string.loc_missing_permissions, missingPermissions.toString())
        )
    }

    healthConnectClient.deleteRecords(
        ExerciseSessionRecord::class,
        clientRecordIdsList = workoutHistories.map { it.id.toString() },
        recordIdsList = emptyList()
    )

    healthConnectClient.deleteRecords(
        HeartRateRecord::class,
        clientRecordIdsList = workoutHistories.map { it.id.toString() },
        recordIdsList = emptyList()
    )

    healthConnectClient.deleteRecords(
        TotalCaloriesBurnedRecord::class,
        clientRecordIdsList = workoutHistories.map { it.id.toString() },
        recordIdsList = emptyList()
    )
}

/**
 * Median VO2max (mL/kg/min) from Health Connect records of the last [lookbackDays]
 * days, or null when nothing usable is readable. Mirrors the resting-HR reader:
 * requires the READ_VO2_MAX permission and ignores absent/out-of-range values.
 */
suspend fun getHistoricalVo2MaxFromHealthConnect(
    healthConnectClient: HealthConnectClient,
    lookbackDays: Long = 60
): Double? {
    val vo2MaxPermission = HealthPermission.getReadPermission(Vo2MaxRecord::class)
    val grantedPermissions = healthConnectClient.permissionController.getGrantedPermissions()
    if (!grantedPermissions.contains(vo2MaxPermission)) {
        return null
    }

    val endTime = Instant.now()
    val response = try {
        healthConnectClient.readRecords(
            ReadRecordsRequest(
                recordType = Vo2MaxRecord::class,
                timeRangeFilter = TimeRangeFilter.between(
                    endTime.minus(Duration.ofDays(lookbackDays)),
                    endTime
                )
            )
        )
    } catch (exception: Exception) {
        Log.e("WorkoutCoreUtils", "Failed reading VO2max from Health Connect", exception)
        return null
    }

    val values = response.records
        .map { it.vo2MillilitersPerMinuteKilogram }
        .filter { it in 10.0..95.0 }
    if (values.isEmpty()) {
        return null
    }
    val sorted = values.sorted()
    val median = sorted[sorted.size / 2]
    return (median * 10).roundToInt() / 10.0
}

/**
 * Median run-based VO2max estimate over completed workout histories of the last
 * [lookbackDays] days, or null when no run qualifies. Hyrox-style WOD runs already
 * persist RunningResult(distance, duration, avgHR), so this accumulates for free.
 */
fun estimateVo2MaxFromRecentRuns(
    workoutHistories: List<WorkoutHistory>,
    maxHeartRateBpm: Int,
    lookbackDays: Long = 90,
): Double? {
    val cutoff = LocalDate.now().minusDays(lookbackDays)
    val estimates = workoutHistories.asSequence()
        .filter { it.date >= cutoff }
        .flatMap { it.runningResults }
        .mapNotNull { estimateVo2MaxFromRun(it, maxHeartRateBpm) }
        .sorted()
        .toList()
    if (estimates.isEmpty()) {
        return null
    }
    return estimates[estimates.size / 2]
}

/** VO2max source ranks stored on the workout store; USER > HEALTH > RUN > RESTING. */
private val VO2MAX_SOURCE_RANK = mapOf("USER" to 3, "HEALTH" to 2, "RUN" to 1, "RESTING" to 0)

/**
 * Computes the next persisted VO2max (run-based median preferred, resting-HR
 * fallback) under the source ranking, and returns an updated store copy — or null
 * when nothing should change (same value, or the current source outranks the new
 * estimate: a manual or Health Connect value is never overwritten automatically).
 */
fun refreshVo2MaxEstimate(
    workoutStore: WorkoutStore,
    userAge: Int,
    runEstimate: Double?,
): WorkoutStore? {
    val effectiveHrMax = getEffectiveMaxHeartRate(userAge, workoutStore.measuredMaxHeartRate)
    val restingEstimate = estimateVo2MaxFromRestingHr(
        effectiveHrMax,
        getEffectiveRestingHeartRate(workoutStore.restingHeartRate),
    )
    val candidate = runEstimate ?: restingEstimate ?: return null
    val candidateSource = if (runEstimate != null) "RUN" else "RESTING"

    val current = workoutStore.estimatedVo2MaxMlKgMin
        ?.takeIf { it in 15.0..90.0 }
    val currentSource = workoutStore.vo2MaxSource
        ?.takeIf { VO2MAX_SOURCE_RANK.containsKey(it) }
    if (current != null && currentSource != null &&
        VO2MAX_SOURCE_RANK[currentSource]!! > VO2MAX_SOURCE_RANK[candidateSource]!!
    ) {
        return null
    }
    if (current != null && currentSource == candidateSource &&
        kotlin.math.abs(candidate - current) < 0.1
    ) {
        return null
    }
    return workoutStore.copy(
        estimatedVo2MaxMlKgMin = candidate,
        vo2MaxSource = candidateSource,
        vo2MaxEstimatedAtEpochDay = LocalDate.now().toEpochDay(),
    )
}

suspend fun getHistoricalRestingHeartRateFromHealthConnect(
    healthConnectClient: HealthConnectClient,
    lookbackDays: Long = 14
): Int? {
    val heartRatePermission = HealthPermission.getReadPermission(HeartRateRecord::class)
    val restingPermission = HealthPermission.getReadPermission(RestingHeartRateRecord::class)
    val sleepPermission = HealthPermission.getReadPermission(SleepSessionRecord::class)

    val grantedPermissions = healthConnectClient.permissionController.getGrantedPermissions()
    val canReadHeartRate = grantedPermissions.contains(heartRatePermission)
    val canReadResting = grantedPermissions.contains(restingPermission)
    val canReadSleep = grantedPermissions.contains(sleepPermission)

    if (!canReadHeartRate && !canReadResting) {
        return null
    }

    val endTime = Instant.now()
    val startTime = endTime.minus(Duration.ofDays(lookbackDays))
    val zoneId = ZoneId.systemDefault()
    val targetCoverageDays = lookbackDays.coerceAtLeast(1).toDouble()
    val estimates = mutableListOf<WeightedEstimate>()

    if (canReadResting) {
        val restingValues = mutableListOf<Double>()
        val restingDays = mutableSetOf<LocalDate>()
        var restingPageToken: String? = null
        do {
            val response = healthConnectClient.readRecords(
                ReadRecordsRequest(
                    recordType = RestingHeartRateRecord::class,
                    timeRangeFilter = TimeRangeFilter.between(startTime, endTime),
                    pageToken = restingPageToken
                )
            )
            response.records
                .asSequence()
                .onEach { restingDays.add(it.time.atZone(zoneId).toLocalDate()) }
                .map { it.beatsPerMinute.toDouble() }
                .filter { it > 0.0 }
                .forEach { restingValues.add(it) }
            restingPageToken = response.pageToken
        } while (restingPageToken != null)

        if (restingValues.isNotEmpty()) {
            val value = medianValue(restingValues)
            val dayCoverageFactor = (restingDays.size / targetCoverageDays).coerceIn(0.25, 1.0)
            val sampleFactor = (restingValues.size / 20.0).coerceIn(0.4, 1.0)
            estimates.add(
                WeightedEstimate(
                    value = value,
                    weight = 0.5 * dayCoverageFactor * sampleFactor
                )
            )
        }
    }

    if (canReadHeartRate) {
        val allSamples = mutableListOf<HeartRateRecord.Sample>()
        var hrPageToken: String? = null
        do {
            val response = healthConnectClient.readRecords(
                ReadRecordsRequest(
                    recordType = HeartRateRecord::class,
                    timeRangeFilter = TimeRangeFilter.between(startTime, endTime),
                    pageToken = hrPageToken
                )
            )

            response.records.forEach { record ->
                record.samples
                    .asSequence()
                    .filter { it.beatsPerMinute > 0 }
                    .forEach { allSamples.add(it) }
            }
            hrPageToken = response.pageToken
        } while (hrPageToken != null)

        if (allSamples.isNotEmpty()) {
            val sortedSamples = allSamples.sortedBy { it.time }

            if (canReadSleep) {
                val sleepSessions = mutableListOf<SleepSessionRecord>()
                var sleepPageToken: String? = null
                do {
                    val response = healthConnectClient.readRecords(
                        ReadRecordsRequest(
                            recordType = SleepSessionRecord::class,
                            timeRangeFilter = TimeRangeFilter.between(startTime, endTime),
                            pageToken = sleepPageToken
                        )
                    )
                    sleepSessions.addAll(response.records)
                    sleepPageToken = response.pageToken
                } while (sleepPageToken != null)

                val nightlyValues = sleepSessions.mapNotNull { session ->
                    val sessionBpms = sortedSamples
                        .asSequence()
                        .filter { it.time >= session.startTime && it.time <= session.endTime }
                        .map { it.beatsPerMinute.toDouble() }
                        .toList()
                    if (sessionBpms.isEmpty()) {
                        null
                    } else {
                        percentile(sessionBpms, 5.0)
                    }
                }

                if (nightlyValues.isNotEmpty()) {
                    val value = medianValue(nightlyValues)
                    val sleepCoverageFactor = (nightlyValues.size / targetCoverageDays).coerceIn(0.25, 1.0)
                    estimates.add(
                        WeightedEstimate(
                            value = value,
                            weight = 0.3 * sleepCoverageFactor
                        )
                    )
                }
            }

            // Fallback signal: estimate only from overnight low-variance samples to avoid workout-only skew.
            val filtered = sortedSamples.filterIndexed { index, sample ->
                if (sample.beatsPerMinute !in 30..120) {
                    return@filterIndexed false
                }
                if (index == 0) {
                    return@filterIndexed true
                }
                val previous = sortedSamples[index - 1]
                val seconds = Duration.between(previous.time, sample.time).seconds
                if (seconds <= 0 || seconds > 15) {
                    return@filterIndexed true
                }
                val delta = kotlin.math.abs(sample.beatsPerMinute - previous.beatsPerMinute)
                delta <= 3
            }

            val overnightByDay = filtered
                .asSequence()
                .filter {
                    val localTime = it.time.atZone(zoneId).toLocalTime()
                    localTime.hour in 0..5
                }
                .groupBy { it.time.atZone(zoneId).toLocalDate() }
            val dailyLowValues = overnightByDay.values.mapNotNull { daySamples ->
                val bpms = daySamples.map { it.beatsPerMinute.toDouble() }
                if (bpms.isEmpty()) null else percentile(bpms, 5.0)
            }

            val daysWithCoverage = overnightByDay.values.count { it.size >= 10 }
            if (daysWithCoverage >= 3 && dailyLowValues.isNotEmpty()) {
                val value = medianValue(dailyLowValues)
                val overnightCoverageFactor = (daysWithCoverage / targetCoverageDays).coerceIn(0.25, 1.0)
                estimates.add(
                    WeightedEstimate(
                        value = value,
                        weight = 0.2 * overnightCoverageFactor
                    )
                )
            }
        }
    }

    if (estimates.isEmpty()) {
        return null
    }

    val sourceMedian = medianValue(estimates.map { it.value })
    val inliers = estimates.filter { kotlin.math.abs(it.value - sourceMedian) <= 15.0 }
    val selectedEstimates = if (inliers.isNotEmpty()) inliers else estimates

    return weightedMedianValue(selectedEstimates).roundToInt().coerceIn(30, 120)
}

/** Latest height (cm) and weight (kg) readable from Health Connect; each is null when absent. */
data class HealthConnectBodyMeasurements(
    val heightCm: Int?,
    val weightKg: Double?
)

/**
 * Most recent HeightRecord and WeightRecord from Health Connect, or null members when the
 * matching permission is missing or no in-range record exists. Requires the
 * READ_HEIGHT / READ_WEIGHT permissions; gender has no Health Connect record.
 */
suspend fun getLatestBodyMeasurementsFromHealthConnect(
    healthConnectClient: HealthConnectClient
): HealthConnectBodyMeasurements {
    val heightPermission = HealthPermission.getReadPermission(HeightRecord::class)
    val weightPermission = HealthPermission.getReadPermission(WeightRecord::class)
    val grantedPermissions = try {
        healthConnectClient.permissionController.getGrantedPermissions()
    } catch (_: Exception) {
        emptySet()
    }
    val canReadHeight = grantedPermissions.contains(heightPermission)
    val canReadWeight = grantedPermissions.contains(weightPermission)
    if (!canReadHeight && !canReadWeight) {
        return HealthConnectBodyMeasurements(heightCm = null, weightKg = null)
    }

    var heightCm: Int? = null
    if (canReadHeight) {
        val response = try {
            healthConnectClient.readRecords(
                ReadRecordsRequest(
                    recordType = HeightRecord::class,
                    timeRangeFilter = TimeRangeFilter.between(
                        Instant.now().minus(Duration.ofDays(365)),
                        Instant.now()
                    )
                )
            )
        } catch (exception: Exception) {
            Log.e("WorkoutCoreUtils", "Failed reading height from Health Connect", exception)
            null
        }
        val latest = response?.records?.maxByOrNull { it.time }
        val meters = latest?.height?.inMeters
        if (meters != null && meters in 0.5..2.5) {
            heightCm = (meters * 100).roundToInt()
        }
    }

    var weightKg: Double? = null
    if (canReadWeight) {
        val response = try {
            healthConnectClient.readRecords(
                ReadRecordsRequest(
                    recordType = WeightRecord::class,
                    timeRangeFilter = TimeRangeFilter.between(
                        Instant.now().minus(Duration.ofDays(365)),
                        Instant.now()
                    )
                )
            )
        } catch (exception: Exception) {
            Log.e("WorkoutCoreUtils", "Failed reading weight from Health Connect", exception)
            null
        }
        val latest = response?.records?.maxByOrNull { it.time }
        val kilograms = latest?.weight?.inKilograms
        if (kilograms != null && kilograms in 20.0..400.0) {
            weightKg = (kilograms * 10).roundToInt() / 10.0
        }
    }

    return HealthConnectBodyMeasurements(heightCm = heightCm, weightKg = weightKg)
}

private data class WeightedEstimate(
    val value: Double,
    val weight: Double
)

private fun weightedMedianValue(estimates: List<WeightedEstimate>): Double {
    if (estimates.isEmpty()) {
        return 0.0
    }

    val positiveWeightEstimates = estimates.filter { it.weight > 0.0 }
    if (positiveWeightEstimates.isEmpty()) {
        return medianValue(estimates.map { it.value })
    }

    val sorted = positiveWeightEstimates.sortedBy { it.value }
    val totalWeight = sorted.sumOf { it.weight }
    val halfWeight = totalWeight / 2.0
    var cumulative = 0.0

    sorted.forEach { estimate ->
        cumulative += estimate.weight
        if (cumulative >= halfWeight) {
            return estimate.value
        }
    }

    return sorted.last().value
}

private fun percentile(values: List<Double>, p: Double): Double {
    if (values.isEmpty()) {
        return 0.0
    }
    val sorted = values.sorted()
    if (sorted.size == 1) {
        return sorted.first()
    }
    val clampedP = p.coerceIn(0.0, 100.0)
    val rank = (clampedP / 100.0) * (sorted.size - 1)
    val lowIndex = kotlin.math.floor(rank).toInt()
    val highIndex = kotlin.math.ceil(rank).toInt()
    if (lowIndex == highIndex) {
        return sorted[lowIndex]
    }
    val fraction = rank - lowIndex
    return sorted[lowIndex] + (sorted[highIndex] - sorted[lowIndex]) * fraction
}

private fun medianValue(values: List<Double>): Double {
    if (values.isEmpty()) {
        return 0.0
    }
    val sorted = values.sorted()
    val n = sorted.size
    return if (n % 2 == 1) {
        sorted[n / 2]
    } else {
        (sorted[n / 2 - 1] + sorted[n / 2]) / 2.0
    }
}

fun calculateVolume(weight: Double, reps: Int): Double {
    if(weight == 0.0) return reps.toDouble()
    return weight * reps
}

fun calculateOneRepMax(weight: Double, reps: Int): Double =
    weight * reps.toDouble().pow(0.10)

fun Double.round(decimals: Int): Double {
    var multiplier = 1.0
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.round(this * multiplier) / multiplier
}

fun Float.round(decimals: Int): Float {
    var multiplier = 1.0f
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.round(this * multiplier) / multiplier
}

