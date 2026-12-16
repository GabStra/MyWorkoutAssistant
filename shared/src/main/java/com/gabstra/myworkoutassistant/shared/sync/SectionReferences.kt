package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import java.io.DataInputStream
import java.io.DataOutputStream
import java.security.MessageDigest

/** A missing bit means send and apply the actual list, including an intentional empty list. */
class SectionReferences private constructor(private val hashes: Map<Section, ByteArray>) {
    private enum class Section(val bit: Int, val field: String) {
        INFO(1, "ExerciseInfos"),
        SCHEDULES(2, "WorkoutSchedules"),
        RECORDS(4, "WorkoutRecords");

        fun hash(rows: List<*>): ByteArray = MessageDigest.getInstance("SHA-256").run {
            update("section-v1:$field:".toByteArray())
            digest(CanonicalSyncJson.write(rows).toByteArray())
        }

        fun incoming(backup: AppBackup): ByteArray = when (this) {
            INFO -> hash(backup.ExerciseInfos.sortedBy { it.id })
            SCHEDULES -> hash(backup.WorkoutSchedules.sortedBy { it.id })
            RECORDS -> hash(backup.WorkoutRecords.sortedBy { it.id })
        }
    }

    val exerciseInfos get() = Section.INFO in hashes
    val schedules get() = Section.SCHEDULES in hashes
    val records get() = Section.RECORDS in hashes
    internal val fields get() = hashes.keys.map { it.field }

    internal fun write(out: DataOutputStream) {
        out.writeByte(hashes.keys.sumOf { it.bit })
        for (section in Section.entries) hashes[section]?.let { out.write(it) }
    }

    // A handshake only chooses bytes to omit. Check current rows before touching the store,
    // then again inside the write transaction. Active records always go through ownership merge.
    suspend fun verify(db: AppDatabase, incoming: AppBackup): AppBackup {
        check(db.openHelper.writableDatabase.inTransaction())
        if (exerciseInfos) {
            require(incoming.ExerciseInfos.isEmpty())
            checkMatch(Section.INFO, db.exerciseInfoDao().getAllExerciseInfos().sortedBy { it.id })
        }
        if (schedules) {
            require(incoming.WorkoutSchedules.isEmpty())
            checkMatch(Section.SCHEDULES, db.workoutScheduleDao().getAllSchedules().sortedBy { it.id })
        }
        if (!records) return incoming
        require(incoming.WorkoutRecords.isEmpty())
        val local = db.workoutRecordDao().getAll().sortedBy { it.id }
        checkMatch(Section.RECORDS, local)
        return incoming.copy(WorkoutRecords = local)
    }

    private fun checkMatch(section: Section, local: List<*>) {
        check(section.hash(local).contentEquals(hashes.getValue(section))) {
            "Referenced ${section.field} changed; retry with the complete snapshot"
        }
    }

    companion object {
        const val KEY = "sectionDigestsV1"
        private const val SIZE = 32

        internal suspend fun offer(db: AppDatabase): ByteArray {
            check(db.openHelper.writableDatabase.inTransaction())
            return Section.INFO.hash(db.exerciseInfoDao().getAllExerciseInfos().sortedBy { it.id }) +
                Section.SCHEDULES.hash(db.workoutScheduleDao().getAllSchedules().sortedBy { it.id }) +
                Section.RECORDS.hash(db.workoutRecordDao().getAll().sortedBy { it.id })
        }

        internal fun select(input: DataInputStream, backup: AppBackup): SectionReferences? {
            if (input.available() == 0) return null
            val matches = Section.entries.associateWith { ByteArray(SIZE).also(input::readFully) }
                .filter { (section, hash) -> hash.contentEquals(section.incoming(backup)) }
            return if (matches.isEmpty()) null else SectionReferences(matches)
        }

        internal fun read(input: DataInputStream): SectionReferences {
            val mask = input.readUnsignedByte()
            require(mask in 1..7)
            return SectionReferences(Section.entries.filter { it.bit and mask != 0 }
                .associateWith { ByteArray(SIZE).also(input::readFully) })
        }
    }
}
