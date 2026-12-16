package com.gabstra.myworkoutassistant.sync

import android.content.Context
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

private const val STATE_VERSION = 1
private const val TEMP_FILE_SUFFIX = ".tmp"
private const val MAX_IDENTITY_LENGTH = 256
private const val MAX_DIGEST_LENGTH = 128

private const val KEY_VERSION = "v"
private const val KEY_NODES = "nodes"
private const val KEY_INSTALL_ID = "installId"
private const val KEY_PROFILES = "profiles"
private const val KEY_PAYLOAD_DIGEST = "payloadDigest"
private const val KEY_GENERATION = "generation"
private const val KEY_CONFIRMED_AT_MS = "confirmedAtMs"

/**
 * The result a watch reports for one profile payload it received. Only [APPLIED] and
 * [ALREADY_APPLIED] are explicit statements that the payload is on the watch; the other outcomes
 * must never become a durable confirmation.
 */
internal enum class WatchSyncOutcome {
    APPLIED,
    ALREADY_APPLIED,
    NEED_FULL,
    FAILED;

    val confirmsAppliedPayload: Boolean
        get() = this == APPLIED || this == ALREADY_APPLIED
}

/**
 * A watch -> phone attestation that one exact payload snapshot was applied.
 *
 * [payloadDigest] and [generation] identify the immutable payload snapshot; together with
 * [nodeId], [installId] and [profileId] they form the identity a confirmation is keyed by. A
 * receipt only describes the payload it names, so a receipt for another digest or generation can
 * never confirm the snapshot the phone is about to skip.
 */
internal data class WatchSyncReceipt(
    val nodeId: String,
    val installId: String,
    val profileId: String,
    val payloadDigest: String,
    val generation: Long,
    val outcome: WatchSyncOutcome,
    val appliedAtMs: Long = 0L,
)

/**
 * Durable, phone-side confirmation state for incremental profile sync.
 *
 * A confirmation means: this watch install reported an explicit successful receipt for this exact
 * payload snapshot (node + install + profile + digest + generation). The store deliberately has no
 * "sent" or "requested" bookkeeping, so it can never be optimistic: nothing becomes confirmed
 * unless [acceptReceipt] validated an explicit applied receipt and its write committed.
 *
 * Safety properties enforced here:
 * - Exact-match lookups. [isConfirmed] is true only for the exact five-part identity above.
 * - New watch install invalidates old state. A receipt carrying a different install id for a node
 *   drops every confirmation recorded for the previous install before recording.
 * - No downgrade. A receipt older than the recorded generation, or an ambiguous same-generation
 *   conflict, is rejected instead of overwriting a newer confirmation.
 * - Conservative reads. An absent, unreadable, corrupt or unknown-schema file is treated as "no
 *   confirmations" (which forces a full sync) instead of guessing.
 * - Atomic, serialized persistence. Writes go to a sibling temp file, are fsynced and renamed over
 *   the state file under a process-wide lock, so readers never observe a partial file.
 * - Failed writes never confirm. The write result is the method result; on failure no confirmation
 *   is reported and the previous file is left in place.
 *
 * The file contains only opaque ids, digests, generations and timestamps. Payload contents are
 * never stored, and this class performs no logging.
 */
internal class ProfileSyncConfirmationStore(
    private val stateFile: File,
    private val now: () -> Long = System::currentTimeMillis,
) {
    /**
     * @return true only when this exact snapshot was durably confirmed for [nodeId]'s current
     *   [installId]. Any mismatch (including a different install) is unconfirmed.
     */
    fun isConfirmed(
        nodeId: String,
        installId: String,
        profileId: String,
        payloadDigest: String,
        generation: Long,
    ): Boolean {
        if (!identityIsValid(nodeId, installId, profileId, payloadDigest, generation)) return false
        return synchronized(lock) {
            val state = load()
            val node = state.nodes[nodeId] ?: return@synchronized false
            if (node.installId != installId) return@synchronized false
            val confirmation = node.profiles[profileId] ?: return@synchronized false
            confirmation.payloadDigest == payloadDigest && confirmation.generation == generation
        }
    }

    /**
     * Content-only lookup used to decide whether a profile must be transferred again.
     *
     * Unlike [isConfirmed] this ignores the capture generation: the digest is already derived from
     * the complete payload content (see [com.gabstra.myworkoutassistant.shared.sync.PhoneToWearContentDigest]),
     * so an equal digest for the same node/install/profile provably names the same logical payload.
     * Any mismatch — including a different install after a watch reset/reinstall — is unconfirmed.
     */
    fun isContentConfirmed(
        nodeId: String,
        installId: String,
        profileId: String,
        payloadDigest: String,
    ): Boolean {
        if (!contentIdentityIsValid(nodeId, installId, profileId, payloadDigest)) return false
        return synchronized(lock) {
            val state = load()
            val node = state.nodes[nodeId] ?: return@synchronized false
            if (node.installId != installId) return@synchronized false
            val confirmation = node.profiles[profileId] ?: return@synchronized false
            confirmation.payloadDigest == payloadDigest
        }
    }

    /** A partial application revokes older proof, but cannot undo a newer receipt. */
    fun invalidateThroughGeneration(nodeId: String, installId: String, profileId: String, generation: Long): Boolean {
        if (!fieldIsValid(nodeId, MAX_IDENTITY_LENGTH) || !fieldIsValid(installId, MAX_IDENTITY_LENGTH) ||
            !fieldIsValid(profileId, MAX_IDENTITY_LENGTH) || generation < 0L) return false
        return synchronized(lock) {
            val state = load()
            val node = state.nodes[nodeId] ?: return@synchronized false
            if (node.installId != installId) return@synchronized false
            val existing = node.profiles[profileId] ?: return@synchronized true
            if (existing.generation > generation) return@synchronized false
            val profiles = LinkedHashMap(node.profiles).apply { remove(profileId) }
            val nodes = LinkedHashMap(state.nodes).apply { put(nodeId, node.copy(profiles = profiles)) }
            persist(PersistedState(nodes = nodes))
        }
    }

    /**
     * Records a watch receipt as a durable confirmation.
     *
     * @return true only when the exact snapshot is now durably confirmed. Structurally invalid
     *   receipts, non-success outcomes, stale/conflicting generations and failed writes all return
     *   false and leave the previous state untouched.
     */
    fun acceptReceipt(receipt: WatchSyncReceipt): Boolean {
        if (!receipt.isStructurallyValid() || !receipt.outcome.confirmsAppliedPayload) return false
        return synchronized(lock) {
            val state = load()
            val recordedNode = state.nodes[receipt.nodeId]
            // A different install id means the watch was reset/reinstalled: its old confirmations
            // describe data that no longer exists on that install.
            val node = if (recordedNode != null && recordedNode.installId == receipt.installId) {
                recordedNode
            } else {
                PersistedNode(installId = receipt.installId)
            }
            val previous = node.profiles[receipt.profileId]
            when {
                previous == null -> Unit
                previous.payloadDigest == receipt.payloadDigest &&
                    previous.generation == receipt.generation -> return@synchronized true
                previous.generation >= receipt.generation -> return@synchronized false
            }
            val updatedProfiles = LinkedHashMap(node.profiles)
            updatedProfiles[receipt.profileId] = PersistedConfirmation(
                payloadDigest = receipt.payloadDigest,
                generation = receipt.generation,
                confirmedAtMs = receipt.appliedAtMs.takeIf { it > 0L } ?: now(),
            )
            val updatedNodes = LinkedHashMap(state.nodes)
            updatedNodes[receipt.nodeId] = node.copy(profiles = updatedProfiles)
            persist(PersistedState(nodes = updatedNodes))
        }
    }

    private fun load(): PersistedState {
        if (!stateFile.isFile) return EMPTY_STATE
        val raw = try {
            stateFile.readText()
        } catch (exception: IOException) {
            return EMPTY_STATE
        } catch (exception: SecurityException) {
            return EMPTY_STATE
        }
        return decode(raw) ?: EMPTY_STATE
    }

    /** Returns null for any unreadable/incompatible document so the caller can fall back safely. */
    private fun decode(raw: String): PersistedState? {
        return try {
            val root = JSONObject(raw)
            if (root.optInt(KEY_VERSION, -1) != STATE_VERSION) return null
            val nodesJson = root.optJSONObject(KEY_NODES) ?: return null
            val nodes = LinkedHashMap<String, PersistedNode>()
            val nodeIds = nodesJson.keys()
            while (nodeIds.hasNext()) {
                val nodeId = nodeIds.next()
                if (!fieldIsValid(nodeId, MAX_IDENTITY_LENGTH)) return null
                val nodeJson = nodesJson.optJSONObject(nodeId) ?: return null
                val installId = nodeJson.optString(KEY_INSTALL_ID, "")
                if (!fieldIsValid(installId, MAX_IDENTITY_LENGTH)) return null
                val profilesJson = nodeJson.optJSONObject(KEY_PROFILES) ?: return null
                val profiles = LinkedHashMap<String, PersistedConfirmation>()
                val profileIds = profilesJson.keys()
                while (profileIds.hasNext()) {
                    val profileId = profileIds.next()
                    if (!fieldIsValid(profileId, MAX_IDENTITY_LENGTH)) return null
                    val confirmationJson = profilesJson.optJSONObject(profileId) ?: return null
                    val payloadDigest = confirmationJson.optString(KEY_PAYLOAD_DIGEST, "")
                    if (!fieldIsValid(payloadDigest, MAX_DIGEST_LENGTH)) return null
                    val generation = confirmationJson.optLong(KEY_GENERATION, -1L)
                    if (generation < 0L) return null
                    profiles[profileId] = PersistedConfirmation(
                        payloadDigest = payloadDigest,
                        generation = generation,
                        confirmedAtMs = confirmationJson.optLong(KEY_CONFIRMED_AT_MS, 0L),
                    )
                }
                nodes[nodeId] = PersistedNode(installId = installId, profiles = profiles)
            }
            PersistedState(nodes = nodes)
        } catch (exception: JSONException) {
            null
        }
    }

    /**
     * @return true only when [state] is durably on disk. No in-memory view is mutated, so a failed
     *   write cannot leave a confirmation that a later read would report.
     */
    private fun persist(state: PersistedState): Boolean {
        val parent = stateFile.parentFile ?: return false
        val temporary = File(parent, stateFile.name + TEMP_FILE_SUFFIX)
        return try {
            if (!parent.exists() && !parent.mkdirs()) return false
            val bytes = encode(state).toByteArray(Charsets.UTF_8)
            FileOutputStream(temporary).use { output ->
                output.write(bytes)
                output.fd.sync()
            }
            if (temporary.renameTo(stateFile)) return true
            // Some filesystems cannot replace an existing file via rename; fall back to a delete
            // first. A missing file reads as "unconfirmed", which is the safe direction.
            if (stateFile.exists() && !stateFile.delete()) {
                temporary.delete()
                return false
            }
            if (temporary.renameTo(stateFile)) {
                true
            } else {
                temporary.delete()
                false
            }
        } catch (exception: IOException) {
            temporary.delete()
            false
        } catch (exception: JSONException) {
            temporary.delete()
            false
        } catch (exception: SecurityException) {
            temporary.delete()
            false
        }
    }

    private fun encode(state: PersistedState): String {
        val root = JSONObject()
        root.put(KEY_VERSION, STATE_VERSION)
        val nodesJson = JSONObject()
        state.nodes.forEach { (nodeId, node) ->
            val profilesJson = JSONObject()
            node.profiles.forEach { (profileId, confirmation) ->
                profilesJson.put(
                    profileId,
                    JSONObject()
                        .put(KEY_PAYLOAD_DIGEST, confirmation.payloadDigest)
                        .put(KEY_GENERATION, confirmation.generation)
                        .put(KEY_CONFIRMED_AT_MS, confirmation.confirmedAtMs),
                )
            }
            nodesJson.put(
                nodeId,
                JSONObject()
                    .put(KEY_INSTALL_ID, node.installId)
                    .put(KEY_PROFILES, profilesJson),
            )
        }
        root.put(KEY_NODES, nodesJson)
        return root.toString()
    }

    private data class PersistedState(val nodes: Map<String, PersistedNode>)

    private data class PersistedNode(
        val installId: String,
        val profiles: Map<String, PersistedConfirmation> = emptyMap(),
    )

    private data class PersistedConfirmation(
        val payloadDigest: String,
        val generation: Long,
        val confirmedAtMs: Long,
    )

    companion object {
        internal const val STATE_FILE_NAME = "profile_sync_confirmations.json"

        private const val STATE_DIRECTORY = "sync"

        private val EMPTY_STATE = PersistedState(nodes = emptyMap())

        /** Serializes read/modify/write cycles across every store instance in this process. */
        private val lock = Any()

        /** Canonical location for the phone-wide confirmation state. */
        fun forContext(context: Context): ProfileSyncConfirmationStore =
            ProfileSyncConfirmationStore(
                File(File(context.applicationContext.filesDir, STATE_DIRECTORY), STATE_FILE_NAME),
            )
    }
}

private fun fieldIsValid(value: String, maxLength: Int): Boolean =
    value.isNotBlank() && value.length <= maxLength

private fun identityIsValid(
    nodeId: String,
    installId: String,
    profileId: String,
    payloadDigest: String,
    generation: Long,
): Boolean = fieldIsValid(nodeId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(installId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(profileId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(payloadDigest, MAX_DIGEST_LENGTH) &&
    generation >= 0L

private fun contentIdentityIsValid(
    nodeId: String,
    installId: String,
    profileId: String,
    payloadDigest: String,
): Boolean = fieldIsValid(nodeId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(installId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(profileId, MAX_IDENTITY_LENGTH) &&
    fieldIsValid(payloadDigest, MAX_DIGEST_LENGTH)

private fun WatchSyncReceipt.isStructurallyValid(): Boolean = identityIsValid(
    nodeId = nodeId,
    installId = installId,
    profileId = profileId,
    payloadDigest = payloadDigest,
    generation = generation,
)
