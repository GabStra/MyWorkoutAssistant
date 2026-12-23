package com.gabstra.myworkoutassistant.shared

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import com.gabstra.myworkoutassistant.shared.setdata.WeightSetData
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [30])
class CompletionRecoveryMigrationTest {
    private val addedColumns = setOf(
        "completionSessionStart", "cyclingPowerSamples", "recordedWorkoutName",
        "recordedPrescriptionLabel", "recordedPrescriptionOrdinal",
    )

    @Test
    fun migrationPreservesHistoryAndCreatesLocalIntentTable() = runBlocking {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val name = "cr-${UUID.randomUUID().toString().take(8)}.db"
        val historyId = UUID.randomUUID()
        val setId = UUID.randomUUID()
        try {
            val initial = Room.databaseBuilder(context, AppDatabase::class.java, name).allowMainThreadQueries().build()
            initial.workoutHistoryDao().insert(WorkoutHistory(
                id = historyId, workoutId = UUID.randomUUID(), date = LocalDate.of(2026, 1, 1),
                time = LocalTime.NOON, startTime = LocalDateTime.of(2026, 1, 1, 12, 0),
                duration = 100, heartBeatRecords = emptyList(), isDone = true,
                hasBeenSentToHealth = false, globalId = UUID.randomUUID()
            ))
            initial.setHistoryDao().insert(SetHistory(
                id = setId, workoutHistoryId = historyId, setId = UUID.randomUUID(), order = 0u,
                startTime = null, endTime = null, setData = WeightSetData(8, 40.0, 320.0), skipped = false
            ))
            initial.close()
            val raw = SQLiteDatabase.openDatabase(context.getDatabasePath(name).path, null, SQLiteDatabase.OPEN_READWRITE)
            raw.execSQL("DROP TABLE completion_recovery")
            raw.execSQL("DROP TABLE completion_sync_journal")
            raw.execSQL("DROP TABLE incoming_sync_fence")
            raw.execSQL("DROP TABLE retired_sync_sender")
            raw.execSQL("DROP TABLE workout_history_deletion")
            val schema = raw.rawQuery("SELECT sql FROM sqlite_master WHERE type='table' AND name='workout_history'", null).use {
                check(it.moveToFirst()); it.getString(0)
            }
            val oldSchema = schema
                .replace("`workout_history`", "`workout_history_previous`")
                .replace(", `completionSessionStart` TEXT", "")
                .replace(", `cyclingPowerSamples` TEXT NOT NULL", "")
                .replace(", `recordedWorkoutName` TEXT", "")
                .replace(", `recordedPrescriptionLabel` TEXT", "")
                .replace(", `recordedPrescriptionOrdinal` INTEGER", "")
            check(oldSchema != schema && addedColumns.none { it in oldSchema })
            val columns = raw.rawQuery("PRAGMA table_info(workout_history)", null).use { cursor ->
                val result = mutableListOf<String>()
                while (cursor.moveToNext()) {
                    val column = cursor.getString(1)
                    if (column !in addedColumns) result.add("`$column`")
                }
                result.joinToString(", ")
            }
            raw.setForeignKeyConstraintsEnabled(false)
            raw.execSQL(oldSchema)
            raw.execSQL("INSERT INTO workout_history_previous ($columns) SELECT $columns FROM workout_history")
            raw.execSQL("DROP TABLE workout_history")
            raw.execSQL("ALTER TABLE workout_history_previous RENAME TO workout_history")
            raw.version = 73
            raw.close()

            val migrated = Room.databaseBuilder(context, AppDatabase::class.java, name)
                .addMigrations(AppDatabase.MIGRATION_73_74, AppDatabase.MIGRATION_74_75, AppDatabase.MIGRATION_75_76, AppDatabase.MIGRATION_76_77, AppDatabase.MIGRATION_77_78, AppDatabase.MIGRATION_78_79, AppDatabase.MIGRATION_79_80).allowMainThreadQueries().build()
            val history = migrated.workoutHistoryDao().getWorkoutHistoryById(historyId)!!
            assertEquals(100, history.duration)
            assertNull(history.completionSessionStart)
            assertNull(history.recordedWorkoutName)
            assertEquals(historyId, migrated.setHistoryDao().getSetHistoryById(setId)?.workoutHistoryId)
            val intent = CompletionRecovery(historyId, "baseline", "desired")
            migrated.workoutHistoryDao().saveCompletionRecovery(intent)
            assertEquals(intent, migrated.workoutHistoryDao().getCompletionRecovery(historyId))
            migrated.close()
        } finally {
            context.deleteDatabase(name)
        }
    }
}
