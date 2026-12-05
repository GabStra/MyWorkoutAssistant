package com.gabstra.myworkoutassistant.shared.datalayer

import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.util.UUID
import java.util.zip.GZIPOutputStream

class BackupV2ProtocolTest {
    private fun binding(wire: ByteArray, peer: String = "watch-a") = BackupV2Protocol.Binding(
        UUID.randomUUID().toString(), peer, "install-$peer", "profile", "phone-install", 1,
        "a".repeat(64), BackupV2Protocol.sha256(wire),
    )

    @Test fun realFramesReassembleReorderedAndAreImmutableForTwoPeers() {
        val payload = ByteArray(BackupV2Protocol.MAX_CHUNK_BYTES + 19) { (it % 239).toByte() }
        val peers = listOf(binding(payload), binding(payload, "watch-b"))
        for (binding in peers) {
            val assembler = BackupV2Assembler(binding, 2, 10_000)
            val pieces = listOf(payload.copyOfRange(0, BackupV2Protocol.MAX_CHUNK_BYTES),
                payload.copyOfRange(BackupV2Protocol.MAX_CHUNK_BYTES, payload.size))
            val frames = pieces.mapIndexed { i, bytes ->
                BackupV2Protocol.decode(BackupV2Protocol.encode(binding, i, bytes))!!
            }
            assertTrue(assembler.add(frames[1], 1))
            assertTrue(assembler.add(frames[0], 2))
            val result = assembler.complete(3)!!
            assertArrayEquals(payload, result)
            result[0] = 0
            assertArrayEquals(payload, assembler.complete(3))
        }
    }

    @Test fun rejectsMalformedFramesIdentityConflictsDuplicatesExpiryAndMissingChunks() {
        val payload = byteArrayOf(1, 2, 3)
        val b = binding(payload)
        val valid = BackupV2Protocol.encode(b, 0, payload)
        assertNull(BackupV2Protocol.decode(valid + byteArrayOf(0)))
        assertNull(BackupV2Protocol.decode(valid.copyOf(BackupV2Protocol.MAX_FRAME_BYTES + 1)))

        val assembler = BackupV2Assembler(b, 2, 10)
        val frame = BackupV2Protocol.decode(valid)!!
        assertFalse(assembler.add(frame.copy(binding = b.copy(recipientNodeId = "other")), 1))
        assertTrue(assembler.add(frame, 1))
        assertTrue(assembler.add(frame, 2))
        assertFalse(assembler.add(frame.copy(payload = byteArrayOf(9)), 3))
        assertNull(assembler.complete(3))

        val incomplete = BackupV2Assembler(b, 2, 10)
        assertTrue(incomplete.add(frame, 1))
        assertNull(incomplete.complete(2))
        assertNull(incomplete.complete(10))
        assertFalse(incomplete.add(frame, 10))
        val cancelled = BackupV2Assembler(b, 1, 10)
        cancelled.cancel()
        assertFalse(cancelled.add(frame, 1))
    }

    @Test fun gzipExpansionAndDeclaredMetadataAreBounded() {
        val raw = ByteArray(4096) { 7 }
        val sink = ByteArrayOutputStream()
        GZIPOutputStream(sink).use { it.write(raw) }
        val compressed = sink.toByteArray()
        assertArrayEquals(raw, BackupV2Protocol.decompressGzip(compressed, raw.size))
        assertNull(BackupV2Protocol.decompressGzip(compressed, raw.size - 1))
        assertNull(BackupV2Protocol.decompressGzip(compressed, BackupV2Protocol.MAX_DECOMPRESSED_BYTES + 1))
        assertTrue(BackupV2Protocol.TransferMetadata(1, compressed.size, raw.size).valid())
        assertTrue(BackupV2Protocol.TransferMetadata(1, compressed.size, raw.size + 1).valid())
        assertFalse(BackupV2Protocol.TransferMetadata(
            1, compressed.size, BackupV2Protocol.MAX_DECOMPRESSED_BYTES + 1,
        ).valid())
    }
}
