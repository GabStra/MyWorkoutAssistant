package com.gabstra.myworkoutassistant.preview

import android.app.Application
import android.graphics.BitmapFactory
import android.os.SystemClock
import android.view.MotionEvent
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import com.github.takahirom.roborazzi.InternalRoborazziApi
import com.github.takahirom.roborazzi.fetchRobolectricWindowRoots
import com.github.takahirom.roborazzi.captureRootsInternal
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.RoborazziTaskType
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowLooper
import org.robolectric.shadows.ShadowChoreographer
import org.robolectric.shadows.ShadowLog
import com.gabstra.myworkoutassistant.shared.AppDatabase
import com.gabstra.myworkoutassistant.ScreenData
import com.gabstra.myworkoutassistant.shared.setdata.RunningSetData
import kotlinx.coroutines.runBlocking
import java.util.UUID
import sergio.sastre.composable.preview.scanner.android.AndroidComposablePreviewScanner
import java.io.File
import java.time.Duration

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], application = Application::class)
class BoundedPreviewPrototypeTest {
    @OptIn(InternalRoborazziApi::class)
    @Test(timeout = 30_000)
    fun detectsDialogWindow() {
        RuntimeEnvironment.setQualifiers("+it-w360dp-h780dp-port-xxhdpi")
        val controller = Robolectric.buildActivity(ComponentActivity::class.java).setup()
        try {
            controller.get().setContent {
                AlertDialog(onDismissRequest = {}, confirmButton = {}, title = { Text("Dialog") })
            }
            ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
            val roots = fetchRobolectricWindowRoots()
            check(roots.size > 1) { "Expected dialog and activity windows, got ${roots.size}" }
            val file = File("build/outputs/roborazzi/phone-previews/bounded-dialog-prototype.png")
            file.parentFile?.mkdirs()
            captureRootsInternal(roots, RoborazziOptions(taskType = RoborazziTaskType.Record), file)
        } finally {
            controller.pause().stop().destroy()
        }
    }

    @OptIn(InternalRoborazziApi::class)
    @Test(timeout = 30_000)
    fun capture() {
        val method = System.getenv("PHONE_BOUNDED_PREVIEW").orEmpty().ifBlank { "PopulatedExerciseHistoryPreview" }
        val locale = System.getenv("PHONE_BOUNDED_LOCALE").orEmpty().ifBlank { "it" }
        require(locale in setOf("en", "it"))
        val preview = AndroidComposablePreviewScanner()
            .scanPackageTrees("com.gabstra.myworkoutassistant")
            .includePrivatePreviews().getPreviews()
            .first { it.methodName == method && it.previewInfo.locale == locale }
        val regionQualifier = System.getenv("PHONE_BOUNDED_REGION")?.takeIf { it.isNotBlank() }
            ?.let { "-r${it.uppercase()}" }.orEmpty()
        RuntimeEnvironment.setQualifiers("+$locale$regionQualifier-w360dp-h780dp-port-xxhdpi")
        System.getenv("PHONE_BOUNDED_FONT_SCALE")?.toFloatOrNull()?.let { scale ->
            require(scale in 0.5f..3f)
            val resources = RuntimeEnvironment.getApplication().resources
            val configuration = android.content.res.Configuration(resources.configuration).apply { fontScale = scale }
            @Suppress("DEPRECATION")
            resources.updateConfiguration(configuration, resources.displayMetrics)
        }
        ShadowChoreographer.setPaused(true)
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
        val controller = Robolectric.buildActivity(ComponentActivity::class.java).setup()
        try {
            val activity = controller.get()
            activity.setContent {
                val density = LocalDensity.current
                val fontScale = System.getenv("PHONE_BOUNDED_FONT_SCALE")?.toFloatOrNull() ?: density.fontScale
                require(fontScale in 0.5f..3f)
                CompositionLocalProvider(
                    LocalInspectionMode provides true,
                    LocalDensity provides Density(density.density, fontScale),
                ) { preview() }
            }
            ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
            repeat(System.getenv("PHONE_BOUNDED_STEPS")?.toIntOrNull()?.coerceIn(1, 100) ?: 10) {
                Thread.sleep(100)
                ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
            }
            System.getenv("PHONE_BOUNDED_TAP")?.split(";")?.forEach { point ->
                val coordinates = point.split(",")
                require(coordinates.size == 2)
                val x = coordinates[0].toFloat()
                val y = coordinates[1].toFloat()
                val now = SystemClock.uptimeMillis()
                val roots = fetchRobolectricWindowRoots()
                if (System.getenv("PHONE_BOUNDED_LOG_ERRORS") == "1") {
                    roots.forEach { root -> println("Window root: ${root.decorView} size=${root.decorView.width}x${root.decorView.height}") }
                }
                val target = roots.last().decorView
                val location = IntArray(2).also { target.getLocationOnScreen(it) }
                if (roots.size > 1 && System.getenv("PHONE_BOUNDED_CENTER_DIALOG") == "1") {
                    location[0] = (activity.window.decorView.width - target.width) / 2
                    location[1] = (activity.window.decorView.height - target.height) / 2
                }
                if (System.getenv("PHONE_BOUNDED_LOG_ERRORS") == "1") println("Target location: ${location.toList()}")
                listOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP).forEach { action ->
                    val event = MotionEvent.obtain(now, now, action, x - location[0], y - location[1], 0)
                    target.dispatchTouchEvent(event)
                    event.recycle()
                }
                repeat(10) { ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100)) }
            }
            System.getenv("PHONE_BOUNDED_HOLD")?.split(",")?.let { coordinates ->
                require(coordinates.size == 2)
                val roots = fetchRobolectricWindowRoots()
                val target = roots.last().decorView
                val location = IntArray(2).also { target.getLocationOnScreen(it) }
                if (roots.size > 1 && System.getenv("PHONE_BOUNDED_CENTER_DIALOG") == "1") {
                    location[0] = (activity.window.decorView.width - target.width) / 2
                    location[1] = (activity.window.decorView.height - target.height) / 2
                }
                val now = SystemClock.uptimeMillis()
                val x = coordinates[0].toFloat() - location[0]
                val y = coordinates[1].toFloat() - location[1]
                val down = MotionEvent.obtain(now, now, MotionEvent.ACTION_DOWN, x, y, 0)
                target.dispatchTouchEvent(down)
                down.recycle()
                repeat(20) {
                    Thread.sleep(100)
                    ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
                }
                val up = MotionEvent.obtain(now, SystemClock.uptimeMillis(), MotionEvent.ACTION_UP, x, y, 0)
                target.dispatchTouchEvent(up)
                up.recycle()
                repeat(30) {
                    Thread.sleep(100)
                    ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
                }
            }
            fun swipe(swipe: String, count: Int) {
                val coordinates = swipe.split(",")
                require(coordinates.size == 4)
                val (x1, y1, x2, y2) = coordinates.map(String::toFloat)
                val roots = fetchRobolectricWindowRoots()
                val target = roots.last().decorView
                val location = IntArray(2).also { target.getLocationOnScreen(it) }
                if (roots.size > 1 && System.getenv("PHONE_BOUNDED_CENTER_DIALOG") == "1") {
                    location[0] = (activity.window.decorView.width - target.width) / 2
                    location[1] = (activity.window.decorView.height - target.height) / 2
                }
                repeat(count) {
                    val now = SystemClock.uptimeMillis()
                    for (step in 0..10) {
                        val action = when (step) { 0 -> MotionEvent.ACTION_DOWN; 10 -> MotionEvent.ACTION_UP; else -> MotionEvent.ACTION_MOVE }
                        val fraction = step / 10f
                        val event = MotionEvent.obtain(now, now + step * 30L, action, x1 + (x2 - x1) * fraction - location[0], y1 + (y2 - y1) * fraction - location[1], 0)
                        target.dispatchTouchEvent(event)
                        event.recycle()
                        ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(30))
                    }
                    repeat(10) { ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100)) }
                }
            }
            System.getenv("PHONE_BOUNDED_SWIPE")?.split(";")?.forEach {
                swipe(it, System.getenv("PHONE_BOUNDED_SWIPE_COUNT")?.toIntOrNull()?.coerceIn(1, 5) ?: 1)
            }
            System.getenv("PHONE_BOUNDED_POST_TAP")?.split(";")?.forEach { point ->
                val coordinates = point.split(",")
                require(coordinates.size == 2)
                val (x, y) = coordinates.map(String::toFloat)
                val target = fetchRobolectricWindowRoots().last().decorView
                val location = IntArray(2).also { target.getLocationOnScreen(it) }
                val now = SystemClock.uptimeMillis()
                listOf(MotionEvent.ACTION_DOWN, MotionEvent.ACTION_UP).forEachIndexed { index, action ->
                    val event = MotionEvent.obtain(now, now + index * 50L, action, x - location[0], y - location[1], 0)
                    target.dispatchTouchEvent(event)
                    event.recycle()
                }
                repeat(10) { ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100)) }
            }
            System.getenv("PHONE_BOUNDED_POST_SWIPE")?.let {
                swipe(it, System.getenv("PHONE_BOUNDED_POST_SWIPE_COUNT")?.toIntOrNull()?.coerceIn(1, 5) ?: 1)
            }
            repeat(System.getenv("PHONE_BOUNDED_POST_STEPS")?.toIntOrNull()?.coerceIn(0, 100) ?: 0) {
                Thread.sleep(100)
                ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(100))
            }
            activity.window.decorView.invalidate()
            ShadowLooper.shadowMainLooper().idleFor(Duration.ofMillis(32))
            val roots = fetchRobolectricWindowRoots()
            check(roots.isNotEmpty()) { "No active window roots" }
            if (System.getenv("PHONE_BOUNDED_LOG_ERRORS") == "1") {
                roots.forEach { println("Capture root: ${it.decorView} size=${it.decorView.width}x${it.decorView.height} params=${it.windowLayoutParams.get()}") }
            }
            val file = File("build/outputs/roborazzi/phone-previews/bounded_${method}_$locale.png")
            file.parentFile?.mkdirs()
            captureRootsInternal(roots, RoborazziOptions(taskType = RoborazziTaskType.Record), file)
            if (System.getenv("PHONE_VERIFY_RUNNING_DETAIL_NAV") == "1") {
                val destination = RunningExerciseFixtureAccess.model?.currentScreenData as? ScreenData.EditExercise
                check(destination?.workoutId == UUID.fromString("44444444-4444-4444-4444-444444444444") &&
                    destination.selectedExerciseId == UUID.fromString("11111111-1111-1111-1111-111111111111")) {
                    "Tapping a running set did not navigate to the exercise editor"
                }
            }
            val bitmap = BitmapFactory.decodeFile(file.absolutePath)
            check(bitmap.width == 1080 && bitmap.height == 2340) { "Wrong size ${bitmap.width}x${bitmap.height}" }
            if (method == "SkippedRunningFixturePreview" || System.getenv("PHONE_VERIFY_SKIPPED_RUNNING") == "1") {
                val histories = runBlocking {
                    AppDatabase.getDatabase(activity).setHistoryDao()
                        .getSetHistoriesByExerciseId(UUID.fromString("a1000000-0000-0000-0000-000000000002"))
                }
                check(histories.any { it.skipped && it.setData is RunningSetData }) { "Running skip was not persisted" }
            }
            if (System.getenv("PHONE_BOUNDED_LOG_ERRORS") == "1") {
                ShadowLog.getLogs().filter { it.type >= android.util.Log.ERROR }.forEach { println("${it.tag}: ${it.msg} ${it.throwable}") }
            }
        } finally {
            controller.pause().stop().destroy()
        }
    }
}
