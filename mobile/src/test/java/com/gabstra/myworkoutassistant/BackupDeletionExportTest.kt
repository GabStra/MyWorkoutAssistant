package com.gabstra.myworkoutassistant

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDeletion
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.fromAppBackupToJSON
import com.gabstra.myworkoutassistant.shared.fromJSONtoAppBackup
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
class BackupDeletionExportTest {
    @Test
    fun fullExportUsesEachProfileOwner() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val otherId = "second"
        Profiles.ensureProfile(context, otherId, "Second")
        Profiles.setActiveProfile(context, otherId)
        try {
            WorkoutStoreRepository(Profiles.directory(context, otherId), context.filesDir)
                .saveWorkoutStore(WorkoutStore(birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 0.0))
            val full = requireNotNull(createFullBackupMetadata(context))
            assertEquals(otherId, full.activeProfileId)
            assertEquals(2, full.profiles.size)
            full.profiles.forEach { profile ->
                assertEquals(profile.profileId, profile.backup.ProfileId)
                assertEquals(profile.profileName, profile.backup.ProfileName)
            }
        } finally {
            AppDatabase.closeInstance()
        }
    }

    @Test
    fun tombstoneOnlyProfileIsExportedAndSurvivesSerialization() = runBlocking {
        val db = Room.inMemoryDatabaseBuilder(
            ApplicationProvider.getApplicationContext<Context>(), AppDatabase::class.java,
        ).allowMainThreadQueries().build()
        try {
            val id = UUID.randomUUID()
            db.workoutHistoryDao().insertDeletionTombstones(listOf(WorkoutHistoryDeletion(id)))
            val store = WorkoutStore(birthDateYear = 1990, weightKg = 80.0, progressionPercentageAmount = 0.0)
            val backup = requireNotNull(createAppBackup(store, db, throwOnError = true))
            val restored = fromJSONtoAppBackup(fromAppBackupToJSON(backup))
            assertEquals(listOf(id), restored.PhoneDeletedHistoryIds)
        } finally {
            db.close()
        }
    }
}
