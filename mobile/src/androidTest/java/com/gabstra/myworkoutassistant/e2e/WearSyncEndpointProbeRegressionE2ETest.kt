package com.gabstra.myworkoutassistant.e2e

import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.SyncHandshakeManager
import com.gabstra.myworkoutassistant.probeWearSyncEndpoint
import com.google.android.gms.tasks.TaskCompletionSource
import com.google.android.gms.tasks.Tasks
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.atomic.AtomicInteger

/**
 * Regression coverage for the manual phone->Wear sync that never started when the watch
 * acknowledged after the probe's old hardcoded 5s wait but inside the real handshake budget
 * (`DataLayerListenerService.HANDSHAKE_TIMEOUT_MS` = 15s).
 *
 * The production [probeWearSyncEndpoint] policy is exercised without overriding its timeout.
 * The Data Layer send is a real `com.google.android.gms.tasks.Task` completed late, and the
 * acknowledgement is delayed past the legacy budget, so `Tasks.await` and the shared ack wait
 * follow the same calling convention as production.
 */
@RunWith(AndroidJUnit4::class)
class WearSyncEndpointProbeRegressionE2ETest {

    @Test
    fun probe_acceptsAckDelayedPastLegacyFiveSecondWait() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val transactionId = "probe-delayed-ack"
        val deliveryDelayMs = 500L
        val ackDelayAfterDeliveryMs = 6_000L
        try {
            val delivered = TaskCompletionSource<Unit>()
            val ackJob = scope.launch {
                delay(deliveryDelayMs + ackDelayAfterDeliveryMs)
                SyncHandshakeManager.completeAck(transactionId)
            }
            scope.launch {
                delay(deliveryDelayMs)
                delivered.setResult(Unit)
            }

            val acknowledged = probeWearSyncEndpoint(
                sendRequest = { Tasks.await(delivered.task) },
                connectionCheck = { true },
                transactionId = transactionId,
            )

            assertTrue(
                "An acknowledgement after 5s but within the real 15s handshake budget must not " +
                    "be reported as an unavailable Wear app",
                acknowledged,
            )
            ackJob.cancel()
        } finally {
            SyncHandshakeManager.cleanup(transactionId)
            scope.cancel()
        }
    }

    @Test
    fun legacyFiveSecondBudget_rejectsSixSecondAck_reproducingReportedFailure() = runBlocking {
        val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val transactionId = "probe-legacy-budget"
        try {
            val ackJob = scope.launch {
                delay(6_000L)
                SyncHandshakeManager.completeAck(transactionId)
            }

            val acknowledged = probeWearSyncEndpoint(
                sendRequest = { },
                connectionCheck = { true },
                transactionId = transactionId,
                ackTimeoutMs = 5_000L,
            )

            assertFalse(
                "The legacy 5s probe budget is exactly what rejected a working but slow watch",
                acknowledged,
            )
            ackJob.cancel()
        } finally {
            SyncHandshakeManager.cleanup(transactionId)
            scope.cancel()
        }
    }

    @Test
    fun probe_stillReportsUnavailableWhenWatchNeverAcknowledges() = runBlocking {
        val transactionId = "probe-never-acknowledges"
        try {
            val acknowledged = probeWearSyncEndpoint(
                sendRequest = { },
                connectionCheck = { true },
                transactionId = transactionId,
                ackTimeoutMs = 300L,
            )

            assertFalse(
                "A Wear app that never answers the handshake must still be reported unavailable",
                acknowledged,
            )
        } finally {
            SyncHandshakeManager.cleanup(transactionId)
        }
    }

    @Test
    fun probe_doesNotSendWhenNoWearNodeIsConnected() = runBlocking {
        val transactionId = "probe-no-node"
        val sentRequests = AtomicInteger(0)
        try {
            val acknowledged = probeWearSyncEndpoint(
                sendRequest = { sentRequests.incrementAndGet() },
                connectionCheck = { false },
                transactionId = transactionId,
            )

            assertFalse("No connected Wear node means unavailable", acknowledged)
            assertEquals("The probe must not send when no node is connected", 0, sentRequests.get())
        } finally {
            SyncHandshakeManager.cleanup(transactionId)
        }
    }
}
