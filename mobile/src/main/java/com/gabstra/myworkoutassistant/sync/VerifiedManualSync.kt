package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.util.Log
import com.gabstra.myworkoutassistant.shared.sync.SyncProof
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

internal object VerifiedManualSync {
    private val pending = ConcurrentHashMap<String, Capture>()

    class Capture(
        private val context: Context, private val profile: String,
        private val marker: String, private val files: String,
    ) {
        private var transaction: String? = null

        fun register(id: String) {
            transaction = id
            pending[id] = this
        }

        fun release() {
            transaction?.let { pending.remove(it, this) }
        }

        @Volatile var receipt: WatchSyncReceipt? = null

        fun finish(sender: String?, generation: Long?, digest: String?) {
            val confirmed = receipt ?: return
            if (confirmed.profileId != profile || confirmed.generation != generation ||
                confirmed.payloadDigest != digest || sender == null || files != SyncProof.files(context, profile)
            ) return
            runCatching {
                SyncProof.finish(context, SyncProof.Receipt(
                    profile, sender, confirmed.generation, confirmed.payloadDigest,
                    requireNotNull(transaction), confirmed.installId,
                ), confirmed.nodeId, files, marker)
            }.onFailure { Log.w("DataLayerSync", "Could not seal manual receipt", it) }
        }
    }

    fun begin(context: Context, profile: String): Capture? {
        val marker = SyncProof.begin(context, profile) ?: return null
        return Capture(context, profile, marker, SyncProof.files(context, profile) ?: return null)
    }

    fun accepted(transaction: String, receipt: WatchSyncReceipt) {
        pending[transaction]?.receipt = receipt
    }

    private fun node(context: Context): String? = runCatching {
        Tasks.await(Wearable.getNodeClient(context).connectedNodes, 2, TimeUnit.SECONDS).singleOrNull()?.id
    }.getOrNull()

    fun candidate(context: Context): Challenge? {
        val node = node(context) ?: return null
        val prefs = context.getSharedPreferences("phone_sync_capture_generation", Context.MODE_PRIVATE)
        val manifest = SyncProof.manifest(context) { r, target ->
            target == node && prefs.getString("sender", null) == r.sender &&
                prefs.getLong("generation:${r.profile}", -1) == r.generation &&
                ProfileSyncConfirmationStore.forContext(context).isConfirmed(
                    node, r.install, r.profile, r.digest, r.generation,
                )
        } ?: return null
        return Challenge(node, manifest)
    }

    data class Challenge(val node: String, val manifest: SyncProof.Manifest) {
        val transaction = java.util.UUID.randomUUID().toString()
        @Volatile var peerManifest: String? = null

        fun verifiedProfiles(context: Context): Set<String> {
            val matches = manifest.matchingProfiles(peerManifest)
            return if (matches.isNotEmpty() && candidate(context) == this) matches else emptySet()
        }
    }
}
