package com.gabstra.myworkoutassistant.screens

import android.content.SharedPreferences
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WorkoutCompletionExitCleanupTest {

    @Test
    fun completedExitClearsInProgressFlagAndNotification() {
        val preferences = FakeSharedPreferences().apply {
            edit().putBoolean("isWorkoutInProgress", true).apply()
        }
        var notificationCancelled = false
        var completionSignalCleared = false

        clearCompletedWorkoutExitState(
            preferences = preferences,
            cancelNotification = { notificationCancelled = true },
            clearCompletionSignal = { completionSignalCleared = true },
        )

        assertFalse(
            "Leaving a saved completion must not leave the workout marked in progress",
            preferences.getBoolean("isWorkoutInProgress", true)
        )
        assertTrue("The active workout notification must be cancelled", notificationCancelled)
        assertTrue("The completion signal must be cleared on exit", completionSignalCleared)
    }

    @Test
    fun abandoningAnInProgressWorkoutClearsFlagAndNotificationOnly() {
        val preferences = FakeSharedPreferences().apply {
            edit().putBoolean("isWorkoutInProgress", true).apply()
        }
        var notificationCancelled = false

        clearWorkoutInProgressState(
            preferences = preferences,
            cancelNotification = { notificationCancelled = true },
        )

        assertFalse(preferences.getBoolean("isWorkoutInProgress", true))
        assertTrue(notificationCancelled)
    }

    private class FakeSharedPreferences : SharedPreferences {
        private val stored = mutableMapOf<String, Any?>()

        override fun getAll(): MutableMap<String, *> = stored.toMutableMap()

        override fun getString(key: String, defValue: String?): String? =
            stored[key] as? String ?: defValue

        override fun getStringSet(
            key: String,
            defValues: MutableSet<String>?,
        ): MutableSet<String>? = stored[key] as? MutableSet<String> ?: defValues

        override fun getInt(key: String, defValue: Int): Int = stored[key] as? Int ?: defValue

        override fun getLong(key: String, defValue: Long): Long = stored[key] as? Long ?: defValue

        override fun getFloat(key: String, defValue: Float): Float =
            stored[key] as? Float ?: defValue

        override fun getBoolean(key: String, defValue: Boolean): Boolean =
            stored[key] as? Boolean ?: defValue

        override fun contains(key: String): Boolean = stored.containsKey(key)

        override fun edit(): SharedPreferences.Editor = FakeEditor()

        override fun registerOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener,
        ) = Unit

        override fun unregisterOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener,
        ) = Unit

        private inner class FakeEditor : SharedPreferences.Editor {
            private val pending = mutableMapOf<String, Any?>()
            private val removals = mutableSetOf<String>()

            override fun putString(key: String, value: String?): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun putStringSet(
                key: String,
                set: MutableSet<String>?,
            ): SharedPreferences.Editor {
                pending[key] = set
                return this
            }

            override fun putInt(key: String, value: Int): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun putLong(key: String, value: Long): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun putFloat(key: String, value: Float): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun putBoolean(key: String, value: Boolean): SharedPreferences.Editor {
                pending[key] = value
                return this
            }

            override fun remove(key: String): SharedPreferences.Editor {
                removals.add(key)
                return this
            }

            override fun clear(): SharedPreferences.Editor {
                stored.clear()
                pending.clear()
                removals.clear()
                return this
            }

            override fun commit(): Boolean {
                flush()
                return true
            }

            override fun apply() {
                flush()
            }

            private fun flush() {
                removals.forEach { stored.remove(it) }
                stored.putAll(pending)
                removals.clear()
                pending.clear()
            }
        }
    }
}
