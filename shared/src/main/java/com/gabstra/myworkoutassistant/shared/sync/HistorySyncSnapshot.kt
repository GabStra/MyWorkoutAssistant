package com.gabstra.myworkoutassistant.shared.sync

import androidx.sqlite.db.SupportSQLiteDatabase
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ExerciseSessionProgression
import com.gabstra.myworkoutassistant.shared.RestHistory
import com.gabstra.myworkoutassistant.shared.SetHistory
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import java.util.UUID

data class HistoryProof(
    val full: String,
    val sampleless: String,
    val components: Map<String, String>,
) {
    fun coveredBy(fullDigest: String?, samplelessDigest: String?, samples: Map<String, String>?): Boolean =
        full == fullDigest || (sampleless == samplelessDigest &&
            components.all { (key, digest) -> samples?.get(key) == digest })
}

/** Load once inside the caller's Room transaction. Never cache a projection of incoming data. */
class HistorySyncSnapshot private constructor(
    val histories: List<WorkoutHistory>,
    val sets: List<SetHistory>,
    val rests: List<RestHistory>,
    val progressions: List<ExerciseSessionProgression>,
    val proofs: Map<String, HistoryProof>,
    val reused: Int,
) {
    companion object {
        /** Keep conflict coverage global but fetch only rows the delta can actually write.
         * Child primary keys (not parent ids) also cover reparenting. A cache miss must
         * rebuild from all local rows, never from this partial projection. */
        suspend fun forMerge(database: AppDatabase, incoming: AppBackup): HistorySyncSnapshot {
            val proofs = cachedProofs(database) ?: return load(database)
            suspend fun <T> existing(ids: List<UUID>, read: suspend (List<UUID>) -> List<T>): List<T> =
                ids.chunked(500).flatMap { read(it) }
            return HistorySyncSnapshot(
                existing(incoming.WorkoutHistories.map { it.id }, database.workoutHistoryDao()::getWorkoutHistoriesByIds),
                existing(incoming.SetHistories.map { it.id }, database.setHistoryDao()::getByIds),
                existing(incoming.RestHistories.orEmpty().map { it.id }, database.restHistoryDao()::getByIds),
                existing(incoming.ExerciseSessionProgressions.map { it.id }, database.exerciseSessionProgressionDao()::getByIds),
                proofs,
                proofs.size,
            )
        }

        private suspend fun cachedProofs(database: AppDatabase): Map<String, HistoryProof>? {
            val sql = database.openHelper.writableDatabase
            check(sql.inTransaction())
            val proofs = HistoryProofCache.read(sql)
            val completed = database.workoutHistoryDao().getCompletedWorkoutHistoryIds()
            return proofs.takeIf { completed.size == it.size && completed.all { id -> id.toString() in proofs } }
        }

        /** Only derived proofs are warmed. The eventual send/merge rechecks its own snapshot. */
        suspend fun warm(database: AppDatabase) {
            val sql = database.openHelper.writableDatabase
            check(sql.inTransaction())
            val missing = sql.query("""SELECT 1 FROM workout_history h
                LEFT JOIN sync_history_proof p ON p.historyId=h.id AND p.format=${HistoryProofCache.FORMAT}
                WHERE h.isDone=1 AND p.historyId IS NULL LIMIT 1""").use { it.moveToFirst() }
            if (missing) load(database)
        }

        suspend fun load(database: AppDatabase): HistorySyncSnapshot {
            val sql = database.openHelper.writableDatabase
            check(sql.inTransaction()) { "History proofs require a consistent database snapshot" }
            val histories = database.workoutHistoryDao().getAllWorkoutHistories()
            val sets = database.setHistoryDao().getAllSetHistories()
            val rests = database.restHistoryDao().getAll()
            val progressions = database.exerciseSessionProgressionDao().getAllExerciseSessionProgressions()
            val proofs = HistoryProofCache.read(sql)
            proofs.keys.retainAll(histories.filter { it.isDone }.mapTo(hashSetOf()) { it.id.toString() })
            val reused = proofs.size
            val missing = histories.filter { it.isDone && it.id.toString() !in proofs }
            if (missing.isNotEmpty()) {
                val bySet = sets.groupBy { it.workoutHistoryId }
                val byRest = rests.groupBy { it.workoutHistoryId }
                val byProgression = progressions.groupBy { it.workoutHistoryId }
                for (history in missing) {
                    val id = history.id
                    val children = bySet[id].orEmpty()
                    val pauses = byRest[id].orEmpty()
                    val steps = byProgression[id].orEmpty()
                    val full = CompletedHistoryDigest.of(history, children, pauses, steps)
                    val sampleless = if (CompletedHistoryDigest.hasSamples(history)) {
                        CompletedHistoryDigest.withoutSamples(history, children, pauses, steps)
                    } else full
                    val proof = HistoryProof(full, sampleless, CompletedHistoryDigest.sampleComponents(history))
                    proofs[id.toString()] = proof
                    HistoryProofCache.save(sql, id, proof)
                }
            }
            return HistorySyncSnapshot(histories, sets, rests, progressions, proofs, reused)
        }
    }
}

/**
 * Derived, profile-local SQLite index. Triggers participate in the data transaction, including
 * rollback, cascades and writes outside the sync DAOs. BEFORE INSERT also covers SQLite REPLACE,
 * whose implicit delete may not fire DELETE triggers. Invalidate both owners on child moves.
 */
internal object HistoryProofCache {
    private val gson = Gson()
    private val mapType = TypeToken.getParameterized(Map::class.java, String::class.java, String::class.java).type
    // Bump for any change to the canonical digest or persisted model projection.
    const val FORMAT = 1
    private val tables = listOf("workout_history", "set_history", "rest_history", "exercise_session_progression")

    fun install(db: SupportSQLiteDatabase) {
        db.execSQL("""CREATE TABLE IF NOT EXISTS sync_history_proof (
            historyId TEXT PRIMARY KEY NOT NULL, format INTEGER NOT NULL, digest TEXT NOT NULL,
            sampleless TEXT NOT NULL, components TEXT NOT NULL)""")
        // Existing format-1 entries use the same canonical projection. From this rollout on,
        // don't carry derived hashes across incompatible validators, even if FORMAT is unchanged.
        db.execSQL("CREATE TABLE IF NOT EXISTS sync_history_contract (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        val contract = db.query("SELECT value FROM sync_history_contract WHERE id=1").use {
            if (it.moveToFirst()) it.getString(0) else null
        }
        if (contract != SyncCompatibility.CONTRACT) {
            if (contract != null) db.execSQL("DELETE FROM sync_history_proof")
            db.execSQL("INSERT OR REPLACE INTO sync_history_contract VALUES (1, ?)", arrayOf(SyncCompatibility.CONTRACT))
        }
        for (table in tables) {
            val key = if (table == "workout_history") "id" else "workoutHistoryId"
            for (event in listOf("INSERT", "UPDATE", "DELETE")) {
                val owners = when (event) {
                    "INSERT" -> "NEW.$key, (SELECT $key FROM $table WHERE id = NEW.id)"
                    "UPDATE" -> "OLD.$key, NEW.$key, (SELECT $key FROM $table WHERE id = NEW.id)"
                    else -> "OLD.$key"
                }
                db.execSQL("""CREATE TRIGGER IF NOT EXISTS sync_proof_${table}_$event
                    BEFORE $event ON $table BEGIN
                    DELETE FROM sync_history_proof WHERE historyId IN ($owners);
                    END""")
            }
        }
    }

    fun read(db: SupportSQLiteDatabase): MutableMap<String, HistoryProof> {
        val result = mutableMapOf<String, HistoryProof>()
        db.query("SELECT historyId,digest,sampleless,components FROM sync_history_proof WHERE format = $FORMAT").use { rows ->
            while (rows.moveToNext()) {
                result[rows.getString(0)] = HistoryProof(
                    rows.getString(1), rows.getString(2), gson.fromJson(rows.getString(3), mapType)
                )
            }
        }
        return result
    }

    fun save(db: SupportSQLiteDatabase, id: UUID, proof: HistoryProof) {
        db.execSQL(
            "INSERT OR REPLACE INTO sync_history_proof(historyId,format,digest,sampleless,components) VALUES (?,?,?,?,?)",
            arrayOf<Any>(id.toString(), FORMAT, proof.full, proof.sampleless, gson.toJson(proof.components))
        )
    }
}
