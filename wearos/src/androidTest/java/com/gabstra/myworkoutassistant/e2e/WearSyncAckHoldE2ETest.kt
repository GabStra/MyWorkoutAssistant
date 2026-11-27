package com.gabstra.myworkoutassistant.e2e

import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.gabstra.myworkoutassistant.data.SyncAckHoldGate
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.Wearable
import java.io.File
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Wear-side half of the isolated endpoint-ACK regression.
 *
 * [SyncAckHoldGate] is the only test-only hook in the production receiver: it delays the real
 * SYNC_ACK send and records the held/sent timing. These tests verify that timing and confirm the
 * delayed probe's follow-up manual sync really applied a backup on this watch.
 */
@RunWith(AndroidJUnit4::class)
class WearSyncAckHoldE2ETest {

    @Test
    fun clearAckHoldState() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == SYNC_SAFE_PACKAGE)
        SyncAckHoldGate.clear(context)
        runCatching {
            val uri = Uri.Builder().scheme("wear").path(MARKER_ROOT).build()
            Tasks.await(
                Wearable.getDataClient(context).deleteDataItems(uri, DataClient.FILTER_PREFIX),
                30,
                TimeUnit.SECONDS,
            )
        }
    }

    @Test
    fun verifyDelayedProbeAckAndRealSyncCompletion() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        check(context.packageName == SYNC_SAFE_PACKAGE)

        val events = readEvents(context)
        val delayedSends = events.filter {
            it.optString("event") == "SENT" && it.optLong("delayMs") >= LEGACY_PROBE_BUDGET_MS
        }
        assertTrue(
            "No receiver ACK was sent after a delay beyond the legacy 5s probe budget; events=$events",
            delayedSends.isNotEmpty(),
        )
        delayedSends.forEach { sent ->
            val nonce = sent.getString("nonce")
            val held = events.firstOrNull { it.optString("event") == "HELD" && it.optString("nonce") == nonce }
            assertNotNull("Delayed ACK $nonce has no matching held marker", held)
            val observedHoldMs = sent.getLong("timestamp") - held!!.getLong("timestamp")
            assertTrue(
                "Receiver ACK $nonce was released too early: observed ${observedHoldMs}ms " +
                    "for planned ${sent.getLong("delayMs")}ms",
                observedHoldMs >= sent.getLong("delayMs") - TIMING_SLACK_MS,
            )
        }

        // The delayed probe's accepted ACK must be followed by the real manual-sync
        // transaction the probe released: a real receiver ACK, then a real applied-backup
        // SYNC_COMPLETE. Both are written by the production Data Layer paths.
        val latestDelayedSend = delayedSends.maxByOrNull { it.getLong("timestamp") }!!
        val realAck = events
            .filter {
                it.optString("event") == "REAL_ACK_SENT" &&
                    it.getLong("timestamp") >= latestDelayedSend.getLong("timestamp")
            }
            .minByOrNull { it.getLong("timestamp") }
            ?: error("No real receiver ACK followed the delayed endpoint probe; events=$events")
        assertTrue(
            "The completed sync must be a new transaction, not the held probe itself",
            realAck.optString("transactionId") != latestDelayedSend.optString("transactionId"),
        )
        val completion = events
            .filter {
                it.optString("event") == "COMPLETE" &&
                    it.getLong("timestamp") >= realAck.getLong("timestamp")
            }
            .minByOrNull { it.getLong("timestamp") }
            ?: error("No applied-backup SYNC_COMPLETE followed the real ACK; events=$events")
        println(
            "ENDPOINT_ACK_RECEIVER_VERIFIED delayed_probes=${delayedSends.size} " +
                "real_ack_tx=${realAck.optString("transactionId")} " +
                "complete_tx=${completion.optString("transactionId")}",
        )
    }

    private fun readEvents(context: android.content.Context): List<JSONObject> {
        val file = File(context.filesDir, EVENTS_FILE)
        if (!file.isFile) return emptyList()
        return file.readLines()
            .filter { it.isNotBlank() }
            .mapNotNull { line -> runCatching { JSONObject(line) }.getOrNull() }
    }

    private companion object {
        const val SYNC_SAFE_PACKAGE = "com.gabstra.myworkoutassistant.syncsafe"
        const val MARKER_ROOT = "/sync/test/ack-hold"
        const val EVENTS_FILE = "sync_ack_hold_events.jsonl"
        const val LEGACY_PROBE_BUDGET_MS = 5_000L
        const val TIMING_SLACK_MS = 1_000L
    }
}
