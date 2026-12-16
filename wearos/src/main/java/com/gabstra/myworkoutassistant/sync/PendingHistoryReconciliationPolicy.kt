package com.gabstra.myworkoutassistant.sync

import java.util.UUID

internal data class PendingHistoryOwners(val owners: Map<UUID, String>, val unresolved: Set<UUID>)

/** An unknown or ambiguous owner must stay queued, never be routed to the active profile. */
internal fun resolvePendingHistoryOwners(
    pending: Set<UUID>,
    completedByProfile: Map<String, Set<UUID>>,
): PendingHistoryOwners {
    val owners = mutableMapOf<UUID, String>()
    val unresolved = mutableSetOf<UUID>()
    pending.forEach { id ->
        val matches = completedByProfile.filterValues { id in it }.keys
        if (matches.size == 1) owners[id] = matches.single() else unresolved += id
    }
    return PendingHistoryOwners(owners, unresolved)
}

/** Only a claimed record actually attempted and not failed is eligible for dequeue. */
internal fun confirmedCompletedHistoryIds(
    claimed: Set<UUID>,
    results: Collection<WearCompletedHistorySyncResult>,
): Set<UUID> {
    val attempted = results.flatMapTo(mutableSetOf()) { it.attemptedHistoryIds }
    val failed = results.flatMapTo(mutableSetOf()) { it.failedHistoryIds }
    return claimed.intersect(attempted) - failed
}

/**
 * A transaction's snapshot may itself be null (no correction existed when it was sent), so
 * null is compared exactly like any other snapshot: a later correction must survive its ack.
 */
internal fun shouldDequeueAcknowledgedHistory(
    sentCorrectionBaseDigests: List<String>?,
    currentCorrectionBaseDigests: List<String>?
): Boolean {
    return sentCorrectionBaseDigests == currentCorrectionBaseDigests
}
