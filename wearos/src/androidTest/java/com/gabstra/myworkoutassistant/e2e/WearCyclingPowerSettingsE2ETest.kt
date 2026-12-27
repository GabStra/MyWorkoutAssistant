package com.gabstra.myworkoutassistant.e2e

import android.content.Context
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerPreferences
import com.gabstra.myworkoutassistant.shared.cycling.CyclingPowerDevice
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Emulator UI/prefs check only: does not scan, connect, bond, or simulate physical pedal data. */
@RunWith(AndroidJUnit4::class)
class WearCyclingPowerSettingsE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test fun powerSelectionIsIndependentOfHeartRatePreferences() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        check(context.packageName.endsWith(".debug")) { "Debug package required" }
        val oldDevice = CyclingPowerPreferences.device(context)
        val oldEnabled = CyclingPowerPreferences.enabled(context)
        val hrPrefs = context.getSharedPreferences("wear_freeform_sensor_prefs", Context.MODE_PRIVATE)
        val oldHr = hrPrefs.all.toMap()
        try {
            CyclingPowerPreferences.select(context, CyclingPowerDevice("00:11:22:33:44:55", "Test power meter"))
            assertEquals("Test power meter", CyclingPowerPreferences.device(context)?.name)
            assertEquals(oldHr, hrPrefs.all)
        } finally {
            CyclingPowerPreferences.forget(context)
            if (oldDevice != null) CyclingPowerPreferences.select(context, oldDevice)
            CyclingPowerPreferences.setEnabled(context, oldEnabled)
            if (oldDevice == null) assertNull(CyclingPowerPreferences.device(context))
        }
    }
}
