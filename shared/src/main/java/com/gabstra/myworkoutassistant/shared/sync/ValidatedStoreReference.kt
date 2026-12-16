package com.gabstra.myworkoutassistant.shared.sync

import android.content.Context
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.fromWorkoutStoreToJSON
import com.gabstra.myworkoutassistant.shared.personalSettingsOnly
import com.gabstra.myworkoutassistant.shared.sharedContentOnly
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
 * A memo of a verified, byte-identical split-store round trip, not a sync receipt. No model
 * instances or user settings are stored. A different sync contract, locale, file, expected full store
 * or incoming personal payload invalidates it. Both lookup and recording run under storeLock.
 */
class ValidatedStoreReference internal constructor(
    private val file: File,
    private val key: ByteArray,
    private val sender: String? = null,
    private val resolve: ((WorkoutStore) -> WorkoutStore)? = null,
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
            return create(context, profile, reference, backup.SyncSenderId) { catalog ->
                body.resolve(catalog, backup.WorkoutStore)
            }
        }

        // Local preparation only populates the cache. The receiver must still pass prepare()
        // and supply the exact full-store and personal digests before it can consume the proof.
        internal fun local(context: Context, profile: String, resolved: WorkoutStore) =
            create(context, profile, SharedStoreTransfer.localReferenceKey(resolved), null, null)

        private fun create(
            context: Context, profile: String, reference: ByteArray, sender: String?,
            resolve: ((WorkoutStore) -> WorkoutStore)?,
        ): ValidatedStoreReference? {
            val installation = runCatching { SyncCompatibility.installation(context) }.getOrNull() ?: return null
            val environment = listOf(
                SyncCompatibility.CONTRACT, installation,
                Locale.getDefault().toLanguageTag(), profile,
            )
                .joinToString("\u0000").toByteArray()
            val cache = File(context.cacheDir, "store-proof-${UUID.nameUUIDFromBytes(profile.toByteArray())}")
            return ValidatedStoreReference(
                cache, digest().digest(environment) + reference, sender, resolve,
            ) {
                requireExerciseMovementPayloads(context, it)
            }
        }
    }

    // Owned exclusively by the store lock. No personal data or model is returned to the caller.
    // A follow-up may reuse only a canonical catalog, never the previous profile's validation.
    internal class Catalog(
        val sender: String, val locale: Locale, val hash: ByteArray, val shared: WorkoutStore,
    )

    internal fun catalog(file: File, store: WorkoutStore): Catalog? {
        val owner = sender ?: return null
        val hash = SharedStoreTransfer.advertisedHash(file) ?: return null
        return Catalog(owner, Locale.getDefault(), hash, store.sharedContentOnly())
    }

    internal fun reuseCatalog(catalog: Catalog, shared: File, personal: File, fingerprint: ByteArray): Boolean {
        if (catalog.sender != sender || catalog.locale != Locale.getDefault() ||
            !catalog.hash.contentEquals(SharedStoreTransfer.advertisedHash(shared))
        ) return false
        // Reconstruct and check the exact full-store SHA for THIS profile before skipping writes.
        val resolved = resolve?.invoke(catalog.shared) ?: return false
        val settings = fromWorkoutStoreToJSON(resolved.personalSettingsOnly()).toByteArray()
        if (!digest().digest(settings).contentEquals(SharedStoreTransfer.advertisedHash(personal))) return false
        validateAssets(resolved.referencedMovementRefs())
        check(fingerprint.contentEquals(fingerprint(shared, personal))) { "Store changed during catalog reuse" }
        remember(fingerprint, resolved)
        return true
    }

    internal fun fingerprint(shared: File, personal: File): ByteArray? {
        val catalog = SharedStoreTransfer.advertisedHash(shared) ?: return null
        val settings = SharedStoreTransfer.advertisedHash(personal) ?: return null
        return fingerprint(catalog, settings)
    }

    internal fun fingerprint(catalog: ByteArray, settings: ByteArray): ByteArray =
        digest().digest(key + catalog + settings)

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
