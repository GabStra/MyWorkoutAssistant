package com.gabstra.myworkoutassistant.shared.datalayer

import android.content.Context
import java.util.UUID

/**
 * Persisted identity of one Wear app install.
 *
 * The value is generated once and kept for as long as the app data survives, so reinstalling or
 * resetting the Wear app produces a new identity. The phone records sync confirmations per
 * (node, install, profile) and therefore never trusts confirmations from a previous install.
 *
 * Only opaque identity state lives here; payload contents are never stored.
 */
object WatchInstallIdentity {
    private const val PREFS = "watch_install_identity"
    private const val KEY_INSTALL_ID = "install_id"
    private const val MAX_IDENTITY_LENGTH = 256

    /** Returns the stable install id, creating and persisting one on first use. */
    fun get(context: Context): String {
        val prefs = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val existing = prefs.getString(KEY_INSTALL_ID, null)
        if (existing != null && existing.isNotBlank() && existing.length <= MAX_IDENTITY_LENGTH) {
            return existing
        }
        val generated = UUID.randomUUID().toString()
        prefs.edit().putString(KEY_INSTALL_ID, generated).apply()
        return generated
    }
}
