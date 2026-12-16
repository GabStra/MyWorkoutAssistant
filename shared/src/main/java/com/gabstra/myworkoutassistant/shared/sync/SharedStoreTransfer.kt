package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.compressString
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.mergedWithPersonalSettingsOf
import com.gabstra.myworkoutassistant.shared.personalSettingsOnly
import com.gabstra.myworkoutassistant.shared.sharedContentOnly
import com.gabstra.myworkoutassistant.shared.storeJsonForBackup
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.DataInputStream
import java.util.zip.GZIPOutputStream
import com.gabstra.myworkoutassistant.shared.AppBackup
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.util.zip.GZIPInputStream

/**
 * Only a single, explicitly capable receiver can use a shared-store reference. The ordinary
 * gzip format remains the fallback. A distinct magic makes old readers reject (not apply)
 * a retained personal-only packet. No sync identity or cached delivery receipt is a store proof.
 */
object SharedStoreTransfer {
    const val ACK_KEY = "sharedStoreSha256V1"
    private val sectionMagic = "MWAD2".toByteArray()
    private val deltaMagic = "MWAD1".toByteArray()
    private val magic = "MWAS1".toByteArray()
    private fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
    private fun hash(store: WorkoutStore) = sha(fromWorkoutStoreToJSON(store).toByteArray())

    // Same pair as the wire reference: full resolved store, then the personal-only payload.
    internal fun localReferenceKey(resolved: WorkoutStore): ByteArray =
        hash(resolved) + hash(resolved.personalSettingsOnly())

    fun advertisedHash(file: File): ByteArray? =
        if (file.isFile) runCatching { sha(file.readBytes()) }.getOrNull() else null

    fun encode(
        payload: String, original: WorkoutStore, decoded: WorkoutStore, advertised: ByteArray,
    ): ByteArray? {
        val reduced = personalPayload(payload, original, decoded, advertised) ?: return null
        return magic + hash(decoded) + compressString(reduced)
    }

    private fun personalPayload(
        payload: String, original: WorkoutStore, decoded: WorkoutStore, advertised: ByteArray,
    ): String? {
        if (!advertised.contentEquals(hash(decoded.sharedContentOnly()))) return null
        // Replace only the exact frozen store. The histories, inventory and all other bytes
        // come from the original capture, not another read of mutable application state.
        val storeJson = storeJsonForBackup(original)
        val key = "\"WorkoutStore\":"
        val start = payload.indexOf(key)
        if (start < 0 || !payload.startsWith(storeJson, start + key.length)) return null
        val offset = start + key.length
        val personal = storeJsonForBackup(decoded.personalSettingsOnly())
        return payload.replaceRange(offset, offset + storeJson.length, personal)
    }

    class Packet(val bytes: ByteArray, val shared: Boolean, val sessions: Int, val assets: Int)

    fun incremental(
        payload: String, original: WorkoutStore, frozen: AppBackup, advertised: ByteArray, offer: ByteArray,
        replayHint: ByteArray? = null,
    ): Packet? {
        val personal = personalPayload(payload, original, frozen.WorkoutStore, advertised)
        val delta = IncrementalTransfer.reduce(personal ?: payload, frozen, offer, replayHint != null) ?: return null
        val bytes = ByteArrayOutputStream()
        bytes.write(if (delta.sections == null) deltaMagic else sectionMagic)
        // Keep the references under the same gzip checksum as the remaining data.
        DataOutputStream(GZIPOutputStream(bytes)).use { out ->
            out.writeBoolean(personal != null)
            if (personal != null) out.write(hash(frozen.WorkoutStore))
            delta.references.write(out)
            delta.sections?.write(out)
            out.write(delta.json.toByteArray(Charsets.UTF_8))
        }
        val packet = bytes.toByteArray()
        val wire = if (replayHint == null) packet else {
            DeltaReplay.encode(packet, requireNotNull(frozen.SyncGeneration), replayHint)
                ?: return incremental(payload, original, frozen, advertised, offer)
        }
        return Packet(wire, personal != null, delta.references.sessions.size, delta.skippedAssets)
    }

    class Body(
        val gzip: GZIPInputStream,
        private val expected: ByteArray?,
        val references: IncrementalTransfer.References? = null,
        private val generation: Long? = null,
        private val profile: String? = null,
        val sections: SectionReferences? = null,
    ) {
        val referencesSharedStore: Boolean get() = expected != null

        fun readBackup(): AppBackup {
            val backup = gzip.bufferedReader(Charsets.UTF_8).use {
                com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup(it)
            }
            if (generation == null) return backup
            require(backup.ProfileId == profile && backup.SyncGeneration == null && !backup.SyncSenderId.isNullOrBlank())
            return backup.copy(SyncGeneration = generation)
        }

        internal fun referenceKey(incoming: WorkoutStore): ByteArray? =
            expected?.let { it + hash(incoming) }

        /** Must run inside the atomic store update, before any movement or store write. */
        fun resolve(current: WorkoutStore, incoming: WorkoutStore): WorkoutStore {
            if (expected == null) return incoming
            val resolved = current.sharedContentOnly().mergedWithPersonalSettingsOf(incoming)
            check(expected.contentEquals(hash(resolved))) {
                "Shared workout store changed during transfer; retry with the full store"
            }
            return resolved
        }
    }

    fun open(input: InputStream, profile: String? = null): Body {
        var stream = DataInputStream(input.buffered())
        stream.mark(magic.size)
        val prefix = ByteArray(magic.size).also(stream::readFully)
        var generation: Long? = null
        if (prefix.contentEquals(DeltaReplay.magic)) {
            val (current, packet) = DeltaReplay.decode(stream, requireNotNull(profile))
            generation = current
            stream = DataInputStream(packet.inputStream())
            stream.readFully(prefix)
            require(prefix.contentEquals(deltaMagic) || prefix.contentEquals(sectionMagic))
        }
        if (prefix.contentEquals(deltaMagic) || prefix.contentEquals(sectionMagic)) {
            val gzip = GZIPInputStream(stream)
            val metadata = DataInputStream(gzip)
            val hash = if (metadata.readBoolean()) ByteArray(32).also(metadata::readFully) else null
            val references = IncrementalTransfer.readReferences(metadata)
            val sections = if (prefix.contentEquals(sectionMagic)) SectionReferences.read(metadata) else null
            return Body(gzip, hash, references, generation, profile, sections)
        }
        val expected = if (prefix.contentEquals(magic)) {
            ByteArray(32).also(stream::readFully)
        } else {
            stream.reset()
            null
        }
        return Body(GZIPInputStream(stream), expected)
    }
}
