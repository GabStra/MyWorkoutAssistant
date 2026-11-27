package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PhoneSyncProgressSessionTest {
    @Test
    fun twoProfileTransactionsKeepOneContinuousProgress() = runBlocking {
        val coordinator = PhoneToWatchSyncCoordinator
        try {
            coordinator.onWorkerSyncStopped()
            coordinator.onTransactionStarted("first", hasFollowUp = true)
            coordinator.updateManualSyncState("first", SyncPhase.TRANSFERRING, 1f)
            val first = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.phase == SyncPhase.TRANSFERRING }
            }
            assertEquals(0.5f, first!!.progress, 0.001f)
            coordinator.updateManualSyncState("first", SyncPhase.PROCESSING, 1f)
            assertTrue(withTimeout(5_000) {
                coordinator.awaitManualSyncPhaseDisplayed("first", SyncPhase.PROCESSING)
            })
            assertEquals(SyncPhase.PROCESSING, coordinator.manualSyncUiState.value?.phase)
            coordinator.onProfileSyncFinished("first", hasFollowUp = true)
            coordinator.onTransactionStarted("second", hasFollowUp = false)
            coordinator.updateManualSyncState("second", SyncPhase.TRANSFERRING, 0f)
            val continuing = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.phase == SyncPhase.TRANSFERRING && it.progress == 0.5f }
            }
            assertEquals(0.5f, continuing!!.progress, 0.001f)
            coordinator.updateManualSyncState("second", SyncPhase.TRANSFERRING, 0.5f)
            val second = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.progress == 0.75f }
            }
            assertEquals(0.75f, second!!.progress, 0.001f)
            coordinator.updateManualSyncState("second", SyncPhase.PROCESSING, 1f)
            assertTrue(withTimeout(5_000) {
                coordinator.awaitManualSyncPhaseDisplayed("second", SyncPhase.PROCESSING)
            })
        } finally {
            coordinator.onWorkerSyncStopped()
        }
    }

    /**
     * The watch reports raw per-profile chunk progress; the phone maps it once, displays the
     * aggregate, and acknowledges that same aggregate. Re-feeding the aggregate through the
     * worker's raw-progress path would map it twice and desynchronise the two loaders.
     */
    @Test
    fun watchAcknowledgedProgressIsPublishedOnceAndStaysVisible() = runBlocking {
        val coordinator = PhoneToWatchSyncCoordinator
        try {
            coordinator.onWorkerSyncStopped()
            coordinator.onTransactionStarted("acknowledged", hasFollowUp = true)

            val acknowledged = coordinator.acceptWearProgress(
                "acknowledged",
                SyncPhase.TRANSFERRING,
                1f,
            )
            assertEquals(
                "The first of two profiles owns half of the whole-sync range",
                0.5f,
                acknowledged!!.progress,
                0.001f,
            )

            val displayed = withTimeout(5_000) {
                coordinator.manualSyncUiState.first {
                    it?.phase == SyncPhase.TRANSFERRING && it.progress == 0.5f
                }
            }
            assertNotNull("The sync screen must still be visible while transferring", displayed)
            assertEquals(0.5f, displayed!!.progress, 0.001f)

            // The screen must also survive the profile hand-over instead of closing between them.
            coordinator.onProfileSyncFinished("acknowledged", hasFollowUp = true)
            coordinator.onTransactionStarted("next", hasFollowUp = false)
            assertTrue(
                "The sync screen must stay visible across the profile boundary",
                coordinator.manualSyncUiState.value != null,
            )
        } finally {
            coordinator.onWorkerSyncStopped()
        }
    }
}
