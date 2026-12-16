package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.withoutCompletedHeartRateSamples
import java.security.MessageDigest

/**
 * Content digest of a full phone -> Wear profile payload.
 *
 * Unlike [PhoneToWearSyncPayloadIdentity] (which hashes the exact bytes, including the volatile
 * per-capture sender/generation identity), this digest is stable across captures so the phone can
 * prove that the watch already holds the same logical payload. It covers every transmitted
 * payload field after completed heart-rate samples are stripped, which mirrors what the watch
 * actually receives.
 *
 * Normalization is deliberate:
 *  - volatile sync identity (`SyncSenderId`/`SyncGeneration`) is removed;
 *  - DAO row lists are sorted by primary key because their order is not semantically meaningful
 *    and the DAO does not guarantee one.
 * Ordered/semantic collections (workout component order, set rows, heart-rate samples) are left
 * untouched. Every returned string is prefixed with the algorithm version.
 *
 * This digest is a *confirmation label*, never a substitute for validating the payload or for
 * checking the receiving watch identity: callers must only treat it as proof when a receipt for
 * this exact digest was received from the exact (node, install, profile) the phone will send to.
 */
object PhoneToWearContentDigest {
    const val VERSION = 1
    private const val DIGEST_ALGORITHM = "SHA-256"

    fun of(backup: AppBackup): String {
        val normalized = canonicalize(backup.withoutCompletedHeartRateSamples())
        val hash = MessageDigest.getInstance(DIGEST_ALGORITHM)
            .digest(CanonicalSyncJson.write(normalized).toByteArray(Charsets.UTF_8))
        return "cv$VERSION:" + hash.joinToString(separator = "") { byte -> "%02x".format(byte) }
    }

    private fun canonicalize(backup: AppBackup): AppBackup = backup.copy(
        // Volatile per-capture identity must never influence the content digest.
        SyncSenderId = null,
        SyncGeneration = null,
        PhoneCompletedHistoryIds = backup.PhoneCompletedHistoryIds?.sortedBy { it.toString() },
        PhoneDeletedHistoryIds = backup.PhoneDeletedHistoryIds?.sortedBy { it.toString() },
        WorkoutHistories = backup.WorkoutHistories.sortedBy { it.id.toString() },
        SetHistories = backup.SetHistories.sortedBy { it.id.toString() },
        ExerciseInfos = backup.ExerciseInfos.sortedBy { it.id.toString() },
        WorkoutSchedules = backup.WorkoutSchedules.sortedBy { it.id.toString() },
        WorkoutRecords = backup.WorkoutRecords.sortedBy { it.id.toString() },
        ExerciseSessionProgressions = backup.ExerciseSessionProgressions.sortedBy { it.id.toString() },
        ErrorLogs = backup.ErrorLogs?.sortedBy { it.id.toString() },
        RestHistories = backup.RestHistories?.sortedBy { it.id.toString() },
    )
}
