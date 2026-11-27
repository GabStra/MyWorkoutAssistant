package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.DataLayerSyncSession
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Regression for a live Wear sync being cancelled when the Android Service instance is
 * destroyed and re-bound (e.g. WorkManager's RescheduleReceiver on PACKAGE_CHANGED).
 *
 * The phase-acknowledgement waiter must be owned by the process-scoped
 * [DataLayerSyncSession], not by a single service instance, so a re-bind neither cancels
 * the wait nor strands the acknowledgement from the replacement instance.
 */
@RunWith(RobolectricTestRunner::class)
@Config(manifest = Config.NONE, sdk = [35], application = android.app.Application::class)
class DataLayerSyncSessionTest {

    @Test
    fun acknowledgementFromReboundInstanceCompletesPendingWait() = runBlocking {
        val published = CompletableDeferred<Unit>()
        val wait = async {
            DataLayerSyncSession.publishAndAwaitAck(
                transactionId = "tx-rebind",
                phase = SyncPhase.PROCESSING,
                timeoutMillis = 1_000L,
            ) {
                published.complete(Unit)
            }
        }

        published.await()
        // The ack is delivered to whichever instance is bound now (the replacement),
        // so it must still reach the waiter started by the previous instance.
        DataLayerSyncSession.acknowledge("tx-rebind", SyncPhase.PROCESSING)

        assertTrue(withTimeout(1_000L) { wait.await() })
    }

    @Test
    fun missingAcknowledgementTimesOutInsteadOfHanging() = runBlocking {
        val acknowledged = DataLayerSyncSession.publishAndAwaitAck(
            transactionId = "tx-timeout",
            phase = SyncPhase.CONNECTING,
            timeoutMillis = 50L,
        ) {}

        assertFalse(acknowledged)
    }
}
