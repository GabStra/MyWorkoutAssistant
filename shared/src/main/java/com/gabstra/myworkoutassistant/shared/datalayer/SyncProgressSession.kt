package com.gabstra.myworkoutassistant.shared.datalayer

/**
 * Outcome of trying to start/restart the segment for a phone backup transaction.
 */
enum class ProfileStartResult {
    /** The event started a new profile segment. */
    STARTED,

    /** The event belongs to the profile that is already being displayed. */
    DUPLICATE_ACTIVE,

    /** The event belongs to a completed, superseded or unexpected transaction. */
    REJECTED,
}

/**
 * Maps per-profile backup progress onto one continuous progress value for the whole phone sync.
 *
 * Each phone profile is sent as its own transaction. Showing each transaction's 0..1 progress
 * directly makes the Wear loader restart from zero at every profile boundary. Instead, a profile
 * with a known follow-up owns the first half of the remaining range; the next profile continues
 * from that point. The UI therefore only ever moves forward through one sync session.
 *
 * Transaction identity is part of the session state: progress and end events are only accepted
 * for the transaction that currently owns the segment. Events replayed for an earlier profile
 * (which can arrive after the next profile has started) can therefore never move the current
 * profile's progress or close its overlay.
 */
class SyncProgressSession(
    private val followUpShare: Float = 0.5f,
    private val retainedTransactionIds: Int = 64,
) {
    private var activeTransactionId: String? = null
    private var profileStart = 0f
    private var profileEnd = 1f
    private var awaitingNextProfile = false
    private var finished = true
    private var activeProfileId: String? = null

    /** Transactions that already owned a segment in this session. */
    private val startedTransactionIds = LinkedHashSet<String>()

    /**
     * Transactions whose sync segment completed or was explicitly abandoned. Retained across
     * [reset] so a persisted/replayed old request cannot reopen the overlay for a stale sync.
     */
    private val completedTransactionIds = LinkedHashSet<String>()

    var progress: Float = 0f
        private set

    val isActive: Boolean
        get() = !finished

    val isAwaitingNextProfile: Boolean
        get() = awaitingNextProfile

    fun isCompletedTransaction(transactionId: String?): Boolean =
        transactionId != null && transactionId in completedTransactionIds

    fun isActiveTransaction(transactionId: String?): Boolean =
        !finished && transactionId == activeTransactionId

    fun activeProfileIdentity(): String? = activeProfileId

    /**
     * Starts the segment for [transactionId].
     *
     * A transaction that is already active is reported as [ProfileStartResult.DUPLICATE_ACTIVE]
     * and must not reset the displayed progress. A completed or previously used transaction is
     * rejected, as is a different transaction while the current profile has not announced a
     * follow-up. Only the genuine next profile is allowed to take ownership while awaiting one.
     *
     * A genuine new sync always starts at zero, even if the previous session stopped at 100%
     * and its completion screen has not been dismissed yet.
     */
    fun beginProfile(
        transactionId: String?,
        hasFollowUp: Boolean,
        profileIdentity: String? = null,
    ): ProfileStartResult {
        if (isCompletedTransaction(transactionId)) {
            return ProfileStartResult.REJECTED
        }
        if (!finished) {
            if (transactionId == activeTransactionId) {
                return ProfileStartResult.DUPLICATE_ACTIVE
            }
            if (!awaitingNextProfile) {
                return ProfileStartResult.REJECTED
            }
            if (transactionId == null || transactionId in startedTransactionIds) {
                return ProfileStartResult.REJECTED
            }
            profileStart = progress
        } else {
            activeTransactionId = transactionId
            startedTransactionIds.clear()
            profileStart = 0f
            progress = 0f
        }

        if (profileStart >= 1f) {
            // A follow-up arrived after the previous profile already displayed 100%. Keep a
            // visible remainder for it rather than freezing at 100%; this only applies to
            // malformed/legacy events.
            profileStart = MaxContinuationProgress
            progress = minOf(progress, profileStart)
        }
        profileEnd = if (hasFollowUp) {
            profileStart + (1f - profileStart) * followUpShare.coerceIn(0f, 1f)
        } else {
            1f
        }
        awaitingNextProfile = false
        finished = false
        activeTransactionId = transactionId
        activeProfileId = profileIdentity?.takeIf(String::isNotBlank)
        transactionId?.let { startedTransactionIds.addBounded(it, retainedTransactionIds) }
        return ProfileStartResult.STARTED
    }

    /** Maps this profile's local 0..1 transfer progress into the session's continuous range. */
    fun updateProfileProgress(transactionId: String?, localProgress: Float): Float {
        if (!isActiveTransaction(transactionId)) {
            return progress
        }
        val local = localProgress.coerceIn(0f, 1f)
        val mapped = profileStart + (profileEnd - profileStart) * local
        progress = maxOf(progress, mapped.coerceIn(0f, 1f))
        return progress
    }

    /**
     * Accepts a progress value that is already expressed in this session's continuous
     * whole-sync range (for example the acknowledged progress a peer echoed back).
     *
     * Such a value must not be mapped through the per-profile segment again: doing so squares
     * each profile's share and makes the two devices display different fractions of the same
     * transfer. Only values for the active transaction are accepted, and progress stays
     * monotonic.
     */
    fun acceptAggregateProgress(transactionId: String?, aggregateProgress: Float): Float {
        if (!isActiveTransaction(transactionId) || !aggregateProgress.isFinite()) {
            return progress
        }
        progress = maxOf(progress, aggregateProgress.coerceIn(0f, 1f))
        return progress
    }

    /**
     * Marks the current profile's transfer/processing as done. With [moreComing] the session
     * stays open for the next transaction; otherwise it reaches 100% and becomes inactive.
     * Events for any transaction other than the active one are ignored.
     */
    fun finishProfile(transactionId: String?, moreComing: Boolean): Float {
        if (finished || !isActiveTransaction(transactionId)) {
            return progress
        }
        if (!moreComing) {
            progress = 1f
            finished = true
            awaitingNextProfile = false
            activeTransactionId?.let {
                completedTransactionIds.addBounded(it, retainedTransactionIds)
            }
        } else {
            awaitingNextProfile = true
        }
        return progress
    }

    /**
     * Clears the current session. Completed transactions stay rejected so persisted events from
     * the finished sync cannot reopen the loader. When the session is abandoned because a
     * follow-up never arrived, [ignoreActiveTransaction] also rejects the transaction that was
     * waiting for that follow-up.
     */
    fun reset(ignoreActiveTransaction: Boolean = false) {
        if (ignoreActiveTransaction) {
            activeTransactionId?.let {
                completedTransactionIds.addBounded(it, retainedTransactionIds)
            }
        }
        activeTransactionId = null
        activeProfileId = null
        profileStart = 0f
        profileEnd = 1f
        awaitingNextProfile = false
        finished = true
        startedTransactionIds.clear()
        progress = 0f
    }

    private fun LinkedHashSet<String>.addBounded(value: String, maxEntries: Int) {
        add(value)
        while (size > maxEntries) {
            remove(first())
        }
    }

    private companion object {
        const val MaxContinuationProgress = 0.9f
    }
}

/**
 * Per-transaction negotiation and monotonic acknowledgement state for Wear's chunk progress.
 * A phone must explicitly opt in on the backup start item; absent that marker, Wear keeps its
 * historical local-receipt display and never waits for an acknowledgement.
 */
class AcknowledgedProgressSession {
    private var activeTransactionId: String? = null
    private var negotiated = false
    private var lastAcknowledgedProgress = 0f

    @Synchronized
    fun begin(transactionId: String?, supported: Boolean) {
        activeTransactionId = transactionId
        negotiated = supported && transactionId != null
        lastAcknowledgedProgress = 0f
    }

    @Synchronized
    fun accept(transactionId: String?, progress: Float): Float? {
        if (!negotiated || transactionId == null || transactionId != activeTransactionId) return null
        if (!progress.isFinite()) return null
        val next = progress.coerceIn(0f, 1f)
        if (next <= lastAcknowledgedProgress) return null
        lastAcknowledgedProgress = next
        return next
    }

    @Synchronized
    fun isNegotiated(transactionId: String?): Boolean =
        negotiated && transactionId != null && transactionId == activeTransactionId

    @Synchronized
    fun clear(transactionId: String? = null) {
        if (transactionId != null && transactionId != activeTransactionId) return
        activeTransactionId = null
        negotiated = false
        lastAcknowledgedProgress = 0f
    }
}

/** Phone-side monotonic gate for receipt events before they are mapped to aggregate progress. */
class WearProgressAcceptanceSession(
    private val maxTransactions: Int = 64,
) {
    private var activeTransactionId: String? = null
    private var lastProgressByTransaction = LinkedHashMap<String, Float>()

    @Synchronized
    fun begin(transactionId: String?) {
        activeTransactionId = transactionId
        if (transactionId != null) {
            lastProgressByTransaction.remove(transactionId)
            lastProgressByTransaction[transactionId] = 0f
            while (lastProgressByTransaction.size > maxTransactions) {
                lastProgressByTransaction.remove(lastProgressByTransaction.keys.first())
            }
        }
    }

    @Synchronized
    fun accept(transactionId: String?, progress: Float): Float? {
        if (transactionId == null || transactionId != activeTransactionId || !progress.isFinite()) return null
        val normalized = progress.coerceIn(0f, 1f)
        val previous = lastProgressByTransaction[transactionId] ?: 0f
        if (normalized <= previous) return null
        lastProgressByTransaction[transactionId] = normalized
        return normalized
    }
}

