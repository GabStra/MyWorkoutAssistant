package com.gabstra.myworkoutassistant.sync

import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import com.gabstra.myworkoutassistant.shared.setdata.BodyWeightSetData
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryStore
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.sync.CompletedHistoryDigest

/** An actual data mismatch, not a malformed payload or an intentional deletion. */
class HistorySyncConflictException(message: String) : IllegalArgumentException(message)

/** A partial replay cannot prove that a previously flagged mismatch was resolved. */
suspend fun historyExactlyMatches(database: AppDatabase, store: WorkoutHistoryStore): Boolean {
    val id = store.WorkoutHistory.id
    val stored = database.workoutHistoryDao().getWorkoutHistoryById(id) ?: return false
    return CompletedHistoryDigest.of(
        stored,
        database.setHistoryDao().getSetHistoriesByWorkoutHistoryId(id),
        database.restHistoryDao().getByWorkoutHistoryId(id),
        database.exerciseSessionProgressionDao().getByWorkoutHistoryId(id),
    ) == CompletedHistoryDigest.of(
        store.WorkoutHistory, store.SetHistories, store.RestHistories, store.ExerciseSessionProgressions,
    )
}

private fun <T> mergeMissing(current: T?, incoming: T?): T? = when {
    current == null -> incoming
    incoming == null || current == incoming -> current
    else -> throw HistorySyncConflictException("History fields differ")
}

private fun mergeSet(current: SetHistory, incoming: SetHistory): SetHistory {
    val merged = current.copy(
        version = maxOf(current.version, incoming.version),
        exerciseId = mergeMissing(current.exerciseId, incoming.exerciseId),
        equipmentIdSnapshot = mergeMissing(current.equipmentIdSnapshot, incoming.equipmentIdSnapshot),
        equipmentNameSnapshot = mergeMissing(current.equipmentNameSnapshot, incoming.equipmentNameSnapshot),
        equipmentTypeSnapshot = mergeMissing(current.equipmentTypeSnapshot, incoming.equipmentTypeSnapshot),
        startTime = mergeMissing(current.startTime, incoming.startTime),
        endTime = mergeMissing(current.endTime, incoming.endTime),
        supersetId = mergeMissing(current.supersetId, incoming.supersetId),
        supersetRound = mergeMissing(current.supersetRound, incoming.supersetRound),
        supersetExerciseIndex = mergeMissing(current.supersetExerciseIndex, incoming.supersetExerciseIndex),
        executionSequence = mergeMissing(current.executionSequence, incoming.executionSequence),
        recurringExerciseId = mergeMissing(current.recurringExerciseId, incoming.recurringExerciseId),
        exerciseDefinitionIdSnapshot = mergeMissing(current.exerciseDefinitionIdSnapshot, incoming.exerciseDefinitionIdSnapshot),
        exerciseTypeSnapshot = mergeMissing(current.exerciseTypeSnapshot, incoming.exerciseTypeSnapshot),
        exerciseNameSnapshot = mergeMissing(current.exerciseNameSnapshot, incoming.exerciseNameSnapshot),
    )
    if (incoming.copy(version = merged.version, exerciseId = merged.exerciseId,
            equipmentIdSnapshot = merged.equipmentIdSnapshot, equipmentNameSnapshot = merged.equipmentNameSnapshot,
            equipmentTypeSnapshot = merged.equipmentTypeSnapshot, startTime = merged.startTime, endTime = merged.endTime,
            supersetId = merged.supersetId, supersetRound = merged.supersetRound,
            supersetExerciseIndex = merged.supersetExerciseIndex, executionSequence = merged.executionSequence,
            recurringExerciseId = merged.recurringExerciseId, exerciseDefinitionIdSnapshot = merged.exerciseDefinitionIdSnapshot,
            exerciseTypeSnapshot = merged.exerciseTypeSnapshot, exerciseNameSnapshot = merged.exerciseNameSnapshot) != merged) {
        throw HistorySyncConflictException("Set ID collision")
    }
    return merged
}

private fun mergeRest(current: RestHistory, incoming: RestHistory): RestHistory {
    val merged = current.copy(version = maxOf(current.version, incoming.version),
        executionSequence = mergeMissing(current.executionSequence, incoming.executionSequence),
        startTime = mergeMissing(current.startTime, incoming.startTime), endTime = mergeMissing(current.endTime, incoming.endTime),
        workoutComponentId = mergeMissing(current.workoutComponentId, incoming.workoutComponentId),
        exerciseId = mergeMissing(current.exerciseId, incoming.exerciseId))
    if (incoming.copy(version = merged.version, executionSequence = merged.executionSequence,
            startTime = merged.startTime, endTime = merged.endTime,
            workoutComponentId = merged.workoutComponentId, exerciseId = merged.exerciseId) != merged) {
        throw HistorySyncConflictException("Rest ID collision")
    }
    return merged
}

private fun mergeHistoricalSamples(existing: WorkoutHistory, incoming: WorkoutHistory): WorkoutHistory {
    fun withoutSamples(history: WorkoutHistory) = history.copy(
        hasBeenSentToHealth = false,
        heartBeatRecords = emptyList(), ibiRecords = emptyList(),
        heartRateStreams = emptyMap(), heartRateStreamTimes = emptyMap(),
        heartRateStreamsStartEpochMs = null, cyclingPowerSamples = emptyList(),
    )
    val combinedMetadata = existing.copy(
        version = maxOf(existing.version, incoming.version),
        restRmssdMs = mergeMissing(existing.restRmssdMs, incoming.restRmssdMs),
        restSdnnMs = mergeMissing(existing.restSdnnMs, incoming.restSdnnMs),
        sweatLossMl = mergeMissing(existing.sweatLossMl, incoming.sweatLossMl),
        skinTempStartC = mergeMissing(existing.skinTempStartC, incoming.skinTempStartC),
        skinTempMaxC = mergeMissing(existing.skinTempMaxC, incoming.skinTempMaxC),
        heartRateSource = mergeMissing(existing.heartRateSource, incoming.heartRateSource),
        recurringSessionId = mergeMissing(existing.recurringSessionId, incoming.recurringSessionId),
        completionSessionStart = mergeMissing(existing.completionSessionStart, incoming.completionSessionStart),
    )
    val comparableIncoming = incoming.copy(
        version = combinedMetadata.version,
        restRmssdMs = combinedMetadata.restRmssdMs,
        restSdnnMs = combinedMetadata.restSdnnMs,
        sweatLossMl = combinedMetadata.sweatLossMl,
        skinTempStartC = combinedMetadata.skinTempStartC,
        skinTempMaxC = combinedMetadata.skinTempMaxC,
        heartRateSource = combinedMetadata.heartRateSource,
        recurringSessionId = combinedMetadata.recurringSessionId,
        completionSessionStart = combinedMetadata.completionSessionStart,
    )
    if (withoutSamples(combinedMetadata) != withoutSamples(comparableIncoming))
        throw HistorySyncConflictException("History ID collision with different content")
    fun <T> mergeList(current: List<T>, received: List<T>): List<T> = when {
        current.isEmpty() -> received
        received.isEmpty() || current == received -> current
        current.size <= received.size && received.take(current.size) == current -> received
        received.size <= current.size && current.take(received.size) == received -> current
        else -> throw HistorySyncConflictException("History samples differ")
    }
    fun <T> mergeMap(current: Map<String, List<T>>, received: Map<String, List<T>>): Map<String, List<T>> {
        val merged = current.toMutableMap()
        for ((key, value) in received) merged[key] = mergeList(merged[key].orEmpty(), value)
        return merged
    }
    val start = existing.heartRateStreamsStartEpochMs
    val incomingStart = incoming.heartRateStreamsStartEpochMs
    if (start != null && incomingStart != null && start != incomingStart)
        throw HistorySyncConflictException("History sample origins differ")
    return combinedMetadata.copy(
        heartBeatRecords = mergeList(existing.heartBeatRecords, incoming.heartBeatRecords),
        ibiRecords = mergeList(existing.ibiRecords, incoming.ibiRecords),
        heartRateStreams = mergeMap(existing.heartRateStreams, incoming.heartRateStreams),
        heartRateStreamTimes = mergeMap(existing.heartRateStreamTimes, incoming.heartRateStreamTimes),
        heartRateStreamsStartEpochMs = start ?: incomingStart,
        cyclingPowerSamples = mergeList(existing.cyclingPowerSamples, incoming.cyclingPowerSamples),
    )
}

data class HistoricalWatchHistoryAppendResult(
    val insertedHistories: Int,
    val insertedSets: Int,
    val insertedRests: Int,
    val insertedProgressions: Int,
)

/** A correction is accepted only against an exact, complete ancestor receipt. */
internal fun isExplicitHistoryCorrection(
    current: String,
    currentVersion: UInt,
    incomingVersion: UInt,
    correctionBaseDigests: List<String>?,
): Boolean = incomingVersion > currentVersion &&
    !correctionBaseDigests.isNullOrEmpty() &&
    correctionBaseDigests.contains(current)

private fun validStrengthCorrection(current: SetHistory, incoming: SetHistory): Boolean {
    if (current == incoming) return true
    if (current.skipped || incoming.version <= current.version ||
        current.copy(setData = incoming.setData, version = incoming.version) != incoming) return false
    val data = incoming.setData
    return when (val old = current.setData) {
        is WeightSetData -> data is WeightSetData && data.actualReps > 0 &&
            data.actualWeight.isFinite() && data.actualWeight >= 0 &&
            old.copy(actualReps = data.actualReps, actualWeight = data.actualWeight,
                volume = data.calculateVolume()) == data
        is BodyWeightSetData -> data is BodyWeightSetData && data.actualReps > 0 &&
            data.getWeight().isFinite() && data.getWeight() >= 0 &&
            old.copy(actualReps = data.actualReps, additionalWeight = data.additionalWeight,
                volume = data.calculateVolume()) == data
        else -> false
    }
}

/**
 * Appends completed historical sessions without applying their completion to workout definitions.
 * Any identity collision with different stored content rejects the whole operation.
 */
suspend fun appendHistoricalWatchHistory(
    database: AppDatabase,
    store: WorkoutHistoryStore,
): HistoricalWatchHistoryAppendResult = database.withTransaction {
    val history = store.WorkoutHistory
    require(history.isDone) { "Historical watch history must be completed" }
    require(store.SetHistories.all { it.workoutHistoryId == history.id }) {
        "Every set must reference the supplied history"
    }
    require(store.RestHistories.all { it.workoutHistoryId == history.id }) {
        "Every rest must reference the supplied history"
    }
    require(store.ExerciseSessionProgressions.all { it.workoutHistoryId == history.id }) {
        "Every progression must reference the supplied history"
    }
    require(store.SetHistories.map { it.id }.distinct().size == store.SetHistories.size) {
        "Duplicate set IDs"
    }
    require(store.RestHistories.map { it.id }.distinct().size == store.RestHistories.size) {
        "Duplicate rest IDs"
    }
    require(store.ExerciseSessionProgressions.map { it.id }.distinct().size ==
        store.ExerciseSessionProgressions.size) { "Duplicate progression IDs" }

    val historyDao = database.workoutHistoryDao()
    require(history.id !in historyDao.getWorkoutHistoryDeletionIds()) {
        "The user deleted this history on the phone"
    }
    val setDao = database.setHistoryDao()
    val restDao = database.restHistoryDao()
    val progressionDao = database.exerciseSessionProgressionDao()

    val existingHistory = historyDao.getWorkoutHistoryById(history.id)
    val historyAlreadyExists = existingHistory != null
    if (existingHistory != null && !store.correctionBaseDigests.isNullOrEmpty()) {
        val existingSets = setDao.getSetHistoriesByWorkoutHistoryId(history.id).associateBy { it.id }
        val existingRests = restDao.getByWorkoutHistoryId(history.id)
        val existingProgressions = progressionDao.getByWorkoutHistoryId(history.id).associateBy { it.id }
        val digest = CompletedHistoryDigest.of(
            existingHistory, existingSets.values.toList(), existingRests, existingProgressions.values.toList()
        )
        if (digest == CompletedHistoryDigest.of(history, store.SetHistories, store.RestHistories, store.ExerciseSessionProgressions)) {
            return@withTransaction HistoricalWatchHistoryAppendResult(0, 0, 0, 0)
        }
        val revised = history.copy(hasBeenSentToHealth = existingHistory.hasBeenSentToHealth)
        if (!isExplicitHistoryCorrection(digest, existingHistory.version, history.version, store.correctionBaseDigests) ||
            existingHistory.copy(version = history.version) != revised ||
            existingRests.toSet() != store.RestHistories.toSet() ||
            existingSets.keys != store.SetHistories.map { it.id }.toSet() ||
            existingProgressions.keys != store.ExerciseSessionProgressions.map { it.id }.toSet()) {
            throw HistorySyncConflictException("Correction does not match the stored session")
        }
        val affected = mutableSetOf<java.util.UUID>()
        store.SetHistories.forEach { row ->
            val old = existingSets.getValue(row.id)
            if (!validStrengthCorrection(old, row)) throw HistorySyncConflictException("Invalid set correction")
            if (old != row) {
                row.exerciseId?.let(affected::add)
                setDao.update(row)
            }
        }
        store.ExerciseSessionProgressions.forEach { row ->
            val old = existingProgressions.getValue(row.id)
            if (old != row) {
                if (row.exerciseId !in affected || row.version <= old.version ||
                    old.copy(version = row.version, vsExpected = row.vsExpected, vsPrevious = row.vsPrevious,
                        executedVolume = row.executedVolume) != row) {
                    throw HistorySyncConflictException("Invalid progression correction")
                }
                progressionDao.update(row)
            }
        }
        database.exerciseInfoDao().insertAllWithVersionCheck(
            *store.ExerciseInfos.filter { it.id in affected }.toTypedArray()
        )
        historyDao.update(revised)
        return@withTransaction HistoricalWatchHistoryAppendResult(0, 0, 0, 0)
    }
    val completingCheckpoint = existingHistory != null && !existingHistory.isDone
    val mergedHistory = existingHistory?.let { local ->
        // The last watch checkpoint and its final snapshot share an ID. Only
        // advance a newer, complete continuation, never an unrelated replay.
        val baseline = if (completingCheckpoint) {
            val setIds = store.SetHistories.mapTo(hashSetOf()) { it.id }
            val restIds = store.RestHistories.mapTo(hashSetOf()) { it.id }
            val progressionIds = store.ExerciseSessionProgressions.mapTo(hashSetOf()) { it.id }
            if (history.version <= local.version || history.duration < local.duration ||
                history.date.atTime(history.time) < local.date.atTime(local.time) ||
                setDao.getSetHistoriesByWorkoutHistoryId(history.id).any { it.id !in setIds } ||
                restDao.getByWorkoutHistoryId(history.id).any { it.id !in restIds } ||
                progressionDao.getByWorkoutHistoryId(history.id).any { it.id !in progressionIds }
            ) throw HistorySyncConflictException("Completion does not extend the saved checkpoint")
            local.copy(isDone = true, date = history.date, time = history.time,
                duration = history.duration, endReason = history.endReason)
        } else local
        // Still check workout identity, start time, all other metadata, samples
        // and individual child contents with the normal lossless merge rules.
        mergeHistoricalSamples(baseline, history)
    }
    val mergedSets = store.SetHistories.mapNotNull { row ->
        setDao.getSetHistoryById(row.id)?.let { current -> mergeSet(current, row).takeIf { it != current } }
    }
    val mergedRests = store.RestHistories.mapNotNull { row ->
        restDao.getById(row.id)?.let { current -> mergeRest(current, row).takeIf { it != current } }
    }
    val mergedProgressions = mutableListOf<com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression>()
    store.ExerciseSessionProgressions.forEach { row ->
        progressionDao.getExerciseSessionProgressionById(row.id)?.let {
            if (it.copy(version = row.version) != row) throw HistorySyncConflictException("Progression ID collision")
            if (row.version > it.version) mergedProgressions.add(row)
        }
    }

    if (existingHistory == null) historyDao.insert(history)
    else if (mergedHistory != existingHistory) historyDao.update(requireNotNull(mergedHistory))
    mergedSets.forEach { setDao.update(it) }
    mergedRests.forEach { restDao.update(it) }
    mergedProgressions.forEach { progressionDao.update(it) }
    val sets = store.SetHistories.filter { setDao.getSetHistoryById(it.id) == null }
    val rests = store.RestHistories.filter { restDao.getById(it.id) == null }
    val progressions = store.ExerciseSessionProgressions.filter {
        progressionDao.getExerciseSessionProgressionById(it.id) == null
    }
    if (sets.isNotEmpty()) setDao.insertAll(*sets.toTypedArray())
    if (rests.isNotEmpty()) restDao.insertAll(*rests.toTypedArray())
    if (progressions.isNotEmpty()) progressionDao.insertAll(*progressions.toTypedArray())

    if (completingCheckpoint) {
        database.workoutRecordDao().deleteByWorkoutHistoryId(history.id)
    }
    HistoricalWatchHistoryAppendResult(
        insertedHistories = if (historyAlreadyExists) 0 else 1,
        insertedSets = sets.size,
        insertedRests = rests.size,
        insertedProgressions = progressions.size,
    )
}
