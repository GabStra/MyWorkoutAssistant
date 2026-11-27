package com.gabstra.myworkoutassistant.shared.datalayer

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Guards the contract the phone completion dismissal depends on: [StagedPhaseDisplay.show]
 * must expose the job that owns the requested publication so callers can wait for the screen
 * (including a debug gate hold) instead of dismissing it early.
 */
class StagedPhaseDisplayPublicationJobTest {

    @Test
    fun `show returns a job that publishes the requested phase once joined`() = runTest {
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)

        val publication = display.show(SyncPhase.COMPLETED, null) { published += it }

        assertNotNull(publication)
        assertFalse(publication!!.isCompleted)
        assertEquals(emptyList<SyncPhase>(), published)
        publication.join()
        assertEquals(listOf(SyncPhase.COMPLETED), published)
    }

    @Test
    fun `a phase queued behind another waits for the earlier publication job`() = runTest {
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)

        val completed = display.show(SyncPhase.COMPLETED, SyncPhase.PROCESSING) { published += it }
        val next = display.show(SyncPhase.CONNECTING, SyncPhase.COMPLETED) { published += it }

        assertNotNull(completed)
        assertNotNull(next)
        assertEquals(emptyList<SyncPhase>(), published)
        next!!.join()
        assertEquals(listOf(SyncPhase.COMPLETED, SyncPhase.CONNECTING), published)
    }

    @Test
    fun `repeated requests for a queued phase return the same owning job`() = runTest {
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)

        var publishes = 0
        val first = display.show(SyncPhase.PROCESSING, SyncPhase.CONNECTING) { publishes++ }
        val duplicate = display.show(SyncPhase.PROCESSING, SyncPhase.CONNECTING) { publishes++ }

        assertSame(first, duplicate)
        first!!.join()
        assertEquals(1, publishes)
    }

    @Test
    fun `a full staged sequence publishes every phase in display order`() = runTest {
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)
        val phases = SyncPhase.STAGED_UI_PHASES.sortedBy { it.ordinal }

        val publications = phases.mapIndexed { index, phase ->
            display.show(phase, phases.getOrNull(index - 1)) { published += it }
        }
        publications.forEach { it?.join() }

        assertEquals(phases, published)
    }

    @Test
    fun `cancel stops an active gate hold even when a newer phase is queued behind it`() = runTest {
        val gate = SuspendingGate(armedPhase = SyncPhase.CONNECTING)
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(
            scope = this,
            minimumHoldMillis = 0L,
            gateDevice = SyncUiGateDevice.PHONE,
        )
        display.gate = gate

        // Same phase already on screen: publishes once and suspends at the debug gate.
        val hold = display.show(SyncPhase.CONNECTING, SyncPhase.CONNECTING) { published += it }
        // This transition queues behind the gate hold instead of replacing it.
        val queued = display.show(SyncPhase.TRANSFERRING, SyncPhase.CONNECTING) { published += it }
        advanceUntilIdle()

        assertTrue("gate hold should have been reached", gate.holdStarted.isCompleted)
        assertFalse(hold!!.isCancelled)
        assertFalse(queued!!.isCancelled)

        display.cancel()
        advanceUntilIdle()

        assertTrue("active gate hold must not outlive cancel()", hold.isCancelled)
        assertTrue("queued publication must not resume after cancel()", queued.isCancelled)
        assertEquals(listOf(SyncPhase.CONNECTING), published)
    }

    @Test
    fun `retry after cancel publishes the phase again and owns a fresh gate hold`() = runTest {
        val firstGate = SuspendingGate(armedPhase = SyncPhase.CONNECTING)
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(
            scope = this,
            minimumHoldMillis = 0L,
            gateDevice = SyncUiGateDevice.PHONE,
        )
        display.gate = firstGate

        display.show(SyncPhase.CONNECTING, SyncPhase.CONNECTING) { published += it }
        advanceUntilIdle()
        assertTrue(firstGate.holdStarted.isCompleted)

        // The worker retry clears the screen and cancels the in-flight hold.
        display.cancel()
        advanceUntilIdle()

        val retryGate = SuspendingGate(armedPhase = SyncPhase.CONNECTING)
        display.gate = retryGate
        val retryHold = display.show(SyncPhase.CONNECTING, SyncPhase.CONNECTING) { published += it }
        advanceUntilIdle()

        assertEquals(listOf(SyncPhase.CONNECTING, SyncPhase.CONNECTING), published)
        assertTrue(retryGate.holdStarted.isCompleted)
        assertFalse(retryHold!!.isCancelled)

        display.cancel()
        advanceUntilIdle()
        assertTrue(retryHold.isCancelled)
    }

    @Test
    fun `cancel stops queued publications without publishing when no gate is armed`() = runTest {
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)

        val first = display.show(SyncPhase.PROCESSING, SyncPhase.CONNECTING) { published += it }
        val second = display.show(SyncPhase.COMPLETED, SyncPhase.PROCESSING) { published += it }
        display.cancel()
        advanceUntilIdle()

        assertEquals(emptyList<SyncPhase>(), published)
        assertTrue(first!!.isCancelled)
        assertTrue(second!!.isCancelled)
    }

    @Test
    fun `same-phase completion waits for the newer queued phase instead of the older gate hold`() =
        runTest {
            val gate = ControllableGate(SyncPhase.COMPLETED, SyncPhase.PROCESSING)
            val published = mutableListOf<SyncPhase>()
            val display = StagedPhaseDisplay(
                scope = this,
                minimumHoldMillis = 0L,
                gateDevice = SyncUiGateDevice.PHONE,
            )
            display.gate = gate

            // Profile 1 COMPLETED is displayed and paused at gate #3.
            val firstCompleted =
                display.show(SyncPhase.COMPLETED, SyncPhase.TRANSFERRING) { published += it }
            advanceUntilIdle()
            assertEquals(listOf(SyncPhase.COMPLETED), published)

            // Profile 2 PROCESSING queues behind the held COMPLETED.
            val processing =
                display.show(SyncPhase.PROCESSING, SyncPhase.COMPLETED) { published += it }
            advanceUntilIdle()

            // Profile 2 COMPLETED arrives while the UI still shows COMPLETED: it belongs after
            // PROCESSING, so it must queue behind it rather than collapse into a same-phase
            // no-op that would swallow the newer stage.
            val secondCompleted =
                display.show(SyncPhase.COMPLETED, SyncPhase.COMPLETED) { published += it }

            assertNotNull(secondCompleted)
            assertNotSame(
                "dismissal must not bind to the older held COMPLETED job",
                firstCompleted,
                secondCompleted,
            )
            assertNotSame(processing, secondCompleted)
            assertFalse(secondCompleted!!.isCompleted)
            // A repeated completion request returns the same owning job instead of queueing another.
            assertSame(
                secondCompleted,
                display.show(SyncPhase.COMPLETED, SyncPhase.COMPLETED) { published += it },
            )

            // Releasing gate #3 publishes the queued PROCESSING, which then pauses at gate #4.
            gate.release(SyncPhase.COMPLETED)
            advanceUntilIdle()
            assertEquals(listOf(SyncPhase.COMPLETED, SyncPhase.PROCESSING), published)
            assertFalse("newer PROCESSING stage must not be canceled", processing!!.isCancelled)
            assertFalse(
                "completion dismissal must still await the newer stage",
                secondCompleted.isCompleted,
            )

            // The completion dismissal only finishes once the newer PROCESSING stage releases
            // and its own COMPLETED screen publishes and releases.
            gate.release(SyncPhase.PROCESSING)
            advanceUntilIdle()
            assertEquals(
                listOf(SyncPhase.COMPLETED, SyncPhase.PROCESSING, SyncPhase.COMPLETED),
                published,
            )
            assertFalse(secondCompleted.isCompleted)
            gate.release(SyncPhase.COMPLETED, index = 1)
            advanceUntilIdle()
            assertTrue(secondCompleted.isCompleted)
        }

    @Test
    fun `a queued completion does not erase a newer queued phase`() = runTest {
        val gate = ControllableGate(SyncPhase.TRANSFERRING, SyncPhase.COMPLETED, SyncPhase.PROCESSING)
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(
            scope = this,
            minimumHoldMillis = 0L,
            gateDevice = SyncUiGateDevice.PHONE,
        )
        display.gate = gate

        // Profile 1 is transferring and paused at the gate.
        display.show(SyncPhase.TRANSFERRING, SyncPhase.CONNECTING) { published += it }
        advanceUntilIdle()
        assertEquals(listOf(SyncPhase.TRANSFERRING), published)

        // Profile 1's COMPLETED queues behind the held TRANSFERRING, and a later profile's
        // PROCESSING queues behind that COMPLETED while TRANSFERRING is still held. This matches
        // the real three-profile run where the intermediate COMPLETED is collapsed.
        val firstCompleted =
            display.show(SyncPhase.COMPLETED, SyncPhase.TRANSFERRING) { published += it }
        val processing =
            display.show(SyncPhase.PROCESSING, SyncPhase.TRANSFERRING) { published += it }
        advanceUntilIdle()
        assertEquals(listOf(SyncPhase.TRANSFERRING), published)

        // Releasing TRANSFERRING publishes the first COMPLETED, which holds at its own gate.
        gate.release(SyncPhase.TRANSFERRING)
        advanceUntilIdle()
        assertEquals(listOf(SyncPhase.TRANSFERRING, SyncPhase.COMPLETED), published)

        // The final profile's COMPLETED arrives while the first COMPLETED is visible. It must own
        // a distinct publication after the queued PROCESSING, not collapse into the held job.
        val finalCompleted =
            display.show(SyncPhase.COMPLETED, SyncPhase.COMPLETED) { published += it }
        assertNotNull(finalCompleted)
        assertNotSame(firstCompleted, finalCompleted)
        assertNotSame(processing, finalCompleted)
        assertFalse(finalCompleted!!.isCompleted)

        gate.release(SyncPhase.COMPLETED)
        advanceUntilIdle()
        assertEquals(
            listOf(SyncPhase.TRANSFERRING, SyncPhase.COMPLETED, SyncPhase.PROCESSING),
            published,
        )
        assertFalse("final COMPLETED must wait for the queued PROCESSING", finalCompleted.isCompleted)

        gate.release(SyncPhase.PROCESSING)
        advanceUntilIdle()
        assertEquals(
            listOf(
                SyncPhase.TRANSFERRING,
                SyncPhase.COMPLETED,
                SyncPhase.PROCESSING,
                SyncPhase.COMPLETED,
            ),
            published,
        )
        assertFalse("final COMPLETED must hold at its own gate", finalCompleted.isCompleted)

        gate.release(SyncPhase.COMPLETED, index = 1)
        advanceUntilIdle()
        assertTrue(finalCompleted.isCompleted)
    }

    @Test
    fun `a dismissal token flags a newer outstanding publication so it is not cleared`() = runTest {
        val published = mutableListOf<SyncPhase>()
        val display = StagedPhaseDisplay(scope = this, minimumHoldMillis = 0L)

        val completion = display.show(SyncPhase.COMPLETED, SyncPhase.TRANSFERRING) { published += it }
        completion!!.join()
        val token = display.latestPublicationToken()
        assertFalse(display.hasOutstandingPublicationNewerThan(token))

        val newer = display.show(SyncPhase.PROCESSING, SyncPhase.COMPLETED) { published += it }
        assertTrue(
            "a newer publication must defer a stale dismissal",
            display.hasOutstandingPublicationNewerThan(token),
        )
        newer!!.join()
        assertFalse(display.hasOutstandingPublicationNewerThan(token))
    }

    @Test
    fun `a gate hold reports the identity captured with the publication request`() = runTest {
        val gate = RecordingGate(SyncPhase.PROCESSING)
        val display = StagedPhaseDisplay(
            scope = this,
            minimumHoldMillis = 0L,
            gateDevice = SyncUiGateDevice.PHONE,
        )
        display.gate = gate
        val metadata = SyncUiGateMetadata("tx-request", "Profile 1")

        display.show(SyncPhase.PROCESSING, SyncPhase.CONNECTING, metadata) { }
        advanceUntilIdle()

        assertEquals(metadata, gate.received)
        display.cancel()
        advanceUntilIdle()
    }

    private class SuspendingGate(
        private val armedPhase: SyncPhase,
    ) : StagedPhaseGate {
        val holdStarted = CompletableDeferred<SyncPhase>()

        override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean =
            phase == armedPhase

        override suspend fun holdAfterPublish(
            device: SyncUiGateDevice,
            phase: SyncPhase,
            metadata: SyncUiGateMetadata,
        ): Boolean {
            holdStarted.complete(phase)
            awaitCancellation()
        }
    }
    /**
     * Gate whose holds can be released step by step. Each armed phase records every hold so a
     * phase published twice can be released independently.
     */
    private class ControllableGate(vararg armedPhases: SyncPhase) : StagedPhaseGate {
        private val armed = armedPhases.toSet()
        private val releases = mutableMapOf<SyncPhase, MutableList<CompletableDeferred<Unit>>>()

        override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean =
            phase in armed

        override suspend fun holdAfterPublish(
            device: SyncUiGateDevice,
            phase: SyncPhase,
            metadata: SyncUiGateMetadata,
        ): Boolean {
            val releaseHold = synchronized(this) {
                CompletableDeferred<Unit>().also { releases.getOrPut(phase) { mutableListOf() }.add(it) }
            }
            releaseHold.await()
            return true
        }

        fun release(phase: SyncPhase, index: Int = 0) {
            synchronized(this) { releases[phase]?.getOrNull(index) }?.complete(Unit)
        }
    }

    /** Records the metadata a hold was requested with, then suspends until canceled. */
    private class RecordingGate(private val armedPhase: SyncPhase) : StagedPhaseGate {
        @Volatile
        var received: SyncUiGateMetadata? = null
            private set

        override fun isArmedFor(device: SyncUiGateDevice, phase: SyncPhase): Boolean =
            phase == armedPhase

        override suspend fun holdAfterPublish(
            device: SyncUiGateDevice,
            phase: SyncPhase,
            metadata: SyncUiGateMetadata,
        ): Boolean {
            received = metadata
            awaitCancellation()
        }
    }

}
