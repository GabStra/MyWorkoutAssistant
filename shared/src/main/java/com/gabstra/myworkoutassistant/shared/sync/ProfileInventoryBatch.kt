package com.gabstra.myworkoutassistant.shared.sync

import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream

/** Bounded capability negotiation only. Never a receipt, never authorization to omit a validation. */
object ProfileInventoryBatch {
    const val KEY = "profileInventoryBatchV1"
    private const val MAX_BYTES = 72 * 1024
    private const val MAX_PROFILES = 32
    private const val SHA_SIZE = 32

    data class Entry(val profile: String, val hint: ByteArray, val inventory: ByteArray = byteArrayOf())

    fun request(profiles: List<String>): ByteArray? {
        if (profiles.size !in 1..MAX_PROFILES) return null
        return encode(profiles.map { Entry(it, DeltaReplay.request(it)) })
    }

    /** Entries exceeding one DataItem use the legacy per-profile exchange instead. */
    fun encode(entries: List<Entry>): ByteArray? {
        if (entries.size !in 1..MAX_PROFILES) return null
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { out ->
            out.writeInt(entries.size)
            for ((profile, hint, inventory) in entries) {
                if (profile.isBlank() || profile.length > 128 ||
                    (hint.isNotEmpty() && hint.size != SHA_SIZE) || inventory.size > MAX_BYTES
                ) return null
                out.writeUTF(profile)
                out.writeByte(hint.size)
                out.write(hint)
                out.writeInt(inventory.size)
                out.write(inventory)
                if (bytes.size() > MAX_BYTES) return null
            }
        }
        return bytes.toByteArray()
    }

    fun decode(bytes: ByteArray, response: Boolean): List<Entry> {
        require(bytes.size <= MAX_BYTES)
        val input = DataInputStream(bytes.inputStream())
        val count = input.readInt()
        require(count in 1..MAX_PROFILES)
        val seen = hashSetOf<String>()
        return List(count) {
            val id = input.readUTF()
            require(id.isNotBlank() && id.length <= 128 && seen.add(id))
            val size = input.readUnsignedByte()
            require(size == 0 || size == SHA_SIZE)
            val hint = ByteArray(size).also(input::readFully)
            val length = input.readInt()
            require(length in 0..input.available() && (length > 0) == response)
            Entry(id, hint, ByteArray(length).also(input::readFully))
        }.also { require(input.available() == 0) }
    }
}
