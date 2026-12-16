package com.gabstra.myworkoutassistant.shared.sync

import java.io.DataInputStream
import java.nio.ByteBuffer
import java.security.MessageDigest

/**
 * Transport-only, bounded RAM caches. A hit replaces bytes, never the receiver's validation,
 * apply, generation fence or receipt. Hints and packets are scoped by profile and untrusted
 * until checked against the exact current bytes. A process restart just loses the hints.
 */
object DeltaReplay {
    const val KEY = "deltaReplayV1"
    internal val magic = "MWAR1".toByteArray()
    private const val LIMIT = 256 * 1024
    private const val SHA_BYTES = 32
    private const val FOOTER = 4

    private class Cache {
        private val entries = linkedMapOf<String, ByteArray>()

        @Synchronized fun get(profile: String): ByteArray? = entries[profile]

        @Synchronized fun put(profile: String, bytes: ByteArray) {
            if (bytes.size > LIMIT) return
            entries.remove(profile)
            if (entries.size >= 4) entries.remove(entries.keys.first())
            entries[profile] = bytes
        }
    }

    private val offers = Cache()
    private val packets = Cache()
    private fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)

    /** Empty hints negotiate support on first contact without claiming a cache hit. */
    fun request(profile: String): ByteArray = offers.get(profile)?.let(::sha) ?: byteArrayOf()
    fun advertisedPacket(profile: String): ByteArray = packets.get(profile)?.let(::sha) ?: byteArrayOf()

    fun offerReply(request: ByteArray?, fresh: ByteArray): ByteArray =
        if (request?.size == SHA_BYTES && request.contentEquals(sha(fresh))) request else fresh

    fun resolveOffer(profile: String, reply: ByteArray): ByteArray {
        // Full offers are 8 + 81 * sessions + 64 * assets bytes, never 32.
        if (reply.size == SHA_BYTES) {
            val cached = checkNotNull(offers.get(profile))
            check(reply.contentEquals(sha(cached)))
            return cached.copyOf()
        }
        offers.put(profile, reply.copyOf())
        return reply
    }

    /** Bind the current generation and ISIZE to the exact generation-free compressed delta. */
    private fun binding(generation: Long, packet: ByteArray, footer: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").apply {
            update(ByteBuffer.allocate(8).putLong(generation).array())
            update(packet)
            update(footer)
        }.digest()

    internal fun encode(packet: ByteArray, generation: Long, advertised: ByteArray): ByteArray? {
        if (packet.size > LIMIT || generation <= 0) return null
        val reference = advertised.contentEquals(sha(packet))
        val size = if (reference) 0 else packet.size
        val footer = packet.copyOfRange(packet.size - FOOTER, packet.size)
        return ByteBuffer.allocate(magic.size + 8 + 4 + SHA_BYTES + size + FOOTER).apply {
            put(magic)
            putLong(generation)
            putInt(size)
            put(binding(generation, packet, footer))
            if (!reference) put(packet)
            put(footer)
        }.array()
    }

    internal fun decode(input: DataInputStream, profile: String): Pair<Long, ByteArray> {
        val generation = input.readLong()
        val size = input.readInt()
        require(generation > 0 && size in 0..LIMIT)
        val expected = ByteArray(SHA_BYTES).also(input::readFully)
        val packet = if (size == 0) {
            checkNotNull(packets.get(profile)) { "Delta evicted; retry with full sync" }
        } else ByteArray(size).also(input::readFully)
        val footer = ByteArray(FOOTER).also(input::readFully)
        require(input.read() == -1 && expected.contentEquals(binding(generation, packet, footer))) {
            "Delta bytes changed; retry with full sync"
        }
        require(packet.size >= FOOTER && footer.contentEquals(packet.copyOfRange(packet.size - FOOTER, packet.size)))
        if (size != 0) packets.put(profile, packet)
        return generation to packet
    }
}
