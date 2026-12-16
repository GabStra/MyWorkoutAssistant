package com.gabstra.myworkoutassistant.shared

import androidx.room.Entity
import androidx.room.PrimaryKey
import java.util.UUID

/** Durable phone-originated deletion intent, scoped by the profile database containing this row. */
@Entity(tableName = "workout_history_deletion")
data class WorkoutHistoryDeletion(
    @PrimaryKey val historyId: UUID,
)
