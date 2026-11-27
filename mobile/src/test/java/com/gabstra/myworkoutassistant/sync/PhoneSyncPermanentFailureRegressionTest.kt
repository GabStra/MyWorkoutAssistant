package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressSession
import com.gabstra.myworkoutassistant.shared.datalayer.WearProgressAcceptanceSession
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneSyncPermanentFailureRegressionTest {
    @Test
    fun consecutiveProfileFailureThenRetryStartsWithFreshProgress() {
        val progress = SyncProgressSession()
        val wearAcceptance = WearProgressAcceptanceSession()

        // A profile's acknowledged progress was retained when the next profile failed.
        wearAcceptance.begin("profile-1")
        progress.beginProfile("profile-1", hasFollowUp = true, profileIdentity = "First")
        assertEquals(0.4f, progress.updateProfileProgress("profile-1", wearAcceptance.accept("profile-1", 0.8f)!!))
        progress.finishProfile("profile-1", moreComing = true)
        wearAcceptance.begin("profile-2")
        progress.beginProfile("profile-2", hasFollowUp = false, profileIdentity = "Second")
        // Profile 2 owns the remaining 60% after profile 1's 40%, so its 60% tick maps to 0.76.
        assertEquals(0.76f, progress.updateProfileProgress("profile-2", wearAcceptance.accept("profile-2", 0.6f)!!))

        // Permanent movement error cleanup clears both sources before a later manual retry.
        resetMovementFailureProgress(progress, wearAcceptance)
        wearAcceptance.begin("retry-profile-1")
        progress.beginProfile("retry-profile-1", hasFollowUp = true, profileIdentity = "First")
        assertEquals(0.1f, progress.updateProfileProgress("retry-profile-1", wearAcceptance.accept("retry-profile-1", 0.2f)!!))
        assertNull(wearAcceptance.accept("profile-2", 1f))
    }

    @Test
    fun delayedCompletionCannotDismissLaterMovementErrorOrRetry() {
        val generation = TerminalSyncUiGeneration()
        val pendingCompletionClear = generation.newCompletion()

        generation.invalidate() // Permanent failure publishes a persistent, dismissible error.
        assertFalse(generation.isCurrent(pendingCompletionClear))

        val retryCompletionClear = generation.newCompletion()
        assertTrue(generation.isCurrent(retryCompletionClear))
        generation.invalidate() // A new transaction supersedes the retry's old delayed clear.
        assertFalse(generation.isCurrent(retryCompletionClear))
    }
}
