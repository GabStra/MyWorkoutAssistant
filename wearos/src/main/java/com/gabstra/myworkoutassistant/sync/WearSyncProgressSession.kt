package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.ProfileStartResult
import com.gabstra.myworkoutassistant.shared.datalayer.SyncProgressSession

/**
 * Per-transaction display identity for the Wear sync loader.
 *
 * A profile name belongs to the transaction that carried it, not to the loader as a whole:
 * phases of one profile can still be on screen while the next profile is already being
 * announced, and a legacy sender may omit the name entirely. Keying the name by transaction
 * prevents a later event from relabelling an earlier phase (or the completion screen), and lets
 * a name-less legacy transaction render without inheriting the previous profile's label.
 */
internal class SyncProfileIdentitySession(
    private val maxEntries: Int = 64,
) {
    private val nameByTransaction = LinkedHashMap<String, String?>()
    private var activeTransactionId: String? = null

    /** Name of the transaction currently owning the loader, or null when it has none. */
    val profileName: String?
        get() = nameFor(activeTransactionId)

    fun accept(transactionId: String?, profileName: String?, result: ProfileStartResult) {
        if (result != ProfileStartResult.STARTED) return
        if (transactionId == null) return
        activeTransactionId = transactionId
        record(transactionId, profileName)
    }

    /**
     * Records the name carried by a phase event. An already established non-blank identity for
     * the same transaction is never replaced by a later event.
     */
    fun observe(transactionId: String?, profileName: String?) {
        if (transactionId == null) return
        record(transactionId, profileName)
    }

    fun nameFor(transactionId: String?): String? {
        if (transactionId == null) return null
        return nameByTransaction[transactionId]
    }

    /** True when no backup transaction identity is retained or in flight. */
    val isEmpty: Boolean
        get() = nameByTransaction.isEmpty()

    fun forget(transactionId: String?) {
        if (transactionId == null) return
        nameByTransaction.remove(transactionId)
        if (activeTransactionId == transactionId) {
            activeTransactionId = nameByTransaction.keys.lastOrNull()
        }
    }

    fun clear() {
        nameByTransaction.clear()
        activeTransactionId = null
    }

    private fun record(transactionId: String, profileName: String?) {
        // An absent or still-empty entry is filled from any later event of the same transaction.
        // A name already established for this transaction is authoritative and is not replaced.
        if (nameByTransaction[transactionId].isNullOrBlank()) {
            nameByTransaction[transactionId] = profileName?.takeIf(String::isNotBlank)
        }
        while (nameByTransaction.size > maxEntries) {
            val oldest = nameByTransaction.keys.first()
            nameByTransaction.remove(oldest)
            if (activeTransactionId == oldest) activeTransactionId = null
        }
    }
}

/**
 * Remembers which backup transaction IDs announced that another profile follows them.
 *
 * The phone sends the next profile request as soon as it receives the previous profile's
 * completion acknowledgment, so a single shared "current follow-up" field can be overwritten
 * before the previous profile computes its end broadcast. Keying the flag by transaction keeps
 * the decision local to the transaction it belongs to.
 */
internal class BackupFollowUpTransactionRegistry(
    private val maxEntries: Int = 64,
) {
    private val lock = Any()
    private val transactionIds = LinkedHashSet<String>()

    fun remember(transactionId: String?, hasFollowUp: Boolean) {
        if (transactionId == null) return
        synchronized(lock) {
            if (hasFollowUp) {
                transactionIds.add(transactionId)
                while (transactionIds.size > maxEntries) {
                    transactionIds.remove(transactionIds.first())
                }
            } else {
                transactionIds.remove(transactionId)
            }
        }
    }

    fun hasFollowUp(transactionId: String?): Boolean {
        if (transactionId == null) return false
        return synchronized(lock) { transactionId in transactionIds }
    }

    fun consume(transactionId: String?): Boolean {
        if (transactionId == null) return false
        return synchronized(lock) { transactionIds.remove(transactionId) }
    }

    fun forget(transactionId: String?) {
        if (transactionId == null) return
        synchronized(lock) { transactionIds.remove(transactionId) }
    }
}

/**
 * Resolves the whole-sync progress the Wear loader should display for one progress event.
 *
 * A local chunk receipt is a display source only for peers that did not negotiate acknowledged
 * progress. Under the acknowledged protocol the phone echoes back the value it actually
 * displayed, already expressed in the continuous whole-sync range, so it must be accepted as-is
 * instead of being mapped through the per-profile segment a second time.
 *
 * Returns null when the event must not move the loader.
 */
internal fun wearDisplayProgress(
    session: SyncProgressSession,
    transactionId: String?,
    progress: Float,
    acknowledgedProtocol: Boolean,
    isLocalReceipt: Boolean,
): Float? = when {
    acknowledgedProtocol && isLocalReceipt -> null
    acknowledgedProtocol -> session.acceptAggregateProgress(transactionId, progress)
    else -> session.updateProfileProgress(transactionId, progress)
}
