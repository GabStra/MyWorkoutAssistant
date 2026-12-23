package com.gabstra.myworkoutassistant.shared.datalayer

/** DataMap key naming the profile a payload belongs to. */
const val PROFILE_ID_KEY = "profileId"
/** Profile name paired with [PROFILE_ID_KEY] when a phone pushes a full backup. */
const val PROFILE_NAME_KEY = "profileName"
const val SYNC_PROFILE_POSITION_KEY = "syncProfilePosition"

/** Presentation only: never append the counter to the persisted profile identity. */
fun syncProfileLabel(name: String?, position: String?): String? =
    if (name.isNullOrBlank() || position.isNullOrBlank()) name else "$name · $position"
/**
 * Watch -> phone: JSON [WatchWorkoutDefinitionEditIntent] for a definition edit.
 * Payloads without it use the conservative legacy snapshot merge for older clients.
 */
const val WORKOUT_DEFINITION_EDIT_KEY = "workoutDefinitionEditJson"
/** Current phone profile index sent with a backup start so the target is selectable after restore. */
const val PROFILE_INDEX_JSON_KEY = "profileIndexJson"

/**
 * Stable identity of the exact profile payload the phone is transmitting. The watch echoes this
 * value back only after it has applied the payload, which lets the phone bind a confirmation to
 * one immutable payload instead of to a phone-side store hash.
 */
const val PAYLOAD_DIGEST_KEY = "payloadDigest"

/**
 * Wear -> phone: the watch's persisted per-install identity. It changes only when the watch app is
 * reinstalled or its data is reset, so a confirmation recorded for an old install can never be
 * trusted for a new one.
 */
const val WATCH_INSTALL_ID_KEY = "watchInstallId"

/** Sender/generation fence values echoed with a watch completion so the phone can key a receipt. */
const val SYNC_SENDER_ID_KEY = "syncSenderId"
const val SYNC_GENERATION_KEY = "syncGeneration"
/** Watch -> phone: outcome of applying a payload. */
const val SYNC_OUTCOME_KEY = "outcome"
const val SYNC_OUTCOME_APPLIED = "APPLIED"
const val SYNC_OUTCOME_PARTIAL = "PARTIAL"

/**
 * Shared utilities for building and parsing DataLayer paths.
 * All paths are transaction-scoped to enable concurrent transfers.
 */
object DataLayerPaths {
    const val PHONE_BACKUP_V2_CAPABILITY = "mwa_phone_backup_v2_receive"
    const val PHONE_APP_CAPABILITY = "data_layer_app_helper_device_phone"
    const val WEAR_APP_CAPABILITY = "data_layer_app_helper_device_watch"
    /** Advertised by watch builds that can store and play v2 movement bundles. */
    const val MOVEMENT_BUNDLE_CAPABILITY = "mwa_movement_bundle_v2"

    // Path prefixes (without transaction ID)
    const val SYNC_REQUEST_PREFIX = "/sync/request"
    const val SYNC_ACK_PREFIX = "/sync/ack"
    const val SYNC_COMPLETE_PREFIX = "/sync/complete"
    const val SYNC_ERROR_PREFIX = "/sync/error"
    const val SYNC_CANCEL_PREFIX = "/sync/cancel"
    const val SYNC_PROGRESS_PREFIX = "/sync/progress"
    /** Phone -> Wear: progress actually accepted/displayed by the phone for this transaction. */
    const val SYNC_PROGRESS_ACK_PREFIX = "/sync/progressAck"
    const val SYNC_SCHEDULED_PROGRESS_KEY = "scheduledProgressSupported"
    const val SYNC_RECEIPT_CLOCK_KEY = "wearReceiptClockSupported"
    const val SYNC_PROGRESS_CAPABILITY_KEY = "acknowledgedProgressSupported"
    const val SYNC_PHASE_ACK_TIMEOUT_MS = 5_000L
    // A profile-only push has a receipt channel but no phone UI to acknowledge PROCESSING.
    const val SYNC_PHASE_DISPLAY_KEY = "phoneDisplaysSyncPhases"
    const val SYNC_PHASE_PREFIX = "/sync/phase"
    const val SYNC_PHASE_ACK_PREFIX = "/sync/phaseAck"
    const val WORKOUT_HISTORY_START_PREFIX = "/workoutHistory/start"
    /** New history-only reconciliation; older phones ignore this start path. */
    const val WORKOUT_HISTORY_RECONCILE_START_PREFIX = "/workoutHistory/reconcile/start"
    const val WORKOUT_HISTORY_RECONCILE_CHUNK_PREFIX = "/workoutHistory/reconcile/chunk"
    const val WORKOUT_HISTORY_CHUNK_PREFIX = "/workoutHistory/chunk"
    const val WORKOUT_HISTORY_DISCARD_PREFIX = "/workoutHistory/discard"
    const val SENSOR_SESSION_START_PREFIX = "/sensorSession/start"
    const val SENSOR_SESSION_CHUNK_PREFIX = "/sensorSession/chunk"
    const val SENSOR_SESSION_DISCARD_PREFIX = "/sensorSession/discard"
    const val WORKOUT_SESSION_HEARTBEAT_PATH = "/workoutSession/heartbeat"
    const val WORKOUT_SESSION_COMMAND_PATH = "/workoutSession/command"
    const val APP_BACKUP_START_PREFIX = "/appBackup/start"
    const val APP_BACKUP_CHUNK_PREFIX = "/appBackup/chunk"
    /** Legacy DataItems may carry only v1 skeleton movement payloads. */
    const val LEGACY_MOVEMENT_FORMAT_VERSION = 1
    const val EXERCISE_MOVEMENT_START_PREFIX = "/exerciseMovement/start"
    const val EXERCISE_MOVEMENT_CHUNK_PREFIX = "/exerciseMovement/chunk"
    const val WORKOUT_STORE_PREFIX = "/workoutStore"
    /** Small idempotent payload carrying the phone's profile list and its active profile. */
    const val PROFILE_INDEX_PATH = "/profiles/index"

    /** Wear -> phone: the watch's persisted install identity, republished on every service start. */
    const val WATCH_IDENTITY_PATH = "/watch/identity"

    /** Watch -> phone: "this watch is using profile X". */
    const val PROFILE_BIND_PREFIX = "/profiles/bind"

    /** Watch -> phone: "I have never been told which profiles exist". */
    const val PROFILE_REQUEST_PATH = "/profiles/request"
    /** Wear requests a fresh phone inventory so unqueued local histories can be discovered. */
    const val HISTORY_INVENTORY_REQUEST_PATH = "/history/inventory/request"
    const val HISTORY_INVENTORY_CHECK_PATH = "/history/inventory/check-v2"
    const val HISTORY_INVENTORY_RESPONSE_PATH = "/history/inventory/response-v2"
    const val HISTORY_INVENTORY_V2_CAPABILITY = "mwa_history_inventory_v2"
    const val PHONE_LLM_OPERATION_REQUEST_PREFIX = "/phoneLlm/request"
    const val PHONE_LLM_OPERATION_RESULT_PREFIX = "/phoneLlm/result"

    /**
     * Builds a transaction-scoped path.
     *
     * @param prefix The path prefix (e.g., SYNC_REQUEST_PREFIX)
     * @param transactionId The transaction ID
     * @param index Optional chunk index (for chunk paths)
     * @return The full path (e.g., "/sync/request/{transactionId}" or "/workoutHistory/chunk/{transactionId}/{index}")
     */
    fun buildPath(prefix: String, transactionId: String, index: Int? = null): String {
        return if (index != null) {
            "$prefix/$transactionId/$index"
        } else {
            "$prefix/$transactionId"
        }
    }

    /**
     * Parses the transaction ID from a path.
     *
     * @param path The full path (e.g., "/sync/request/abc-123")
     * @param prefix The expected prefix (e.g., SYNC_REQUEST_PREFIX)
     * @return The transaction ID, or null if the path doesn't match the prefix
     */
    fun parseTransactionId(path: String, prefix: String): String? {
        if (!path.startsWith(prefix)) {
            return null
        }
        
        // Remove prefix and leading slash
        val remaining = path.removePrefix(prefix).removePrefix("/")
        
        // For chunk paths, transaction ID is before the last segment (index)
        val segments = remaining.split("/")
        return when {
            segments.isEmpty() -> null
            segments.size == 1 -> segments[0] // Simple path like /sync/request/{tid}
            segments.size >= 2 -> segments[0] // Chunk path like /workoutHistory/chunk/{tid}/{index}
            else -> null
        }
    }

    /**
     * Parses the chunk index from a chunk path.
     *
     * @param path The full path (e.g., "/workoutHistory/chunk/abc-123/5")
     * @param prefix The expected prefix (e.g., WORKOUT_HISTORY_CHUNK_PREFIX)
     * @return The chunk index, or null if the path doesn't match or isn't a chunk path
     */
    fun parseChunkIndex(path: String, prefix: String): Int? {
        if (!path.startsWith(prefix)) {
            return null
        }
        
        // Remove prefix and leading slash
        val remaining = path.removePrefix(prefix).removePrefix("/")
        val segments = remaining.split("/")
        
        // For chunk paths, index is the last segment
        return if (segments.size >= 2) {
            segments.lastOrNull()?.toIntOrNull()
        } else {
            null
        }
    }

    /**
     * Checks if a path matches a prefix (for use in when statements).
     *
     * @param path The path to check
     * @param prefix The prefix to match against
     * @return True if the path starts with the prefix
     */
    fun matchesPrefix(path: String, prefix: String): Boolean {
        return path.startsWith(prefix)
    }
}
