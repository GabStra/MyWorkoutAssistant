package com.gabstra.myworkoutassistant.sync

import android.content.Context
import kotlinx.coroutines.sync.Mutex
import java.util.UUID

object PendingWorkoutHistorySyncTracker {
    private const val PREFS_NAME = "pending_outbound_workout_history_ids"
    private const val IDS_KEY = "ids"

    @Synchronized
    fun getPendingIds(context: Context): Set<UUID> {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val ids = prefs.getStringSet(IDS_KEY, null) ?: emptySet()
        return ids.mapNotNull { runCatching { UUID.fromString(it) }.getOrNull() }.toSet()
    }

    fun enqueue(context: Context, id: UUID) {
        enqueue(context, listOf(id))
    }

    @Synchronized
    fun enqueue(context: Context, ids: Collection<UUID>) {
        if (ids.isEmpty()) return
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val current = prefs.getStringSet(IDS_KEY, null)?.toMutableSet() ?: mutableSetOf()
        current.addAll(ids.map(UUID::toString))
        check(prefs.edit().putStringSet(IDS_KEY, current).commit()) { "Could not persist pending workout histories" }
    }

    @Synchronized
    fun acknowledge(context: Context, id: UUID, sentBases: List<String>?) {
        if (shouldDequeueAcknowledgedHistory(sentBases, CompletionCorrectionLedger.baseDigests(context, id))) dequeue(context, id)
    }

    fun dequeue(context: Context, id: UUID) {
        dequeue(context, listOf(id))
    }

    @Synchronized
    fun dequeue(context: Context, ids: Collection<UUID>) {
        if (ids.isEmpty()) return
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val current = prefs.getStringSet(IDS_KEY, null)?.toMutableSet() ?: return
        if (current.removeAll(ids.map(UUID::toString).toSet())) {
            val editor = prefs.edit()
            if (current.isEmpty()) editor.remove(IDS_KEY) else editor.putStringSet(IDS_KEY, current)
            check(editor.commit()) { "Could not update pending workout histories" }
        }
    }

    @Synchronized
    fun retain(context: Context, validIds: Set<UUID>) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val current = prefs.getStringSet(IDS_KEY, null)?.toMutableSet() ?: return
        val validStrings = validIds.map(UUID::toString).toSet()
        if (current.retainAll(validStrings)) {
            val editor = prefs.edit()
            if (current.isEmpty()) editor.remove(IDS_KEY) else editor.putStringSet(IDS_KEY, current)
            check(editor.commit()) { "Could not update pending workout histories" }
        }
    }

    @Synchronized
    fun clear(context: Context) {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        check(prefs.edit().remove(IDS_KEY).commit()) { "Could not clear pending workout histories" }
    }
}

object WorkoutHistoryTransferCoordinator {
    val sendMutex = Mutex()
}
