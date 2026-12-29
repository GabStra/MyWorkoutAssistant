package com.gabstra.myworkoutassistant.shared

import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef

/** One profile-scoped, explicitly acknowledged phone-to-watch history correction. */
data class HistoryRestore(
    val token: java.util.UUID,
    val ids: List<java.util.UUID>,
    val referencesOnly: Boolean,
) {
    companion object { const val RECEIPT_KEY = "historyRestoreToken" }
}

data class AppBackup(
    val WorkoutStore: WorkoutStore,
    val WorkoutHistories: List<WorkoutHistory>,
    val SetHistories: List<SetHistory>,
    val ExerciseInfos: List<ExerciseInfo>,
    val WorkoutSchedules: List<WorkoutSchedule>,
    val WorkoutRecords: List<WorkoutRecord>,
    val ExerciseSessionProgressions: List<ExerciseSessionProgression>,
    val ErrorLogs: List<ErrorLog>? = null,
    /** Session rest intervals; omitted in older backup JSON. */
    val RestHistories: List<RestHistory>? = null,
    /** LiteRT-LM model source URI used to repopulate the local model file on restore. */
    val LiteRtLmModelSourceUri: String? = null,
    /** Wear skeleton movement JSON assets referenced by exercises in the workout store. */
    val ExerciseMovements: List<ExerciseMovementBackup>? = null,
    /** Global AI-features switch; null in backups created before insights settings were exported. */
    val MobileLlmEnabled: Boolean? = null,
    /** Selected insights transport ("LOCAL"/"REMOTE"); null leaves the current setting untouched on restore. */
    val WorkoutInsightsMode: String? = null,
    /** Hosted OpenAI-compatible endpoint used by remote insights; blank fields mean unset. */
    val RemoteInsightsBaseUrl: String? = null,
    val RemoteInsightsApiKey: String? = null,
    val RemoteInsightsModel: String? = null,
    /** User insight preferences appended to insight and chat requests. */
    val WorkoutInsightsCustomInstructions: String? = null,
    /**
     * Profile this backup belongs to. Null for backups written before profiles existed, which
     * any profile may accept.
     */
    val ProfileId: String? = null,
    /** Profile name at export time; lets a restore recognise its owner after a reinstall. */
    val ProfileName: String? = null,
    /**
     * False when [WorkoutStore] is only a placeholder because the receiving watch already holds
     * the same store; receivers must keep their current store. Null means "include it" (legacy).
     */
    val IncludeWorkoutStore: Boolean? = null,
    /** Completed history rows omit raw heart-rate samples; receivers must preserve local samples. */
    val OmitCompletedHeartRateSamples: Boolean? = null,
    /** Identity and monotonic generation assigned before the phone captures this snapshot. */
    val SyncSenderId: String? = null,
    val SyncGeneration: Long? = null,
    /** Complete phone-side completed-history IDs, including sessions omitted from the compact backup. */
    val PhoneCompletedHistoryIds: List<java.util.UUID>? = null,
    /** Full-content receipts used to detect missing or divergent session details. */
    val PhoneCompletedHistoryDigests: Map<String, String>? = null,
    val PhoneCompletedHistorySamplelessDigests: Map<String, String>? = null,
    /** Per-component receipts prove the phone has each populated watch sensor stream. */
    val PhoneCompletedHistorySampleComponents: Map<String, Map<String, String>>? = null,
    /** Explicit phone-side deletions, distinct from histories omitted by retention. */
    val PhoneDeletedHistoryIds: List<java.util.UUID>? = null,
    val PendingHistoryRestore: HistoryRestore? = null,
)

fun AppBackup.withoutCompletedHeartRateSamples(): AppBackup {
    val activeHistoryIds = WorkoutRecords.mapTo(mutableSetOf()) { it.workoutHistoryId }
    return copy(
        WorkoutHistories = WorkoutHistories.map { history ->
            if (!history.isDone || history.id in activeHistoryIds) history else history.copy(
                heartBeatRecords = emptyList(),
                ibiRecords = emptyList(),
                heartRateStreams = emptyMap(),
                heartRateStreamTimes = emptyMap(),
                heartRateStreamsStartEpochMs = null,
            )
        },
        OmitCompletedHeartRateSamples = true,
    )
}

data class ExerciseMovementBackup(
    val movementRef: ExerciseMovementRef,
    val json: String? = null,
    val compressedJsonBase64: String? = null,
    val compression: String? = null,
) {
    companion object {
        const val COMPRESSION_GZIP_BASE64 = "gzip+base64"
    }
}
