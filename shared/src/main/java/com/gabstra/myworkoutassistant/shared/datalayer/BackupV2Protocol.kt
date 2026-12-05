package com.gabstra.myworkoutassistant.shared.datalayer

import java.nio.ByteBuffer
import java.security.MessageDigest
import java.util.UUID
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.zip.GZIPInputStream

/** Recipient-addressed, non-retained phone-to-Wear backup transport constants and frames. */
object BackupV2Protocol {
    const val CAPABILITY = "mwa_phone_backup_v2_receive"
    const val START = "/phoneBackupV2/start"
    const val CHUNK = "/phoneBackupV2/chunk"
    const val COMMIT = "/phoneBackupV2/commit"
    const val CANCEL = "/phoneBackupV2/cancel"
    const val ACK = "/phoneBackupV2/ack"
    const val RESULT = "/phoneBackupV2/result"

    const val MAX_CHUNK_BYTES = 24 * 1024
    const val MAX_COMPRESSED_BYTES = 8 * 1024 * 1024
    const val MAX_DECOMPRESSED_BYTES = 32 * 1024 * 1024
    const val MAX_CHUNKS = (MAX_COMPRESSED_BYTES + MAX_CHUNK_BYTES - 1) / MAX_CHUNK_BYTES
    const val MAX_FRAME_BYTES = MAX_CHUNK_BYTES + 4096
    const val EXPIRY_MS = 2 * 60 * 1000L

    data class Binding(
        val transactionId: String,
        val recipientNodeId: String,
        val recipientInstallId: String,
        val profileId: String,
        val senderId: String,
        val generation: Long,
        val contentDigest: String,
        val wireSha256: String,
    ) {
        fun valid(): Boolean = runCatching { UUID.fromString(transactionId) }.isSuccess &&
            recipientNodeId.isNotBlank() && recipientInstallId.isNotBlank() &&
            profileId.isNotBlank() && senderId.isNotBlank() && generation > 0 &&
            contentDigest.matches(Regex("[0-9a-fA-F]{64}")) &&
            wireSha256.matches(Regex("[0-9a-fA-F]{64}"))
    }

    fun sha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256")
        .digest(bytes).joinToString("") { "%02x".format(it) }

    /** Binary envelope with bounded UTF-8 fields; rejects truncation, trailing bytes and oversized input. */
    fun encode(binding: Binding, index: Int? = null, payload: ByteArray = byteArrayOf()): ByteArray {
        require(binding.valid() && payload.size <= MAX_CHUNK_BYTES)
        val fields = listOf(binding.transactionId, binding.recipientNodeId, binding.recipientInstallId,
            binding.profileId, binding.senderId, binding.contentDigest, binding.wireSha256)
            .map { it.toByteArray(Charsets.UTF_8) }
        require(fields.all { it.size <= 256 })
        val size = 1 + fields.sumOf { 2 + it.size } + 8 + 4 + 4 + payload.size
        require(size <= MAX_FRAME_BYTES)
        return ByteBuffer.allocate(size).apply {
            put(1)
            fields.forEach { putShort(it.size.toShort()); put(it) }
            putLong(binding.generation)
            putInt(index ?: -1)
            putInt(payload.size)
            put(payload)
        }.array()
    }

    data class Frame(val binding: Binding, val index: Int, val payload: ByteArray) {
        fun immutableCopy() = copy(payload = payload.copyOf())
    }

    data class TransferMetadata(val chunkCount: Int, val compressedBytes: Int, val decompressedBytes: Int) {
        fun valid(): Boolean = chunkCount in 1..MAX_CHUNKS &&
            compressedBytes in 1..MAX_COMPRESSED_BYTES &&
            decompressedBytes in 1..MAX_DECOMPRESSED_BYTES
    }

    fun decode(bytes: ByteArray): Frame? = runCatching {
        require(bytes.size in 1..MAX_FRAME_BYTES)
        val b = ByteBuffer.wrap(bytes)
        require(b.get().toInt() == 1)
        val f = List(7) {
            val n = b.short.toInt() and 0xffff
            require(n in 1..256 && n <= b.remaining())
            Charsets.UTF_8.newDecoder()
                .decode(ByteBuffer.wrap(ByteArray(n).also(b::get))).toString()
        }
        val generation = b.long
        val index = b.int
        val count = b.int
        require(count in 0..MAX_CHUNK_BYTES && count == b.remaining())
        val payload = ByteArray(count).also(b::get)
        val binding = Binding(f[0], f[1], f[2], f[3], f[4], generation, f[5], f[6])
        require(binding.valid() && (index == -1 || index in 0 until MAX_CHUNKS))
        Frame(binding, index, payload)
    }.getOrNull()

    /** Inflates gzip payloads with independent compressed and expanded byte ceilings. */
    fun decompressGzip(compressed: ByteArray, expectedBytes: Int): ByteArray? {
        if (compressed.isEmpty() || compressed.size > MAX_COMPRESSED_BYTES ||
            expectedBytes !in 1..MAX_DECOMPRESSED_BYTES) return null
        return runCatching {
            GZIPInputStream(ByteArrayInputStream(compressed)).use { input ->
                val output = ByteArrayOutputStream(minOf(expectedBytes, 64 * 1024))
                val buffer = ByteArray(8 * 1024)
                var total = 0
                while (true) {
                    val read = input.read(buffer)
                    if (read < 0) break
                    total = Math.addExact(total, read)
                    require(total <= MAX_DECOMPRESSED_BYTES && total <= expectedBytes)
                    output.write(buffer, 0, read)
                }
                require(total == expectedBytes)
                output.toByteArray()
            }
        }.getOrNull()
    }
}

/** In-memory bounded assembler; caller must authenticate source and recipient before admitting start. */
class BackupV2Assembler(
    private val binding: BackupV2Protocol.Binding,
    private val chunkCount: Int,
    private val expiresAtMillis: Long,
) {
    private val chunks = arrayOfNulls<ByteArray>(chunkCount.coerceIn(0, BackupV2Protocol.MAX_CHUNKS))
    private var bytes = 0
    private var cancelled = false
    private var failed = false

    init { require(binding.valid() && chunkCount in 1..BackupV2Protocol.MAX_CHUNKS) }

    @Synchronized fun add(frame: BackupV2Protocol.Frame, now: Long): Boolean {
        if (cancelled || failed || now >= expiresAtMillis || frame.binding != binding || frame.index !in chunks.indices ||
            frame.payload.isEmpty() || frame.payload.size > BackupV2Protocol.MAX_CHUNK_BYTES) return false
        val old = chunks[frame.index]
        if (old != null) {
            if (old.contentEquals(frame.payload)) return true
            failed = true
            chunks.fill(null)
            bytes = 0
            return false
        }
        if (bytes.toLong() + frame.payload.size > BackupV2Protocol.MAX_COMPRESSED_BYTES) {
            failed = true
            chunks.fill(null)
            bytes = 0
            return false
        }
        chunks[frame.index] = frame.payload.copyOf()
        bytes += frame.payload.size
        return true
    }

    @Synchronized fun complete(now: Long): ByteArray? {
        if (cancelled || failed || now >= expiresAtMillis || chunks.any { it == null }) return null
        val out = ByteArray(bytes)
        var offset = 0
        chunks.forEach { chunk -> chunk!!.copyInto(out, offset).also { offset += chunk.size } }
        if (bytes !in 1..BackupV2Protocol.MAX_COMPRESSED_BYTES ||
            BackupV2Protocol.sha256(out) != binding.wireSha256) return null
        return out
    }

    @Synchronized fun cancel() {
        cancelled = true
        chunks.fill(null)
        bytes = 0
    }
}
