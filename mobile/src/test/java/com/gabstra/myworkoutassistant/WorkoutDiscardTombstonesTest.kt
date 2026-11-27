package com.gabstra.myworkoutassistant

import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.util.UUID
import kotlin.io.path.createTempDirectory

class WorkoutDiscardTombstonesTest {
    private lateinit var temporaryDirectory: File

    @Before
    fun setUp() {
        temporaryDirectory = createTempDirectory("workout-discard-tombstones").toFile()
    }

    @After
    fun tearDown() {
        temporaryDirectory.deleteRecursively()
    }

    @Test
    fun `tombstones survive a process restart`() {
        val historyId = UUID.randomUUID()

        store("profile-a").record(historyId)

        val afterRestart = store("profile-a")
        assertTrue(afterRestart.contains(historyId))
        assertTrue(
            afterRestart.shouldIgnoreIncomingHistory(
                workoutHistoryId = historyId,
                isDone = false
            )
        )
        assertFalse(
            afterRestart.shouldIgnoreIncomingHistory(
                workoutHistoryId = historyId,
                isDone = true
            )
        )
    }

    @Test
    fun `forgetting a discarded history is durable`() {
        val historyId = UUID.randomUUID()
        val firstProcess = store("profile-a")

        firstProcess.record(historyId)
        firstProcess.forget(historyId)

        assertFalse(store("profile-a").contains(historyId))
    }

    @Test
    fun `profiles do not share tombstones`() {
        val historyId = UUID.randomUUID()

        store("profile-a").record(historyId)

        assertFalse(store("profile-b").contains(historyId))

        store("profile-b").record(historyId)
        assertTrue(store("profile-a").contains(historyId))
        assertTrue(store("profile-b").contains(historyId))

        store("profile-a").forget(historyId)
        assertFalse(store("profile-a").contains(historyId))
        assertTrue(store("profile-b").contains(historyId))
    }

    @Test
    fun `re-recording keeps the history out of the eviction window`() {
        val ids = List(WorkoutDiscardTombstones.MAX_TRACKED_HISTORY_IDS) { UUID.randomUUID() }
        ids.forEach(store("profile-a")::record)

        store("profile-a").record(ids.first())
        store("profile-a").record(UUID.randomUUID())

        val afterRestart = store("profile-a")
        assertTrue(afterRestart.contains(ids.first()))
        assertFalse(afterRestart.contains(ids[1]))
        assertTrue(afterRestart.contains(ids.last()))
    }

    private fun store(profileId: String): WorkoutDiscardTombstoneStore {
        return WorkoutDiscardTombstoneStore(
            File(File(temporaryDirectory, profileId), "workout_discard_tombstones.json")
        )
    }
}
