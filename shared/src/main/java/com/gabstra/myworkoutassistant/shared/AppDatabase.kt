package com.gabstra.myworkoutassistant.shared

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.sqlite.db.SupportSQLiteDatabase
import androidx.room.migration.Migration
import androidx.room.TypeConverters
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.gabstra.myworkoutassistant.shared.typeconverters.HeartRateStreamsTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.HeartRateStreamTimesTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.ExerciseSessionSnapshotTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.DateTimeTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.DateTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.ListIntConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.IbiRecordsTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.ListSimpleSetTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.ProgressionStateTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.RestHistoryScopeTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.SetDataTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.TernaryTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.TimeTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.UIntConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.UUIDConverter
import com.gabstra.myworkoutassistant.shared.datalayer.MotionCaptureSyncDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.typeconverters.WorkoutSessionEndReasonTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.RunningResultsTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.WorkoutHistoryOriginTypeConverter
import com.gabstra.myworkoutassistant.shared.typeconverters.CyclingPowerSamplesTypeConverter
import java.util.concurrent.ConcurrentHashMap

@Database(
    entities = [
        SetHistory::class,
        RestHistory::class,
        WorkoutHistory::class,
        WorkoutRecord::class,
        ExerciseInfo::class,
        WorkoutSchedule::class,
        ExerciseSessionProgression::class,
        ErrorLog::class,
        MotionCaptureSessionEntity::class,
        MotionCaptureSegmentEntity::class,
        CompletionRecovery::class,
        CompletionSyncJournal::class,
        IncomingSyncFence::class,
        RetiredSyncSender::class,
        WorkoutHistoryDeletion::class
    ],
    version = 80,
    exportSchema = false
)
@TypeConverters(
    DateTimeTypeConverter::class,
    DateTypeConverter::class,
    TimeTypeConverter::class,
    SetDataTypeConverter::class,
    RestHistoryScopeTypeConverter::class,
    UUIDConverter::class,
    UIntConverter::class,
    ListIntConverter::class,
    IbiRecordsTypeConverter::class,
    HeartRateStreamsTypeConverter::class,
    HeartRateStreamTimesTypeConverter::class,
    ExerciseSessionSnapshotTypeConverter::class,
    ListSimpleSetTypeConverter::class,
    ProgressionStateTypeConverter::class,
    TernaryTypeConverter::class,
    WorkoutSessionEndReasonTypeConverter::class,
    RunningResultsTypeConverter::class,
    WorkoutHistoryOriginTypeConverter::class,
    CyclingPowerSamplesTypeConverter::class
)

abstract class AppDatabase : RoomDatabase() {
    abstract fun setHistoryDao(): SetHistoryDao
    abstract fun restHistoryDao(): RestHistoryDao
    abstract fun workoutHistoryDao(): WorkoutHistoryDao
    abstract fun workoutRecordDao(): WorkoutRecordDao
    abstract fun exerciseInfoDao(): ExerciseInfoDao
    abstract fun workoutScheduleDao(): WorkoutScheduleDao
    abstract fun exerciseSessionProgressionDao(): ExerciseSessionProgressionDao
    abstract fun errorLogDao(): ErrorLogDao
    abstract fun motionCaptureSessionDao(): MotionCaptureSessionDao
    abstract fun motionCaptureSegmentDao(): MotionCaptureSegmentDao
    abstract fun motionCaptureSyncDao(): MotionCaptureSyncDao

    companion object {
        internal val MIGRATION_77_78 = object : Migration(77, 78) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN cyclingPowerSamples TEXT NOT NULL DEFAULT '[]'")
            }
        }
        internal val MIGRATION_79_80 = object : Migration(79, 80) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN recordedWorkoutName TEXT")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN recordedPrescriptionLabel TEXT")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN recordedPrescriptionOrdinal INTEGER")
            }
        }

        internal val MIGRATION_78_79 = object : Migration(78, 79) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "CREATE TABLE IF NOT EXISTS workout_history_deletion " +
                        "(historyId TEXT NOT NULL PRIMARY KEY)"
                )
            }
        }
        internal val MIGRATION_76_77 = object : Migration(76, 77) {
            override fun migrate(db: SupportSQLiteDatabase) {
                // Existing rows were written from the session-hydrated workout, so they must keep
                // the legacy marker (0). Only rows written from now on carry version 1.
                db.execSQL("ALTER TABLE completion_recovery ADD COLUMN producerVersion INTEGER NOT NULL DEFAULT 0")
            }
        }
        internal val MIGRATION_75_76 = object : Migration(75, 76) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE TABLE IF NOT EXISTS retired_sync_sender (sender TEXT NOT NULL PRIMARY KEY)")
            }
        }
        internal val MIGRATION_74_75 = object : Migration(74, 75) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("CREATE TABLE IF NOT EXISTS completion_sync_journal (historyId TEXT NOT NULL PRIMARY KEY, desired TEXT NOT NULL)")
                db.execSQL("CREATE TABLE IF NOT EXISTS incoming_sync_fence (id INTEGER NOT NULL PRIMARY KEY, sender TEXT NOT NULL, generation INTEGER NOT NULL)")
            }
        }
        internal val MIGRATION_73_74 = object : Migration(73, 74) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN completionSessionStart TEXT")
                db.execSQL("CREATE TABLE IF NOT EXISTS completion_recovery (historyId TEXT NOT NULL PRIMARY KEY, baseline TEXT NOT NULL, desired TEXT NOT NULL)")
            }
        }
        private val MIGRATION_60_61 = object : Migration(60, 61) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN runningResults TEXT NOT NULL DEFAULT '[]'")
            }
        }

        private val MIGRATION_62_63 = object : Migration(62, 63) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN ibiRecords TEXT NOT NULL DEFAULT '[]'")
            }
        }

        private val MIGRATION_63_64 = object : Migration(63, 64) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN restRmssdMs REAL")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN restSdnnMs REAL")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN sweatLossMl INTEGER")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN spo2MinPercent INTEGER")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN spo2AvgPercent INTEGER")
            }
        }

        private val MIGRATION_69_70 = object : Migration(69, 70) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "ALTER TABLE workout_history ADD COLUMN heartRateStreamTimes TEXT NOT NULL DEFAULT '{}'"
                )
                db.execSQL(
                    "ALTER TABLE workout_history ADD COLUMN heartRateStreamsStartEpochMs INTEGER"
                )
            }
        }

        private val MIGRATION_70_71 = object : Migration(70, 71) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN recurringSessionId TEXT")
                db.execSQL("ALTER TABLE set_history ADD COLUMN recurringExerciseId TEXT")
                db.execSQL("ALTER TABLE set_history ADD COLUMN exerciseDefinitionIdSnapshot TEXT")
                db.execSQL("ALTER TABLE set_history ADD COLUMN exerciseTypeSnapshot TEXT")
            }
        }

        private val MIGRATION_71_72 = object : Migration(71, 72) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN origin TEXT NOT NULL DEFAULT 'RECORDED'")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN startTimeKnown INTEGER NOT NULL DEFAULT 1")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN durationKnown INTEGER NOT NULL DEFAULT 1")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN sourceNote TEXT")
                db.execSQL("ALTER TABLE set_history ADD COLUMN exerciseNameSnapshot TEXT")
            }
        }

        /**
         * Removes the retired workout-level source note without dropping history rows.
         *
         * SQLite DROP COLUMN is not available on all supported Android versions, so rebuild
         * only workout_history from the exact Room 73 model. Before dropping the parent, stage
         * every table with an incoming workout-history foreign key: SQLite's implicit delete for
         * DROP TABLE can cascade into children when foreign-key enforcement is enabled. Restore
         * rows after the replacement parent has its original name, then verify relationships.
         */
        private val MIGRATION_72_73 = object : Migration(72, 73) {
            override fun migrate(db: SupportSQLiteDatabase) {
                val childTables = listOf(
                    "set_history",
                    "rest_history",
                    "exercise_session_progression",
                )
                childTables.forEach { table ->
                    db.execSQL("CREATE TEMP TABLE `${table}_migration_backup` AS SELECT * FROM `$table`")
                }
                db.execSQL(
                    """
                    CREATE TABLE IF NOT EXISTS `workout_history_new` (
                        `id` TEXT NOT NULL,
                        `workoutId` TEXT NOT NULL,
                        `date` INTEGER NOT NULL,
                        `time` TEXT NOT NULL,
                        `startTime` INTEGER NOT NULL,
                        `duration` INTEGER NOT NULL,
                        `heartBeatRecords` TEXT NOT NULL,
                        `ibiRecords` TEXT NOT NULL,
                        `restRmssdMs` REAL,
                        `restSdnnMs` REAL,
                        `sweatLossMl` INTEGER,
                        `skinTempStartC` REAL,
                        `skinTempMaxC` REAL,
                        `heartRateSource` TEXT,
                        `heartRateStreams` TEXT NOT NULL,
                        `heartRateStreamTimes` TEXT NOT NULL,
                        `heartRateStreamsStartEpochMs` INTEGER,
                        `isDone` INTEGER NOT NULL,
                        `hasBeenSentToHealth` INTEGER NOT NULL,
                        `globalId` TEXT NOT NULL,
                        `version` INTEGER NOT NULL,
                        `endReason` TEXT NOT NULL,
                        `runningResults` TEXT NOT NULL,
                        `recurringSessionId` TEXT,
                        `origin` TEXT NOT NULL,
                        `startTimeKnown` INTEGER NOT NULL,
                        `durationKnown` INTEGER NOT NULL,
                        PRIMARY KEY(`id`)
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    INSERT INTO `workout_history_new` (
                        `id`, `workoutId`, `date`, `time`, `startTime`, `duration`,
                        `heartBeatRecords`, `ibiRecords`, `restRmssdMs`, `restSdnnMs`,
                        `sweatLossMl`, `skinTempStartC`, `skinTempMaxC`, `heartRateSource`,
                        `heartRateStreams`, `heartRateStreamTimes`, `heartRateStreamsStartEpochMs`,
                        `isDone`, `hasBeenSentToHealth`, `globalId`, `version`, `endReason`,
                        `runningResults`, `recurringSessionId`, `origin`, `startTimeKnown`,
                        `durationKnown`
                    )
                    SELECT
                        `id`, `workoutId`, `date`, `time`, `startTime`, `duration`,
                        `heartBeatRecords`, `ibiRecords`, `restRmssdMs`, `restSdnnMs`,
                        `sweatLossMl`, `skinTempStartC`, `skinTempMaxC`, `heartRateSource`,
                        `heartRateStreams`, `heartRateStreamTimes`, `heartRateStreamsStartEpochMs`,
                        `isDone`, `hasBeenSentToHealth`, `globalId`, `version`, `endReason`,
                        `runningResults`, `recurringSessionId`, `origin`, `startTimeKnown`,
                        `durationKnown`
                    FROM `workout_history`
                    """.trimIndent()
                )
                db.execSQL("DROP TABLE `workout_history`")
                db.execSQL("ALTER TABLE `workout_history_new` RENAME TO `workout_history`")

                childTables.forEach { table ->
                    db.execSQL(
                        "INSERT OR IGNORE INTO `$table` SELECT * FROM `${table}_migration_backup`",
                    )
                    db.execSQL("DROP TABLE `${table}_migration_backup`")
                }

                db.query("PRAGMA foreign_key_check").use { cursor ->
                    check(!cursor.moveToFirst()) {
                        "Foreign-key violation after rebuilding workout_history for migration 72 -> 73"
                    }
                }
            }
        }

        private val MIGRATION_68_69 = object : Migration(68, 69) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    "ALTER TABLE workout_history ADD COLUMN heartRateStreams TEXT NOT NULL DEFAULT '{}'"
                )
                db.execSQL("ALTER TABLE workout_history DROP COLUMN secondaryHeartBeatRecords")
                db.execSQL("ALTER TABLE workout_history DROP COLUMN secondaryIbiRecords")
            }
        }

        private val MIGRATION_67_68 = object : Migration(67, 68) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_record ADD COLUMN motionCaptureEnabled INTEGER")
            }
        }

        private val MIGRATION_66_67 = object : Migration(66, 67) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN heartRateSource TEXT")
                db.execSQL(
                    "ALTER TABLE workout_history ADD COLUMN secondaryHeartBeatRecords TEXT NOT NULL DEFAULT '[]'"
                )
                db.execSQL(
                    "ALTER TABLE workout_history ADD COLUMN secondaryIbiRecords TEXT NOT NULL DEFAULT '[]'"
                )
            }
        }

        private val MIGRATION_65_66 = object : Migration(65, 66) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history ADD COLUMN skinTempStartC REAL")
                db.execSQL("ALTER TABLE workout_history ADD COLUMN skinTempMaxC REAL")
            }
        }

        private val MIGRATION_64_65 = object : Migration(64, 65) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE workout_history DROP COLUMN spo2MinPercent")
                db.execSQL("ALTER TABLE workout_history DROP COLUMN spo2AvgPercent")
            }
        }

        private val MIGRATION_61_62 = object : Migration(61, 62) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    """
                    CREATE TABLE IF NOT EXISTS `motion_capture_session` (
                        `id` TEXT NOT NULL,
                        `workoutId` TEXT NOT NULL,
                        `workoutHistoryId` TEXT,
                        `status` TEXT NOT NULL,
                        `startedAtEpochMs` INTEGER NOT NULL,
                        `endedAtEpochMs` INTEGER,
                        `deviceManufacturer` TEXT NOT NULL,
                        `deviceModel` TEXT NOT NULL,
                        `deviceName` TEXT NOT NULL,
                        `appVersion` TEXT NOT NULL,
                        `sessionDirectoryName` TEXT NOT NULL,
                        `sensorConfigJson` TEXT NOT NULL,
                        `exerciseCandidatesJson` TEXT NOT NULL,
                        PRIMARY KEY(`id`)
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    CREATE TABLE IF NOT EXISTS `motion_capture_segment` (
                        `id` TEXT NOT NULL,
                        `sessionId` TEXT NOT NULL,
                        `sequenceIndex` INTEGER NOT NULL,
                        `startedAtEpochMs` INTEGER NOT NULL,
                        `endedAtEpochMs` INTEGER,
                        `startedAtElapsedRealtimeNanos` INTEGER NOT NULL,
                        `endedAtElapsedRealtimeNanos` INTEGER,
                        `stateName` TEXT NOT NULL,
                        `autoLabelJson` TEXT NOT NULL,
                        `correctedLabelJson` TEXT,
                        `reviewStatus` TEXT NOT NULL,
                        `chunkFileNamesJson` TEXT NOT NULL,
                        PRIMARY KEY(`id`)
                    )
                    """.trimIndent()
                )
            }
        }

        // One live instance per profile database, keyed by database name.
        private val instances = ConcurrentHashMap<String, AppDatabase>()

        fun getDatabase(context: Context): AppDatabase =
            getDatabase(context, Profiles.activeProfileId(context))

        /**
         * Returns the single RoomDatabase for [profileId], building it on first use.
         *
         * Room builds databases lazily: RoomDatabase.isOpen() is false until the first query
         * opens the support database. It therefore cannot decide whether a cached instance is
         * reusable: consecutive callers before that first query would each replace the cache
         * with a new instance, and DAOs captured from those instances would later open
         * separate connection pools for the same file. Reuse is keyed by database name only;
         * [closeInstance] clears the cache when the instances are closed.
         */
        fun getDatabase(context: Context, profileId: String): AppDatabase {
            val databaseName = Profiles.databaseName(profileId)
            instances[databaseName]?.let { return it }

            return synchronized(this) {
                instances[databaseName] ?: buildDatabase(context.applicationContext, databaseName)
                    .also { instances[databaseName] = it }
            }
        }

        private fun buildDatabase(context: Context, databaseName: String): AppDatabase =
            Room.databaseBuilder(
                context,
                AppDatabase::class.java,
                databaseName,
            )
                .addMigrations(
                    MIGRATION_60_61, MIGRATION_61_62, MIGRATION_62_63, MIGRATION_63_64,
                    MIGRATION_64_65, MIGRATION_65_66, MIGRATION_66_67, MIGRATION_67_68,
                    MIGRATION_68_69, MIGRATION_69_70, MIGRATION_70_71, MIGRATION_71_72,
                    MIGRATION_72_73, MIGRATION_73_74, MIGRATION_74_75, MIGRATION_75_76, MIGRATION_76_77, MIGRATION_77_78,
                    MIGRATION_78_79, MIGRATION_79_80
                )
                .fallbackToDestructiveMigration(dropAllTables = true)
                .addCallback(object : RoomDatabase.Callback() {
                    override fun onOpen(db: SupportSQLiteDatabase) {
                        super.onOpen(db)
                        com.gabstra.myworkoutassistant.shared.sync.HistoryProofCache.install(db)
                        com.gabstra.myworkoutassistant.shared.sync.SyncProof.install(db)
                        db.execSQL(
                            "DELETE FROM workout_record WHERE workoutHistoryId NOT IN " +
                                "(SELECT id FROM workout_history)"
                        )
                        db.execSQL(
                            """
                            DELETE FROM workout_record
                            WHERE id IN (
                                SELECT victim.id
                                FROM workout_record AS victim
                                JOIN workout_record AS keeper
                                    ON victim.workoutId = keeper.workoutId
                                    AND (
                                        COALESCE(victim.lastActiveSyncAt, '') < COALESCE(keeper.lastActiveSyncAt, '')
                                        OR (
                                            COALESCE(victim.lastActiveSyncAt, '') = COALESCE(keeper.lastActiveSyncAt, '')
                                            AND victim.activeSessionRevision < keeper.activeSessionRevision
                                        )
                                        OR (
                                            COALESCE(victim.lastActiveSyncAt, '') = COALESCE(keeper.lastActiveSyncAt, '')
                                            AND victim.activeSessionRevision = keeper.activeSessionRevision
                                            AND victim.id < keeper.id
                                        )
                                    )
                            )
                            """.trimIndent()
                        )
                        db.execSQL(
                            "CREATE UNIQUE INDEX IF NOT EXISTS " +
                                "index_workout_record_workoutId_unique ON workout_record(workoutId)"
                        )
                    }
                })
                .build()

        fun closeInstance() {
            synchronized(this) {
                instances.values.forEach { it.close() }
                instances.clear()
            }
        }
    }
}
