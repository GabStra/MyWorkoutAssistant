package com.gabstra.myworkoutassistant.shared

import androidx.room.Entity
import androidx.room.PrimaryKey
import java.util.UUID

/** Device-local recovery intent, written atomically with the completed history. */
@Entity(tableName = "completion_recovery")
data class CompletionRecovery(
    @PrimaryKey val historyId: UUID,
    val baseline: String,
    val desired: String,
)
