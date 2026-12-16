package com.gabstra.myworkoutassistant.e2e

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.colorspace.ColorSpaces
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.SemanticsNodeInteraction
import android.graphics.BitmapFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.ControlButtonsVertical
import com.gabstra.myworkoutassistant.composables.CustomDialogYesOnLongPress
import com.gabstra.myworkoutassistant.composables.SetStopControlsDialog
import com.gabstra.myworkoutassistant.composables.heldConfirmationContainerColor
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import java.io.File
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WearHoldIconE2ETest {
    @get:Rule val composeRule = createComposeRule()

    @Test
    fun heldColorsStayInGamutAndPreserveHue() {
        for (color in listOf(Color(1f, 0.5f, 0f), Color.Red)) {
            val original = color.convert(ColorSpaces.Oklab)
            val held = heldConfirmationContainerColor(color)
            val heldLab = held.convert(ColorSpaces.Oklab)
            assertTrue("Held color must remain in sRGB", held.red in 0f..1f && held.green in 0f..1f && held.blue in 0f..1f)
            assertTrue("Held color must be perceptually darker", heldLab.red < original.red * 0.7f)
            assertTrue("Held color must preserve hue", kotlin.math.abs(original.green * heldLab.blue - original.blue * heldLab.green) < 0.003f)
        }
    }

    @Test
    fun captureConfirmationHoldStates() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val device = UiDevice.getInstance(InstrumentationRegistry.getInstrumentation())
        val captures = File(context.getExternalFilesDir(null), "wear-hold-audit").apply { mkdirs() }
        val screen = mutableStateOf("disabled_reset")
        var activated = false
        composeRule.mainClock.autoAdvance = false
        composeRule.setContent {
            MyWorkoutAssistantTheme {
                key(screen.value) {
                    when (screen.value) {
                        "confirm" -> CustomDialogYesOnLongPress(
                            show = true, title = "Confirm", message = "Hold to confirm",
                            holdTimeInMillis = 10_000, handleNoClick = {}, handleYesClick = { activated = true },
                        )
                        "stop" -> SetStopControlsDialog(isSingleSetExercise = false, onStop = { activated = true }, onDismiss = {})
                        else -> ControlButtonsVertical(
                            modifier = Modifier.fillMaxSize(), onMinusTap = {}, onMinusLongPress = {},
                            onPlusTap = {}, onPlusLongPress = {}, onCloseClick = {},
                            onResetClick = { activated = true }, isResetEnabled = screen.value != "disabled_reset",
                        ) { }
                    }
                }
            }
        }
        fun capture(name: String): File {
            composeRule.mainClock.advanceTimeBy(400)
            composeRule.waitForIdle()
            android.os.SystemClock.sleep(250)
            val file = File(captures, "$name.png")
            assertTrue(device.takeScreenshot(file))
            return file
        }
        fun whitePixels(file: File, node: SemanticsNodeInteraction): Int {
            val image = BitmapFactory.decodeFile(file.absolutePath)
            val center = node.fetchSemanticsNode().boundsInRoot.center
            val radius = (10f * context.resources.displayMetrics.density).toInt()
            var count = 0
            for (y in (center.y.toInt() - radius).coerceAtLeast(0) until (center.y.toInt() + radius).coerceAtMost(image.height)) {
                for (x in (center.x.toInt() - radius).coerceAtLeast(0) until (center.x.toInt() + radius).coerceAtMost(image.width)) {
                    val pixel = image.getPixel(x, y)
                    if (android.graphics.Color.red(pixel) > 230 && android.graphics.Color.green(pixel) > 230 && android.graphics.Color.blue(pixel) > 230) count++
                }
            }
            return count
        }
        fun backgroundPixel(file: File, node: SemanticsNodeInteraction, offsetDp: Float): Int {
            val image = BitmapFactory.decodeFile(file.absolutePath)
            val center = node.fetchSemanticsNode().boundsInRoot.center
            val x = (center.x + offsetDp * context.resources.displayMetrics.density).toInt().coerceIn(0, image.width - 1)
            return image.getPixel(x, center.y.toInt().coerceIn(0, image.height - 1))
        }
        val disabled = capture("disabled-reset")
        val reset = composeRule.onNodeWithContentDescription(context.getString(R.string.components_cd_reset))
        assertTrue("Disabled reset icon should be muted", whitePixels(disabled, reset) == 0)
        for ((name, resource) in listOf(
            "confirm" to R.string.dialog_cd_done,
            "reset" to R.string.components_cd_reset,
            "stop" to R.string.set_controls_cd_hold_to_stop,
        )) {
            composeRule.runOnIdle { screen.value = name }
            composeRule.mainClock.advanceTimeBy(500)
            val button = composeRule.onNodeWithContentDescription(context.getString(resource))
            if (name == "reset") {
                val add = composeRule.onNodeWithContentDescription(context.getString(R.string.components_cd_add))
                    .fetchSemanticsNode().boundsInRoot
                val resetBounds = button.fetchSemanticsNode().boundsInRoot
                val density = context.resources.displayMetrics.density
                assertTrue("Reset ring must clear the add button", resetBounds.center.y - 29f * density >= add.center.y + 25f * density)
            }
            val idle = capture("idle-$name")
            button.performTouchInput { down(center) }
            val held = capture("held-$name")
            assertTrue("$name icon should remain white while held", whitePixels(held, button) > 3)
            val offset = when (name) { "reset" -> 15f; "stop" -> 23f; else -> 20f }
            val idleColor = backgroundPixel(idle, button, offset)
            val heldColor = backgroundPixel(held, button, offset)
            fun brightness(color: Int) = android.graphics.Color.red(color) + android.graphics.Color.green(color) + android.graphics.Color.blue(color)
            assertTrue("$name background should darken while held", brightness(heldColor) < brightness(idleColor))
            if (name != "stop") assertTrue("$name should remain orange", android.graphics.Color.green(heldColor) > android.graphics.Color.red(heldColor) / 4)
            button.performTouchInput { up() }
            composeRule.mainClock.advanceTimeBy(100)
            composeRule.runOnIdle { assertFalse("$name activated before the hold completed", activated) }
        }
    }
}
