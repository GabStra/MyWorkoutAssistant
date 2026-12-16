package com.gabstra.myworkoutassistant.shared.sync

import android.content.Context
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.CompletionSyncJournal
import com.gabstra.myworkoutassistant.shared.IncomingSyncFence
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.referencedMovementRefs
import com.gabstra.myworkoutassistant.shared.motion.requireExerciseMovementPayloads
import com.gabstra.myworkoutassistant.shared.validateSyncOrder
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

/**
 * A memo of a successful, byte-identical split-store apply, not a sync receipt. No model
 * instances or user settings are stored. A different APK, locale, file, expected full store
 * or incoming personal payload invalidates it. Both lookup and recording run under storeLock.
 */
class ValidatedStoreReference internal constructor(
    private val file: File,
    private val key: ByteArray,
    private val validateAssets: (Sequence<ExerciseMovementRef>) -> Unit,
) {
    companion object {
        private const val MAX_BYTES = 256 * 1024
        private const val MAX_REFS = 4096
        private fun digest() = MessageDigest.getInstance("SHA-256")

        fun prepare(
            context: Context, body: SharedStoreTransfer.Body, backup: AppBackup,
            previous: IncomingSyncFence?, journal: List<CompletionSyncJournal>, retired: Boolean,
        ): ValidatedStoreReference? {
            if (!body.referencesSharedStore || backup.IncludeWorkoutStore == false ||
                previous == null || previous.sender != backup.SyncSenderId ||
                journal.isNotEmpty() || !backup.ExerciseMovements.isNullOrEmpty()
            ) return null
            // Only this case makes reconciliation independent of the catalog contents.
            validateSyncOrder(previous, backup.SyncSenderId, backup.SyncGeneration, journal, retired)
            val profile = backup.ProfileId ?: return null
            val reference = body.referenceKey(backup.WorkoutStore) ?: return null
            val environment = listOf("v1", context.applicationInfo.sourceDir, Locale.getDefault().toLanguageTag(), profile)
                .joinToString("\u0000").toByteArray()
            val cache = File(context.cacheDir, "store-proof-${UUID.nameUUIDFromBytes(profile.toByteArray())}")
            return ValidatedStoreReference(cache, digest().digest(environment) + reference) {
                requireExerciseMovementPayloads(context, it)
            }
        }
    }

    internal fun fingerprint(shared: File, personal: File): ByteArray? {
        val catalog = SharedStoreTransfer.advertisedHash(shared) ?: return null
        val settings = SharedStoreTransfer.advertisedHash(personal) ?: return null
        return digest().digest(key + catalog + settings)
    }

    internal fun matches(fingerprint: ByteArray): Boolean {
        val refs = runCatching {
            if (file.length() !in 36L..MAX_BYTES.toLong()) return false
            val bytes = file.readBytes()
            val input = DataInputStream(bytes.inputStream())
            val checksum = ByteArray(32).also(input::readFully)
            val actual = digest().apply {
                update(fingerprint)
                update(bytes, 32, bytes.size - 32)
            }.digest()
            if (!checksum.contentEquals(actual)) return false
            val count = input.readInt()
            require(count in 0..MAX_REFS)
            List(count) {
                ExerciseMovementRef(input.readUTF(), input.readUTF(), input.readUTF(), input.readInt())
            }.also { require(input.read() == -1) }
        }.getOrNull() ?: return false
        // Never cache file availability or integrity. Missing/corrupt assets must fail the
        // transaction just like the normal apply, causing a retry with the full payload.
        validateAssets(refs.asSequence())
        return true
    }

    internal fun remember(fingerprint: ByteArray, store: WorkoutStore) {
        // An evicted, torn or unwritable cache entry is just a miss.
        runCatching {
            val refs = store.referencedMovementRefs().take(MAX_REFS + 1).toList()
            if (refs.size > MAX_REFS) return
            val bytes = ByteArrayOutputStream()
            DataOutputStream(bytes).use { out ->
                out.writeInt(refs.size)
                for (ref in refs) {
                    out.writeUTF(ref.movementId)
                    out.writeUTF(ref.contentHash)
                    out.writeUTF(ref.format)
                    out.writeInt(ref.version)
                    if (bytes.size() + 32 > MAX_BYTES) return
                }
            }
            val payload = bytes.toByteArray()
            file.writeBytes(digest().digest(fingerprint + payload) + payload)
        }
    }
}
