package com.gabstra.myworkoutassistant.sync

import android.os.SystemClock
import com.gabstra.myworkoutassistant.SyncHandshakeManager.Offer
import com.gabstra.myworkoutassistant.shared.sync.ProfileInventoryBatch
import java.util.UUID

/** WorkManager persists just the random batch id. Death, retry, expiry or a different peer
 * always returns to an ordinary handshake. Each inventory can only be claimed once. */
internal class PhoneInventoryBatch(
    val profiles: List<String>,
    val id: String = UUID.randomUUID().toString(),
) {
    fun accept(node: String, store: ByteArray, bytes: ByteArray) {
        if (node.isBlank() || store.size != 32) return
        val entries = runCatching { ProfileInventoryBatch.decode(bytes, response = true) }.getOrNull() ?: return
        if (entries.map { it.profile } != profiles) return
        val offers = entries.associate { it.profile to Offer(node, store, it.inventory, it.hint) }
        synchronized(batches) {
            batches[id] = Batch(SystemClock.elapsedRealtime(), offers.toMutableMap())
            while (batches.size > 4) batches.remove(batches.keys.first())
        }
    }

    private class Batch(val created: Long, val offers: MutableMap<String, Offer>)

    companion object {
        private val batches = linkedMapOf<String, Batch>()

        fun take(id: String?, profile: String?, node: String?): Offer? = synchronized(batches) {
            val batch = batches[id ?: return null] ?: return null
            val offer = batch.offers.remove(profile ?: return null)
            if (batch.offers.isEmpty()) batches.remove(id)
            offer?.takeIf { it.node == node && SystemClock.elapsedRealtime() - batch.created in 0..120_000L }
        }
    }
}
