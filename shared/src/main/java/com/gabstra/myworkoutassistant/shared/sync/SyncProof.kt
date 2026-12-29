package com.gabstra.myworkoutassistant.shared.sync

import android.content.Context
import androidx.sqlite.db.SupportSQLiteDatabase
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.shared.WorkoutStoreRepository
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.gson.Gson
import java.io.File
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

/**
 * Each side seals its own state, not a claim that the two databases are identical.
 * The shared identity is the exact, successfully applied manual transaction per profile.
 * A write anywhere in a profile removes its seal in the writer's transaction, even for
 * raw SQL, reparenting, tombstones, or a change later reverted to the original value.
 */
object SyncProof {
    const val KEY = "verifiedManualV1"
    const val MANIFEST_PREFIX = "p2:"
    const val RESULT_PATH = "/sync/phase/verified-v1/"
    private const val TABLE = "manual_sync_seal"
    private val gson = Gson()

    @androidx.annotation.Keep
    data class Receipt(
        val profile: String, val sender: String, val generation: Long,
        val digest: String, val transaction: String, val install: String,
    )

    @androidx.annotation.Keep
    private data class Seal(val receipt: Receipt, val node: String, val checksum: String)

    internal fun install(db: SupportSQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS $TABLE (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        db.execSQL("CREATE TABLE IF NOT EXISTS sync_alarm_pending (id TEXT PRIMARY KEY NOT NULL, token TEXT NOT NULL)")
        val tables = db.query("SELECT name FROM sqlite_master WHERE type='table'").use { rows ->
            buildList {
                while (rows.moveToNext()) {
                    val name = rows.getString(0)
                    if (name !in setOf(TABLE, "sync_alarm_pending", "sync_history_proof", "room_master_table", "android_metadata") &&
                        !name.startsWith("sqlite_")
                    ) add(name)
                }
            }
        }
        for (table in tables) {
            require(table.matches(Regex("[A-Za-z0-9_]+")))
            for (event in listOf("INSERT", "UPDATE", "DELETE")) {
                db.execSQL("CREATE TRIGGER IF NOT EXISTS seal_${table}_$event AFTER $event ON [$table] " +
                    "BEGIN DELETE FROM $TABLE; END")
            }
        }
    }

    private fun hash(parts: List<String>): String {
        val digest = MessageDigest.getInstance("SHA-256")
        for (part in parts) {
            val bytes = part.toByteArray()
            digest.update("${bytes.size}:".toByteArray())
            digest.update(bytes)
        }
        return android.util.Base64.encodeToString(digest.digest(), android.util.Base64.NO_WRAP)
    }

    // Share a byte scan only inside one manifest pass. The post-probe pass reads everything anew.
    private fun fileHash(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(65536)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return android.util.Base64.encodeToString(digest.digest(), android.util.Base64.NO_WRAP)
    }

    private fun sharedFiles(context: Context): String = hash(buildList {
        add(KEY)
        add(SyncCompatibility.CONTRACT)
        add(SyncCompatibility.installation(context))
        add(Locale.getDefault().toLanguageTag())
        add(fileHash(WorkoutStoreRepository.sharedFile(context)))
        add(fileHash(File(context.filesDir, "profiles/index.json")))
        val assets = File(context.filesDir, "exercise_movements")
        if (assets.exists()) for (file in requireNotNull(assets.listFiles()).sortedBy { it.name }) {
            add(file.name)
            add(fileHash(file))
        }
    })

    private fun profileFiles(context: Context, profile: String, shared: String): String =
        hash(listOf(shared, profile, fileHash(File(Profiles.directory(context, profile), "workout_store.json"))))

    fun files(context: Context, profile: String): String? = runCatching {
        profileFiles(context, profile, sharedFiles(context))
    }.onFailure { android.util.Log.d("DataLayerSync", "No stable file proof", it) }.getOrNull()

    private fun schema(db: SupportSQLiteDatabase) =
        db.query("PRAGMA schema_version").use { check(it.moveToFirst()); it.getString(0) }

    private fun clean(db: SupportSQLiteDatabase) =
        db.query("SELECT 1 FROM completion_sync_journal UNION ALL SELECT 1 FROM completion_recovery " +
            "UNION ALL SELECT 1 FROM sync_alarm_pending LIMIT 1")
            .use { !it.moveToFirst() }

    private fun database(context: Context, profile: String) =
        AppDatabase.getDatabase(context, profile).openHelper.writableDatabase

    /** A single-use marker before payload capture. Any intervening write makes finish a no-op. */
    fun begin(context: Context, profile: String): String? = runCatching {
        val db = database(context, profile)
        val marker = UUID.randomUUID().toString()
        db.execSQL("INSERT OR REPLACE INTO $TABLE VALUES (1, ?)", arrayOf(marker))
        marker
    }.getOrNull()

    fun finish(
        context: Context, receipt: Receipt, node: String, files: String, marker: String,
    ) {
        val db = database(context, receipt.profile)
        val value = encodeSeal(db, receipt, node, files)
        db.execSQL("UPDATE $TABLE SET value=? WHERE id=1 AND value=?", arrayOf(value, marker))
    }

    /** Called inside the receiver's apply transaction after the last business write. */
    fun applied(db: SupportSQLiteDatabase, receipt: Receipt, files: String) {
        check(db.inTransaction())
        db.execSQL("INSERT OR REPLACE INTO $TABLE VALUES (1, ?)", arrayOf(encodeSeal(db, receipt, "", files)))
    }

    private fun encodeSeal(db: SupportSQLiteDatabase, receipt: Receipt, node: String, files: String): String =
        gson.toJson(Seal(receipt, node, hash(listOf(schema(db), files, node, gson.toJson(receipt)))))

    private fun read(db: SupportSQLiteDatabase): String =
        db.query("SELECT value FROM $TABLE WHERE id=1").use { check(it.moveToFirst()); it.getString(0) }

    /** Sorted slots are bound to the profile list and each receipt includes its own profile id.
     * A missing seal must never match another missing seal, even on identical manifests. */
    data class Manifest internal constructor(val profiles: List<String>, private val slots: List<String>) {
        val wire = MANIFEST_PREFIX + slots.joinToString(":")
        fun matchingProfiles(peer: String?): Set<String> {
            if (peer == null || !peer.startsWith(MANIFEST_PREFIX)) return emptySet()
            val other = peer.removePrefix(MANIFEST_PREFIX).split(':')
            if (other.size != slots.size || other.first() != slots.first()) return emptySet()
            return profiles.indices.filter { i ->
                slots[i + 1] != "-" && slots[i + 1] == other[i + 1]
            }.mapTo(mutableSetOf()) { profiles[it] }
        }

        fun fullyMatches(peer: String?) = wire == peer && "-" !in slots
    }

    /** Recheck each seal after file I/O. Only that profile loses proof on a local write. */
    fun manifest(context: Context, validate: (Receipt, String) -> Boolean): Manifest? = runCatching {
        val profiles = Profiles.profiles(context).map { it.id }.sorted()
        require(profiles.size in 1..32 && profiles.distinct() == profiles)
        val shared by lazy { sharedFiles(context) }
        val snapshots = profiles.map { profile ->
            runCatching {
                val db = database(context, profile)
                val raw = read(db)
                val seal = gson.fromJson(raw, Seal::class.java)
                val receipt = seal.receipt
                require(receipt.profile == profile && clean(db))
                if (seal.node.isEmpty()) {
                    db.query("SELECT sender,generation FROM incoming_sync_fence").use { fence ->
                        require(fence.moveToFirst() && fence.getString(0) == receipt.sender &&
                            fence.getLong(1) == receipt.generation && !fence.moveToNext())
                    }
                }
                require(raw == encodeSeal(db, receipt, seal.node, profileFiles(context, profile, shared)))
                Triple(db, raw, seal)
            }.getOrNull()
        }
        val proofs = snapshots.map { snapshot ->
            if (snapshot == null) return@map "-"
            val (db, raw, seal) = snapshot
            if (read(db) != raw || !validate(seal.receipt, seal.node)) return@map "-"
            with(seal.receipt) {
                hash(listOf(profile, sender, generation.toString(), digest, transaction, install))
            }
        }
        if (proofs.all { it == "-" }) null
        else Manifest(profiles, listOf(hash(profiles)) + proofs)
    }.onFailure {
        android.util.Log.d("DataLayerSync", "Manual proof unavailable: ${it.javaClass.simpleName} at ${it.stackTrace.firstOrNull()?.lineNumber}")
    }.getOrNull()
}
