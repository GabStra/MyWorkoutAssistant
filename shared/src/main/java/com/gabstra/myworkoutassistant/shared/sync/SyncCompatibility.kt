package com.gabstra.myworkoutassistant.shared.sync

import android.content.Context
import com.gabstra.myworkoutassistant.shared.BuildConfig
import java.io.File
import java.util.UUID

/** Survives an in-place update, never an app-data restore onto another installation. */
internal object SyncCompatibility {
    const val CONTRACT = "sync-v2:" + BuildConfig.SYNC_CONTRACT

    @Synchronized
    fun installation(context: Context): String {
        val file = File(context.noBackupFilesDir, "sync-installation-v1")
        if (!file.isFile || file.length() != 36L) {
            val temporary = File.createTempFile("sync-install-", ".tmp", context.noBackupFilesDir)
            try {
                temporary.writeText(UUID.randomUUID().toString())
                check(temporary.renameTo(file))
            } finally {
                temporary.delete()
            }
        }
        return UUID.fromString(file.readText()).toString()
    }
}
