package com.gabstra.myworkoutassistant

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutHistoryDeletion
import com.gabstra.myworkoutassistant.shared.WorkoutStore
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
