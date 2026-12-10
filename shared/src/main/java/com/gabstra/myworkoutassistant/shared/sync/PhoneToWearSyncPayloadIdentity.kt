package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ExerciseMovementBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.decompressToString
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.withoutCompletedHeartRateSamples
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Superset
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.security.MessageDigest
import java.util.Base64

/**
 * Versioned identity of one exact phone -> Wear full-payload send.
 *
 * ## Why this is not a canonical re-projection of the model
 *
 * The previous implementation hashed a *separate* canonical projection of an [AppBackup] that the
 * transport never actually serialized (it re-resolved `ProfileName`, re-stripped completed
 * heart-rate samples and shipped a live, mutable object). It also dropped `ExerciseMovements` and
 * the `profileIndexJson` side channel, so two genuinely different wire payloads could hash equal.
 *
 * This identity is instead defined over the *exact bytes that will be transmitted*:
 *  - [SendArtifact.payloadJson] is the exact decompressed JSON body produced by the same
 *    serializer the transport uses (`fromAppBackupToJSON(backup.withoutCompletedHeartRateSamples())`)
 *    and captured once at freeze time. It already contains every `ExerciseMovements` byte.
 *  - [SendArtifact.profileIndexJson] is the exact `Profiles.exportIndexJson` string carried in the
 *    start DataItem (or `null` when the transport sends no index).
 *
 * Equal identities therefore always imply equal transmitted payload bodies and equal side-channel
 * bytes. There is no normalization that could diverge from the wire because the identity input is
 * the wire artifact itself. The tradeoff is deliberate: a semantically-benign row reordering
 * produces a different identity and can cause one extra resend. It can never cause a missed update.
 *
 * ## Fail-closed validation
 *
 * Before freezing, the artifact is validated so a malformed/ambiguous producer cannot mint an
 * identity that implies data the watch cannot actually apply:
 *  - `IncludeWorkoutStore` must be exactly `true`. `false`/`null`/placeholder payloads are rejected:
 *    an elided artifact is not a full snapshot and must never become a confirmation identity.
 *  - Every movement reference reachable from the sent [WorkoutStore] must be covered by exactly one
 *    [ExerciseMovementBackup] with a well-formed (non-blank) SHA-256 content hash that matches the
 *    movement bytes, and with exactly one unambiguous byte representation. The old "blank hash
 *    accepts anything" storage behaviour is not trusted here.
 *  - Duplicate primary keys (and duplicate `WorkoutRecord.workoutId`, which the watch merge keys
 *    on) are rejected instead of being silently collapsed by a canonicalization pass.
 *
 * ## Caller contract (transport wiring is intentionally not part of this change)
 *
 * The producer must pass the exact [AppBackup] it intends to send and then transmit
 * [SendArtifact.payloadJson]/[SendArtifact.profileIndexJson] verbatim, not a re-serialization.
 * Because the artifact is frozen (an immutable [String] plus a validated movement snapshot), later
 * mutation of the source [AppBackup] can no longer change either the identity or the payload.
 */
object PhoneToWearSyncPayloadIdentity {

    /** Bump when the identity algorithm or the covered artifact changes. */
    const val CANONICAL_VERSION: Int = 2

    const val DIGEST_ALGORITHM: String = "SHA-256"

    private const val IDENTITY_DOMAIN = "phone_to_wear_full_send"

    private val CONTENT_HASH_REGEX = Regex("[0-9a-fA-F]{64}")

    /**
     * A frozen, validated, exact phone -> Wear send. [payloadJson] and [profileIndexJson] are the
     * precise bytes the transport must transmit; [identity] is their versioned digest.
     */
    class SendArtifact internal constructor(
        val payloadJson: String,
        val profileIndexJson: String?,
        val identity: String,
    )

    /**
     * Validate the exact full-payload send for [backup] and freeze its identity.
     *
     * @param backup the exact snapshot that will be sent (must include the store).
     * @param profileIndexJson the exact `Profiles.exportIndexJson` string sent on the start item,
     *   or `null` only when the transport genuinely sends no index (e.g. no `Context`).
     * @throws IllegalArgumentException when the payload is elided, ambiguous, incomplete or
     *   internally inconsistent.
     */
    fun freezeSendArtifact(backup: AppBackup, profileIndexJson: String?): SendArtifact {
        require(backup.IncludeWorkoutStore == true) {
            "Refusing to derive a phone->Wear payload identity from a store-elided backup " +
                "(IncludeWorkoutStore=${backup.IncludeWorkoutStore}). Compute the identity only " +
                "from a full logical snapshot; an elided artifact must never become a " +
                "confirmation identity."
        }
        require(profileIndexJson == null || profileIndexJson.isNotBlank()) {
            "profileIndexJson must be the exact sent index string, or null when no index is sent; " +
                "a blank string is ambiguous."
        }

        validateUniqueRowKeys(backup)
        validateMovementCoverage(backup)

        val payloadJson = fromAppBackupToJSON(backup.withoutCompletedHeartRateSamples())
        require(payloadJson.isNotBlank()) {
            "Serialized phone->Wear payload body must not be blank."
        }
        val identity = computeIdentity(payloadJson, profileIndexJson)
        return SendArtifact(payloadJson, profileIndexJson, identity)
    }

    /** Convenience wrapper returning only the identity string. */
    fun payloadIdentity(backup: AppBackup, profileIndexJson: String?): String =
        freezeSendArtifact(backup, profileIndexJson).identity

    /**
     * `v<version>:<sha256-hex>` identity of a workout store, for store-inclusion/elision decisions.
     *
     * This is intentionally a *separate* canonical projection from [freezeSendArtifact]: the store
     * hash must be stable across DAO row order so an unchanged store is not re-sent. It must never
     * be used as a delivery/confirmation identity because it does not cover the rest of the backup,
     * the movements or the profile-index side channel.
     */
    fun storeHash(store: WorkoutStore): String =
        versionedDigest(CanonicalSyncJson.write(store))

    private fun validateUniqueRowKeys(backup: AppBackup) {
        requireUnique(backup.WorkoutHistories.map { history -> history.id }, "WorkoutHistories.id")
        requireUnique(backup.SetHistories.map { history -> history.id }, "SetHistories.id")
        requireUnique(backup.ExerciseInfos.map { info -> info.id }, "ExerciseInfos.id")
        requireUnique(backup.WorkoutSchedules.map { schedule -> schedule.id }, "WorkoutSchedules.id")
        requireUnique(backup.WorkoutRecords.map { record -> record.id }, "WorkoutRecords.id")
        // The watch merge is keyed by workoutId, so duplicate workoutIds are genuinely ambiguous:
        // only one survives and which one would depend on input order. Reject instead of guessing.
        requireUnique(backup.WorkoutRecords.map { record -> record.workoutId }, "WorkoutRecords.workoutId")
        requireUnique(
            backup.ExerciseSessionProgressions.map { progression -> progression.id },
            "ExerciseSessionProgressions.id",
        )
        backup.ErrorLogs?.let { logs -> requireUnique(logs.map { log -> log.id }, "ErrorLogs.id") }
        backup.RestHistories?.let { rests -> requireUnique(rests.map { rest -> rest.id }, "RestHistories.id") }
    }

    private fun <T> requireUnique(values: List<T>, label: String) {
        val seen = HashSet<T>(values.size)
        for (value in values) {
            require(seen.add(value)) { "Ambiguous payload: $label contains a duplicate key: $value" }
        }
    }

    private fun validateMovementCoverage(backup: AppBackup) {
        val requiredRefs = referencedMovementRefs(backup.WorkoutStore)
        val requiredByMovementId = LinkedHashMap<String, ExerciseMovementRef>()
        for (ref in requiredRefs) {
            require(ref.movementId.isNotBlank()) {
                "Workout store references a movement with a blank movementId."
            }
            require(ExerciseMovementRef.supports(ref)) {
                "Unsupported movement format '${ref.format}' for movementId=${ref.movementId}."
            }
            requireWellFormedContentHash(ref.contentHash, "workout store reference ${ref.movementId}")
            val existing = requiredByMovementId.putIfAbsent(ref.movementId, ref)
            if (existing != null) {
                require(
                    existing.format == ref.format &&
                        existing.contentHash.equals(ref.contentHash, ignoreCase = true)
                ) {
                    "Conflicting movement references for movementId=${ref.movementId}: the store " +
                        "references more than one content hash for a single movement file."
                }
            }
        }

        val movements = backup.ExerciseMovements
        movements?.forEach { movement -> validateMovementBackup(movement) }
        ensureUniqueMovementIds(movements)

        if (requiredRefs.isEmpty()) {
            return
        }
        val requiredMovements = movements ?: throw IllegalArgumentException(
            "Full payload references ${requiredByMovementId.size} movement(s) but ExerciseMovements " +
                "is null. A full snapshot must carry every movement byte the watch will need."
        )
        require(requiredMovements.isNotEmpty()) {
            "Full payload references movements but ExerciseMovements is empty."
        }
        val providedByMovementId =
            requiredMovements.associateBy { movement -> movement.movementRef.movementId }
        val uncovered = requiredByMovementId.values.filter { required ->
            val provided = providedByMovementId[required.movementId]
            provided == null ||
                provided.movementRef.format != required.format ||
                !provided.movementRef.contentHash.equals(required.contentHash, ignoreCase = true)
        }.map { ref -> ref.movementId }
        require(uncovered.isEmpty()) {
            "ExerciseMovements is incomplete or inconsistent for movementId(s): " +
                uncovered.distinct().joinToString()
        }
    }

    private fun ensureUniqueMovementIds(movements: List<ExerciseMovementBackup>?) {
        if (movements == null) {
            return
        }
        requireUnique(movements.map { movement -> movement.movementRef.movementId }, "ExerciseMovements.movementId")
    }

    private fun validateMovementBackup(movement: ExerciseMovementBackup) {
        val ref = movement.movementRef
        require(ref.movementId.isNotBlank()) { "Exercise movement reference has a blank movementId." }
        require(ExerciseMovementRef.supports(ref)) {
            "Unsupported movement format '${ref.format}' for movementId=${ref.movementId}."
        }
        requireWellFormedContentHash(ref.contentHash, "movement ${ref.movementId}")

        val hasInlineJson = movement.json != null
        val hasCompressedBase64 = movement.compressedJsonBase64 != null
        require(hasInlineJson != hasCompressedBase64) {
            "Ambiguous movement payload for movementId=${ref.movementId}: exactly one of " +
                "json/compressedJsonBase64 must be present."
        }

        val resolvedJson = if (hasCompressedBase64) {
            require(movement.compression == ExerciseMovementBackup.COMPRESSION_GZIP_BASE64) {
                "Movement ${ref.movementId} is base64 encoded but compression is " +
                    "'${movement.compression}', not ${ExerciseMovementBackup.COMPRESSION_GZIP_BASE64}."
            }
            val encoded = movement.compressedJsonBase64!!.takeIf { it.isNotBlank() }
                ?: throw IllegalArgumentException(
                    "Movement ${ref.movementId} has a blank compressedJsonBase64."
                )
            val bytes = try {
                Base64.getDecoder().decode(encoded)
            } catch (exception: IllegalArgumentException) {
                throw IllegalArgumentException(
                    "Movement ${ref.movementId} compressedJsonBase64 is not valid base64.",
                    exception,
                )
            }
            try {
                decompressToString(bytes)
            } catch (exception: RuntimeException) {
                throw IllegalArgumentException(
                    "Movement ${ref.movementId} compressedJsonBase64 is not valid gzip.",
                    exception,
                )
            }
        } else {
            movement.json!!
        }
        require(resolvedJson.isNotBlank()) { "Movement ${ref.movementId} payload is blank." }

        if (ref.format == com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementBundleCodec.FORMAT) {
            com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementBundleCodec.decode(resolvedJson)
        }
        val actualHash = ExerciseMovementRef.contentHashFor(resolvedJson)
        require(actualHash.equals(ref.contentHash, ignoreCase = true)) {
            "Movement ${ref.movementId} contentHash does not match its bytes."
        }
    }

    private fun requireWellFormedContentHash(contentHash: String, subject: String) {
        require(CONTENT_HASH_REGEX.matches(contentHash)) {
            "Blank or malformed movement contentHash for $subject: '$contentHash'. A missing hash " +
                "would let arbitrary movement bytes pass the watch's storage check."
        }
    }

    private fun referencedMovementRefs(store: WorkoutStore): List<ExerciseMovementRef> {
        val refs = ArrayList<ExerciseMovementRef>()
        store.exerciseDefinitions.forEach { definition -> definition.movementRef?.let(refs::add) }
        store.workouts.forEach { workout ->
            workout.workoutComponents.forEach { component ->
                when (component) {
                    is Exercise -> component.movementRef?.let(refs::add)
                    is Superset -> component.exercises.forEach { exercise ->
                        exercise.movementRef?.let(refs::add)
                    }
                    else -> Unit
                }
            }
        }
        return refs
    }

    private fun computeIdentity(payloadJson: String, profileIndexJson: String?): String {
        val buffer = ByteArrayOutputStream()
        DataOutputStream(buffer).use { out ->
            out.writeUTF(IDENTITY_DOMAIN)
            out.writeInt(CANONICAL_VERSION)
            writeLengthPrefixed(out, payloadJson.toByteArray(Charsets.UTF_8))
            if (profileIndexJson == null) {
                out.writeByte(0)
            } else {
                out.writeByte(1)
                writeLengthPrefixed(out, profileIndexJson.toByteArray(Charsets.UTF_8))
            }
        }
        val hash = MessageDigest.getInstance(DIGEST_ALGORITHM).digest(buffer.toByteArray())
        return "v$CANONICAL_VERSION:" + hash.joinToString(separator = "") { byte -> "%02x".format(byte) }
    }

    private fun writeLengthPrefixed(out: DataOutputStream, bytes: ByteArray) {
        out.writeInt(bytes.size)
        out.write(bytes)
    }

    private fun versionedDigest(canonicalText: String): String {
        val hash = MessageDigest.getInstance(DIGEST_ALGORITHM).digest(canonicalText.toByteArray(Charsets.UTF_8))
        return "v$CANONICAL_VERSION:" + hash.joinToString(separator = "") { byte -> "%02x".format(byte) }
    }
}
