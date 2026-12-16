package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalInspectionMode
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.RoborazziTaskType
import com.github.takahirom.roborazzi.captureRoboImage
import com.github.takahirom.roborazzi.toRoborazziComposeOptions
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.ParameterizedRobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import sergio.sastre.composable.preview.scanner.android.AndroidComposablePreviewScanner
import sergio.sastre.composable.preview.scanner.android.AndroidPreviewInfo
import sergio.sastre.composable.preview.scanner.android.screenshotid.AndroidPreviewScreenshotIdBuilder
import sergio.sastre.composable.preview.scanner.core.preview.ComposablePreview
import java.io.File
import java.security.MessageDigest

@RunWith(ParameterizedRobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], application = Application::class)
class PhonePreviewRenderTest(private val preview: ComposablePreview<AndroidPreviewInfo>) {
    @OptIn(ExperimentalRoborazziApi::class)
    @Test(timeout = 300_000)
    fun render() {
        val id = AndroidPreviewScreenshotIdBuilder(preview).encodeUnsafeCharacters().build()
        val digest = MessageDigest.getInstance("SHA-256").digest(id.toByteArray())
            .take(8).joinToString("") { "%02x".format(it) }
        val file = File(
            "build/outputs/roborazzi/phone-previews",
            "${preview.methodName.take(60)}_${preview.previewInfo.locale}_$digest.png",
        )
        requireNotNull(file.parentFile).mkdirs()
        captureRoboImage(
            filePath = file.absolutePath,
            roborazziOptions = RoborazziOptions(taskType = RoborazziTaskType.Record),
            roborazziComposeOptions = preview.toRoborazziComposeOptions(),
        ) {
            CompositionLocalProvider(LocalInspectionMode provides true) { preview() }
        }
    }

    companion object {
        @JvmStatic
        @ParameterizedRobolectricTestRunner.Parameters(name = "{0}")
        fun previews(): List<ComposablePreview<AndroidPreviewInfo>> =
            AndroidComposablePreviewScanner()
                .scanPackageTrees(include = listOf("com.gabstra.myworkoutassistant"), exclude = listOf("com.gabstra.myworkoutassistant.motionrenderer"))
                .includePrivatePreviews()
                .getPreviews()
                .filter { preview ->
                    val filter = System.getenv("PHONE_PREVIEW_FILTER").orEmpty().ifBlank { "SensorSession" }
                    preview.methodName.contains(filter, ignoreCase = true) ||
                        preview.declaringClass.contains(filter, ignoreCase = true)
                }
                .flatMap { original ->
                    val locales = if (original.previewInfo.device.contains("1080px")) {
                        listOf(original.previewInfo.locale)
                    } else {
                        listOf("en", "it")
                    }
                    locales.map { locale ->
                        object : ComposablePreview<AndroidPreviewInfo> by original {
                            override val previewInfo = original.previewInfo.copy(
                                locale = locale,
                                device = "spec:width=1080px,height=2340px,dpi=480",
                                widthDp = -1,
                                heightDp = -1,
                            )
                            override fun toString() = "${original.methodName}-${previewInfo.name}-$locale"
                        }
                    }
                }
                .also { check(it.isNotEmpty()) { "No phone previews found for filter" } }
    }
}
