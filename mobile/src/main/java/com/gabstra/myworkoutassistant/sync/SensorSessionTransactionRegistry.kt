package com.gabstra.myworkoutassistant.sync

/**
 * Immutable per-transaction transfer state.
 *
 * The profile and expected chunk count are captured when the start item arrives and are never
 * re-read from a process-wide slot. That keeps a slower transaction from being filed under a
 * newer transaction's profile, and lets several transfers coexist without one resetting another.
 */
internal data class SensorSessionTransactionState(
    val transactionId: String = "",
    val expectedChunks: Int = 0,
    val payloadProfileId: String? = null,
    val targetProfileId: String? = null,
    val profileResolved: Boolean = false,
    val retryGeneration: Int = 0,
    val updatedAtEpochMs: Long = 0L,
)

/**
 * Owns the transaction table. Every mutation is serialized on one lock so a start item and a
 * chunk item cannot interleave into a partially updated transaction, and callers can only observe
 * immutable snapshots.
 */
internal class SensorSessionTransactionRegistry(
    initialStates: Collection<SensorSessionTransactionState> = emptyList(),
) {
    private val lock = Any()
    private val states = LinkedHashMap<String, SensorSessionTransactionState>()
    private val processingTransactionIds = LinkedHashSet<String>()

    init {
        initialStates
            .filter { it.transactionId.isNotBlank() }
            .forEach { states[it.transactionId] = it }
    }

    fun snapshot(): Map<String, SensorSessionTransactionState> = synchronized(lock) {
        states.toMap()
    }

    fun get(transactionId: String): SensorSessionTransactionState? = synchronized(lock) {
        states[transactionId]
    }

    /**
     * Records a start item for [transactionId] without changing any other transaction.
     *
     * A late start may follow chunks that were already staged under the same transaction, so a
     * missing/zero expected count or profile keeps the previously adopted value instead of
     * discarding it.
     */
    fun recordStart(
        transactionId: String,
        expectedChunks: Int,
        payloadProfileId: String?,
        targetProfileId: String?,
        now: Long,
    ): SensorSessionTransactionState = synchronized(lock) {
        val existing = states[transactionId]
        val alreadyResolved = existing?.profileResolved == true
        val updated = SensorSessionTransactionState(
            transactionId = transactionId,
            expectedChunks = expectedChunks.takeIf { it > 0 }
                ?: existing?.expectedChunks
                ?: 0,
            payloadProfileId = if (alreadyResolved) {
                existing?.payloadProfileId
            } else {
                payloadProfileId ?: existing?.payloadProfileId
            },
            targetProfileId = if (alreadyResolved) {
                existing?.targetProfileId
            } else {
                targetProfileId ?: existing?.targetProfileId
            },
            profileResolved = true,
            retryGeneration = existing?.retryGeneration ?: 0,
            updatedAtEpochMs = now,
        )
        states[transactionId] = updated
        updated
    }

    /** Adopts a transaction whose start item has not arrived yet, preserving its chunks. */
    fun adoptChunk(transactionId: String, now: Long): SensorSessionTransactionState =
        synchronized(lock) {
            val existing = states[transactionId]
            val updated = existing?.copy(updatedAtEpochMs = now)
                ?: SensorSessionTransactionState(
                    transactionId = transactionId,
                    updatedAtEpochMs = now,
                )
            states[transactionId] = updated
            updated
        }

    fun updateRetryGeneration(
        transactionId: String,
        retryGeneration: Int,
        now: Long,
    ): SensorSessionTransactionState? = synchronized(lock) {
        val existing = states[transactionId] ?: return@synchronized null
        existing.copy(
            retryGeneration = retryGeneration,
            updatedAtEpochMs = now,
        ).also { states[transactionId] = it }
    }

    /**
     * Atomically marks [transactionId] as processing. Returns the state captured while claiming,
     * or `null` when the transaction was already claimed or has been removed/pruned. A caller
     * that receives `null` must not process the transaction.
     */
    fun tryBeginProcessing(transactionId: String): SensorSessionTransactionState? =
        synchronized(lock) {
            val state = states[transactionId] ?: return@synchronized null
            if (!processingTransactionIds.add(transactionId)) return@synchronized null
            state
        }

    fun endProcessing(transactionId: String) {
        synchronized(lock) {
            processingTransactionIds.remove(transactionId)
        }
    }

    fun isProcessing(transactionId: String): Boolean = synchronized(lock) {
        processingTransactionIds.contains(transactionId)
    }

    /**
     * Removes every transaction that has not made progress since [staleAfterMs] and is not being
     * processed. The staleness check and removal happen under the same lock as
     * [tryBeginProcessing], so a transaction can never be both pruned and claimed for processing.
     * Callers own deleting the matching staging directories after this returns.
     */
    fun pruneStale(
        now: Long,
        keepTransactionId: String?,
        staleAfterMs: Long,
    ): List<SensorSessionTransactionState> = synchronized(lock) {
        val stale = states.values.filter { state ->
            state.transactionId != keepTransactionId &&
                now - state.updatedAtEpochMs > staleAfterMs &&
                !processingTransactionIds.contains(state.transactionId)
        }
        stale.forEach { state ->
            states.remove(state.transactionId)
            processingTransactionIds.remove(state.transactionId)
        }
        stale
    }

    fun remove(transactionId: String): SensorSessionTransactionState? = synchronized(lock) {
        states.remove(transactionId).also {
            processingTransactionIds.remove(transactionId)
        }
    }
}

/**
 * Result of reading the persisted transfer table. The active table replaces the legacy
 * single-transaction keys once it exists, so legacy keys are only consumed during migration and
 * are never allowed to resurrect a transfer after the active table has been observed.
 */
internal data class PersistedSensorSessionTransactions(
    val transactions: List<SensorSessionTransactionState>,
    val clearLegacyKeys: Boolean,
    val clearActiveTable: Boolean = false,
)

internal object SensorSessionTransactionPersistence {
    /**
     * @param parseActive returns `null` when [activeTransactionsJson] cannot be parsed. A present
     *   but unreadable active table is authoritative: it is discarded instead of falling back to
     *   the legacy keys, which would recreate a completed transfer.
     */
    fun resolve(
        activeTransactionsJson: String?,
        parseActive: (String) -> Map<String, SensorSessionTransactionState>?,
        legacyTransaction: SensorSessionTransactionState?,
    ): PersistedSensorSessionTransactions {
        if (!activeTransactionsJson.isNullOrBlank()) {
            val parsed = parseActive(activeTransactionsJson)
                ?: return PersistedSensorSessionTransactions(
                    transactions = emptyList(),
                    clearLegacyKeys = true,
                    clearActiveTable = true,
                )
            return PersistedSensorSessionTransactions(
                transactions = parsed.values.filter { it.transactionId.isNotBlank() },
                clearLegacyKeys = true,
            )
        }
        return PersistedSensorSessionTransactions(
            transactions = listOfNotNull(
                legacyTransaction?.takeIf { it.transactionId.isNotBlank() }
            ),
            clearLegacyKeys = false,
        )
    }
}

internal enum class SensorSessionValidation {
    READY,
    MISSING_START,
    MISSING_CHUNKS,
}

/** Pure validation decisions for a transfer, kept separate so the retention rules are testable. */
internal object SensorSessionTransferPolicy {
    fun missingIndices(
        state: SensorSessionTransactionState,
        receivedIndices: Set<Int>,
    ): List<Int> = (0 until state.expectedChunks).filterNot { it in receivedIndices }

    fun classify(
        state: SensorSessionTransactionState,
        receivedIndices: Set<Int>,
    ): SensorSessionValidation {
        if (!state.profileResolved || state.expectedChunks <= 0) {
            return SensorSessionValidation.MISSING_START
        }
        return if (missingIndices(state, receivedIndices).isEmpty()) {
            SensorSessionValidation.READY
        } else {
            SensorSessionValidation.MISSING_CHUNKS
        }
    }
}
