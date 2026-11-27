package com.gabstra.myworkoutassistant

import android.content.Context
import com.gabstra.myworkoutassistant.shared.profile.Profiles
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import java.io.File
import java.io.IOException
import java.util.UUID

/**
 * Durable, profile-scoped tombstones for discarded workout histories.
 *
 * The watch may still have a history sync in flight when the user discards a workout on the
 * phone. Remembering the discarded history id prevents that late payload from recreating the
 * workout. The set is bounded and keeps the most recently recorded ids, matching the former
 * in-memory guard while surviving a phone process restart.
 */
internal class WorkoutDiscardTombstoneStore(private val file: File) {
    fun record(workoutHistoryId: UUID) {
        synchronized(lock) {
            val ids = load()
            ids.remove(workoutHistoryId)
            ids.add(workoutHistoryId)
            while (ids.size > MAX_TRACKED_HISTORY_IDS) {
                val oldest = ids.iterator()
                oldest.next()
                oldest.remove()
            }
            save(ids)
        }
    }

    fun forget(workoutHistoryId: UUID) {
        synchronized(lock) {
            val ids = load()
            if (ids.remove(workoutHistoryId)) {
                save(ids)
            }
        }
    }

    fun contains(workoutHistoryId: UUID): Boolean = synchronized(lock) {
        workoutHistoryId in load()
    }

    fun shouldIgnoreIncomingHistory(workoutHistoryId: UUID, isDone: Boolean): Boolean {
        return !isDone && contains(workoutHistoryId)
    }

    private fun load(): LinkedHashSet<UUID> = synchronized(lock) {
        val ids = linkedSetOf<UUID>()
        if (!file.exists()) {
            return@synchronized ids
        }
        runCatching {
            val storedIds: List<String>? = gson.fromJson(file.readText(), storedIdListType)
            storedIds.orEmpty().forEach { rawId ->
                runCatching { UUID.fromString(rawId) }.getOrNull()?.let(ids::add)
            }
        }
        while (ids.size > MAX_TRACKED_HISTORY_IDS) {
            val oldest = ids.iterator()
            oldest.next()
            oldest.remove()
        }
        ids
    }

    private fun save(ids: LinkedHashSet<UUID>) {
        val parent = file.parentFile ?: throw IOException("Tombstone file has no parent: $file")
        if (!parent.exists() && !parent.mkdirs()) {
            throw IOException("Could not create tombstone directory: $parent")
        }
        val temporary = File(parent, "${file.name}.tmp")
        temporary.writeText(gson.toJson(ids.map(UUID::toString)))
        if (temporary.renameTo(file)) {
            return
        }
        // Filesystems that cannot replace an existing file via rename need the delete first.
        if (!file.delete() || !temporary.renameTo(file)) {
            temporary.delete()
            throw IOException("Could not persist workout discard tombstones: $file")
        }
    }

    companion object {
        internal const val MAX_TRACKED_HISTORY_IDS = 64

        /** Serializes read/modify/write cycles across every profile's store in this process. */
        private val lock = Any()
        private val gson = Gson()
        private val storedIdListType = object : TypeToken<List<String>>() {}.type
    }
}

/** Resolves the durable tombstone store for one profile. */
internal object WorkoutDiscardTombstones {
    internal const val MAX_TRACKED_HISTORY_IDS =
        WorkoutDiscardTombstoneStore.MAX_TRACKED_HISTORY_IDS
    private const val FILE_NAME = "workout_discard_tombstones.json"

    fun record(context: Context, profileId: String, workoutHistoryId: UUID) {
        store(context, profileId).record(workoutHistoryId)
    }

    fun forget(context: Context, profileId: String, workoutHistoryId: UUID) {
        store(context, profileId).forget(workoutHistoryId)
    }

    fun contains(context: Context, profileId: String, workoutHistoryId: UUID): Boolean {
        return store(context, profileId).contains(workoutHistoryId)
    }

    fun shouldIgnoreIncomingHistory(
        context: Context,
        profileId: String,
        workoutHistoryId: UUID,
        isDone: Boolean
    ): Boolean {
        return store(context, profileId).shouldIgnoreIncomingHistory(workoutHistoryId, isDone)
    }

    private fun store(context: Context, profileId: String): WorkoutDiscardTombstoneStore {
        return WorkoutDiscardTombstoneStore(File(Profiles.directory(context, profileId), FILE_NAME))
    }
}
