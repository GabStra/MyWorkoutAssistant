package com.gabstra.myworkoutassistant.shared

import androidx.room.Entity
import androidx.room.PrimaryKey
import java.util.UUID

/**
 * Device-local recovery intent, written atomically with the completed history.
 *
 * [producerVersion] records which baseline the row was produced with:
 * - [LEGACY_HYDRATED_BASELINE_VERSION] (0): rows written before the baseline was taken from the
 *   persisted workout definition. Their [baseline] is the session-hydrated copy, so it differs
 *   from the stored definition even when the user never edited the workout. Those rows are
 *   reconciled from persisted session evidence instead of being trusted as conflict baselines.
 * - [PERSISTED_BASELINE_VERSION] (1): [baseline] is the workout definition actually stored at
 *   completion time, so a mismatch with the current definition is a real newer edit.
 */
@Entity(tableName = "completion_recovery")
data class CompletionRecovery(
    @PrimaryKey val historyId: UUID,
    val baseline: String,
    val desired: String,
    val producerVersion: Int = LEGACY_HYDRATED_BASELINE_VERSION,
) {
    companion object {
        const val LEGACY_HYDRATED_BASELINE_VERSION = 0
        const val PERSISTED_BASELINE_VERSION = 1
        const val CURRENT_PRODUCER_VERSION = PERSISTED_BASELINE_VERSION
    }
}
