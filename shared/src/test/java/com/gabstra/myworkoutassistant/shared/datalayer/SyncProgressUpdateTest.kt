package com.gabstra.myworkoutassistant.shared.datalayer

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class SyncProgressUpdateTest {

    @Test
    fun `acknowledged progress is negotiated transaction scoped and monotonic`() {
        val session = AcknowledgedProgressSession()
        session.begin("tx-1", supported = true)

        assertEquals(0.25f, session.accept("tx-1", 0.25f)!!, 0.0001f)
        assertNull(session.accept("tx-1", 0.2f))
        assertNull(session.accept("stale", 0.9f))
        assertEquals(0.8f, session.accept("tx-1", 0.8f)!!, 0.0001f)
        assertNull(session.accept("tx-1", Float.NaN))
    }

    @Test
    fun `legacy peer does not negotiate acknowledgement`() {
        val session = AcknowledgedProgressSession()
        session.begin("legacy", supported = false)

        assertFalse(session.isNegotiated("legacy"))
        assertNull(session.accept("legacy", 0.75f))
    }

    @Test
    fun `new transaction rejects acknowledgements for the previous transaction`() {
        val session = AcknowledgedProgressSession()
        session.begin("first", supported = true)
        assertEquals(0.6f, session.accept("first", 0.6f)!!, 0.0001f)

        session.begin("second", supported = true)
        assertNull(session.accept("first", 1f))
        assertEquals(0f, session.accept("second", 0f) ?: 0f, 0.0001f)
        assertEquals(0.4f, session.accept("second", 0.4f)!!, 0.0001f)
    }

    @Test
    fun `phone receipt gate rejects duplicates stale transactions and regressions`() {
        val session = WearProgressAcceptanceSession()
        session.begin("tx-1")
        assertEquals(0.3f, session.accept("tx-1", 0.3f)!!, 0.0001f)
        assertNull(session.accept("tx-1", 0.3f))
        assertNull(session.accept("tx-1", 0.2f))
        assertNull(session.accept("other", 0.9f))
        session.begin("tx-2")
        assertNull(session.accept("tx-1", 0.8f))
        assertEquals(0.6f, session.accept("tx-2", 0.6f)!!, 0.0001f)
    }

    @Test
    fun roundTrip_preservesAcknowledgedTransferProgress() {
        val update = SyncProgressUpdate(
            phase = SyncPhase.TRANSFERRING,
            progress = 13f / 31f
        )

        assertEquals(update, SyncProgressUpdate.fromByteArray(update.toByteArray()))
    }

    @Test
    fun scheduledTicksRespectLegacyPeersAndBoundClockSkew() {
        val original = SyncProgressUpdate(SyncPhase.TRANSFERRING, 0.5f)
        assertEquals("TRANSFERRING|0.5", original.toByteArray().decodeToString())
        assertEquals(0L, original.presentationDelay(1000L))
        val scheduled = original.copy(displayAtMillis = 1100L)
        assertEquals(scheduled, SyncProgressUpdate.fromByteArray(scheduled.toByteArray()))
        assertEquals(100L, scheduled.presentationDelay(1000L))
        assertEquals(0L, scheduled.presentationDelay(1200L))
        assertEquals(0L, scheduled.presentationDelay(1L))
        assertNull(SyncProgressUpdate.fromByteArray("TRANSFERRING|0.5|bad".toByteArray()))
    }

    @Test
    fun decode_rejectsMalformedPayload() {
        assertNull(SyncProgressUpdate.fromByteArray("TRANSFERRING".toByteArray()))
        assertNull(SyncProgressUpdate.fromByteArray("UNKNOWN|0.5".toByteArray()))
        assertNull(SyncProgressUpdate.fromByteArray("TRANSFERRING|NaN".toByteArray()))
    }

    @Test
    fun encode_clampsProgressToProtocolRange() {
        val decoded = SyncProgressUpdate.fromByteArray(
            SyncProgressUpdate(SyncPhase.TRANSFERRING, 2f).toByteArray()
        )

        assertEquals(1f, decoded?.progress)
    }
}
