package com.gabstra.myworkoutassistant.sync

import android.app.Application
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.CompletionSyncJournal
import com.gabstra.myworkoutassistant.shared.IncomingSyncFence
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import com.gabstra.myworkoutassistant.shared.sync.SharedStoreTransfer
import com.gabstra.myworkoutassistant.shared.sync.ValidatedStoreReference
import java.util.UUID
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class StoreReferenceGuardTest {
    @Test fun postUpdateProofRequiresBothCanonicalFilesAndExactIncomingStore() {
        val app = RuntimeEnvironment.getApplication()
        val profile = UUID.randomUUID().toString()
        val directory = Profiles.directory(app, profile).apply { mkdirs() }
        val repo = WorkoutStoreRepository(directory, app.filesDir)
        val store = WorkoutStore(birthDateYear = 1990, weightKg = 72.0, progressionPercentageAmount = 2.0)
        repo.saveWorkoutStore(store)
        val backup = AppBackup(
            store, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(),
            ProfileId = profile, SyncSenderId = "phone", SyncGeneration = 4,
        )
        val shared = WorkoutStoreRepository.sharedFile(app)
        val offer = requireNotNull(SharedStoreTransfer.advertisedHash(shared))
        val json = fromAppBackupToJSON(backup)
        val packet = requireNotNull(SharedStoreTransfer.encode(json, store, fromJSONtoAppBackup(json).WorkoutStore, offer))
        val body = SharedStoreTransfer.open(packet.inputStream())
        val wire = body.readBackup()
        fun reference(incoming: AppBackup = wire) = ValidatedStoreReference.prepare(
            app, body, incoming, IncomingSyncFence(sender = "phone", generation = 3), emptyList(), false,
        )
        WorkoutStoreRepository.prepareSyncStores(app, listOf(profile))
        assertTrue(repo.applySyncSnapshot(reference()) { error("decoded the catalog again") })
        assertFalse(repo.applySyncSnapshot(reference(wire.copy(WorkoutStore = wire.WorkoutStore.copy(weightKg = 55.0)))) { null })
        repo.savePersonalSettings(store.copy(weightKg = 67.0))
        assertFalse(repo.applySyncSnapshot(reference()) { null })
        repo.savePersonalSettings(store)
        shared.appendText(" ")
        val before = shared.readBytes()
        WorkoutStoreRepository.prepareSyncStores(app, listOf(profile))
        assertTrue(before.contentEquals(shared.readBytes()))
        assertFalse(repo.applySyncSnapshot(reference()) { null })
    }

    @Test fun warmReferenceStillRequiresCurrentSenderNewGenerationAndNoJournal() {
        val context = RuntimeEnvironment.getApplication()
        val profile = UUID.randomUUID().toString()
        val repo = WorkoutStoreRepository(context.filesDir.resolve(profile).apply { mkdirs() }, context.filesDir)
        val store = WorkoutStore(birthDateYear = 1990, weightKg = 72.0, progressionPercentageAmount = 2.0)
        repo.saveWorkoutStore(store)
        val backup = AppBackup(
            store, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList(),
            ProfileId = profile, SyncSenderId = "phone", SyncGeneration = 4,
        )
        val offer = requireNotNull(SharedStoreTransfer.advertisedHash(WorkoutStoreRepository.sharedFile(context)))
        val json = fromAppBackupToJSON(backup)
        val bytes = requireNotNull(SharedStoreTransfer.encode(json, store, fromJSONtoAppBackup(json).WorkoutStore, offer))
        val body = SharedStoreTransfer.open(bytes.inputStream())
        val partial = body.gzip.bufferedReader().use { fromJSONtoAppBackup(it) }
        val previous = IncomingSyncFence(sender = "phone", generation = 3)
        fun prepare(
            payload: AppBackup = partial, journal: List<CompletionSyncJournal> = emptyList(), retired: Boolean = false,
        ) = ValidatedStoreReference.prepare(context, body, payload, previous, journal, retired)

        assertFalse(repo.applySyncSnapshot(prepare(), hasFollowUp = true) { body.resolve(it, partial.WorkoutStore) })
        val otherId = UUID.randomUUID().toString()
        val other = WorkoutStoreRepository(context.filesDir.resolve(otherId).apply { mkdirs() }, context.filesDir)
        val otherStore = store.copy(weightKg = 63.0)
        other.saveWorkoutStore(otherStore)
        val otherJson = fromAppBackupToJSON(backup.copy(ProfileId = otherId, WorkoutStore = otherStore))
        val otherBody = SharedStoreTransfer.open(requireNotNull(SharedStoreTransfer.encode(
            otherJson, otherStore, fromJSONtoAppBackup(otherJson).WorkoutStore, offer,
        )).inputStream())
        val otherBackup = otherBody.readBackup()
        val ref = ValidatedStoreReference.prepare(context, otherBody, otherBackup, previous, emptyList(), false)
        assertTrue(other.applySyncSnapshot(ref) { error("reparsed identical catalog") })
        assertTrue(other.getWorkoutStore().weightKg == 63.0)
        other.savePersonalSettings(otherStore.copy(weightKg = 64.0))
        assertFalse(other.applySyncSnapshot(ref) { null })
        assertTrue(repo.applySyncSnapshot(prepare()) { error("Expected validated reference") })
        assertNull(prepare(partial.copy(SyncSenderId = "replacement")))
        assertNull(prepare(journal = listOf(CompletionSyncJournal(UUID.randomUUID(), "{}"))))
        assertThrows(IllegalStateException::class.java) { prepare(retired = true) }
        assertThrows(IllegalStateException::class.java) { prepare(partial.copy(SyncGeneration = 3)) }
        assertFalse(repo.applySyncSnapshot(prepare(partial.copy(WorkoutStore = partial.WorkoutStore.copy(weightKg = 74.0)))) { null })
    }
}
