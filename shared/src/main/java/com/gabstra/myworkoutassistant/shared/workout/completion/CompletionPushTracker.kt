package com.gabstra.myworkoutassistant.shared.workout.completion

import java.time.LocalDateTime
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Observable state of the single completion persistence attempt that owns the current
 * workout session.
 *
 * Every state carries the session start and attempt id it belongs to, so consumers can
 * distinguish "my session's save finished" from a stale callback or a row that was
 * produced by another attempt. [Idle] carries no identity and therefore never matches a
 * session.
 */
sealed interface CompletionPushState {
    data object Idle : CompletionPushState

    data class Running(
        val sessionStart: LocalDateTime?,
        val historyId: UUID,
        val attemptId: Long,
    ) : CompletionPushState

    data class Succeeded(
        val sessionStart: LocalDateTime?,
        val historyId: UUID,
        val attemptId: Long,
    ) : CompletionPushState

    data class Failed(
        val sessionStart: LocalDateTime?,
        val historyId: UUID?,
        val attemptId: Long,
    ) : CompletionPushState
}

/** True when this state describes an attempt for [sessionStart] (not [CompletionPushState.Idle]). */
fun CompletionPushState.matchesSession(sessionStart: LocalDateTime?): Boolean = when (this) {
    CompletionPushState.Idle -> false
    is CompletionPushState.Running -> sameSession(this.sessionStart, sessionStart)
    is CompletionPushState.Succeeded -> sameSession(this.sessionStart, sessionStart)
    is CompletionPushState.Failed -> sameSession(this.sessionStart, sessionStart)
}

/**
 * True only when both sides carry the same, fully known session start.
 *
 * Two unknown starts are not the same session: treating `null == null` as a match let a
 * completed attempt for an unidentified session block (or be reused by) every later
 * unidentified session. A truncated/epoch-second comparison was also unsafe because two
 * genuinely different sessions can start within the same second; [LocalDateTime] equality
 * keeps the full precision that the in-memory session identity carries.
 */
private fun sameSession(first: LocalDateTime?, second: LocalDateTime?): Boolean =
    first != null && second != null && first == second

/** Immutable identity of one completion persistence attempt. */
data class CompletionAttempt(
    val attemptId: Long,
    val sessionStart: LocalDateTime?,
    val historyId: UUID,
)

/**
 * Session-keyed single-flight gate for the completion persistence push.
 *
 * Guarantees:
 * - At most one attempt is active for the current session; a duplicate request while an
 *   attempt is [CompletionPushState.Running] (or already [CompletionPushState.Succeeded])
 *   returns no attempt instead of queueing a second write.
 * - A retry is only accepted after the latest attempt for the session has conclusively
 *   [CompletionPushState.Failed].
 * - The history id is allocated once per session and reused by every retry of that exact
 *   session, so a second attempt upserts the same row instead of creating a duplicate
 *   completed session. A different session never inherits another session's id.
 * - A stale attempt can never publish [CompletionPushState.Succeeded]/[CompletionPushState.Failed]
 *   over a newer attempt: writes are gated by the active attempt id, and [reset] (used when
 *   a new session starts) clears the active attempt so an outliving job cannot touch the
 *   new session's state.
 */
class CompletionPushTracker {
    private val lock = Any()
    private var nextAttemptId = 0L
    private var pendingHistoryId: UUID? = null
    private var pendingHistorySessionStart: LocalDateTime? = null
    private var activeAttempt: CompletionAttempt? = null
    private val _state = MutableStateFlow<CompletionPushState>(CompletionPushState.Idle)
    val state: StateFlow<CompletionPushState> = _state.asStateFlow()

    /**
     * Registers a new attempt, or returns null when this session already has a running or
     * succeeded completion. A failed attempt may be retried.
     */
    fun register(
        sessionStart: LocalDateTime?,
        preferredHistoryId: UUID? = null,
    ): CompletionAttempt? = synchronized(lock) {
        // Strict single-flight: never overlap attempts, even if a caller supplies a
        // different session identity. A new session must reset() first.
        if (activeAttempt != null) return null
        val current = _state.value
        if (current.matchesSession(sessionStart) &&
            (current is CompletionPushState.Running || current is CompletionPushState.Succeeded)
        ) {
            return null
        }
        // A pending id belongs to the session that produced it. It may only be reused by a
        // retry of that exact session; a different session (even one that starts in the same
        // epoch second) must never inherit another session's completed history row.
        val reusePendingHistoryId = pendingHistoryId != null &&
            sameSession(pendingHistorySessionStart, sessionStart)
        val historyId = (if (reusePendingHistoryId) pendingHistoryId else null)
            ?: preferredHistoryId
            ?: UUID.randomUUID()
        pendingHistoryId = historyId
        pendingHistorySessionStart = sessionStart
        nextAttemptId += 1
        val attempt = CompletionAttempt(nextAttemptId, sessionStart, historyId)
        activeAttempt = attempt
        _state.value = CompletionPushState.Running(sessionStart, historyId, attempt.attemptId)
        attempt
    }

    /** True only while [attempt] is still the active attempt for the current session. */
    fun isCurrent(attempt: CompletionAttempt): Boolean = synchronized(lock) {
        activeAttempt?.attemptId == attempt.attemptId
    }

    /** Publishes success for [attempt] with the exact persisted [historyId], or returns null if stale. */
    fun succeed(attempt: CompletionAttempt, historyId: UUID): CompletionPushState.Succeeded? = synchronized(lock) {
        if (activeAttempt?.attemptId != attempt.attemptId) return null
        activeAttempt = null
        // Persistence may have resolved a different id than the attempt proposed (for
        // example when a stale preferred id belonged to another session). Retries of this
        // session must target the row that was actually written.
        pendingHistoryId = historyId
        pendingHistorySessionStart = attempt.sessionStart
        CompletionPushState.Succeeded(attempt.sessionStart, historyId, attempt.attemptId).also {
            _state.value = it
        }
    }

    /** Publishes a conclusive failure for [attempt], or returns null if the attempt is stale. */
    fun fail(attempt: CompletionAttempt): CompletionPushState.Failed? = synchronized(lock) {
        if (activeAttempt?.attemptId != attempt.attemptId) return null
        activeAttempt = null
        CompletionPushState.Failed(attempt.sessionStart, attempt.historyId, attempt.attemptId).also {
            _state.value = it
        }
    }

    /** Clears the session: a new session always gets a fresh attempt sequence and history id. */
    fun reset() = synchronized(lock) {
        activeAttempt = null
        pendingHistoryId = null
        pendingHistorySessionStart = null
        _state.value = CompletionPushState.Idle
    }
}