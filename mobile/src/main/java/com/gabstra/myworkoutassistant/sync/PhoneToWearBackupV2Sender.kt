package com.gabstra.myworkoutassistant.sync

import android.content.Context
import com.gabstra.myworkoutassistant.shared.datalayer.BackupV2Protocol
import com.gabstra.myworkoutassistant.shared.sync.PhoneToWearSendSnapshot
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.util.zip.GZIPOutputStream
import java.io.ByteArrayOutputStream

data class BackupV2Peer(val nodeId: String, val installId: String)

/** Deliberately separate MessageClient transport; it never creates or deletes retained DataItems. */
object PhoneToWearBackupV2Sender {
    suspend fun sendToPeer(context: Context, snapshot: PhoneToWearSendSnapshot, peer: BackupV2Peer): Boolean {
        require(peer.nodeId.isNotBlank() && peer.installId.isNotBlank())
        val backup = com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup(snapshot.payloadJson)
        val artifact = requireNotNull(snapshot.sendArtifact) { "v2 requires a validated frozen identity" }
        val profileId = requireNotNull(snapshot.profileId) { "v2 requires an explicit profile" }
        val senderId = requireNotNull(backup.SyncSenderId)
        val generation = requireNotNull(backup.SyncGeneration)
        val compressed = ByteArrayOutputStream().use { out ->
            GZIPOutputStream(out).use { it.write(snapshot.payloadJson.toByteArray(Charsets.UTF_8)) }
            out.toByteArray()
        }
        require(compressed.size in 1..BackupV2Protocol.MAX_COMPRESSED_BYTES)
        val digest = BackupV2Protocol.sha256(snapshot.payloadJson.toByteArray(Charsets.UTF_8))
        val binding = BackupV2Protocol.Binding(UUID.randomUUID().toString(), peer.nodeId, peer.installId,
            profileId, senderId, generation, digest, BackupV2Protocol.sha256(compressed))
        val client = Wearable.getMessageClient(context)
        val start = ByteBufferStart.encode(binding, compressed.size)
        Tasks.await(client.sendMessage(peer.nodeId, BackupV2Protocol.START, start), 15, TimeUnit.SECONDS)
        val chunks = compressed.asList().chunked(BackupV2Protocol.MAX_CHUNK_BYTES)
        chunks.forEachIndexed { index, bytes ->
            val payload = bytes.toByteArray()
            val frame = BackupV2Protocol.encode(binding, index, payload)
            Tasks.await(client.sendMessage(peer.nodeId, BackupV2Protocol.CHUNK, frame), 15, TimeUnit.SECONDS)
        }
        // Message submission is not an applied receipt. Result confirmation is handled by the
        // registered phone-side transaction waiter; absent that result this remains incomplete.
        Tasks.await(client.sendMessage(peer.nodeId, BackupV2Protocol.COMMIT,
            BackupV2Protocol.encode(binding, chunks.size, byteArrayOf())), 15, TimeUnit.SECONDS)
        return true
    }

    private object ByteBufferStart {
        fun encode(binding: BackupV2Protocol.Binding, byteCount: Int): ByteArray =
            BackupV2Protocol.encode(binding, -1, byteCount.toString().toByteArray(Charsets.US_ASCII))
    }
}
