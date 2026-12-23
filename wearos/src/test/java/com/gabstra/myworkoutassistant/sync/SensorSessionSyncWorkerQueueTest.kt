package com.gabstra.myworkoutassistant.sync

import androidx.work.ExistingWorkPolicy
import androidx.work.WorkInfo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import java.util.UUID

class SensorSessionSyncWorkerQueueTest {

    @Test
    fun `each session gets a distinct stable unique work name`() {
        val first = UUID.randomUUID()
        val second = UUID.randomUUID()

        assertEquals(
            SensorSessionSyncWorkQueue.forSession(first).uniqueName,
            SensorSessionSyncWorkQueue.forSession(first).uniqueName,
        )
        assertNotEquals(
            SensorSessionSyncWorkQueue.forSession(first).uniqueName,
            SensorSessionSyncWorkQueue.forSession(second).uniqueName,
        )
    }

    @Test
    fun `session retries keep their own chain instead of appending duplicates`() {
        val spec = SensorSessionSyncWorkQueue.forSession(UUID.randomUUID())

        assertEquals(ExistingWorkPolicy.KEEP, spec.existingWorkPolicy)
    }

    @Test
    fun `sweep is separate from session work and only replaces itself`() {
        val sweep = SensorSessionSyncWorkQueue.sweep()
        val session = SensorSessionSyncWorkQueue.forSession(UUID.randomUUID())

        assertEquals(ExistingWorkPolicy.REPLACE, sweep.existingWorkPolicy)
        assertNotEquals(sweep.uniqueName, session.uniqueName)
        assertNotEquals(SensorSessionSyncWorkQueue.LEGACY_UNIQUE_WORK_NAME, sweep.uniqueName)
    }

    @Test
    fun `a transfer waiting in retry backoff is restarted but a running one is kept`() {
        val id = UUID.randomUUID()
        val waiting = listOf(WorkInfo.State.ENQUEUED to 7)
        val running = listOf(WorkInfo.State.RUNNING to 7)
        val firstAttempt = listOf(WorkInfo.State.ENQUEUED to 0)

        assert(SensorSessionSyncWorkQueue.isWaitingInBackoff(waiting))
        assert(!SensorSessionSyncWorkQueue.isWaitingInBackoff(running))
        assert(!SensorSessionSyncWorkQueue.isWaitingInBackoff(firstAttempt))
        assert(!SensorSessionSyncWorkQueue.isWaitingInBackoff(emptyList()))
        assertEquals(
            ExistingWorkPolicy.REPLACE,
            SensorSessionSyncWorkQueue.forSession(id, restartBackedOff = true).existingWorkPolicy,
        )
    }
}
