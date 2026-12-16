package com.gabstra.myworkoutassistant.sync

import android.content.Context
import android.content.SharedPreferences
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import java.util.UUID

/** Durable, profile-scoped indicators only; the two devices keep their actual workout data. */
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
