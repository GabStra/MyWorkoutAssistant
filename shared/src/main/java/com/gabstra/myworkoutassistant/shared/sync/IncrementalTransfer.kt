package com.gabstra.myworkoutassistant.shared.sync

import android.content.Context
import androidx.room.withTransaction
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.motion.allReferencedMovementRefs
import com.gabstra.myworkoutassistant.shared.motion.resolveMovementJson
import com.google.gson.JsonArray
import com.google.gson.JsonParser
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.util.UUID

/**
 * Offers never authorize an update. They only select which immutable session groups to send.
 * The receiver rechecks each reference under the database transaction before advancing its fence.
 * Missing proofs, a pending journal or a legacy peer simply cost a larger transfer.
 */
object IncrementalTransfer {
    const val KEY = "historyDeltaV1"
    private const val MAX_SESSIONS = 700
    private const val MAX_MOVEMENTS = 400
    private const val HASH_SIZE = 64

    suspend fun offer(context: Context, db: AppDatabase, sections: Boolean = false): ByteArray {
        val assets = ExerciseMovementStorage.cachedContentHashes(context)
        return db.withTransaction {
            if (db.workoutHistoryDao().getCompletionSyncJournal().isNotEmpty()) {
                return@withTransaction encodeOffer(emptyMap(), assets)
            }
            val inventory = encodeOffer(localSessions(db), assets)
            if (sections) inventory + SectionReferences.offer(db) else inventory
        }
    }

    // Health export status is deliberately absent from the conflict hash, but is written by
    // the compact parent update. Compare it too. Raw samples are never replaced by that update.
    internal fun localSessions(db: AppDatabase): Map<UUID, Pair<String, Boolean>> {
        val sql = db.openHelper.writableDatabase
        check(sql.inTransaction())
        val result = mutableMapOf<UUID, Pair<String, Boolean>>()
        sql.query("""SELECT h.id, p.sampleless, h.hasBeenSentToHealth
            FROM sync_history_proof p JOIN workout_history h ON p.historyId = h.id
            WHERE p.format = ${HistoryProofCache.FORMAT} AND h.isDone = 1""").use { rows ->
            while (rows.moveToNext()) {
                result[UUID.fromString(rows.getString(0))] = rows.getString(1) to (rows.getInt(2) != 0)
            }
        }
        return result
    }

    internal fun encodeOffer(sessions: Map<UUID, Pair<String, Boolean>>, assets: List<String>): ByteArray {
        val bytes = ByteArrayOutputStream()
        DataOutputStream(bytes).use { output ->
            val entries = sessions.entries.take(MAX_SESSIONS)
            output.writeInt(entries.size)
            entries.forEach { (id, proof) ->
                output.writeLong(id.mostSignificantBits)
                output.writeLong(id.leastSignificantBits)
                output.writeBoolean(proof.second)
                require(proof.first.length == HASH_SIZE)
                output.writeBytes(proof.first)
            }
            require(assets.size <= MAX_MOVEMENTS)
            output.writeInt(assets.size)
            assets.forEach { output.writeBytes(it) }
        }
        return bytes.toByteArray()
    }

    private fun DataInputStream.hash() = String(ByteArray(HASH_SIZE).also(::readFully), Charsets.US_ASCII)
    private fun DataInputStream.id() = UUID(readLong(), readLong())
    private fun DataInputStream.count(max: Int) = readInt().also { require(it in 0..max) }

    class References internal constructor(val sessions: Map<UUID, Boolean>) {
        internal fun write(out: DataOutputStream) {
            out.writeInt(sessions.size)
            sessions.forEach { (id, health) ->
                out.writeLong(id.mostSignificantBits)
                out.writeLong(id.leastSignificantBits)
                out.writeBoolean(health)
            }
        }

        fun verify(db: AppDatabase, backup: AppBackup) {
            if (sessions.isEmpty()) return
            require(backup.OmitCompletedHeartRateSamples == true)
            val local = localSessions(db)
            require(backup.WorkoutRecords.none { it.workoutHistoryId in sessions })
            require(backup.WorkoutHistories.none { it.id in sessions })
            require(backup.SetHistories.none { it.workoutHistoryId in sessions })
            require(backup.RestHistories.orEmpty().none { it.workoutHistoryId in sessions })
            require(backup.ExerciseSessionProgressions.none { it.workoutHistoryId in sessions })
            val inventory = requireNotNull(backup.PhoneCompletedHistoryIds).toHashSet()
            for ((id, health) in sessions) {
                val digest = backup.PhoneCompletedHistorySamplelessDigests?.get(id.toString())
                check(id in inventory && digest != null && local[id] == (digest to health)) {
                    "Referenced session changed during transfer; retry with full snapshot"
                }
            }
        }
    }

    internal fun readReferences(input: DataInputStream): References {
        val sessions = mutableMapOf<UUID, Boolean>()
        repeat(input.count(MAX_SESSIONS)) { require(sessions.put(input.id(), input.readBoolean()) == null) }
        return References(sessions)
    }

    class Delta(
        val json: String, val references: References, val skippedAssets: Int, val sections: SectionReferences?,
    )

    /** Keep the frozen JSON of retained rows, including unknown fields and numeric precision. */
    fun reduce(json: String, backup: AppBackup, offer: ByteArray, separateGeneration: Boolean = false): Delta? {
        if (backup.OmitCompletedHeartRateSamples != true || backup.SyncGeneration == null ||
            backup.SyncSenderId == null || backup.ProfileId == null) return null
        val input = DataInputStream(offer.inputStream())
        val offered = mutableMapOf<UUID, Pair<String, Boolean>>()
        repeat(input.count(MAX_SESSIONS)) {
            val id = input.id()
            val health = input.readBoolean()
            require(offered.put(id, input.hash() to health) == null)
        }
        val assets = List(input.count(MAX_MOVEMENTS)) { input.hash() }.toSet()
        val sections = SectionReferences.select(input, backup)
        require(input.read() == -1)
        val active = backup.WorkoutRecords.mapTo(hashSetOf()) { it.workoutHistoryId }
        val omitted = mutableMapOf<UUID, Boolean>()
        for (row in backup.WorkoutHistories) {
            if (!row.isDone || row.id in active) continue
            val proof = backup.PhoneCompletedHistorySamplelessDigests?.get(row.id.toString()) ?: continue
            if (offered[row.id] == (proof to row.hasBeenSentToHealth)) omitted[row.id] = row.hasBeenSentToHealth
        }
        val refs = backup.WorkoutStore.allReferencedMovementRefs().toSet()
        val skipAssets = backup.ExerciseMovements.orEmpty().filter { asset ->
            asset.movementRef in refs && asset.movementRef.contentHash in assets &&
                asset.json == null && asset.resolveMovementJson() != null
        }.mapTo(hashSetOf()) { it.movementRef }
        if (omitted.isEmpty() && skipAssets.isEmpty() && sections == null) return null
        val root = JsonParser.parseString(json).asJsonObject
        if (separateGeneration) require(root.remove("SyncGeneration").asLong == backup.SyncGeneration)
        fun <T> filter(key: String, rows: List<T>, skip: (T) -> Boolean) {
            if (rows.isEmpty()) return
            val source = root.getAsJsonArray(key)
            require(rows.size == source.size())
            val kept = JsonArray()
            rows.forEachIndexed { index, row -> if (!skip(row)) kept.add(source[index]) }
            root.add(key, kept)
        }
        filter("WorkoutHistories", backup.WorkoutHistories) { it.id in omitted }
        filter("SetHistories", backup.SetHistories) { it.workoutHistoryId in omitted }
        filter("RestHistories", backup.RestHistories.orEmpty()) { it.workoutHistoryId in omitted }
        filter("ExerciseSessionProgressions", backup.ExerciseSessionProgressions) { it.workoutHistoryId in omitted }
        filter("ExerciseMovements", backup.ExerciseMovements.orEmpty()) { it.movementRef in skipAssets }
        sections?.fields?.forEach { root.add(it, JsonArray()) }
        return Delta(root.toString(), References(omitted), skipAssets.size, sections)
    }
}
