package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PhoneSyncDisplayPhaseTest {
    @Test
    fun profileProcessingIsShownButTransactionCompletionIsNot() {
        assertEquals(SyncPhase.CONNECTING, phoneSyncDisplayPhase(SyncPhase.CONNECTING))
        assertEquals(SyncPhase.TRANSFERRING, phoneSyncDisplayPhase(SyncPhase.TRANSFERRING))
        assertEquals(SyncPhase.PROCESSING, phoneSyncDisplayPhase(SyncPhase.PROCESSING))
        assertNull(phoneSyncDisplayPhase(SyncPhase.COMPLETED))
    }
}
