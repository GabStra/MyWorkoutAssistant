package com.gabstra.myworkoutassistant.shared.sync

import androidx.annotation.Keep

/** Non-destructive comparison only: deletions still require a fenced full backup. */
@Keep
data class HistoryInventorySnapshot(
    val profileId: String,
    val completedDigests: Map<String, String>,
    val deletedIds: List<String>,
    val samplelessDigests: Map<String, String>? = null,
    val sampleComponents: Map<String, Map<String, String>>? = null,
)
