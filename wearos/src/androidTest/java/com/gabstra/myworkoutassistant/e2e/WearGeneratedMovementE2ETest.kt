package com.gabstra.myworkoutassistant.e2e

import android.graphics.Bitmap
import android.graphics.Color
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.gabstra.myworkoutassistant.composables.WearSkeletonMotionPreview
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import java.io.File
import java.util.zip.GZIPInputStream
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Render installed movements without modifying the workout store. A clean emulator uses the test fixture. */
@RunWith(AndroidJUnit4::class)
class WearGeneratedMovementE2ETest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test
    fun athleteAppearsOnWatch() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        val directory = File(context.cacheDir, "movement-check").apply { mkdirs() }
        val installed = File(context.filesDir, "exercise_movements").listFiles().orEmpty()
            .filter { it.name.endsWith(".json.gz") }
        val selection = mutableStateOf("")
        compose.mainClock.autoAdvance = false
        compose.setContent {
            MyWorkoutAssistantTheme {
                val json = selection.value
                if (json.isNotEmpty()) key(json) {
                    WearSkeletonMotionPreview(skeletonJson = json, modifier = Modifier.fillMaxSize())
                }
            }
        }
        fun verify(name: String, json: String) {
            instrumentation.runOnMainSync { selection.value = json }
            compose.mainClock.advanceTimeBy(500)
            compose.waitForIdle()
            // Filament draws into its own surface after Compose finishes layout.
            val deadline = SystemClock.elapsedRealtime() + 15000
            do {
                compose.mainClock.advanceTimeBy(200)
                SystemClock.sleep(500)
                val image = checkNotNull(instrumentation.uiAutomation.takeScreenshot())
                val pixels = IntArray(image.width * image.height)
                image.getPixels(pixels, 0, image.width, 0, 0, image.width, image.height)
                val visible = pixels.count { Color.red(it) > 130 && Color.blue(it) < 70 } > 100
                if (visible) File(directory, "$name.png").outputStream().use {
                    check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
                image.recycle()
                if (visible) {
                    instrumentation.runOnMainSync { selection.value = "" }
                    compose.mainClock.advanceTimeByFrame()
                    compose.waitForIdle()
                    return
                }
            } while (SystemClock.elapsedRealtime() < deadline)
            error("No athlete visible in $name")
        }
        if (installed.isEmpty()) {
            verify("pull-up", instrumentation.context.assets.open("pull_up_preview_skeleton.json")
                .bufferedReader().use { it.readText() })
        }
        for (file in installed) {
            val json = GZIPInputStream(file.inputStream()).bufferedReader().use { it.readText() }
            if (!com.google.gson.JsonParser.parseString(json).asJsonObject.has("segments")) {
                verify(file.name.removeSuffix(".json.gz"), json)
            }
        }
    }
}
