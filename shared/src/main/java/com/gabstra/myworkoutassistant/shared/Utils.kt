package com.gabstra.myworkoutassistant.shared

import android.content.Context
import android.content.pm.PackageManager
import android.util.Log
import androidx.compose.ui.graphics.Color
import com.gabstra.myworkoutassistant.shared.adapters.AccessoryEquipmentAdapter
import com.gabstra.myworkoutassistant.shared.adapters.AppBackupStreamingAdapterFactory
import com.gabstra.myworkoutassistant.shared.adapters.EquipmentAdapter
import com.gabstra.myworkoutassistant.shared.adapters.ExerciseSessionSnapshotAdapter
import com.gabstra.myworkoutassistant.shared.adapters.ExerciseLibraryPackageAdapter
import com.gabstra.myworkoutassistant.shared.adapters.ExternalHeartRateConfigAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalDateAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalDateTimeAdapter
import com.gabstra.myworkoutassistant.shared.adapters.LocalTimeAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetAdapter
import com.gabstra.myworkoutassistant.shared.adapters.SetDataAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutComponentAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutHistoryAdapter
import com.gabstra.myworkoutassistant.shared.adapters.UIntAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutPlanPackageAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutPlanAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutRecordAdapter
import com.gabstra.myworkoutassistant.shared.adapters.WorkoutStoreAdapter
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.equipments.Machine
import com.gabstra.myworkoutassistant.shared.equipments.PlateLoadedCable
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.EnduranceSetData
import com.gabstra.myworkoutassistant.shared.setdata.RestSetData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import com.gabstra.myworkoutassistant.shared.setdata.SetData
import com.gabstra.myworkoutassistant.shared.setdata.SetSubCategory
import com.gabstra.myworkoutassistant.shared.setdata.TimedDurationSetData
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.sets.BodyWeightSet
import com.gabstra.myworkoutassistant.shared.sets.WeightedEffortSet
import com.gabstra.myworkoutassistant.shared.sets.EnduranceSet
import com.gabstra.myworkoutassistant.shared.sets.RestSet
import com.gabstra.myworkoutassistant.shared.sets.RunningSet
import com.gabstra.myworkoutassistant.shared.sets.Set
import com.gabstra.myworkoutassistant.shared.sets.TimedDurationSet
import com.gabstra.myworkoutassistant.shared.sets.WeightSet
import com.gabstra.myworkoutassistant.shared.utils.SimpleSet
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Rest
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import com.gabstra.myworkoutassistant.shared.workoutcomponents.WorkoutComponent
import com.google.gson.Gson
import com.google.gson.GsonBuilder
import com.google.gson.JsonParser
import java.io.Reader
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Locale
import java.util.UUID
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

private val storeWriter: Gson by lazy {
    GsonBuilder()
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Dumbbells::class.java, EquipmentAdapter())
        .registerTypeAdapter(Dumbbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(Machine::class.java, EquipmentAdapter())
        .registerTypeAdapter(CardioMachine::class.java, EquipmentAdapter())
        .registerTypeAdapter(PlateLoadedCable::class.java, EquipmentAdapter())
        .registerTypeAdapter(Barbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(WeightSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSet::class.java, SetAdapter())
        .registerTypeAdapter(TimedDurationSet::class.java, SetAdapter())
        .registerTypeAdapter(EnduranceSet::class.java, SetAdapter())
        .registerTypeAdapter(RestSet::class.java, SetAdapter())
        .registerTypeAdapter(RunningSet::class.java, SetAdapter())
        .registerTypeAdapter(WeightedEffortSet::class.java, SetAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(WorkoutRecord::class.java, WorkoutRecordAdapter())
        .create()
}

fun fromWorkoutStoreToJSON(workoutStore: WorkoutStore): String = storeWriter.toJson(workoutStore)


fun fromJSONToWorkoutStore(json: String): WorkoutStore {
    val gson = GsonBuilder()
        .registerTypeAdapter(WorkoutStore::class.java, WorkoutStoreAdapter())
        .registerTypeAdapter(WorkoutPlan::class.java, WorkoutPlanAdapter())
        .registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(WeightLoadedEquipment::class.java,EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(Set::class.java, SetAdapter())
        .registerTypeAdapter(Workout::class.java, WorkoutAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .create()
    return gson.fromJson(json, WorkoutStore::class.java)
}

fun fromWorkoutPlanPackageToJSON(workoutPlanPackage: WorkoutPlanPackage): String {
    val gson = GsonBuilder()
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Dumbbells::class.java, EquipmentAdapter())
        .registerTypeAdapter(Dumbbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(Machine::class.java, EquipmentAdapter())
        .registerTypeAdapter(CardioMachine::class.java, EquipmentAdapter())
        .registerTypeAdapter(PlateLoadedCable::class.java, EquipmentAdapter())
        .registerTypeAdapter(Barbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(WeightSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSet::class.java, SetAdapter())
        .registerTypeAdapter(TimedDurationSet::class.java, SetAdapter())
        .registerTypeAdapter(EnduranceSet::class.java, SetAdapter())
        .registerTypeAdapter(RestSet::class.java, SetAdapter())
        .registerTypeAdapter(RunningSet::class.java, SetAdapter())
        .registerTypeAdapter(WeightedEffortSet::class.java, SetAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(WorkoutHistory::class.java, WorkoutHistoryAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
        .create()
    return gson.toJson(workoutPlanPackage)
}

fun fromJSONToExerciseLibraryPackage(json: String): ExerciseLibraryPackage {
    val gson = GsonBuilder()
        .registerTypeAdapter(ExerciseLibraryPackage::class.java, ExerciseLibraryPackageAdapter())
        .registerTypeAdapter(WeightLoadedEquipment::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .create()
    return gson.fromJson(json, ExerciseLibraryPackage::class.java)
}

fun fromJSONToWorkoutPlanPackage(json: String): WorkoutPlanPackage {
    val gson = GsonBuilder()
        .registerTypeAdapter(WorkoutPlanPackage::class.java, WorkoutPlanPackageAdapter())
        .registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(WeightLoadedEquipment::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(Set::class.java, SetAdapter())
        .registerTypeAdapter(Workout::class.java, WorkoutAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .create()
    return gson.fromJson(json, WorkoutPlanPackage::class.java)
}

fun logLargeString(tag: String, content: String, chunkSize: Int  = 200) {
    var i = 0
    while (i < content.length) {
        Log.d(tag, content.substring(i, Math.min(content.length, i + chunkSize)))
        i += chunkSize
    }
}

private val backupWriter: Gson by lazy {
    GsonBuilder()
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Dumbbells::class.java, EquipmentAdapter())
        .registerTypeAdapter(Dumbbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(Machine::class.java, EquipmentAdapter())
        .registerTypeAdapter(CardioMachine::class.java, EquipmentAdapter())
        .registerTypeAdapter(PlateLoadedCable::class.java, EquipmentAdapter())
        .registerTypeAdapter(Barbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(WeightSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSet::class.java, SetAdapter())
        .registerTypeAdapter(TimedDurationSet::class.java, SetAdapter())
        .registerTypeAdapter(EnduranceSet::class.java, SetAdapter())
        .registerTypeAdapter(RestSet::class.java, SetAdapter())
        .registerTypeAdapter(RunningSet::class.java, SetAdapter())
        .registerTypeAdapter(WeightedEffortSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(EnduranceSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(TimedDurationSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(WeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(RestSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
        .create()
}

fun fromAppBackupToJSON(appBackup: AppBackup): String = backupWriter.toJson(appBackup)

internal fun storeJsonForBackup(store: WorkoutStore): String = backupWriter.toJson(store)

fun fromAppBackupToJSONPrettyPrint(appBackup: AppBackup) : String {
    val gson = GsonBuilder()
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Dumbbells::class.java, EquipmentAdapter())
        .registerTypeAdapter(Dumbbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(Machine::class.java, EquipmentAdapter())
        .registerTypeAdapter(CardioMachine::class.java, EquipmentAdapter())
        .registerTypeAdapter(PlateLoadedCable::class.java, EquipmentAdapter())
        .registerTypeAdapter(Barbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(WeightSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSet::class.java, SetAdapter())
        .registerTypeAdapter(TimedDurationSet::class.java, SetAdapter())
        .registerTypeAdapter(EnduranceSet::class.java, SetAdapter())
        .registerTypeAdapter(RestSet::class.java, SetAdapter())
        .registerTypeAdapter(RunningSet::class.java, SetAdapter())
        .registerTypeAdapter(WeightedEffortSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(EnduranceSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(TimedDurationSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(WeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(RestSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(WorkoutRecord::class.java, WorkoutRecordAdapter())
        .registerTypeAdapter(WorkoutHistory::class.java, WorkoutHistoryAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
        .setPrettyPrinting()
        .create()

    return gson.toJson(appBackup)
}

enum class BackupFileType {
    FULL_BACKUP,
    APP_BACKUP,
    INCREMENTAL_APP_BACKUP,
    EXERCISE_LIBRARY_PACKAGE,
    WORKOUT_PLAN_PACKAGE,
    PLAN_UPDATE,
    WORKOUT_STORE,
    UNKNOWN
}

/**
 * Detects the type of backup file by examining its JSON structure.
 * - AppBackup has a "WorkoutStore" field (capital W)
 * - WorkoutPlanPackage has "name", "workouts", and "equipments" at root level
 * - WorkoutStore has "workouts" plus user/global root fields like "birthDateYear"
 * 
 * @param json The JSON string to analyze
 * @return The detected file type, or UNKNOWN if detection fails
 */
fun detectBackupFileType(json: String): BackupFileType {
    return try {
        val jsonElement = JsonParser.parseString(json)
        if (!jsonElement.isJsonObject) {
            return BackupFileType.UNKNOWN
        }
        
        val jsonObject = jsonElement.asJsonObject
        
        val format = jsonObject.get("format")?.takeIf { it.isJsonPrimitive }?.asString
        if (format == FULL_BACKUP_FORMAT) {
            return BackupFileType.FULL_BACKUP
        }
        if (format == APP_BACKUP_ARCHIVE_FORMAT) {
            return BackupFileType.INCREMENTAL_APP_BACKUP
        }
        if (format == PLAN_UPDATE_FORMAT) {
            return BackupFileType.PLAN_UPDATE
        }
        if (format == EXERCISE_LIBRARY_PACKAGE_FORMAT) {
            return BackupFileType.EXERCISE_LIBRARY_PACKAGE
        }

        // Check for AppBackup structure (has "WorkoutStore" field)
        if (jsonObject.has("WorkoutStore")) {
            return BackupFileType.APP_BACKUP
        }
        
        // Check for WorkoutPlanPackage structure before WorkoutStore
        if (
            jsonObject.has("name") &&
            jsonObject.has("workouts") &&
            jsonObject.has("equipments") &&
            !jsonObject.has("birthDateYear")
        ) {
            return BackupFileType.WORKOUT_PLAN_PACKAGE
        }

        // Check for WorkoutStore structure (has "workouts" and user/global root fields)
        if (
            jsonObject.has("workouts") &&
            jsonObject.has("birthDateYear") &&
            jsonObject.has("weightKg") &&
            jsonObject.has("progressionPercentageAmount")
        ) {
            return BackupFileType.WORKOUT_STORE
        }
        
        BackupFileType.UNKNOWN
    } catch (e: Exception) {
        BackupFileType.UNKNOWN
    }
}

/** Gson configured for AppBackup trees; shared with [FullBackup] JSON. */
private val sharedBackupGson: Gson by lazy(LazyThreadSafetyMode.SYNCHRONIZED) {
    GsonBuilder()
        .registerTypeAdapterFactory(AppBackupStreamingAdapterFactory())
        .registerTypeAdapter(WorkoutStore::class.java, WorkoutStoreAdapter())
        .registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(WeightLoadedEquipment::class.java,EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(Set::class.java, SetAdapter())
        .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
        .registerTypeAdapter(Workout::class.java, WorkoutAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(SetData::class.java, SetDataAdapter())
        .registerTypeAdapter(WorkoutRecord::class.java, WorkoutRecordAdapter())
        .registerTypeAdapter(WorkoutHistory::class.java, WorkoutHistoryAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
        .create()
}

internal fun backupGson(): Gson = sharedBackupGson

fun fromJSONtoAppBackup(json: String): AppBackup = backupGson().fromJson(json, AppBackup::class.java)

fun fromJSONtoAppBackup(reader: Reader): AppBackup = backupGson().fromJson(reader, AppBackup::class.java)

fun fromBackupJsonToAppBackup(json: String): AppBackup {
    return when (detectBackupFileType(json)) {
        BackupFileType.INCREMENTAL_APP_BACKUP -> {
            fromIncrementalBackupArchiveToAppBackup(fromJSONToAppBackupArchive(json))
        }

        BackupFileType.APP_BACKUP -> fromJSONtoAppBackup(json)
        else -> fromJSONtoAppBackup(json)
    }
}

fun fromAppBackupArchiveToJSON(appBackupArchive: AppBackupArchive): String {
    return appBackupArchiveGsonBuilder().create().toJson(appBackupArchive)
}

fun fromAppBackupArchiveToJSONPrettyPrint(appBackupArchive: AppBackupArchive): String {
    return appBackupArchiveGsonBuilder()
        .setPrettyPrinting()
        .create()
        .toJson(appBackupArchive)
}

fun fromJSONToAppBackupArchive(json: String): AppBackupArchive {
    return appBackupArchiveGsonBuilder()
        .create()
        .fromJson(json, AppBackupArchive::class.java)
}

fun createAppBackupArchive(
    appBackup: AppBackup,
    createdAt: LocalDateTime = LocalDateTime.now()
): AppBackupArchive {
    return AppBackupArchive(
        baseBackup = appBackup,
        baseHash = calculateAppBackupHash(appBackup),
        createdAt = createdAt,
        lastCompactedAt = createdAt,
    )
}

fun compactAppBackupArchive(
    appBackup: AppBackup,
    existingArchive: AppBackupArchive,
    compactedAt: LocalDateTime = LocalDateTime.now()
): AppBackupArchive {
    return AppBackupArchive(
        baseBackup = appBackup,
        baseHash = calculateAppBackupHash(appBackup),
        createdAt = existingArchive.createdAt,
        lastCompactedAt = compactedAt,
    )
}

fun buildAppBackupArchiveWithCurrentBackup(
    existingArchive: AppBackupArchive,
    currentBackup: AppBackup,
    createdAt: LocalDateTime = LocalDateTime.now()
): AppBackupArchive {
    val previousBackup = fromIncrementalBackupArchiveToAppBackup(existingArchive)
    val delta = buildAppBackupDelta(
        previousBackup = previousBackup,
        currentBackup = currentBackup,
        createdAt = createdAt
    )
    if (delta.previousHash == delta.resultHash) return existingArchive
    // List deltas cannot represent every change (e.g. deletion receipts or list ordering).
    // Store a full checkpoint rather than publishing an archive that cannot replay exactly.
    if (delta.isEmpty() || calculateAppBackupHash(applyAppBackupDelta(previousBackup, delta)) != delta.resultHash) {
        return compactAppBackupArchive(currentBackup, existingArchive, createdAt)
    }
    return existingArchive.copy(deltas = existingArchive.deltas + delta)
}

fun buildAppBackupDelta(
    previousBackup: AppBackup,
    currentBackup: AppBackup,
    createdAt: LocalDateTime = LocalDateTime.now()
): AppBackupDelta {
    return AppBackupDelta(
        createdAt = createdAt,
        previousHash = calculateAppBackupHash(previousBackup),
        resultHash = calculateAppBackupHash(currentBackup),
        workoutStore = currentBackup.WorkoutStore.takeIf { it != previousBackup.WorkoutStore },
        workoutHistories = buildListDelta(previousBackup.WorkoutHistories, currentBackup.WorkoutHistories) { it.id.toString() },
        setHistories = buildListDelta(previousBackup.SetHistories, currentBackup.SetHistories) { it.id.toString() },
        restHistories = buildListDelta(previousBackup.RestHistories.orEmpty(), currentBackup.RestHistories.orEmpty()) { it.id.toString() },
        exerciseInfos = buildListDelta(previousBackup.ExerciseInfos, currentBackup.ExerciseInfos) { it.id.toString() },
        workoutSchedules = buildListDelta(previousBackup.WorkoutSchedules, currentBackup.WorkoutSchedules) { it.id.toString() },
        workoutRecords = buildListDelta(previousBackup.WorkoutRecords, currentBackup.WorkoutRecords) { it.id.toString() },
        exerciseSessionProgressions = buildListDelta(
            previousBackup.ExerciseSessionProgressions,
            currentBackup.ExerciseSessionProgressions
        ) { it.id.toString() },
        errorLogs = buildListDelta(previousBackup.ErrorLogs.orEmpty(), currentBackup.ErrorLogs.orEmpty()) { it.id },
        exerciseMovements = buildListDelta(
            previousBackup.ExerciseMovements.orEmpty(),
            currentBackup.ExerciseMovements.orEmpty()
        ) { "${it.movementRef.movementId}:${it.movementRef.contentHash}" },
    )
}

fun fromIncrementalBackupArchiveToAppBackup(appBackupArchive: AppBackupArchive): AppBackup {
    require(appBackupArchive.format == APP_BACKUP_ARCHIVE_FORMAT) {
        "Unsupported backup archive format: ${appBackupArchive.format}"
    }
    require(appBackupArchive.formatVersion == APP_BACKUP_ARCHIVE_FORMAT_VERSION) {
        "Unsupported backup archive format version: ${appBackupArchive.formatVersion}"
    }

    var currentBackup = appBackupArchive.baseBackup
    var currentHash = calculateAppBackupHash(currentBackup)
    require(currentHash == appBackupArchive.baseHash) {
        "Incremental backup base hash mismatch."
    }

    appBackupArchive.deltas.forEach { delta ->
        require(delta.previousHash == currentHash) {
            "Incremental backup delta chain is out of order or corrupted."
        }
        currentBackup = applyAppBackupDelta(currentBackup, delta)
        currentHash = calculateAppBackupHash(currentBackup)
        require(delta.resultHash == currentHash) {
            "Incremental backup delta result hash mismatch."
        }
    }

    return currentBackup
}

fun calculateAppBackupHash(appBackup: AppBackup): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val hashBytes = digest.digest(fromAppBackupToJSON(appBackup).toByteArray(Charsets.UTF_8))
    return hashBytes.joinToString("") { "%02x".format(it) }
}

fun calculateWorkoutStoreHash(workoutStore: WorkoutStore): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val hashBytes = digest.digest(fromWorkoutStoreToJSON(workoutStore).toByteArray(Charsets.UTF_8))
    return hashBytes.joinToString("") { "%02x".format(it) }
}

private fun appBackupArchiveGsonBuilder(): GsonBuilder {
    return GsonBuilder()
        .registerTypeAdapter(WorkoutStore::class.java, WorkoutStoreAdapter())
        .registerTypeAdapter(WorkoutComponent::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Exercise::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Rest::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Superset::class.java, WorkoutComponentAdapter())
        .registerTypeAdapter(Dumbbells::class.java, EquipmentAdapter())
        .registerTypeAdapter(Dumbbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(Machine::class.java, EquipmentAdapter())
        .registerTypeAdapter(CardioMachine::class.java, EquipmentAdapter())
        .registerTypeAdapter(PlateLoadedCable::class.java, EquipmentAdapter())
        .registerTypeAdapter(Barbell::class.java, EquipmentAdapter())
        .registerTypeAdapter(WeightLoadedEquipment::class.java, EquipmentAdapter())
        .registerTypeAdapter(AccessoryEquipment::class.java, AccessoryEquipmentAdapter())
        .registerTypeAdapter(WeightSet::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSet::class.java, SetAdapter())
        .registerTypeAdapter(TimedDurationSet::class.java, SetAdapter())
        .registerTypeAdapter(EnduranceSet::class.java, SetAdapter())
        .registerTypeAdapter(RestSet::class.java, SetAdapter())
        .registerTypeAdapter(RunningSet::class.java, SetAdapter())
        .registerTypeAdapter(WeightedEffortSet::class.java, SetAdapter())
        .registerTypeAdapter(Set::class.java, SetAdapter())
        .registerTypeAdapter(BodyWeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(EnduranceSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(TimedDurationSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(WeightSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(RestSetData::class.java, SetDataAdapter())
        .registerTypeAdapter(SetData::class.java, SetDataAdapter())
        .registerTypeAdapter(ExerciseSessionSnapshot::class.java, ExerciseSessionSnapshotAdapter())
        .registerTypeAdapter(LocalDate::class.java, LocalDateAdapter())
        .registerTypeAdapter(LocalTime::class.java, LocalTimeAdapter())
        .registerTypeAdapter(LocalDateTime::class.java, LocalDateTimeAdapter())
        .registerTypeAdapter(ExternalHeartRateConfig::class.java, ExternalHeartRateConfigAdapter())
        .registerTypeAdapter(Workout::class.java, WorkoutAdapter())
        .registerTypeAdapter(WorkoutRecord::class.java, WorkoutRecordAdapter())
        .registerTypeAdapter(WorkoutHistory::class.java, WorkoutHistoryAdapter())
        .registerTypeAdapter(UInt::class.java, UIntAdapter())
}

private fun applyAppBackupDelta(
    appBackup: AppBackup,
    delta: AppBackupDelta
): AppBackup {
    val restHistories = if (appBackup.RestHistories == null && delta.restHistories.isEmpty()) {
        null
    } else {
        applyListDelta(appBackup.RestHistories.orEmpty(), delta.restHistories) { it.id.toString() }
    }
    val errorLogs = if (appBackup.ErrorLogs == null && delta.errorLogs.isEmpty()) {
        null
    } else {
        applyListDelta(appBackup.ErrorLogs.orEmpty(), delta.errorLogs) { it.id }.takeIf { it.isNotEmpty() }
    }
    val exerciseMovements = if (delta.exerciseMovements.isEmpty()) {
        // An explicitly empty list and an omitted list have different serialized hashes.
        appBackup.ExerciseMovements
    } else {
        applyListDelta(appBackup.ExerciseMovements.orEmpty(), delta.exerciseMovements) {
            "${it.movementRef.movementId}:${it.movementRef.contentHash}"
        }.takeIf { it.isNotEmpty() }
    }
    return appBackup.copy(
        WorkoutStore = delta.workoutStore ?: appBackup.WorkoutStore,
        WorkoutHistories = applyListDelta(appBackup.WorkoutHistories, delta.workoutHistories) { it.id.toString() },
        SetHistories = applyListDelta(appBackup.SetHistories, delta.setHistories) { it.id.toString() },
        RestHistories = restHistories,
        ExerciseInfos = applyListDelta(appBackup.ExerciseInfos, delta.exerciseInfos) { it.id.toString() },
        WorkoutSchedules = applyListDelta(appBackup.WorkoutSchedules, delta.workoutSchedules) { it.id.toString() },
        WorkoutRecords = applyListDelta(appBackup.WorkoutRecords, delta.workoutRecords) { it.id.toString() },
        ExerciseSessionProgressions = applyListDelta(
            appBackup.ExerciseSessionProgressions,
            delta.exerciseSessionProgressions
        ) { it.id.toString() },
        ErrorLogs = errorLogs,
        ExerciseMovements = exerciseMovements,
    )
}

private fun <T> buildListDelta(
    previousItems: List<T>,
    currentItems: List<T>,
    idOf: (T) -> String
): BackupListDelta<T> {
    val previousById = previousItems.associateBy(idOf)
    val currentById = currentItems.associateBy(idOf)
    val upserts = currentItems.filter { currentItem ->
        previousById[idOf(currentItem)] != currentItem
    }
    val deletes = (previousById.keys - currentById.keys).sorted()
    return BackupListDelta(upserts = upserts, deletes = deletes)
}

private fun <T> applyListDelta(
    previousItems: List<T>,
    delta: BackupListDelta<T>,
    idOf: (T) -> String
): List<T> {
    val deletes = delta.deletes.toHashSet()
    val itemsById = LinkedHashMap<String, T>()
    previousItems.forEach { item ->
        val id = idOf(item)
        if (id !in deletes) {
            itemsById[id] = item
        }
    }
    delta.upserts.forEach { item ->
        itemsById[idOf(item)] = item
    }
    return itemsById.values.toList()
}

fun initializeSetData(set: Set): SetData = when (set) {
    is WeightSet -> WeightSetData(set.reps, set.weight,0.0,set.subCategory)
    is BodyWeightSet -> BodyWeightSetData(set.reps,set.additionalWeight,0.0,0.0,set.subCategory)
    is TimedDurationSet -> TimedDurationSetData(set.timeInMillis,set.timeInMillis,set.autoStart,set.autoStop, actualWeight = set.targetWeight, durationProgressionSnapshot = set.durationProgressionSnapshot)
    is EnduranceSet -> EnduranceSetData(set.timeInMillis,0,set.autoStart,set.autoStop, actualWeight = set.targetWeight)
    is WeightedEffortSet -> EnduranceSetData(set.timeInMillis ?: 0,0,set.autoStart,set.autoStop, actualWeight = set.targetWeight)
    is RestSet -> RestSetData(set.timeInSeconds,set.timeInSeconds,set.subCategory)
    is RunningSet -> RunningSetData()
}

fun getNewSet(set: Set): Set = when (set) {
    is WeightSet -> WeightSet(UUID.randomUUID(),set.reps, set.weight,set.subCategory, set.shouldReapplyHistoryToSet)
    is BodyWeightSet -> BodyWeightSet(UUID.randomUUID(),set.reps,set.additionalWeight,set.subCategory, set.shouldReapplyHistoryToSet)
    is TimedDurationSet -> TimedDurationSet(UUID.randomUUID(),set.timeInMillis,set.autoStart,set.autoStop, set.shouldReapplyHistoryToSet, set.targetWeight)
    is EnduranceSet -> EnduranceSet(UUID.randomUUID(),set.timeInMillis,set.autoStart,set.autoStop, set.shouldReapplyHistoryToSet, set.targetWeight)
    is RestSet -> RestSet(UUID.randomUUID(),set.timeInSeconds,set.subCategory, set.shouldReapplyHistoryToSet)
    is RunningSet -> RunningSet(UUID.randomUUID(),set.shouldReapplyHistoryToSet)
    is WeightedEffortSet -> WeightedEffortSet(UUID.randomUUID(),set.targetDistanceMeters,set.timeInMillis,set.targetWeight,set.autoStart,set.autoStop,set.shouldReapplyHistoryToSet,set.note)
}

fun copySetData(setData: SetData): SetData = when (setData) {
    is WeightSetData -> setData.copy()
    is BodyWeightSetData -> setData.copy()
    is TimedDurationSetData -> setData.copy()
    is EnduranceSetData -> setData.copy()
    is RestSetData -> setData.copy()
    is RunningSetData -> setData.copy()
}

fun isSetDataValid(set: Set, setData: SetData): Boolean {
    return when (set) {
        is WeightSet -> setData is WeightSetData
        is BodyWeightSet -> setData is BodyWeightSetData
        is TimedDurationSet -> setData is TimedDurationSetData
        is EnduranceSet -> setData is EnduranceSetData
        is RestSet -> setData is RestSetData
        is RunningSet -> setData is RunningSetData
        is WeightedEffortSet -> setData is EnduranceSetData
    }
}

fun getNewSetFromRestHistory(restHistory: RestHistory): Set {
    val setData = restHistory.setData as? RestSetData ?: return RestSet(
        id = restHistory.restSetId,
        timeInSeconds = 0,
        subCategory = SetSubCategory.WorkSet,
        shouldReapplyHistoryToSet = false
    )
    return RestSet(
        id = restHistory.restSetId,
        timeInSeconds = setData.startTimer,
        subCategory = setData.subCategory,
        shouldReapplyHistoryToSet = false
    )
}

fun getNewSetFromSetHistory(
    setHistory: SetHistory,
    shouldReapplyHistoryToSet: Boolean? = null
): Set {
    when (val setData = setHistory.setData) {
        is WeightSetData -> {
            return WeightSet(
                id = setHistory.setId,
                reps = setData.actualReps,
                weight = setData.actualWeight,
                subCategory = setData.subCategory,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: true
            )
        }

        is BodyWeightSetData -> {
            return BodyWeightSet(
                id = setHistory.setId,
                reps = setData.actualReps,
                additionalWeight = setData.additionalWeight,
                subCategory = setData.subCategory,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: true
            )
        }

        is TimedDurationSetData -> {
            return TimedDurationSet(
                id = setHistory.setId,
                timeInMillis = setData.startTimer,
                autoStart = setData.autoStart,
                autoStop = setData.autoStop,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: true,
                targetWeight = setData.actualWeight,
                durationProgressionSnapshot = setData.durationProgressionSnapshot
            )
        }

        is EnduranceSetData -> {
            return EnduranceSet(
                id = setHistory.setId,
                timeInMillis = setData.startTimer,
                autoStart = setData.autoStart,
                autoStop = setData.autoStop,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: true,
                targetWeight = setData.actualWeight
            )
        }

        is RestSetData -> {
            return RestSet(
                id = setHistory.setId,
                timeInSeconds = setData.startTimer,
                subCategory = setData.subCategory,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: false
            )
        }

        is RunningSetData -> {
            return RunningSet(
                id = setHistory.setId,
                shouldReapplyHistoryToSet = shouldReapplyHistoryToSet ?: false
            )
        }
    }
}

fun applySetHistoryToProgrammedSet(set: Set, setHistory: SetHistory?): Set {
    if (setHistory == null || !set.shouldReapplyHistoryToSet || !isSetDataValid(set, setHistory.setData)) {
        return set
    }
    return getNewSetFromSetHistory(
        setHistory = setHistory,
        shouldReapplyHistoryToSet = set.shouldReapplyHistoryToSet
    )
}

fun applyCompletedSetHistoryToSet(set: Set, setHistory: SetHistory?): Set {
    if (setHistory == null || !isSetDataValid(set, setHistory.setData)) {
        return set
    }
    return getNewSetFromSetHistory(
        setHistory = setHistory,
        shouldReapplyHistoryToSet = set.shouldReapplyHistoryToSet
    )
}

fun ExerciseSessionSnapshot.toSets(): List<Set> = sets.map { it.set }

fun ExerciseSessionSnapshot.toExecutedSimpleSets(): List<SimpleSet> = sets.mapNotNull { snapshot ->
    snapshot.simpleSet?.takeIf { snapshot.wasExecuted && !snapshot.wasSkipped }
}

fun exerciseSessionSnapshotFromSets(sets: List<Set>): ExerciseSessionSnapshot =
    ExerciseSessionSnapshot(
        sets = sets.map { set ->
            SessionSetSnapshot(setId = set.id, set = set)
        }
    )

fun exerciseSessionSnapshotFromLegacySetHistories(setHistories: List<SetHistory>): ExerciseSessionSnapshot {
    val latestSetHistoriesById = linkedMapOf<UUID, SetHistory>()
    setHistories
        .sortedBy { it.order.toInt() }
        .forEach { setHistory ->
            if (!isTemporarySessionOnlySetData(setHistory.setData)) {
                latestSetHistoriesById[setHistory.setId] = setHistory
            }
        }

    return ExerciseSessionSnapshot(
        sets = latestSetHistoriesById.values.map { setHistory ->
            SessionSetSnapshot(
                setId = setHistory.setId,
                set = getNewSetFromSetHistory(setHistory),
                simpleSet = setHistory.toSimpleSetOrNull(),
                wasExecuted = true,
                wasSkipped = setHistory.skipped
            )
        }
    )
}

fun buildExerciseSessionSnapshot(
    currentSets: List<Set>,
    setHistories: List<SetHistory>,
    restHistories: List<RestHistory> = emptyList(),
    preservePrescription: Boolean = false
): ExerciseSessionSnapshot {
    val latestSetHistoryById = linkedMapOf<UUID, SetHistory>()
    setHistories
        .sortedBy { it.order.toInt() }
        .forEach { setHistory ->
            if (!isTemporarySessionOnlySetData(setHistory.setData)) {
                latestSetHistoryById[setHistory.setId] = setHistory
            }
        }

    val latestRestHistoryByRestSetId = linkedMapOf<UUID, RestHistory>()
    restHistories
        .sortedBy { it.order.toInt() }
        .forEach { restHistory ->
            val sd = restHistory.setData
            if (sd is RestSetData && !isTemporarySessionOnlySetData(sd)) {
                latestRestHistoryByRestSetId[restHistory.restSetId] = restHistory
            }
        }

    return ExerciseSessionSnapshot(
        sets = currentSets
            .filterNot(::isTemporarySessionOnlySet)
            .map { set ->
                val setHistory = latestSetHistoryById[set.id]
                val resolvedSet = when {
                    setHistory != null && isSetDataValid(set, setHistory.setData) ->
                        if (preservePrescription) set else applyCompletedSetHistoryToSet(set, setHistory)
                    set is RestSet -> {
                        val rh = latestRestHistoryByRestSetId[set.id]
                        if (rh != null) {
                            val fromRest = getNewSetFromRestHistory(rh)
                            if (fromRest is RestSet) {
                                fromRest.copy(shouldReapplyHistoryToSet = set.shouldReapplyHistoryToSet)
                            } else {
                                set
                            }
                        } else {
                            set
                        }
                    }
                    else -> set
                }
                val restOnlyExecuted = set is RestSet && latestRestHistoryByRestSetId[set.id] != null
                SessionSetSnapshot(
                    setId = set.id,
                    set = resolvedSet,
                    simpleSet = setHistory?.toSimpleSetOrNull(),
                    wasExecuted = setHistory != null || restOnlyExecuted,
                    wasSkipped = setHistory?.skipped ?: false
                )
            }
    )
}

fun isTemporarySessionOnlySet(set: Set): Boolean = when (set) {
    is WeightSet -> set.subCategory == SetSubCategory.RestPauseSet || set.subCategory == SetSubCategory.CalibrationSet
    is BodyWeightSet -> set.subCategory == SetSubCategory.RestPauseSet || set.subCategory == SetSubCategory.CalibrationSet
    is RestSet -> set.subCategory == SetSubCategory.RestPauseSet || set.subCategory == SetSubCategory.CalibrationSet
    else -> false
}

fun isTemporarySessionOnlySetData(setData: SetData): Boolean = when (setData) {
    is WeightSetData -> setData.subCategory == SetSubCategory.RestPauseSet || setData.subCategory == SetSubCategory.CalibrationSet
    is BodyWeightSetData -> setData.subCategory == SetSubCategory.RestPauseSet || setData.subCategory == SetSubCategory.CalibrationSet
    is RestSetData -> setData.subCategory == SetSubCategory.RestPauseSet || setData.subCategory == SetSubCategory.CalibrationSet
    else -> false
}

fun SetHistory.toSimpleSetOrNull(): SimpleSet? = when (val setData = setData) {
    is WeightSetData -> SimpleSet(weight = setData.actualWeight, reps = setData.actualReps)
    is BodyWeightSetData -> SimpleSet(weight = setData.getWeight(), reps = setData.actualReps)
    else -> null
}

val colorsByZone = arrayOf(
    MediumLighterGray, // Not used
    Color(0xFF5ca6dd), // Blue
    Color(0xFF2bbb66), // Green
    Color(0xFFaca228), // Yellow
    Color(0xFFdf8629), // Orange
    Color(0xFFfa695e)  // Red
)

//define an array that for each zone, contains the upper and lower limit in percentage
val zoneRanges = arrayOf(
    0f to 50f,
    50f to 60f,
    60f to 70f,
    70f to 80f,
    80f to 90f,
    90f to 100f
)

fun reduceColorLuminance(
    color: Color,
    factor: Float = 0.3f
): Color {
    val f = factor.coerceIn(0f, 1f)

    // Original
    val r0 = color.red
    val g0 = color.green
    val b0 = color.blue
    val a0 = color.alpha

    // Convert RGB -> HSL
    val max = maxOf(r0, g0, b0)
    val min = minOf(r0, g0, b0)
    val delta = max - min

    val l0 = (max + min) / 2f

    // Grayscale edge case
    if (delta == 0f) {
        val targetL = (l0 * f).coerceIn(0f, 1f)
        return Color(targetL, targetL, targetL, a0)
    }

    // Saturation
    val s0 = if (l0 > 0.5f) delta / (2f - max - min) else delta / (max + min)

    // Hue
    val h0 = (when {
        max == r0 -> {
            val hv = ((g0 - b0) / delta) % 6f
            if (hv < 0) hv + 6f else hv
        }
        max == g0 -> (b0 - r0) / delta + 2f
        else -> (r0 - g0) / delta + 4f
    } / 6f).coerceIn(0f, 1f)

    fun hslToRgb(h: Float, s: Float, l: Float): Triple<Float, Float, Float> {
        val c = (1f - kotlin.math.abs(2f * l - 1f)) * s
        val x = c * (1f - kotlin.math.abs((h * 6f) % 2f - 1f))
        val m = l - c / 2f

        val (rr, gg, bb) = when {
            h < 1f / 6f -> Triple(c, x, 0f)
            h < 2f / 6f -> Triple(x, c, 0f)
            h < 3f / 6f -> Triple(0f, c, x)
            h < 4f / 6f -> Triple(0f, x, c)
            h < 5f / 6f -> Triple(x, 0f, c)
            else -> Triple(c, 0f, x)
        }

        return Triple(
            (rr + m).coerceIn(0f, 1f),
            (gg + m).coerceIn(0f, 1f),
            (bb + m).coerceIn(0f, 1f)
        )
    }

    val targetL = (l0 * f).coerceIn(0f, 1f)
    val (cr, cg, cb) = hslToRgb(h0, s0, targetL)
    return Color(cr, cg, cb, a0)
}

/**
 * Reduces luminance via HSL lightness scaling, but guarantees a minimum contrast vs black.
 *
 * minContrastOnBlack:
 *  - 3.0f  good for non-text UI (icons, strokes)
 *  - 4.5f  for text-level readability
 *
 * If the requested factor makes the color too dark, it will return the darkest version
 * (not darker than requested) that still meets the contrast threshold. It will NOT
 * brighten beyond the original color.
 */
fun reduceColorLuminance(
    color: Color,
    factor: Float = 0.3f,
    minContrastOnBlack: Float = 2.5f
): Color {
    val f = factor.coerceIn(0f, 1f)

    // Original
    val r0 = color.red
    val g0 = color.green
    val b0 = color.blue
    val a0 = color.alpha

    // Convert RGB -> HSL
    val max = maxOf(r0, g0, b0)
    val min = minOf(r0, g0, b0)
    val delta = max - min

    val l0 = (max + min) / 2f

    // Grayscale edge case
    if (delta == 0f) {
        val targetL = (l0 * f).coerceIn(0f, 1f)
        val candidate = Color(targetL, targetL, targetL, a0)
        if (contrastOnBlack(candidate) >= minContrastOnBlack) return candidate

        // If original already below threshold, don't brighten past it
        if (contrastOnBlack(color) < minContrastOnBlack) return color

        // Binary search L in [targetL, l0] to find darkest that passes
        var lo = targetL
        var hi = l0
        var best = l0
        repeat(24) {
            val mid = (lo + hi) * 0.5f
            val midColor = Color(mid, mid, mid, a0)
            if (contrastOnBlack(midColor) >= minContrastOnBlack) {
                best = mid
                hi = mid
            } else {
                lo = mid
            }
        }
        return Color(best, best, best, a0)
    }

    // Saturation
    val s0 = if (l0 > 0.5f) delta / (2f - max - min) else delta / (max + min)

    // Hue
    val h0 = (when {
        max == r0 -> {
            val hv = ((g0 - b0) / delta) % 6f
            if (hv < 0) hv + 6f else hv
        }
        max == g0 -> (b0 - r0) / delta + 2f
        else -> (r0 - g0) / delta + 4f
    } / 6f).coerceIn(0f, 1f)

    fun hslToRgb(h: Float, s: Float, l: Float): Triple<Float, Float, Float> {
        val c = (1f - abs(2f * l - 1f)) * s
        val x = c * (1f - abs((h * 6f) % 2f - 1f))
        val m = l - c / 2f

        val (rr, gg, bb) = when {
            h < 1f / 6f -> Triple(c, x, 0f)
            h < 2f / 6f -> Triple(x, c, 0f)
            h < 3f / 6f -> Triple(0f, c, x)
            h < 4f / 6f -> Triple(0f, x, c)
            h < 5f / 6f -> Triple(x, 0f, c)
            else -> Triple(c, 0f, x)
        }

        return Triple(
            (rr + m).coerceIn(0f, 1f),
            (gg + m).coerceIn(0f, 1f),
            (bb + m).coerceIn(0f, 1f),
        )
    }

    val targetL = (l0 * f).coerceIn(0f, 1f)
    run {
        val (cr, cg, cb) = hslToRgb(h0, s0, targetL)
        val candidate = Color(cr, cg, cb, a0)
        if (contrastOnBlack(candidate) >= minContrastOnBlack) return candidate
    }

    // If original already below threshold, don't brighten past it
    if (contrastOnBlack(color) < minContrastOnBlack) return color

    // Binary search L in [targetL, l0] to find darkest that passes
    var lo = targetL
    var hi = l0
    var best = l0
    repeat(24) {
        val mid = (lo + hi) * 0.5f
        val (cr, cg, cb) = hslToRgb(h0, s0, mid)
        val midColor = Color(cr, cg, cb, a0)

        if (contrastOnBlack(midColor) >= minContrastOnBlack) {
            best = mid
            hi = mid // try darker
        } else {
            lo = mid // need brighter
        }
    }

    val (fr, fg, fb) = hslToRgb(h0, s0, best)
    return Color(fr, fg, fb, a0)
}

/**
 * WCAG-style contrast vs black, alpha-aware (blends over black in linear space).
 */
private fun contrastOnBlack(color: Color): Float =
    contrastOnBlack(color.red, color.green, color.blue, color.alpha)

private fun contrastOnBlack(r: Float, g: Float, b: Float, a: Float): Float {
    val rl = srgbToLinear(r.coerceIn(0f, 1f)) * a
    val gl = srgbToLinear(g.coerceIn(0f, 1f)) * a
    val bl = srgbToLinear(b.coerceIn(0f, 1f)) * a
    val y = 0.2126f * rl + 0.7152f * gl + 0.0722f * bl
    return (y + 0.05f) / 0.05f
}

private fun srgbToLinear(x: Float): Float =
    if (x <= 0.04045f) x / 12.92f else ((x + 0.055f) / 1.055f).pow(2.4f)


fun getEffectiveMaxHeartRate(age: Int, measuredMaxHeartRate: Int? = null): Int {
    return measuredMaxHeartRate ?: getMaxHeartRate(age)
}

fun getEffectiveRestingHeartRate(restingHeartRate: Int? = null): Int {
    return restingHeartRate ?: 60
}

/**
 * Human-readable label for the distance/calorie targets a timed set may carry
 * (CrossFit cardio quantities, e.g. "1.1 km · 24 cal"), or null when none apply.
 */
fun buildTimedSetGoalLabel(set: Set): String? {
    val distanceMeters = when (set) {
        is TimedDurationSet -> set.targetDistanceMeters
        is EnduranceSet -> set.targetDistanceMeters
        is WeightedEffortSet -> set.targetDistanceMeters
        else -> null
    }
    val calories = when (set) {
        is TimedDurationSet -> set.targetCalories
        is EnduranceSet -> set.targetCalories
        else -> null
    }
    val parts = mutableListOf<String>()
    if (distanceMeters != null && distanceMeters.isFinite() && distanceMeters > 0) {
        val meters = distanceMeters.toBigDecimal()
        parts.add(
            if (distanceMeters >= 1000) "${meters.movePointLeft(3).stripTrailingZeros().toPlainString()} km"
            else "${meters.stripTrailingZeros().toPlainString()} m"
        )
    }
    if (calories != null && calories.isFinite() && calories > 0) {
        parts.add("${calories.toBigDecimal().stripTrailingZeros().toPlainString()} cal")
    }
    return parts.takeIf { it.isNotEmpty() }?.joinToString(" · ")
}

fun getMaxHearthRatePercentage(
    heartRate: Int,
    age: Int,
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null
): Float{
    val maxHeartRate = getEffectiveMaxHeartRate(age, measuredMaxHeartRate)
    val restHeartRate = getEffectiveRestingHeartRate(restingHeartRate)
    val reserve = (maxHeartRate - restHeartRate).coerceAtLeast(1)
    return ((heartRate - restHeartRate).toFloat() / reserve) * 100f
}

fun getMaxHeartRate(age: Int): Int {
    return 211 - (0.64f * age).roundToInt()
}

fun getHeartRateFromPercentage(
    percentage: Float,
    age: Int,
    measuredMaxHeartRate: Int? = null,
    restingHeartRate: Int? = null
): Int {
    val maxHeartRate = getEffectiveMaxHeartRate(age, measuredMaxHeartRate)
    val restHeartRate = getEffectiveRestingHeartRate(restingHeartRate)
    val reserve = (maxHeartRate - restHeartRate).coerceAtLeast(1)
    val heartRate = restHeartRate + (percentage / 100f) * reserve
    return heartRate.roundToInt()
}

fun Double.round(decimals: Int): Double {
    var multiplier = 1.0
    repeat(decimals) { multiplier *= 10 }
    return kotlin.math.round(this * multiplier) / multiplier
}

fun mapPercentage(percentage: Float): Float {
    return if (percentage <= 50) {
        percentage * 0.00332f
    } else {
        0.166f + ((percentage - 50) / 10) * 0.166f
    }
}

fun mapPercentageToZone(percentage: Float): Int {
    val mappedValue = if (percentage <= 50) {
        percentage * 0.00332f
    } else {
       0.166f + ((percentage - 50) / 10) * 0.166f
    }

    val zone = (mappedValue / 0.166f).toInt()
    return if (zone > 5) 5 else zone
}

/**
 * Determines the heart rate zone from a percentage using the zoneRanges array directly.
 * This ensures consistency with target zone detection which uses percentage ranges.
 * 
 * Note: The display code uses zoneRanges[1-5] (skipping zoneRanges[0] for 0-50%),
 * so this function maps percentages to match that display mapping:
 * - zoneRanges[1] (50-60%) → zone index 1
 * - zoneRanges[2] (60-70%) → zone index 2
 * - zoneRanges[3] (70-80%) → zone index 3
 * - zoneRanges[4] (80-90%) → zone index 4
 * - zoneRanges[5] (90-100%) → zone index 5
 * 
 * @param percentage The heart rate percentage (0-100)
 * @return Zone index (1-5) matching the colorsByZone array and display code
 */
fun getZoneFromPercentage(percentage: Float): Int {
    // Find which zoneRanges entry the percentage falls into
    // Use the same inclusive boundary logic as target zone detection
    // Iterate backwards to handle boundary overlaps (e.g., 50% is in both [0] and [1], prefer [1])
    for (i in zoneRanges.indices.reversed()) {
        val (lower, upper) = zoneRanges[i]
        // Use inclusive bounds to match target zone check: percentage in lower..upper
        if (percentage in lower..upper) {
            return i
        }
    }
    // Fallback: clamp to valid range
    return when {
        percentage < 0f -> 0
        percentage > 100f -> zoneRanges.size - 1
        else -> 0 // Should not reach here, but handle edge cases
    }
}

fun getVersionName(context: Context): String? {
    return try {
        context.packageManager.getPackageInfo(context.packageName, 0).versionName
    } catch (e: PackageManager.NameNotFoundException) {
        e.printStackTrace()
        ""
    }
}

enum class SetType {
    COUNTUP_SET, BODY_WEIGHT_SET, COUNTDOWN_SET, WEIGHT_SET, RUNNING_SET
}

enum class ExerciseType {
    COUNTUP, BODY_WEIGHT, COUNTDOWN, WEIGHT, RUNNING;

    val isSideTimer: Boolean get() = this == COUNTDOWN || this == COUNTUP
    val supportsPairedSides: Boolean get() = this == WEIGHT || this == BODY_WEIGHT || isSideTimer
}

/**
 * Exercise category for evidence-based warm-up volume (NSCA/ACSM).
 * Heavy compound: high axial load (squat, deadlift, bench, OHP, rows). Moderate: lunges, split squats, hip thrusts, machine presses, pull-ups. Isolation: curls, lateral raises, triceps, calf raises.
 */
enum class ExerciseCategory {
    HEAVY_COMPOUND,
    MODERATE_COMPOUND,
    ISOLATION
}

fun getSetTypeFromSet(set: Set): SetType {
    return when (set) {
        is WeightSet -> SetType.WEIGHT_SET
        is BodyWeightSet -> SetType.BODY_WEIGHT_SET
        is EnduranceSet -> SetType.COUNTUP_SET
        is TimedDurationSet -> SetType.COUNTDOWN_SET
        is RunningSet -> SetType.RUNNING_SET
        is WeightedEffortSet -> SetType.COUNTUP_SET
        is RestSet -> throw IllegalArgumentException("RestSet is not a valid set type")
    }
}

fun getExerciseTypeFromSet(set: Set): ExerciseType {
    return when (getSetTypeFromSet(set)) {
        SetType.WEIGHT_SET -> ExerciseType.WEIGHT
        SetType.BODY_WEIGHT_SET -> ExerciseType.BODY_WEIGHT
        SetType.COUNTUP_SET -> ExerciseType.COUNTUP
        SetType.COUNTDOWN_SET -> ExerciseType.COUNTDOWN
        SetType.RUNNING_SET -> ExerciseType.RUNNING
    }
}

fun getAllPreviousVersions(workouts: List<Workout>, currentWorkout: Workout): List<Workout> {
    val previousVersions = mutableListOf<Workout>()
    var workout = currentWorkout

    while (workout.previousVersionId != null) {
        val previousVersion = workouts.find { it.id == workout.previousVersionId }
        if (previousVersion != null) {
            previousVersions.add(previousVersion)
            workout = previousVersion
        } else {
            break
        }
    }

    return previousVersions
}

fun compressString(data: String): ByteArray {
    val byteArrayOutputStream = ByteArrayOutputStream()
    GZIPOutputStream(byteArrayOutputStream).use { gzipStream ->
        gzipStream.write(data.toByteArray(Charsets.UTF_8))
    }
    return byteArrayOutputStream.toByteArray()
}

fun decompressToString(data: ByteArray): String {
    return GZIPInputStream(ByteArrayInputStream(data)).bufferedReader(Charsets.UTF_8).use { it.readText() }
}

fun formatNumber(number: Double): String {
    val suffixes = listOf("", "K", "M", "B", "T")
    var value = number
    var suffixIndex = 0

    while (value >= 1000 && suffixIndex < suffixes.lastIndex) {
        value /= 1000
        suffixIndex++
    }

    return when {
        value == 0.0 -> "0"
        value >= 100 -> "%.0f%s".format(value, suffixes[suffixIndex])
        value >= 10 -> "%.1f%s".format(value, suffixes[suffixIndex])
        else -> "%.2f%s".format(value, suffixes[suffixIndex])
    }.replace(",",".").replace(Regex("\\.0+$"), "")
}

fun Double.isEqualTo(other: Double, epsilon: Double = 1e-2): Boolean {
    return abs(this - other) < epsilon
}

object OneRM {
    private const val REP_CAP = 80.0 // practical upper bound for reps

    // Mayhew %1RM model: %1RM = 0.522 + 0.419 * e^(−0.055 * reps)
    fun percent1RM(reps: Int): Double {
        require(reps >= 1.0) { "reps must be >= 1" }
        return 0.522 + 0.419 * exp(-0.055 * reps)
    }

    // e1RM from a submax set (weight, reps)
    fun estimate1RM(weight: Double, reps: Int): Double {
        require(weight > 0 && reps > 0)
        return weight / percent1RM(reps)
    }

    // Max reps possible at given weight for a known 1RM (invert Mayhew)
    fun maxRepsForWeight(weight: Double, oneRepMax: Double): Double {
        require(weight > 0 && oneRepMax > 0)
        val i = (weight / oneRepMax).coerceIn(1e-9, 1.0) // fraction of 1RM
        if (i >= 1.0) return 1.0
        if (i <= 0.522) return REP_CAP // ≤52.2% 1RM ⇒ very high reps; cap
        val arg = (i - 0.522) / 0.419
        // numerical safety: clamp into (0,1]
        val safe = min(1.0, max(1e-12, arg))
        val reps = -ln(safe) / 0.055
        return reps.coerceIn(1.0, REP_CAP)
    }

    fun calculateRIR(weight: Double, reps: Int, oneRepMax: Double): Double =
        maxRepsForWeight(weight, oneRepMax) - reps

    fun calculateOneRepMax(weight: Double, reps: Int): Double =
        estimate1RM(weight, reps)

    fun repsForTargetRIR(weight: Double, oneRepMax: Double, targetRIR: Double): Double {
        require(weight > 0 && oneRepMax > 0)
        val maxReps = maxRepsForWeight(weight, oneRepMax)
        return (maxReps - targetRIR).coerceAtLeast(1.0)
    }
}

fun List<Double>.median(): Double {
    require(this.isNotEmpty()) { "List is empty" }
    val sorted = this.sorted()
    val n = sorted.size
    return if (n % 2 == 1) {
        sorted[n / 2]
    } else {
        (sorted[n / 2 - 1] + sorted[n / 2]) / 2.0
    }
}

fun List<Double>.standardDeviation(): Double {
    if (this.isEmpty()) {
        throw IllegalArgumentException("Cannot calculate standard deviation of empty list")
    }

    val mean = this.average()
    val variance = this.fold(0.0) { acc, num ->
        acc + (num - mean).pow(2)
    } / this.size

    return sqrt(variance)
}

fun List<Double>.coefficientOfVariation(): Double {
    if (this.isEmpty()) {
        throw IllegalArgumentException("Cannot calculate coefficient of variation of an empty list.")
    }

    val mean = this.average()
    val stdDev = this.standardDeviation()

    // Handle the edge case where the mean is 0.
    if (mean == 0.0) {
        // If the standard deviation is also 0, there's no variation.
        // Otherwise, the relative variation is infinitely large.
        return if (stdDev == 0.0) 0.0 else Double.POSITIVE_INFINITY
    }

    return stdDev / mean
}


fun formatWeight(weight: Double): String {
    val label = String.format(Locale.US, "%.2f", weight).removeSuffix(".00")
    return if (label == "-0") "0" else label
}

fun <T> removeRestAndRestPause(
    sets: List<T>,
    isRestPause: (T) -> Boolean,
    isRestSet: (T) -> Boolean
): List<T> {
    val out = ArrayList<T>(sets.size)
    for (s in sets) {
        if (isRestPause(s)) {
            while (out.isNotEmpty() && isRestSet(out.last())) {
                out.removeAt(out.lastIndex)
            }
            continue // drop the rest-pause set itself
        }
        out += s
    }
    return out
}

/**
 * Moves `from`'s OKLCH hue towards `to`'s hue by `amount` (0..1),
 * keeping `from`'s lightness (L) and chroma (C) unchanged.
 *
 * Notes:
 * - If either color is near-gray (very low chroma), hue is undefined -> returns `from`.
 * - Uses OKLab <-> OKLCH conversions (per Björn Ottosson's OKLab definition).
 */
fun tintHueTowardsOklch(
    from: Color,
    to: Color,
    amount: Float,
    neutralChroma: Float = 0.03f, // typical 0.02–0.05 for “tinted white”
): Color {
    val t = amount.coerceIn(0f, 1f)

    val (L1, C1, h1) = from.toOklch()
    val (L2, C2, h2) = to.toOklch()

    val chromaEps = 1e-4f

    val outHue: Float
    val outChroma: Float

    if (C1 < chromaEps) {
        outHue = h2
        outChroma = neutralChroma.coerceIn(0f, 0.2f)
    } else if (C2 < chromaEps) {
        // target neutral -> nothing meaningful to tint towards
        return from
    } else {
        outHue = lerpHueDegrees(h1, h2, t)
        outChroma = C1 // keep original chroma
    }

    return Color.fromOklch(L1, outChroma, outHue, from.alpha)
}

/** Convenience extension. */
fun Color.hueTowards(target: Color, amount: Float = 0.35f): Color =
    tintHueTowardsOklch(this, target, amount)

/* ----------------------------- OKLCH helpers ----------------------------- */

data class Oklch(val L: Float, val C: Float, val hDeg: Float)

private fun Color.toOklch(): Oklch {
    val (L, a, b) = toOklab()
    val C = hypot(a, b)
    val hRad = atan2(b, a) // [-pi, pi]
    val hDeg = ((hRad * 180.0 / Math.PI).toFloat() + 360f) % 360f
    return Oklch(L, C, hDeg)
}

private fun Color.Companion.fromOklch(L: Float, C: Float, hDeg: Float, alpha: Float = 1f): Color {
    val hRad = (hDeg * Math.PI / 180.0).toFloat()
    val a = C * cos(hRad)
    val b = C * sin(hRad)
    return fromOklab(L, a, b, alpha)
}

/* ----------------------------- Hue interpolation ----------------------------- */

private fun lerpHueDegrees(h1: Float, h2: Float, t: Float): Float {
    // shortest path around the circle
    var delta = (h2 - h1) % 360f
    if (delta > 180f) delta -= 360f
    if (delta < -180f) delta += 360f
    return (h1 + delta * t + 360f) % 360f
}

/* ----------------------------- OKLab conversion ----------------------------- */

private data class Oklab(val L: Float, val a: Float, val b: Float)

private fun Color.toOklab(): Oklab {
    val r = srgbToLinear(red)
    val g = srgbToLinear(green)
    val b = srgbToLinear(blue)

    // linear sRGB -> LMS
    val l = 0.4122214708f * r + 0.5363325363f * g + 0.0514459929f * b
    val m = 0.2119034982f * r + 0.6806995451f * g + 0.1073969566f * b
    val s = 0.0883024619f * r + 0.2817188376f * g + 0.6299787005f * b

    val l_ = cbrt(l)
    val m_ = cbrt(m)
    val s_ = cbrt(s)

    // LMS -> OKLab
    val L = 0.2104542553f * l_ + 0.7936177850f * m_ - 0.0040720468f * s_
    val A = 1.9779984951f * l_ - 2.4285922050f * m_ + 0.4505937099f * s_
    val B = 0.0259040371f * l_ + 0.7827717662f * m_ - 0.8086757660f * s_

    return Oklab(L, A, B)
}

private fun Color.Companion.fromOklab(L: Float, a: Float, b: Float, alpha: Float = 1f): Color {
    // OKLab -> LMS'
    val l_ = L + 0.3963377774f * a + 0.2158037573f * b
    val m_ = L - 0.1055613458f * a - 0.0638541728f * b
    val s_ = L - 0.0894841775f * a - 1.2914855480f * b

    // cube
    val l = l_ * l_ * l_
    val m = m_ * m_ * m_
    val s = s_ * s_ * s_

    // LMS -> linear sRGB
    val rLin = +4.0767416621f * l - 3.3077115913f * m + 0.2309699292f * s
    val gLin = -1.2684380046f * l + 2.6097574011f * m - 0.3413193965f * s
    val bLin = -0.0041960863f * l - 0.7034186147f * m + 1.7076147010f * s

    val r = linearToSrgb(rLin).coerceIn(0f, 1f)
    val g = linearToSrgb(gLin).coerceIn(0f, 1f)
    val bb = linearToSrgb(bLin).coerceIn(0f, 1f)

    return Color(r, g, bb, alpha)
}

/* ----------------------------- sRGB helpers ----------------------------- */

private fun linearToSrgb(c: Float): Float =
    if (c <= 0.0031308f) 12.92f * c else 1.055f * c.pow(1f / 2.4f) - 0.055f

private fun cbrt(x: Float): Float = x.pow(1f / 3f)
