package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.profile.ProfileIndex
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.withoutCompletedHeartRateSamples

/**
 * One immutable phone -> Wear full-backup send, resolved and serialized exactly once.
 *
 * The real transport must publish exactly [payloadJson], [profileIndexJson], [profileId] and
 * [profileName] from this snapshot. Because every field is captured in a single pass from the same
 * [AppBackup] and profile-index read, a later profile rename, active-profile switch or index rewrite
 * cannot make the start item, the chunk metadata or the payload bytes disagree with each other.
 *
 * [sendArtifact] is the exact-bytes identity when it could be formed, or `null` when it could not
 * (for example an elided store, a legacy/partial import the helper rejects, or a missing movement).
 * A `null` artifact is deliberately **not** an error: the send still happens on the historical,
 * unmodified payload path. Callers must never skip a profile or record confirmation based on a null
 * artifact, and must never treat a null artifact as "nothing to send".
 */
class PhoneToWearSendSnapshot internal constructor(
    /** Exact JSON body (already `withoutCompletedHeartRateSamples`) that must be transmitted. */
    val payloadJson: String,
    /** Exact profile-index JSON published on the start item, or `null` when none is sent. */
    val profileIndexJson: String?,
    /** Destination profile id pinned on the sync request / start item / chunks. */
    val profileId: String?,
    /** Destination profile name pinned on the sync request / start item / chunks. */
    val profileName: String?,
    /** Frozen identity of the exact bytes above, or `null` when the optional identity is unavailable. */
    val sendArtifact: PhoneToWearSyncPayloadIdentity.SendArtifact?,
    /** Human-readable reason the identity is unavailable; `null` when [sendArtifact] is present. */
    val identityUnavailableReason: String?,
) {
    /** `v<version>:<sha256>` when the identity could be formed, else `null`. */
    val identity: String? get() = sendArtifact?.identity

    /** True only when an exact-bytes identity was frozen; false means "send, but do not confirm". */
    val hasConfirmableIdentity: Boolean get() = sendArtifact != null
}

/**
 * Resolves the destination profile and index from a single [indexSnapshot] read, then serializes
 * and freezes the exact send.
 *
 * Prefer this over reading `Profiles.profiles`/`Profiles.exportIndexJson` separately: both the
 * pinned profile name and the published index bytes come from the same [ProfileIndex], so a rename
 * or index edit racing the send cannot split the metadata from the payload identity.
 *
 * @throws IllegalStateException when [AppBackup.ProfileId] names a profile that no longer exists in
 *   [indexSnapshot]. This preserves the existing "cannot send for a deleted profile" behaviour.
 */
fun resolvePhoneToWearSendSnapshot(
    appBackup: AppBackup,
    indexSnapshot: ProfileIndex?,
): PhoneToWearSendSnapshot {
    val profileIndexJson = indexSnapshot?.let { Profiles.indexJson(it) }
    val backupToSend = if (appBackup.ProfileId != null && indexSnapshot != null) {
        val targetProfile = indexSnapshot.profiles.firstOrNull { it.id == appBackup.ProfileId }
            ?: error("Cannot send backup for deleted phone profile ${appBackup.ProfileId}")
        appBackup.copy(ProfileName = targetProfile.name)
    } else {
        appBackup
    }
    return freezePhoneToWearSendSnapshot(backupToSend, profileIndexJson)
}

/**
 * Serializes [appBackup] once (exactly as the transport always did) and, when possible, freezes the
 * matching exact-bytes identity over the same [profileIndexJson] that will be published.
 *
 * Identity formation is best-effort by design: any failure to validate the optional identity is
 * swallowed so that a sync is never failed merely because the optional identity cannot be formed.
 * In that case [PhoneToWearSendSnapshot.payloadJson] is the unmodified historical serialization and
 * [PhoneToWearSendSnapshot.sendArtifact] is `null`.
 */
fun freezePhoneToWearSendSnapshot(
    appBackup: AppBackup,
    profileIndexJson: String?,
): PhoneToWearSendSnapshot {
    val artifact = try {
        PhoneToWearSyncPayloadIdentity.freezeSendArtifact(appBackup, profileIndexJson)
    } catch (exception: Exception) {
        null
    }
    val exactPayloadJson = artifact?.payloadJson
        ?: fromAppBackupToJSON(appBackup.withoutCompletedHeartRateSamples())
    return PhoneToWearSendSnapshot(
        payloadJson = exactPayloadJson,
        profileIndexJson = profileIndexJson,
        profileId = appBackup.ProfileId,
        profileName = appBackup.ProfileName,
        sendArtifact = artifact,
        identityUnavailableReason = if (artifact == null) "identity unavailable" else null,
    )
}