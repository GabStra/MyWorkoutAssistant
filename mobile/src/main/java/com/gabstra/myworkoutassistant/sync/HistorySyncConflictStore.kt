package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.content.SharedPreferences
import com.gabstra.myworkoutassistant.shared.HistoryRestore
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import java.util.UUID

/** Profile-scoped conflict indicators and one-shot restore receipts, never workout payloads. */
object HistorySyncConflictStore {
    private const val PREFERENCES = "history_sync_conflicts"
    private val lock = Any()

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
    private fun key(profileId: String) = "profile:$profileId"
    fun ids(context: Context, profileId: String): Set<UUID> =
        prefs(context).getStringSet(key(profileId), emptySet()).orEmpty()
            .mapNotNull { runCatching { UUID.fromString(it) }.getOrNull() }.toSet()

    fun mark(context: Context, profileId: String, id: UUID) = synchronized(lock) {
        val p = prefs(context)
        val updated = p.getStringSet(key(profileId), emptySet()).orEmpty().toMutableSet().apply { add(id.toString()) }
        check(p.edit().putStringSet(key(profileId), updated).commit()) { "Could not save sync conflict indicator" }
    }

    fun clear(context: Context, profileId: String, id: UUID) = synchronized(lock) {
        val p = prefs(context)
        val updated = p.getStringSet(key(profileId), emptySet()).orEmpty().toMutableSet().apply { remove(id.toString()) }
        check(p.edit().putStringSet(key(profileId), updated).commit()) { "Could not clear sync conflict indicator" }
    }

    // Keep restore intent across process death and disconnected watches. Never infer permission
    // to replace workout data from a normal sync conflict.
    fun restored(context: Context, profileId: String, completed: Collection<UUID>) = synchronized(lock) {
        val p = prefs(context)
        val restored = completed.mapTo(hashSetOf()) { it.toString() }
        val editor = p.edit().putStringSet("restored:$profileId", restored)
            .putString("token:$profileId", UUID.randomUUID().toString())
        // A conflict outside the selected snapshot is no longer a comparison of two copies.
        editor.putStringSet(key(profileId), p.getStringSet(key(profileId), emptySet()).orEmpty() intersect restored)
        check(editor.commit())
    }

    fun awaitingRestore(context: Context, profileId: String, id: UUID): Boolean =
        id.toString() in prefs(context).getStringSet("restored:$profileId", emptySet()).orEmpty()

    fun pending(context: Context, profileId: String): HistoryRestore? = synchronized(lock) {
        val p = prefs(context)
        val restored = p.getStringSet("restored:$profileId", emptySet()).orEmpty()
        if (restored.isNotEmpty()) {
            return@synchronized HistoryRestore(UUID.fromString(p.getString("token:$profileId", null)),
                restored.sorted().map(UUID::fromString), referencesOnly = false)
        }
        // Older app versions restored files without recording intent. Only repair proven
        // definition-ID remaps, never arbitrary differences in those histories.
        val flagged = ids(context, profileId).sorted()
        if (flagged.isEmpty()) return@synchronized null
        HistoryRestore(UUID.nameUUIDFromBytes("$profileId:$flagged".toByteArray()), flagged, referencesOnly = true)
    }

    fun superseded(context: Context, profileId: String, id: UUID, sender: String?, generation: Long?): Boolean =
        synchronized(lock) {
            val p = prefs(context)
            generation != null && generation < p.getLong("generation:$profileId", -1L) &&
                (sender == null || sender == p.getString("sender:$profileId", null)) &&
                id.toString() in p.getStringSet("applied:$profileId", emptySet()).orEmpty()
        }

    fun acknowledge(context: Context, profileId: String, token: String, sender: String, generation: Long) = synchronized(lock) {
        val request = pending(context, profileId) ?: return@synchronized
        if (request.token.toString() != token) return@synchronized
        val remaining = ids(context, profileId) - request.ids.toSet()
        check(prefs(context).edit().remove("restored:$profileId").remove("token:$profileId")
            .putLong("generation:$profileId", generation).putString("sender:$profileId", sender)
            .putStringSet("applied:$profileId", request.ids.mapTo(hashSetOf()) { it.toString() })
            .putStringSet(key(profileId), remaining.mapTo(hashSetOf()) { it.toString() }).commit())
    }

    fun observe(context: Context, profileId: String): Flow<Set<UUID>> = callbackFlow {
        val p = prefs(context)
        val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, changed ->
            if (changed == key(profileId)) trySend(ids(context, profileId))
        }
        p.registerOnSharedPreferenceChangeListener(listener)
        trySend(ids(context, profileId))
        awaitClose { p.unregisterOnSharedPreferenceChangeListener(listener) }
    }.distinctUntilChanged()
}
