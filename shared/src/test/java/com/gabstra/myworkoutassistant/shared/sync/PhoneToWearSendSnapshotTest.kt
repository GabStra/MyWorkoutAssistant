package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.profile.ProfileIndex
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.profile.UserProfile
import com.gabstra.myworkoutassistant.shared.withoutCompletedHeartRateSamples
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Producer-bound regressions for [resolvePhoneToWearSendSnapshot].
 *
 * The real transport (`DataLayerSyncUtils.sendAppBackup`) must resolve the destination profile and
 * publish the index from a single `Profiles.index` read, then transmit exactly the snapshot's
 * `payloadJson`/`profileIndexJson`/profile metadata. These tests pin that contract: the artifact is
 * the exact bytes that would be sent, and a later rename/index edit cannot change an already-frozen
 * snapshot.
 */
class PhoneToWearSendSnapshotTest {

    @Test
    fun resolve_bindsArtifactToExactPayloadBytesAndPublishedIndex() {
        val index = indexSnapshot(profileId = PROFILE_ID, profileName = "Alice")
        val backup = backup(profileName = "Alice")

        val snapshot = resolvePhoneToWearSendSnapshot(backup, index)

        assertTrue(snapshot.hasConfirmableIdentity)
        assertNotNull(snapshot.sendArtifact)
        val artifact = snapshot.sendArtifact!!

        // The identity is defined over exactly the bytes the transport sends.
        assertEquals(artifact.payloadJson, snapshot.payloadJson)
        assertEquals(snapshot.payloadJson, fromAppBackupToJSON(backup.withoutCompletedHeartRateSamples()))

        // Metadata is published verbatim from the same snapshot.
        assertEquals(Profiles.indexJson(index), snapshot.profileIndexJson)
        assertEquals(artifact.profileIndexJson, snapshot.profileIndexJson)
        assertEquals(PROFILE_ID, snapshot.profileId)
        assertEquals("Alice", snapshot.profileName)

        // The bytes round-trip to the pinned profile, so the wire body and the start item agree.
        assertEquals("Alice", fromJSONtoAppBackup(snapshot.payloadJson).ProfileName)

        // Identity is the versioned digest of those exact bytes plus the published index.
        assertEquals(
            PhoneToWearSyncPayloadIdentity.payloadIdentity(backup, Profiles.indexJson(index)),
            snapshot.identity,
        )
    }

    @Test
    fun resolve_usesSingleIndexSnapshotSoConcurrentRenameAndIndexChangeCannotDrift() {
        val initialIndex = indexSnapshot(profileId = PROFILE_ID, profileName = "Alice")
        // The worker captured the old name; the live index read is the source of truth.
        val staleBackup = backup(profileName = "StaleName").copy(ProfileId = PROFILE_ID)

        val frozen = resolvePhoneToWearSendSnapshot(staleBackup, initialIndex)
        assertEquals("Alice", frozen.profileName)
        assertEquals("Alice", fromJSONtoAppBackup(frozen.payloadJson).ProfileName)
        val frozenIdentity = frozen.identity
        val frozenIndexJson = frozen.profileIndexJson

        // Concurrent rename + active-profile switch in the live DB after the send snapshot is taken.
        val changedIndex = ProfileIndex(
            activeProfileId = "other",
            profiles = listOf(
                UserProfile(PROFILE_ID, "Bob"),
                UserProfile("other", "Other"),
            ),
        )

        // The already-frozen snapshot keeps its original bytes/metadata and therefore its identity.
        assertEquals("Alice", frozen.profileName)
        assertEquals("Alice", fromJSONtoAppBackup(frozen.payloadJson).ProfileName)
        assertEquals(frozenIndexJson, frozen.profileIndexJson)
        assertEquals(frozenIdentity, frozen.identity)

        // A fresh snapshot from the changed index genuinely differs (no silent equality).
        val afterRename = resolvePhoneToWearSendSnapshot(staleBackup, changedIndex)
        assertEquals("Bob", afterRename.profileName)
        assertEquals("Bob", fromJSONtoAppBackup(afterRename.payloadJson).ProfileName)
        assertNotEquals(frozenIndexJson, afterRename.profileIndexJson)
        assertNotEquals(frozenIdentity, afterRename.identity)
    }

    @Test
    fun resolve_fallsBackConservativelyWhenStoreElidedSoSyncNeverFails() {
        val index = indexSnapshot(profileId = PROFILE_ID, profileName = "Alice")
        val elided = backup(profileName = "Alice").copy(IncludeWorkoutStore = false)

        val snapshot = resolvePhoneToWearSendSnapshot(elided, index)

        // No identity, but the send still happens on the historical payload path.
        assertFalse(snapshot.hasConfirmableIdentity)
        assertNull(snapshot.sendArtifact)
        assertNull(snapshot.identity)
        assertTrue(snapshot.payloadJson.isNotBlank())
        assertEquals(
            fromAppBackupToJSON(elided.withoutCompletedHeartRateSamples()),
            snapshot.payloadJson,
        )
        assertEquals(Profiles.indexJson(index), snapshot.profileIndexJson)
    }

    @Test
    fun resolve_preservesDeletedProfileFailure() {
        val index = indexSnapshot(profileId = PROFILE_ID, profileName = "Alice")

        assertThrows(IllegalStateException::class.java) {
            resolvePhoneToWearSendSnapshot(backup(profileName = "Alice").copy(ProfileId = "missing-profile"), index)
        }
    }

    private fun indexSnapshot(profileId: String, profileName: String): ProfileIndex =
        ProfileIndex(
            activeProfileId = profileId,
            profiles = listOf(UserProfile(profileId, profileName)),
        )

    private fun backup(profileName: String): AppBackup = AppBackup(
        WorkoutStore = WorkoutStore(
            birthDateYear = 1990,
            weightKg = 80.0,
            progressionPercentageAmount = 0.0,
        ),
        WorkoutHistories = emptyList(),
        SetHistories = emptyList(),
        ExerciseInfos = emptyList(),
        WorkoutSchedules = emptyList(),
        WorkoutRecords = emptyList(),
        ExerciseSessionProgressions = emptyList(),
        ErrorLogs = null,
        RestHistories = null,
        ExerciseMovements = null,
        ProfileId = PROFILE_ID,
        ProfileName = profileName,
        IncludeWorkoutStore = true,
    )

    private companion object {
        const val PROFILE_ID = "11111111-1111-1111-1111-111111111111"
    }
}
