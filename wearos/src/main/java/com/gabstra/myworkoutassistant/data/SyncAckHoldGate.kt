package com.gabstra.myworkoutassistant.data

import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataMap
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.io.File
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

/**
 * Test-only, bounded delay gate for the Wear -> phone handshake ACK.
 *
 * The isolated paired regression needs the *real* receiver to withhold its SYNC_ACK long
 * enough for the phone to cancel while the endpoint probe is genuinely blocked, and to delay
 * an ACK past the legacy 5s budget. Instrumentation and the listener service live in the same
 * isolated `.syncsafe` package, so the phone-driven arm command is delivered through the real
 * Data Layer and the gate only ever activates for that package.
 *
 * This gate deliberately does not exist for normal debug/release packages: [isEnabled] returns
 * false unless the application id ends in `.syncsafe`, and the delay is clamped to
 * [MAX_DELAY_MS]. When no gate is armed the ACK path is byte-for-byte the production path.
 */
object SyncAckHoldGate {
    val holdScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    /** Phone -> Wear: arm a one-shot hold for the next endpoint-probe SYNC_REQUEST. */
    const val ARM_PATH = "/sync/test/ack-hold/arm"

    private const val ARMED_PATH_PREFIX = "/sync/test/ack-hold/armed"
    private const val HELD_PATH_PREFIX = "/sync/test/ack-hold/held"
    private const val SENT_PATH_PREFIX = "/sync/test/ack-hold/sent"
    private const val EVENTS_FILE = "sync_ack_hold_events.jsonl"
    private const val ARM_NONCES_FILE = "sync_ack_hold_arm_nonces"
    private const val MAX_DELAY_MS = 30_000L
    private const val ARM_TTL_MS = 60_000L
    private const val TAG = "SyncAckHoldGate"

    /** A consumed arm command: the ACK for [nonce] must be held for [delayMs]. */
    data class Hold(val nonce: String, val delayMs: Long)

    private val lock = Any()
    private var armedNonce: String? = null
    private var armedDelayMs: Long = 0L
    private var armedAtMs: Long = 0L

    fun isEnabled(context: Context): Boolean =
        context.packageName.endsWith(".syncsafe")

    /**
     * Arms a one-shot hold. Returns false when the package is not the isolated test build or
     * the requested delay is outside the bounded range; callers can then fail fast instead of
     * silently running an undelayed probe.
     */
    fun arm(context: Context, nonce: String, delayMs: Long): Boolean {
        if (!isEnabled(context)) return false
        if (nonce.isBlank() || delayMs !in 1..MAX_DELAY_MS) {
            Log.w(TAG, "Rejected test ACK hold arm nonce='$nonce' delayMs=$delayMs")
            return false
        }
        // Data Layer may replay an existing arm item when the listener service is rebound.
        // A consumed nonce must never re-arm a later, unrelated probe.
        val armLog = File(context.filesDir, ARM_NONCES_FILE)
        val seenNonces = if (armLog.isFile) armLog.readLines().toSet() else emptySet()
        if (nonce in seenNonces) {
            Log.d(TAG, "Ignoring replayed test ACK hold arm nonce=$nonce")
            return false
        }
        runCatching { armLog.appendText(nonce + "\n") }
            .onFailure { Log.w(TAG, "Failed to persist test ACK arm nonce", it) }
        synchronized(lock) {
            armedNonce = nonce
            armedDelayMs = delayMs
            armedAtMs = System.currentTimeMillis()
        }
        Log.d(TAG, "Armed test ACK hold nonce=$nonce delayMs=$delayMs")
        return true
    }

    /** Consumes the one-shot hold for an endpoint probe. Non-probes are never delayed. */
    fun beginHold(context: Context, transactionId: String, isEndpointProbe: Boolean): Hold? {
        if (!isEnabled(context) || !isEndpointProbe) return null
        return synchronized(lock) {
            val nonce = armedNonce ?: return@synchronized null
            if (System.currentTimeMillis() - armedAtMs > ARM_TTL_MS) {
                Log.d(TAG, "Expired test ACK hold nonce=$nonce")
                armedNonce = null
                armedDelayMs = 0L
                return@synchronized null
            }
            val delayMs = armedDelayMs
            armedNonce = null
            armedDelayMs = 0L
            armedAtMs = 0L
            Log.d(TAG, "Consumed test ACK hold nonce=$nonce tx=$transactionId delayMs=$delayMs")
            Hold(nonce, delayMs)
        }
    }

    fun clear(context: Context) {
        synchronized(lock) {
            armedNonce = null
            armedDelayMs = 0L
            armedAtMs = 0L
        }
        if (isEnabled(context)) {
            File(context.filesDir, EVENTS_FILE).delete()
            File(context.filesDir, ARM_NONCES_FILE).delete()
        }
    }

    suspend fun publishArmed(context: Context, hold: Hold) = publish(
        context,
        "$ARMED_PATH_PREFIX/${hold.nonce}",
    ) {
        putString("nonce", hold.nonce)
        putLong("delayMs", hold.delayMs)
        putLong("timestamp", System.currentTimeMillis())
    }

    suspend fun recordHeld(context: Context, hold: Hold, transactionId: String) {
        publish(context, "$HELD_PATH_PREFIX/${hold.nonce}") {
            putMarker(hold, transactionId, "held")
            putBoolean("isEndpointProbe", true)
        }
        appendEvent(context, hold, transactionId, "HELD")
    }

    suspend fun recordSent(context: Context, hold: Hold?, transactionId: String, sent: Boolean) {
        if (hold == null) {
            // A real (non-probe) request completed its production ACK path with no hold.
            if (sent) appendStandaloneEvent(context, "REAL_ACK_SENT", transactionId)
            return
        }
        publish(context, "$SENT_PATH_PREFIX/${hold.nonce}") {
            putMarker(hold, transactionId, "sent")
            putBoolean("sent", sent)
        }
        appendEvent(context, hold, transactionId, if (sent) "SENT" else "FAILED")
    }

    /** Records that the real receiver applied a backup and published SYNC_COMPLETE. */
    fun recordCompletion(context: Context, transactionId: String) {
        appendStandaloneEvent(context, "COMPLETE", transactionId)
    }

    private fun DataMap.putMarker(hold: Hold, transactionId: String, phase: String) {
        putString("nonce", hold.nonce)
        putString("transactionId", transactionId)
        putString("phase", phase)
        putLong("delayMs", hold.delayMs)
        putLong("timestamp", System.currentTimeMillis())
    }

    private fun appendEvent(context: Context, hold: Hold, transactionId: String, event: String) {
        appendEventLine(context, event, hold.nonce, transactionId, hold.delayMs)
    }

    private fun appendStandaloneEvent(context: Context, event: String, transactionId: String) {
        appendEventLine(context, event, "", transactionId, 0L)
    }

    private fun appendEventLine(
        context: Context,
        event: String,
        nonce: String,
        transactionId: String,
        delayMs: Long,
    ) {
        if (!isEnabled(context)) return
        val line = JSONObject()
            .put("event", event)
            .put("nonce", nonce)
            .put("transactionId", transactionId)
            .put("delayMs", delayMs)
            .put("timestamp", System.currentTimeMillis())
            .toString()
        runCatching {
            File(context.filesDir, EVENTS_FILE).appendText(line + "\n")
        }.onFailure { Log.w(TAG, "Failed to append test ACK hold event", it) }
    }

    private suspend fun publish(context: Context, path: String, fill: DataMap.() -> Unit) {
        if (!isEnabled(context)) return
        runCatching {
            val request = PutDataMapRequest.create(path).apply {
                dataMap.fill()
            }.asPutDataRequest().setUrgent()
            Tasks.await(Wearable.getDataClient(context).putDataItem(request))
        }.onFailure { Log.w(TAG, "Failed to publish test ACK hold marker $path", it) }
    }
}
