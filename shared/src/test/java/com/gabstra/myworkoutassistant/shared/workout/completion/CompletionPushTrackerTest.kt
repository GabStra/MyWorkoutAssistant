package com.gabstra.myworkoutassistant.shared.workout.completion

import java.time.LocalDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CompletionPushTrackerTest {

    private val sessionStart = LocalDateTime.of(2026, 11, 26, 18, 30, 0)
    private val nextSessionStart = LocalDateTime.of(2026, 11, 27, 7, 0, 0)

    @Test
    fun duplicateRequestWhileRunningWithUnknownSessionIsStillDropped() {
        val tracker = CompletionPushTracker()
        assertNotNull(tracker.register(null))

        assertNull(tracker.register(null))
        assertTrue(tracker.state.value is CompletionPushState.Running)
    }

    @Test
    fun duplicateRequestWhileRunningIsDropped() {
        val tracker = CompletionPushTracker()
        val first = tracker.register(sessionStart)
        assertNotNull(first)

        // The completion screen (or a defensive caller) asks again while the final-set push
        // is still running: it must attach, not enqueue a second write.
        val duplicate = tracker.register(sessionStart)

        assertNull("A second attempt must not be queued while one is running", duplicate)
        assertTrue(tracker.state.value is CompletionPushState.Running)
    }

    @Test
    fun staleAttemptCannotPublishSuccessOverNewerAttempt() {
        val tracker = CompletionPushTracker()
        val stale = tracker.register(sessionStart)!!
        assertNotNull(tracker.fail(stale))

        // Retry after a conclusive failure starts a newer attempt for the same session.
        val newer = tracker.register(sessionStart)!!
        assertNotNull(newer)

        // The old attempt finishes late. It must not report success or clear the newer one.
        assertNull(tracker.succeed(stale, stale.historyId))
        assertTrue(tracker.state.value is CompletionPushState.Running)
        assertEquals(newer.attemptId, (tracker.state.value as CompletionPushState.Running).attemptId)
        assertTrue(tracker.isCurrent(newer))
        assertFalse(tracker.isCurrent(stale))
    }

    @Test
    fun retryAfterFailureReusesSessionHistoryId() {
        val tracker = CompletionPushTracker()
        val first = tracker.register(sessionStart)!!
        tracker.fail(first)

        val retry = tracker.register(sessionStart)!!

        assertEquals(
            "A retry must upsert the same completed session row, never mint a second id",
            first.historyId,
            retry.historyId
        )
        assertTrue(retry.attemptId > first.attemptId)
    }

    @Test
    fun successBlocksFurtherRequestsUntilSessionResets() {
        val tracker = CompletionPushTracker()
        val attempt = tracker.register(sessionStart)!!
        tracker.succeed(attempt, attempt.historyId)

        assertNull(
            "A session that already succeeded must not start another completion push",
            tracker.register(sessionStart)
        )
    }

    @Test
    fun resetDropsTheOldAttemptSoANewSessionCannotBeCaptured() {
        val tracker = CompletionPushTracker()
        val old = tracker.register(sessionStart)!!

        tracker.reset()
        assertFalse(tracker.isCurrent(old))

        // The late old attempt cannot write its state over the new session.
        assertNull(tracker.succeed(old, old.historyId))
        assertEquals(CompletionPushState.Idle, tracker.state.value)

        val fresh = tracker.register(nextSessionStart)
        assertNotNull(fresh)
        assertTrue((tracker.state.value as CompletionPushState.Running).sessionStart == nextSessionStart)
    }

    @Test
    fun newSessionAfterSuccessDoesNotReuseTheCompletedHistoryId() {
        val tracker = CompletionPushTracker()
        val first = tracker.register(sessionStart)!!
        tracker.succeed(first, first.historyId)

        val next = tracker.register(nextSessionStart)

        assertNotNull("A different session must be allowed to complete", next)
        assertNotEquals(
            "A different session must never write into the previous session's history row",
            first.historyId,
            next!!.historyId
        )
    }

    @Test
    fun newSessionAfterFailureDoesNotReuseTheFailedHistoryId() {
        val tracker = CompletionPushTracker()
        val first = tracker.register(sessionStart)!!
        tracker.fail(first)

        val next = tracker.register(nextSessionStart)

        assertNotNull(next)
        assertNotEquals(first.historyId, next!!.historyId)
    }

    @Test
    fun sameEpochSecondWithDifferentPrecisionIsADifferentSession() {
        val tracker = CompletionPushTracker()
        val preciseStart = sessionStart.withNano(123_000_000)
        val sameSecondOtherSession = sessionStart.withNano(456_000_000)

        val first = tracker.register(preciseStart)!!
        tracker.succeed(first, first.historyId)

        val next = tracker.register(sameSecondOtherSession)

        assertNotNull("Full session-start precision must distinguish sessions", next)
        assertNotEquals(first.historyId, next!!.historyId)
    }

    @Test
    fun unknownSessionDoesNotMatchAnotherUnknownSession() {
        val tracker = CompletionPushTracker()
        val first = tracker.register(null)!!
        tracker.succeed(first, first.historyId)

        assertFalse(CompletionPushState.Succeeded(null, first.historyId, first.attemptId).matchesSession(null))
        assertNotNull("A later unknown session must not be blocked by an earlier one", tracker.register(null))
    }

    @Test
    fun failedStateOnlyMatchesItsOwnSession() {
        val tracker = CompletionPushTracker()
        val attempt = tracker.register(sessionStart)!!
        tracker.fail(attempt)

        assertTrue(tracker.state.value.matchesSession(sessionStart))
        assertFalse(tracker.state.value.matchesSession(nextSessionStart))
        assertFalse(CompletionPushState.Idle.matchesSession(sessionStart))
    }
}
