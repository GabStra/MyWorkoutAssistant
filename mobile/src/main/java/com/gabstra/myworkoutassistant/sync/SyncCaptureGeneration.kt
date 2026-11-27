package com.gabstra.myworkoutassistant.sync

import android.content.Context
import java.util.UUID

/** Reserve before reading the store, so later captures always have a later generation. */
internal object SyncCaptureGeneration {
    @Synchronized fun <T> capture(context: Context, profileId: String, read: () -> T): Triple<String, Long, T> {
        val prefs = context.getSharedPreferences("phone_sync_capture_generation", Context.MODE_PRIVATE)
        val sender = prefs.getString("sender", null) ?: UUID.randomUUID().toString()
        val key = "generation:$profileId"
        val generation = Math.addExact(prefs.getLong(key, 0L), 1L)
        check(prefs.edit().putString("sender", sender).putLong(key, generation).commit()) {
            "Unable to reserve sync capture generation"
        }
        return Triple(sender, generation, read())
    }
}
