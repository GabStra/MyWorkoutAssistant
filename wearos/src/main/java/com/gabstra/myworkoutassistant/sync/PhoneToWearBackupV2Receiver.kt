package com.gabstra.myworkoutassistant.sync

import com.gabstra.myworkoutassistant.shared.datalayer.BackupV2Assembler
import com.gabstra.myworkoutassistant.shared.datalayer.BackupV2Protocol
import java.util.concurrent.ConcurrentHashMap

/**
 * Pure bounded receiver state. The Android service must supply verified local node/install
 * identity before calling [admit]; successful assembly is still not an apply/receipt.
 */
class PhoneToWearBackupV2Receiver(
    private val localNodeId: String,
    private val localInstallId: String,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val transfers = ConcurrentHashMap<String, BackupV2Assembler>()
    private val byteCounts = ConcurrentHashMap<String, Int>()

    fun admit(sourceNodeId: String, frame: BackupV2Protocol.Frame, chunkCount: Int): Boolean {
        val binding = frame.binding
        if (sourceNodeId.isBlank() || binding.recipientNodeId != localNodeId ||
            binding.recipientInstallId != localInstallId ||
            chunkCount !in 1..BackupV2Protocol.MAX_CHUNKS ||
            frame.payload.size !in 1..64 || transfers.size >= 2) return false
        val assembler = BackupV2Assembler(binding, chunkCount, clock() + BackupV2Protocol.EXPIRY_MS)
        return transfers.putIfAbsent(binding.transactionId, assembler) == null &&
            byteCounts.putIfAbsent(binding.transactionId, chunkCount) == null
    }

    fun add(sourceNodeId: String, frame: BackupV2Protocol.Frame): Boolean {
        if (frame.binding.recipientNodeId != localNodeId ||
            frame.binding.recipientInstallId != localInstallId ||
            sourceNodeId.isBlank()) return false
        val assembler = transfers[frame.binding.transactionId] ?: return false
        return assembler.add(frame, clock())
    }

    fun commit(sourceNodeId: String, binding: BackupV2Protocol.Binding): ByteArray? {
        if (sourceNodeId.isBlank() || binding.recipientNodeId != localNodeId ||
            binding.recipientInstallId != localInstallId) return null
        val assembler = transfers[binding.transactionId] ?: return null
        val bytes = assembler.complete(clock()) ?: return null
        transfers.remove(binding.transactionId)
        byteCounts.remove(binding.transactionId)
        return bytes
    }

    fun cancel(sourceNodeId: String, transactionId: String) {
        if (sourceNodeId.isNotBlank()) {
            transfers.remove(transactionId)
            byteCounts.remove(transactionId)
        }
    }

    fun expire() {
        // Assembler rejects expired activity. Bound the registry even under unsolicited starts.
        if (transfers.size > 2) transfers.keys.drop(2).forEach(transfers::remove)
    }
}
