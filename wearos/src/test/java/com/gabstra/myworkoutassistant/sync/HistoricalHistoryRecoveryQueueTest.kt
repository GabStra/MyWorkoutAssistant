package com.gabstra.myworkoutassistant.sync

import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class)
class HistoricalHistoryRecoveryQueueTest {
    @Test
    fun queueEntryKeyIsStableAndScopedToProfileAndHistory() {
        val historyId = UUID.fromString("123e4567-e89b-12d3-a456-426614174000")
        val key = HistoricalHistoryRecoveryQueue.entryKey("profile-a", historyId)

        assertEquals(key, HistoricalHistoryRecoveryQueue.entryKey("profile-a", historyId))
        assertNotEquals(key, HistoricalHistoryRecoveryQueue.entryKey("profile-b", historyId))
        assertNotEquals(key, HistoricalHistoryRecoveryQueue.entryKey("profile-a", UUID.randomUUID()))
    }

    @Test
    fun newEnqueueCannotBeClearedByAnEarlierAcknowledgement() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val id = UUID.randomUUID()
        HistoricalHistoryRecoveryQueue.enqueue(context, "profile-a", listOf(id))
        val first = HistoricalHistoryRecoveryQueue.pending(context).single { it.id == id }
        HistoricalHistoryRecoveryQueue.enqueue(context, "profile-a", listOf(id))
        HistoricalHistoryRecoveryQueue.dequeueIfUnchanged(context, first)
        assertEquals(1, HistoricalHistoryRecoveryQueue.pending(context).count { it.id == id })
        HistoricalHistoryRecoveryQueue.removeDeleted(context, "profile-a", listOf(id))
    }

    @Test
    fun concurrentLegacyQueueEnqueuesDoNotLoseIds() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val ids = List(48) { UUID.randomUUID() }
        val threads = ids.map { id -> Thread { PendingWorkoutHistorySyncTracker.enqueue(context, id) } }
        threads.forEach(Thread::start)
        threads.forEach(Thread::join)
        assertEquals(ids.toSet(), PendingWorkoutHistorySyncTracker.getPendingIds(context).intersect(ids.toSet()))
        PendingWorkoutHistorySyncTracker.dequeue(context, ids)
    }
}
