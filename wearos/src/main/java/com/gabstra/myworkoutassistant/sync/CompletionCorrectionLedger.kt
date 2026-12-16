package com.gabstra.myworkoutassistant.sync

import android.content.Context
import java.util.UUID

/** Keep the chain across offline edits: the phone may have received any earlier revision. */
internal object CompletionCorrectionLedger {
    private fun prefs(context: Context) =
        context.getSharedPreferences("completed_set_ancestors", Context.MODE_PRIVATE)

    fun baseDigests(context: Context, historyId: UUID): List<String>? =
        prefs(context).getStringSet(historyId.toString(), null)?.sorted()

    fun record(context: Context, historyId: UUID, digest: String) {
        synchronized(PendingWorkoutHistorySyncTracker) {
            val ancestors = baseDigests(context, historyId).orEmpty().toSet() + digest
            check(prefs(context).edit().putStringSet(historyId.toString(), ancestors).commit())
            PendingWorkoutHistorySyncTracker.enqueue(context, historyId)
        }
    }
}
