package com.gabstra.myworkoutassistant.data

import android.content.Context
import androidx.core.content.edit

internal object DimmingPreferences {
    val brightnessPercent = Setting("dim_brightness_percent", 20, 1..100)
    val delaySeconds = Setting("dim_delay_seconds", 30, 5..120 step 5)

    class Setting(
        private val key: String,
        private val default: Int,
        val levels: IntProgression,
    ) {
        private fun preferences(context: Context) =
            context.getSharedPreferences("wear_display", Context.MODE_PRIVATE)

        fun get(context: Context): Int =
            preferences(context).getInt(key, default).takeIf { it in levels } ?: default

        fun set(context: Context, value: Int) {
            require(value in levels)
            preferences(context).edit { putInt(key, value) }
        }
    }
}
