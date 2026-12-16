package com.gabstra.myworkoutassistant.shared.datalayer

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Regression for the acknowledged progress echo between phone and Wear.
 *
 * The acknowledged value is already expressed in the session's continuous whole-sync range.
 * Mapping it through the per-profile segment a second time halves each profile's share and makes
 * the two loaders show a different fraction of the same transfer.
 */
class SyncProgressSessionAggregateTest {
    @Test
    fun `each profile gets a full bar while older peers still receive continuous acknowledgements`() {
        val phone = SyncProgressSession()
        val watch = SyncProgressSession()
        for (index in 1..3) {
            val tx = "tx$index"
            val more = index < 3
            listOf(phone, watch).forEach {
                it.beginProfile(tx, more)
                assertEquals(0f, it.profileProgress, 0f)
            }
            for (tick in listOf(0.25f, 0.5f, 1f)) {
                val ack = phone.updateProfileProgress(tx, tick)
                watch.acceptAggregateProgress(tx, ack)
                watch.beginProfile(tx, more)
                watch.acceptAggregateProgress("stale", 1f)
                assertEquals(tick, phone.profileProgress, 0.0001f)
                assertEquals(tick, watch.profileProgress, 0.0001f)
            }
            listOf(phone, watch).forEach { it.finishProfile(tx, more) }
        }
    }


    @Test
    fun `acknowledged aggregate progress is not mapped through the profile segment twice`() {
        val session = SyncProgressSession()
        assertEquals(
            ProfileStartResult.STARTED,
            session.beginProfile("profile-1", hasFollowUp = true),
        )

        // The phone mapped the watch's raw 50% receipt once and echoed it back as 25% of the
        // whole sync. Re-mapping 0.5 through the 0..0.5 segment would wrongly yield 0.25.
        assertEquals(0.5f, session.acceptAggregateProgress("profile-1", 0.5f), 0.0001f)
        assertEquals(0.5f, session.progress, 0.0001f)
    }

    @Test
    fun `aggregate progress stays continuous across profile boundaries and monotonic`() {
        val session = SyncProgressSession()
        session.beginProfile("profile-1", hasFollowUp = true)
        assertEquals(0.4f, session.acceptAggregateProgress("profile-1", 0.4f), 0.0001f)
        session.finishProfile("profile-1", moreComing = true)

        assertEquals(
            ProfileStartResult.STARTED,
            session.beginProfile("profile-2", hasFollowUp = false),
        )
        assertEquals(0.4f, session.acceptAggregateProgress("profile-2", 0.4f), 0.0001f)
        assertEquals(0.9f, session.acceptAggregateProgress("profile-2", 0.9f), 0.0001f)
        assertEquals(0.9f, session.acceptAggregateProgress("profile-2", 0.2f), 0.0001f)
    }

    @Test
    fun `aggregate progress rejects stale transactions and non finite values`() {
        val session = SyncProgressSession()
        session.beginProfile("profile-1", hasFollowUp = true)

        assertEquals(0f, session.acceptAggregateProgress("stale", 0.8f), 0.0001f)
        assertEquals(0f, session.acceptAggregateProgress("profile-1", Float.NaN), 0.0001f)
        assertEquals(
            0f,
            session.acceptAggregateProgress("profile-1", Float.POSITIVE_INFINITY),
            0.0001f,
        )
        assertEquals(0f, session.progress, 0.0001f)
    }
}
