package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Focused regressions for the Wear completion-dismissal wait.
 *
 * A debug gated run intentionally holds a pre-completion phase while a genuine COMPLETED
 * publication is pending. The wait must bridge that hold without dismissing the overlay, while
 * ungated runs and real publication failures must still time out within a bounded window.
 */
@OptIn(ExperimentalCoroutinesApi::class)
class WearSyncCompletionDisplayWaitTest {
    @Test
    fun ungatedRunKeepsTheNormalCompletionTimeout() = runTest {
        val phases = MutableStateFlow(SyncPhase.PROCESSING)
        var timeoutCount = 0
        var gateChecks = 0

        awaitSyncCompletionPhasePublished(
            currentPhase = { phases.value },
            phaseUpdates = phases,
            normalTimeoutMillis = 5_000L,
            gateDeferralTimeoutMillis = 120_000L,
            isHeldByGate = { gateChecks++; false },
            awaitGateRelease = { error("Ungated run must not wait for a gate release") },
            onGateDeferred = { error("Ungated run must not defer for a gate") },
            onTimeout = { timeoutCount++ },
        )

        assertEquals(1, timeoutCount)
        assertEquals(1, gateChecks)
        assertEquals(5_000L, testScheduler.currentTime)
    }

    @Test
    fun gatedPendingPublicationDefersDismissalUntilCompleted() = runTest {
        val phases = MutableStateFlow(SyncPhase.TRANSFERRING)
        val releasedPhases = mutableListOf<SyncPhase>()
        var timeoutCount = 0

        val wait = async {
            awaitSyncCompletionPhasePublished(
                currentPhase = { phases.value },
                phaseUpdates = phases,
                normalTimeoutMillis = 5_000L,
                gateDeferralTimeoutMillis = 120_000L,
                isHeldByGate = { it != SyncPhase.COMPLETED },
                awaitGateRelease = { heldPhase ->
                    releasedPhases += heldPhase
                    delay(40_000L)
                    phases.value = when (heldPhase) {
                        SyncPhase.TRANSFERRING -> SyncPhase.PROCESSING
                        else -> SyncPhase.COMPLETED
                    }
                },
                onGateDeferred = { },
                onTimeout = { timeoutCount++ },
            )
        }
        advanceUntilIdle()
        wait.await()

        assertEquals(listOf(SyncPhase.TRANSFERRING, SyncPhase.PROCESSING), releasedPhases)
        assertEquals(0, timeoutCount)
        assertEquals(SyncPhase.COMPLETED, phases.value)
    }

    @Test
    fun gatedButUnpublishedCompletionStillTimesOutWithinTheBound() = runTest {
        val phases = MutableStateFlow(SyncPhase.PROCESSING)
        var timeoutCount = 0

        awaitSyncCompletionPhasePublished(
            currentPhase = { phases.value },
            phaseUpdates = phases,
            normalTimeoutMillis = 5_000L,
            gateDeferralTimeoutMillis = 120_000L,
            isHeldByGate = { true },
            awaitGateRelease = { /* released, but no new phase is ever published */ },
            onGateDeferred = { },
            onTimeout = { timeoutCount++ },
        )

        assertEquals(1, timeoutCount)
        // Normal window plus one change window: a real failure is not deferred indefinitely.
        assertEquals(10_000L, testScheduler.currentTime)
    }
}


