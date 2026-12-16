package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.datalayer.DataLayerPaths
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class WearEndpointProbeCleanupTest {
    @Test
    fun recoveryProbeCannotConfirmOrReplaceTheOriginalTransaction() = runBlocking {
        val commit = CompletableDeferred<Unit>()
        val failure = CompletableDeferred<String>()
        val probed = CompletableDeferred<Unit>()
        var attempts = 0
        val result = async {
            awaitBackupOutcome(commit, failure, timeoutMs = 2_000, probeAfterMs = 5) {
                attempts++
                probed.complete(Unit)
            }
        }
        kotlinx.coroutines.withTimeout(1_000) { probed.await() }
        assertFalse(result.isCompleted)
        failure.complete("SYNC_INCOMPLETE")
        assertEquals(false to "SYNC_INCOMPLETE", result.await())
        commit.complete(Unit)
        val success = awaitBackupOutcome(commit, CompletableDeferred(), 1_000, 5) { attempts++ }
        assertEquals(true to null, success)
        assertEquals(1, attempts)
    }

    @Test
    fun removesOnlyItsRequestAfterAcknowledgementTimeoutAndCancellation() {
        for (outcome in listOf("ack", "timeout", "cancel")) {
            val id = "probe-$outcome"
            val removed = mutableListOf<String>()
            val call: suspend () -> Boolean = {
                probeWearSyncEndpoint(
                    sendRequest = {
                        when (outcome) {
                            "ack" -> SyncHandshakeManager.completeAck(id)
                            "cancel" -> throw CancellationException("cancelled")
                        }
                    },
                    connectionCheck = { true },
                    cleanupRequest = { removed.add(it) },
                    transactionId = id,
                    ackTimeoutMs = 10,
                )
            }
            if (outcome == "cancel") {
                assertThrows(CancellationException::class.java) { runBlocking { call() } }
            } else {
                val result = runBlocking { call() }
                if (outcome == "ack") assertTrue(result) else assertFalse(result)
            }
            assertEquals(listOf(DataLayerPaths.buildPath(DataLayerPaths.SYNC_REQUEST_PREFIX, id)), removed)
        }
    }

    @Test
    fun disconnectedProbeDoesNotSendOrDelete() = runBlocking {
        var operations = 0
        val result = probeWearSyncEndpoint(
            sendRequest = { operations++ },
            connectionCheck = { false },
            cleanupRequest = { operations++ },
            transactionId = "no-node",
        )
        assertFalse(result)
        assertEquals(0, operations)
    }
}
