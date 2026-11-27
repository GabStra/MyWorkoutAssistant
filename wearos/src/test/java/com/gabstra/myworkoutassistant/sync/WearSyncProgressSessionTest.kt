package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.ProfileStartResult

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WearSyncProgressSessionTest {

    @Test
    fun `profile identity follows only accepted transactions and clears`() {
        val identity = SyncProfileIdentitySession()
        identity.accept("a", "Alice", ProfileStartResult.STARTED)
        assertEquals("Alice", identity.profileName)

        identity.accept("a", "stale name", ProfileStartResult.DUPLICATE_ACTIVE)
        identity.accept("old", "Old profile", ProfileStartResult.REJECTED)
        assertEquals("Alice", identity.profileName)

        identity.accept("b", null, ProfileStartResult.STARTED)
        assertEquals(null, identity.profileName) // Legacy event must not retain Alice's label.
        identity.clear()
        assertEquals(null, identity.profileName)
    }

    @Test
    fun `each transaction keeps its own profile identity across later phases`() {
        val identity = SyncProfileIdentitySession()
        identity.accept("tx-1", "Alice", ProfileStartResult.STARTED)
        identity.accept("tx-2", "Bob", ProfileStartResult.STARTED)

        // Starting the next profile must not relabel the previous transaction's pending phases.
        assertEquals("Alice", identity.nameFor("tx-1"))
        assertEquals("Bob", identity.nameFor("tx-2"))
        assertEquals("Bob", identity.profileName)

        identity.forget("tx-2")
        assertEquals("Alice", identity.nameFor("tx-1"))
        assertEquals(null, identity.nameFor("tx-2"))
    }

    @Test
    fun `legacy transaction without a name never inherits the previous profile`() {
        val identity = SyncProfileIdentitySession()
        assertTrue(identity.isEmpty)
        identity.accept("tx-1", "Alice", ProfileStartResult.STARTED)
        assertFalse(identity.isEmpty)
        identity.accept("tx-2", null, ProfileStartResult.STARTED)

        assertEquals("Alice", identity.nameFor("tx-1"))
        assertEquals(null, identity.nameFor("tx-2"))
        assertEquals(null, identity.profileName)
    }

    @Test
    fun `observed name fills a missing identity but never replaces an established one`() {
        val identity = SyncProfileIdentitySession()
        identity.accept("tx-1", null, ProfileStartResult.STARTED)

        identity.observe("tx-1", "Alice")
        assertEquals("Alice", identity.nameFor("tx-1"))

        identity.observe("tx-1", "Someone else")
        assertEquals("Alice", identity.nameFor("tx-1"))
    }


    @Test
    fun `acknowledged progress is displayed without a second profile mapping`() {
        val session = SyncProgressSession()
        session.beginProfile("transaction-1", hasFollowUp = true)

        // The phone already mapped the watch's 100% receipt into the first half of a two-profile
        // sync, so displaying 0.5 must stay 0.5 (remapping through 0..0.5 would show 0.25).
        assertEquals(
            0.5f,
            wearDisplayProgress(
                session = session,
                transactionId = "transaction-1",
                progress = 0.5f,
                acknowledgedProtocol = true,
                isLocalReceipt = false,
            )!!,
            0.0001f,
        )
        assertEquals(0.5f, session.progress, 0.0001f)
    }

    @Test
    fun `local receipts are ignored once acknowledged progress is negotiated`() {
        val session = SyncProgressSession()
        session.beginProfile("transaction-1", hasFollowUp = true)

        assertNull(
            wearDisplayProgress(
                session = session,
                transactionId = "transaction-1",
                progress = 0.5f,
                acknowledgedProtocol = true,
                isLocalReceipt = true,
            ),
        )
        assertEquals(0f, session.progress, 0.0001f)
    }

    @Test
    fun `legacy local receipts still map through the profile segment`() {
        val session = SyncProgressSession()
        session.beginProfile("transaction-1", hasFollowUp = true)

        assertEquals(
            0.25f,
            wearDisplayProgress(
                session = session,
                transactionId = "transaction-1",
                progress = 0.5f,
                acknowledgedProtocol = false,
                isLocalReceipt = true,
            )!!,
            0.0001f,
        )
    }

    @Test
    fun `multiple profiles advance one continuous monotonic progress`() {
        val session = SyncProgressSession()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-1", true))
        assertEquals(0.25f, session.updateProfileProgress("profile-1", 0.5f), 0.0001f)
        assertEquals(0.5f, session.updateProfileProgress("profile-1", 1f), 0.0001f)
        assertEquals(0.5f, session.finishProfile("profile-1", moreComing = true), 0.0001f)

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-2", true))
        assertEquals(0.5f, session.updateProfileProgress("profile-2", 0f), 0.0001f)
        assertEquals(0.75f, session.updateProfileProgress("profile-2", 1f), 0.0001f)
        assertEquals(0.75f, session.finishProfile("profile-2", moreComing = true), 0.0001f)

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-3", false))
        assertEquals(0.75f, session.updateProfileProgress("profile-3", 0f), 0.0001f)
        assertEquals(0.9375f, session.updateProfileProgress("profile-3", 0.75f), 0.0001f)
        assertEquals(1f, session.finishProfile("profile-3", moreComing = false), 0.0001f)
        assertFalse(session.isActive)
    }

    @Test
    fun `duplicate request and start events do not restart a profile`() {
        val session = SyncProgressSession()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-1", false))
        assertEquals(0.4f, session.updateProfileProgress("transaction-1", 0.4f), 0.0001f)
        assertEquals(
            ProfileStartResult.DUPLICATE_ACTIVE,
            session.beginProfile("transaction-1", false)
        )
        assertEquals(0.4f, session.updateProfileProgress("transaction-1", 0f), 0.0001f)
        assertEquals(ProfileStartResult.REJECTED, session.beginProfile(null, false))
    }

    @Test
    fun `late progress from previous transaction cannot hijack next profile`() {
        val session = SyncProgressSession()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-1", true))
        assertEquals(0.5f, session.updateProfileProgress("profile-1", 1f), 0.0001f)
        session.finishProfile("profile-1", moreComing = true)

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-2", true))
        assertEquals(0.5f, session.updateProfileProgress("profile-2", 0f), 0.0001f)

        // A replayed 100% tick from the previous profile must not complete profile-2's segment.
        assertEquals(0.5f, session.updateProfileProgress("profile-1", 1f), 0.0001f)
        assertEquals(0.75f, session.updateProfileProgress("profile-2", 1f), 0.0001f)
    }

    @Test
    fun `stale start from earlier profile cannot take over while awaiting next`() {
        val session = SyncProgressSession()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-1", true))
        session.updateProfileProgress("profile-1", 0.5f)
        session.finishProfile("profile-1", moreComing = true)
        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-2", true))
        session.finishProfile("profile-2", moreComing = true)

        assertEquals(ProfileStartResult.REJECTED, session.beginProfile("profile-1", true))
        assertEquals(ProfileStartResult.STARTED, session.beginProfile("profile-3", false))
    }

    @Test
    fun `a late follow-up keeps a visible remainder instead of freezing at one`() {
        val session = SyncProgressSession()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-1", false))
        assertEquals(1f, session.updateProfileProgress("transaction-1", 1f), 0.0001f)
        assertEquals(1f, session.finishProfile("transaction-1", moreComing = true), 0.0001f)

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-2", true))
        assertTrue(session.progress >= 0.9f)
        assertEquals(0.925f, session.updateProfileProgress("transaction-2", 0.5f), 0.0001f)
        assertEquals(1f, session.finishProfile("transaction-2", moreComing = false), 0.0001f)
    }

    @Test
    fun `new sync after completed transaction starts at zero before reset`() {
        val session = SyncProgressSession()

        session.beginProfile("transaction-1", false)
        session.updateProfileProgress("transaction-1", 1f)
        session.finishProfile("transaction-1", moreComing = false)
        assertEquals(1f, session.progress, 0.0001f)

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-2", false))
        assertEquals(0f, session.progress, 0.0001f)
        assertEquals(0f, session.updateProfileProgress("transaction-2", 0f), 0.0001f)
    }

    @Test
    fun `completed transaction stays rejected after reset`() {
        val session = SyncProgressSession()

        session.beginProfile("transaction-1", false)
        session.updateProfileProgress("transaction-1", 1f)
        session.finishProfile("transaction-1", moreComing = false)
        session.reset()

        assertTrue(session.isCompletedTransaction("transaction-1"))
        assertEquals(ProfileStartResult.REJECTED, session.beginProfile("transaction-1", false))
        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-2", false))
        assertEquals(0f, session.updateProfileProgress("transaction-2", 0f), 0.0001f)
    }

    @Test
    fun `abandoned follow-up transaction cannot reopen session after reset`() {
        val session = SyncProgressSession()

        session.beginProfile("transaction-1", true)
        session.updateProfileProgress("transaction-1", 1f)
        session.finishProfile("transaction-1", moreComing = true)
        session.reset(ignoreActiveTransaction = true)

        assertEquals(ProfileStartResult.REJECTED, session.beginProfile("transaction-1", true))
        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-2", false))
    }

    @Test
    fun `failed transaction retry can restart after a failure reset`() {
        val session = SyncProgressSession()

        session.beginProfile("transaction-1", false)
        session.updateProfileProgress("transaction-1", 0.4f)
        session.reset()

        assertEquals(ProfileStartResult.STARTED, session.beginProfile("transaction-1", false))
        assertEquals(0f, session.progress, 0.0001f)
    }
}
