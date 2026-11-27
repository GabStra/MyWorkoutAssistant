package com.gabstra.myworkoutassistant.e2e

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.screens.FreeformRecordingControlsPage
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class WearFreeformControlsE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test fun optionsRenderAndKeepScreenOnCanBeChanged() {
        val keepOn = mutableStateOf(false)
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                FreeformRecordingControlsPage(
                    extraHeaderSpace = 0.dp,
                    keepScreenOn = keepOn.value,
                    canDiscardRecording = true,
                    onToggleKeepScreenOn = { keepOn.value = !keepOn.value },
                    onDiscardRecordingClick = {},
                )
            }
        }
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assertTrue(UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
            .takeScreenshot(File(context.getExternalFilesDir(null), "freeform-controls.png")))
        composeRule.onNodeWithText("Keep screen on").performClick()
        composeRule.runOnIdle { assertTrue(keepOn.value) }
    }
}
