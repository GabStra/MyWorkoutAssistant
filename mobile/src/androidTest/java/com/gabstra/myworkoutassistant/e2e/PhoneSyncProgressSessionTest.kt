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
    fun eachProfileHasItsOwnFullProgressRing() = runBlocking {
        val coordinator = PhoneToWatchSyncCoordinator
        try {
            coordinator.onWorkerSyncStopped()
            coordinator.onTransactionStarted("first", hasFollowUp = true)
            coordinator.updateManualSyncState("first", SyncPhase.TRANSFERRING, 1f)
            val first = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.phase == SyncPhase.TRANSFERRING }
            }
            assertEquals(1f, first!!.progress, 0.001f)
            coordinator.updateManualSyncState("first", SyncPhase.PROCESSING, 1f)
            assertTrue(withTimeout(5_000) {
                coordinator.awaitManualSyncPhaseDisplayed("first", SyncPhase.PROCESSING)
            })
            assertEquals(SyncPhase.PROCESSING, coordinator.manualSyncUiState.value?.phase)
            coordinator.onProfileSyncFinished("first", hasFollowUp = true)
            coordinator.onTransactionStarted("second", hasFollowUp = false)
            coordinator.updateManualSyncState("second", SyncPhase.TRANSFERRING, 0f)
            val continuing = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.phase == SyncPhase.TRANSFERRING }
            }
            assertEquals(0f, continuing!!.progress, 0.001f)
            coordinator.updateManualSyncState("second", SyncPhase.TRANSFERRING, 0.5f)
            val second = withTimeout(5_000) {
                coordinator.manualSyncUiState.first { it?.progress == 0.5f }
            }
            assertEquals(0.5f, second!!.progress, 0.001f)
            coordinator.updateManualSyncState("second", SyncPhase.PROCESSING, 1f)
            assertTrue(withTimeout(5_000) {
                coordinator.awaitManualSyncPhaseDisplayed("second", SyncPhase.PROCESSING)
            })
        } finally {
            coordinator.onWorkerSyncStopped()
        }
    }

    /** The wire value is aggregate; both loaders display the local fraction exactly once. */
    @Test
    fun watchAcknowledgedProgressIsPublishedOnceAndStaysVisible() = runBlocking {
        val coordinator = PhoneToWatchSyncCoordinator
        try {
            coordinator.onWorkerSyncStopped()
            coordinator.onTransactionStarted("acknowledged", hasFollowUp = true)
            coordinator.expectWearTransferStart("acknowledged")
            coordinator.acceptWearProgress("acknowledged", SyncPhase.TRANSFERRING, 0f)
            val partial = coordinator.acceptWearProgress("acknowledged", SyncPhase.TRANSFERRING, 0.4f)
            assertNotNull(partial?.displayAtMillis)
            assertEquals(0.2f, partial!!.progress, 0.001f)
            withTimeout(5_000) {
                coordinator.manualSyncUiState.first {
                    it?.phase == SyncPhase.TRANSFERRING && it.progress == 0.4f
                }
            }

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
                    it?.phase == SyncPhase.TRANSFERRING && it.progress == 1f
                }
            }
            assertNotNull("The sync screen must still be visible while transferring", displayed)
            assertEquals(1f, displayed!!.progress, 0.001f)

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
