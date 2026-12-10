package com.gabstra.myworkoutassistant.data

import android.content.Context
import androidx.core.content.edit
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice

/** Watch-local selection; never overwrites profile HR devices or creates a Bluetooth bond. */
object CyclingPowerPreferences {
    private fun prefs(context: Context) =
        context.getSharedPreferences("cycling_power_source", Context.MODE_PRIVATE)

    fun device(context: Context): CyclingPowerDevice? {
        val prefs = prefs(context)
        val address = prefs.getString("address", null) ?: return null
        return CyclingPowerDevice(address, prefs.getString("name", null) ?: "Cycling power")
    }

    fun enabled(context: Context): Boolean = prefs(context).getBoolean("enabled", false)

    fun deviceForProfile(context: Context, profileName: String?): CyclingPowerDevice? {
        val saved = device(context) ?: return null
        if (profileName == null) return saved // Existing watch-only selection before profile sync.
        val name = profileName.trim()
        return saved.takeIf {
            if (name.isEmpty()) prefs(context).getString("selected_profile_name", null) == ""
            else it.name.trim().equals(name, ignoreCase = true)
        }
    }

    fun select(context: Context, device: CyclingPowerDevice, profileName: String? = null) {
        prefs(context).edit {
            putString("address", device.address)
            putString("name", device.name)
            putBoolean("enabled", true)
            if (profileName == null) remove("selected_profile_name")
            else putString("selected_profile_name", profileName.trim())
        }
    }

    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit { putBoolean("enabled", enabled) }
    }

    fun forget(context: Context) {
        prefs(context).edit { clear() }
    }
}
