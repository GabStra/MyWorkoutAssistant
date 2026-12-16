package com.gabstra.myworkoutassistant.sync

import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class PendingHistoryReconciliationPolicyTest {
    @Test
    fun `only watch-only protected histories allow a full phone receipt`() {
        val watchOnly = UUID.randomUUID()
        val divergent = UUID.randomUUID()
        org.junit.Assert.assertFalse(phoneHistoryWasNotFullyApplied(setOf(watchOnly), emptySet(), emptySet()))
        org.junit.Assert.assertTrue(phoneHistoryWasNotFullyApplied(setOf(divergent), emptySet(), setOf(divergent)))
        org.junit.Assert.assertTrue(phoneHistoryWasNotFullyApplied(setOf(divergent), setOf(divergent), null))
    }
    private val a = UUID.randomUUID()
    private val b = UUID.randomUUID()
    private val ambiguous = UUID.randomUUID()
    private val absent = UUID.randomUUID()

    @Test fun resolvesEachProfileWithoutDroppingUnknownOrAmbiguousIds() {
        val result = resolvePendingHistoryOwners(
            setOf(a, b, ambiguous, absent),
            mapOf("profile-a" to setOf(a, ambiguous), "profile-b" to setOf(b, ambiguous)),
        )
        assertEquals(mapOf(a to "profile-a", b to "profile-b"), result.owners)
        assertEquals(setOf(ambiguous, absent), result.unresolved)
    }

    @Test fun onlyAttemptedAndAcknowledgedClaimedHistoriesCanBeDequeued() {
        val results = listOf(
            WearCompletedHistorySyncResult(attemptedHistoryIds = setOf(a, b), failedHistoryIds = setOf(b)),
        )
        assertEquals(setOf(a), confirmedCompletedHistoryIds(setOf(a, b, absent), results))
    }
}
