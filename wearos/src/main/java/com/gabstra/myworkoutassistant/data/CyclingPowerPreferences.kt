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

    fun select(context: Context, device: CyclingPowerDevice) {
        prefs(context).edit {
            putString("address", device.address)
            putString("name", device.name)
            putBoolean("enabled", true)
        }
    }

    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit { putBoolean("enabled", enabled) }
    }

    fun forget(context: Context) {
        prefs(context).edit { clear() }
    }
}
