package com.gabstra.myworkoutassistant.e2e

import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.work.WorkInfo
import androidx.work.WorkManager
import com.gabstra.myworkoutassistant.shared.datalayer.SyncPhase
import com.gabstra.myworkoutassistant.sync.MobileSyncToWatchWorker
import com.gabstra.myworkoutassistant.sync.PhoneToWatchSyncCoordinator
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.DataMap
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.takeWhile
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Isolated paired-emulator regression for the real phone -> Wear endpoint probe.
 *
 * Unlike [WearSyncEndpointProbeRegressionE2ETest] (pure simulated ack) these tests send the
 * production SYNC_REQUEST through the real Data Layer and let the *real Wear receiver* withhold
 * its production SYNC_ACK using the bounded test-only `SyncAckHoldGate` in the `.syncsafe`
 * package. The phone observes the receiver's "held" marker, cancels while the ACK is genuinely
 * held, and then proves no manual-sync work starts after the ACK is released.
 *
 * Run only through `scripts/run_cross_device_sync_e2e.ps1 -EndpointAckIsolatedMode ...` so the
 * isolated APKs are installed on paired emulators first.
 */
@RunWith(AndroidJUnit4::class)
class PhoneToWearEndpointAckE2ETest {

    @Test
    fun cancelDuringHeldEndpointAck() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == SYNC_SAFE_PACKAGE)
        cancelExistingManualWork(context)
        val nonce = UUID.randomUUID().toString()
        val heldForMs = 8_000L
        try {
            armHold(context, nonce, heldForMs)
            awaitMarker(context, armedPath(nonce), ARM_TIMEOUT_MS) { it.getString("nonce") == nonce }

            val baseline = uniqueWorkIds(context)
            val requestStartedAt = System.currentTimeMillis()
            val request = async(Dispatchers.IO) {
                PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context)
            }

            val held = awaitMarker(context, heldPath(nonce), ARM_TIMEOUT_MS) {
                it.getString("nonce") == nonce && it.getBoolean("isEndpointProbe", false)
            }
            val heldAt = System.currentTimeMillis()
            assertTrue(
                "Receiver must publish its held marker while the probe coroutine is still blocked",
                request.isActive,
            )
            assertTrue("The endpoint probe must actually be the held request", held.getString("transactionId")!!.isNotBlank())
            assertTrue(
                "The ACK must still be held when the user cancels",
                readMarker(context, sentPath(nonce)) == null,
            )
            assertNoFreshWork(context, baseline, "before the held probe is released")

            PhoneToWatchSyncCoordinator.cancelManualSyncToWatch(context)

            val sent = awaitMarker(context, sentPath(nonce), SENT_TIMEOUT_MS) { it.getString("nonce") == nonce }
            assertTrue("The real Wear ACK send must eventually succeed after release", sent.getBoolean("sent", false))

            val requestResult = request.await()
            val releasedAt = System.currentTimeMillis()
            assertFalse("A request cancelled during the endpoint probe must not report success", requestResult)
            assertTrue(
                "The probe must have stayed blocked after the receiver reported it held the ACK " +
                    "(${releasedAt - heldAt}ms vs ${heldForMs}ms, started at $requestStartedAt)",
                releasedAt - heldAt >= heldForMs - TIMING_SLACK_MS,
            )

            // The ACK was released after cancellation. Give the released probe time to try to
            // enqueue before asserting that it did not.
            delay(POST_RELEASE_GRACE_MS)
            assertNoFreshWork(context, baseline, "after the held ACK was released")
        } finally {
            cleanupMarkers(context, nonce)
        }
    }

    @Test
    fun competingRequestAndCancelDuringHeldEndpointAck() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == SYNC_SAFE_PACKAGE)
        cancelExistingManualWork(context)
        val firstNonce = UUID.randomUUID().toString()
        val secondNonce = UUID.randomUUID().toString()
        val firstHoldMs = 9_000L
        val secondHoldMs = 4_000L
        try {
            armHold(context, firstNonce, firstHoldMs)
            awaitMarker(context, armedPath(firstNonce), ARM_TIMEOUT_MS) {
                it.getString("nonce") == firstNonce
            }
            val baseline = uniqueWorkIds(context)

            val firstRequest = async(Dispatchers.IO) {
                PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context)
            }
            awaitMarker(context, heldPath(firstNonce), ARM_TIMEOUT_MS) {
                it.getString("nonce") == firstNonce
            }

            // A second request races the first one while both real ACKs are held by the watch.
            armHold(context, secondNonce, secondHoldMs)
            awaitMarker(context, armedPath(secondNonce), ARM_TIMEOUT_MS) {
                it.getString("nonce") == secondNonce
            }
            val secondRequest = async(Dispatchers.IO) {
                PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context)
            }
            awaitMarker(context, heldPath(secondNonce), ARM_TIMEOUT_MS) {
                it.getString("nonce") == secondNonce
            }
            assertTrue("Both competing probes must be in flight", firstRequest.isActive && secondRequest.isActive)

            // One cancellation must invalidate both in-flight requests.
            PhoneToWatchSyncCoordinator.cancelManualSyncToWatch(context)

            val firstResult = firstRequest.await()
            val secondResult = secondRequest.await()
            assertFalse("The first request must not start work after cancellation", firstResult)
            assertFalse("A request racing the cancel must not start work either", secondResult)

            awaitMarker(context, sentPath(firstNonce), SENT_TIMEOUT_MS) {
                it.getString("nonce") == firstNonce && it.getBoolean("sent", false)
            }
            awaitMarker(context, sentPath(secondNonce), SENT_TIMEOUT_MS) {
                it.getString("nonce") == secondNonce && it.getBoolean("sent", false)
            }
            delay(POST_RELEASE_GRACE_MS)
            assertNoFreshWork(context, baseline, "after both competing probes were released")
        } finally {
            cleanupMarkers(context, firstNonce)
            cleanupMarkers(context, secondNonce)
        }
    }

    @Test
    fun delayedProbeAckCompletesRealSync() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == SYNC_SAFE_PACKAGE)
        cancelExistingManualWork(context)
        PhoneToWatchSyncCoordinator.onWorkerSyncStopped()
        val nonce = UUID.randomUUID().toString()
        // Reproduce the physical watch acknowledgement observed after the former 15s timeout.
        val delayedAckMs = 24_000L
        // Observe exactly what the phone UI published while the real transfer runs. With the
        // acknowledged-progress channel wired, the phone must show the watch's receipt progress
        // instead of staying at the 0% start tick until PROCESSING.
        val progressObservations = java.util.Collections.synchronizedList(
            mutableListOf<Pair<SyncPhase, Float>>()
        )
        val visibilityObservations = java.util.Collections.synchronizedList(mutableListOf<SyncPhase?>())
        val visibilityCollector = launch(Dispatchers.Default) {
            PhoneToWatchSyncCoordinator.manualSyncUiState.collect { state ->
                visibilityObservations.add(state?.phase)
            }
        }
        val progressCollector = launch(Dispatchers.Default) {
            PhoneToWatchSyncCoordinator.manualSyncUiState
                .filterNotNull()
                .takeWhile { it.phase != SyncPhase.COMPLETED }
                .collect { state -> progressObservations.add(state.phase to state.progress) }
        }
        try {
            armHold(context, nonce, delayedAckMs)
            awaitMarker(context, armedPath(nonce), ARM_TIMEOUT_MS) { it.getString("nonce") == nonce }
            val baseline = uniqueWorkIds(context)

            val startedAt = System.currentTimeMillis()
            val requestResult = PhoneToWatchSyncCoordinator.requestManualSyncToWatch(context)
            val probedForMs = System.currentTimeMillis() - startedAt
            assertTrue("A receiver ACK delayed past the legacy 5s budget must be accepted", requestResult)
            assertTrue(
                "The probe must have waited past the legacy 5s budget (${probedForMs}ms)",
                probedForMs >= LEGACY_PROBE_BUDGET_MS + 500L,
            )
            assertTrue(
                "The probe must really have waited for the delayed ACK (${probedForMs}ms)",
                probedForMs >= delayedAckMs - TIMING_SLACK_MS,
            )
            val sent = awaitMarker(context, sentPath(nonce), SENT_TIMEOUT_MS) { it.getString("nonce") == nonce }
            assertTrue("The delayed ACK must have been sent by the real receiver", sent.getBoolean("sent", false))

            val terminalWork = withTimeout(COMPLETION_TIMEOUT_MS) {
                val flow = WorkManager.getInstance(context)
                    .getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                flow.first { infos ->
                    val fresh = infos.filter { it.id.toString() !in baseline }
                    fresh.isNotEmpty() && fresh.all { it.state.isTerminalOutcome }
                }.filter { it.id.toString() !in baseline }
            }
            assertTrue("Delayed probe ACK produced no manual-sync work", terminalWork.isNotEmpty())
            assertTrue(
                "The phone never displayed watch-acknowledged TRANSFERRING progress; " +
                    "observations=$progressObservations",
                progressObservations.any { (phase, progress) ->
                    phase == SyncPhase.TRANSFERRING && progress > 0f
                },
            )
            assertEquals(
                "Manual sync must complete after the delayed endpoint ACK: $terminalWork",
                emptyList<WorkInfo>(),
                terminalWork.filter { it.state != WorkInfo.State.SUCCEEDED },
            )
            val observed = synchronized(visibilityObservations) { visibilityObservations.toList() }
            val firstVisible = observed.indexOfFirst { it != null }
            val completion = observed.indexOfFirst { it == SyncPhase.COMPLETED }
            val end = if (completion >= 0) completion else observed.indexOfLast { it != null }
            assertTrue("The sync overlay was never visible: $observed", firstVisible >= 0 && end >= firstVisible)
            assertTrue(
                "The sync overlay disappeared before the transfer finished: $observed",
                observed.subList(firstVisible, end + 1).none { it == null },
            )
            println(
                "ENDPOINT_ACK_DELAYED_COMPLETION nonce=$nonce probe_ms=$probedForMs " +
                    "work_ids=${terminalWork.joinToString(",") { it.id.toString() }}",
            )
        } finally {
            progressCollector.cancel()
            visibilityCollector.cancel()
            cleanupMarkers(context, nonce)
        }
    }

    private suspend fun uniqueWorkIds(context: android.content.Context): Set<String> =
        withTimeout(WORK_TIMEOUT_MS) {
            WorkManager.getInstance(context)
                .getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                .first()
        }.map { it.id.toString() }.toSet()

    private suspend fun assertNoFreshWork(
        context: android.content.Context,
        baseline: Set<String>,
        phase: String,
    ) {
        val fresh = withTimeout(WORK_TIMEOUT_MS) {
            WorkManager.getInstance(context)
                .getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                .first()
        }.filter { it.id.toString() !in baseline }
        assertTrue("Manual-sync work appeared $phase: $fresh", fresh.isEmpty())
    }

    private fun cancelExistingManualWork(context: android.content.Context) = runBlocking {
        val manager = WorkManager.getInstance(context)
        manager.cancelUniqueWork(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
        withTimeout(WORK_TIMEOUT_MS) {
            manager.getWorkInfosForUniqueWorkFlow(MobileSyncToWatchWorker.UNIQUE_WORK_NAME)
                .first { entries -> entries.all { it.state.isFinished } }
        }
        Unit
    }

    private fun armHold(context: android.content.Context, nonce: String, delayMs: Long) {
        val request = PutDataMapRequest.create(ARM_PATH).apply {
            dataMap.putString("nonce", nonce)
            dataMap.putLong("delayMs", delayMs)
        }.asPutDataRequest().setUrgent()
        Tasks.await(dataClient(context).putDataItem(request), ARM_TIMEOUT_MS, TimeUnit.MILLISECONDS)
    }

    private suspend fun awaitMarker(
        context: android.content.Context,
        path: String,
        timeoutMs: Long,
        predicate: (DataMap) -> Boolean = { true },
    ): DataMap {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            readMarker(context, path)?.takeIf(predicate)?.let { return it }
            delay(MARKER_POLL_MS)
        }
        error("Timed out after ${timeoutMs}ms waiting for Data Layer marker $path")
    }

    private fun readMarker(context: android.content.Context, path: String): DataMap? {
        val buffer = Tasks.await(
            dataClient(context).getDataItems(markerUri(path)),
            ARM_TIMEOUT_MS,
            TimeUnit.MILLISECONDS,
        )
        return try {
            val item = buffer.firstOrNull() ?: return null
            DataMapItem.fromDataItem(item).dataMap
        } finally {
            buffer.release()
        }
    }

    private fun cleanupMarkers(context: android.content.Context, nonce: String) {
        listOf(armedPath(nonce), heldPath(nonce), sentPath(nonce)).forEach { path ->
            runCatching {
                Tasks.await(
                    dataClient(context).deleteDataItems(markerUri(path), DataClient.FILTER_PREFIX),
                    ARM_TIMEOUT_MS,
                    TimeUnit.MILLISECONDS,
                )
            }
        }
    }

    private fun markerUri(path: String) = Uri.Builder().scheme("wear").path(path).build()

    private fun dataClient(context: android.content.Context) = Wearable.getDataClient(context.applicationContext)

    private val WorkInfo.State.isTerminalOutcome: Boolean
        get() = this == WorkInfo.State.SUCCEEDED ||
            this == WorkInfo.State.FAILED ||
            this == WorkInfo.State.CANCELLED

    private fun armedPath(nonce: String) = "$MARKER_ROOT/armed/$nonce"

    private fun heldPath(nonce: String) = "$MARKER_ROOT/held/$nonce"

    private fun sentPath(nonce: String) = "$MARKER_ROOT/sent/$nonce"

    private companion object {
        const val SYNC_SAFE_PACKAGE = "com.gabstra.myworkoutassistant.syncsafe"
        const val ARM_PATH = "/sync/test/ack-hold/arm"
        const val MARKER_ROOT = "/sync/test/ack-hold"
        const val ARM_TIMEOUT_MS = 30_000L
        const val SENT_TIMEOUT_MS = 30_000L
        const val WORK_TIMEOUT_MS = 30_000L
        const val COMPLETION_TIMEOUT_MS = 300_000L
        const val LEGACY_PROBE_BUDGET_MS = 5_000L
        const val TIMING_SLACK_MS = 2_000L
        const val POST_RELEASE_GRACE_MS = 2_000L
        const val MARKER_POLL_MS = 100L
    }
}
