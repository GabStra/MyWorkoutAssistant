package com.gabstra.myworkoutassistant.sync

import android.app.Application
import com.gabstra.myworkoutassistant.shared.AppBackup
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

        assertFalse(repo.applySyncSnapshot(prepare()) { body.resolve(it, partial.WorkoutStore) })
        assertTrue(repo.applySyncSnapshot(prepare()) { error("Expected validated reference") })
        assertNull(prepare(partial.copy(SyncSenderId = "replacement")))
        assertNull(prepare(journal = listOf(CompletionSyncJournal(UUID.randomUUID(), "{}"))))
        assertThrows(IllegalStateException::class.java) { prepare(retired = true) }
        assertThrows(IllegalStateException::class.java) { prepare(partial.copy(SyncGeneration = 3)) }
        assertFalse(repo.applySyncSnapshot(prepare(partial.copy(WorkoutStore = partial.WorkoutStore.copy(weightKg = 74.0)))) { null })
    }
}
