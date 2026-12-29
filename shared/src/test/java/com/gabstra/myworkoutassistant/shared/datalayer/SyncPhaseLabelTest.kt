package com.gabstra.myworkoutassistant.shared.datalayer

import com.gabstra.myworkoutassistant.shared.R
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SyncPhaseLabelTest {
    @Test fun establishedSessionPreparesInsteadOfReconnecting() {
        assertEquals(R.string.sync_status_connecting, SyncPhase.CONNECTING.statusLabelRes(false))
        assertEquals(R.string.sync_status_preparing, SyncPhase.CONNECTING.statusLabelRes(true))
    }

    @Test fun completionDropsTheLastProfileAndItsPosition() {
        val label = "Alex · 2/2"
        assertEquals("Alex · 2/2 · 50%", SyncPhase.TRANSFERRING.syncProgressDetail(label, 50))
        assertEquals(label, SyncPhase.PROCESSING.syncProgressDetail(label, null))
        assertNull(SyncPhase.COMPLETED.syncProgressDetail(label, null))
    }

    @Test fun displayOnlyAcknowledgedTransferPercentAndNeverRoundUpToCompletion() {
        val transfer = SyncPhase.TRANSFERRING
        assertEquals(0, transfer.transferPercent(0f))
        assertEquals(50, transfer.transferPercent(0.49999997f))
        assertEquals(99, transfer.transferPercent(0.9999f))
        assertEquals(100, transfer.transferPercent(1f))
        assertNull(transfer.transferPercent(Float.NaN))
        for (phase in SyncPhase.entries - transfer) assertNull(phase.transferPercent(1f))
    }
}
