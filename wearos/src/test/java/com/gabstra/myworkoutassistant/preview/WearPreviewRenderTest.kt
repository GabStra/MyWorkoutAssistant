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
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.time.Instant
import java.util.Base64
import javax.imageio.ImageIO

/**
 * Deterministic renderer for the real Wear `@Preview` declarations.
 *
 * It does not re-declare or approximate any preview: [AndroidComposablePreviewScanner] reads the
 * compiled `@Preview` annotations from the `main` source set (including custom multipreview
 * annotations and every `@PreviewParameter` value), and Roborazzi renders each one with
 * Robolectric native graphics using the preview's own `device` string.
 *
 * One PNG is written per preview/device variant under
 * `wearos/build/outputs/roborazzi/wear-previews/`. A JSONL manifest next to it records every
 * variant's status, artifact path, actual image size and failure message.
 *
 * A single Robolectric main looper that never becomes idle can block this JVM forever, and an
 * in-process JUnit timeout cannot recover it. `scripts/render_wear_previews.ps1` therefore runs
 * this class in small, killable processes. Each invocation can be restricted to an exact set of
 * variant ids by passing `-PwearPreviewFilter=ids:<base64 of newline-separated ids>`; otherwise
 * the filter is treated as a case-insensitive id substring. Rendering to a temporary file and
 * atomically promoting it on success means a timed-out re-render never destroys a previously
 * successful PNG.
 *
 * Run the smallest representative check first:
 *   ./gradlew :wearos:testDebugUnitTest --tests "...WearPreviewRenderTest" -PwearPreviewFilter=ControlButtonsVerticalPreview
 * or use scripts/render_wear_previews.ps1.
 */
@RunWith(ParameterizedRobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], application = Application::class)
class WearPreviewRenderTest(
    private val preview: ComposablePreview<AndroidPreviewInfo>,
) {

    @OptIn(ExperimentalRoborazziApi::class)
    @Test(timeout = 300_000)
    fun render() {
        val info = preview.previewInfo
        val previewId = WearPreviewInventory.safeId(preview)
        val safeId = previewId.replace(Regex("[^A-Za-z0-9._-]+"), "_").trim('_')
        val artifact = File(WearPreviewInventory.outputDir, "$safeId.png")
        val jvmPid = ProcessHandle.current().pid()
        // Roborazzi derives its per-capture JSON record name from this path as
        // "<timestamp>_<stem>.partial-<pid>.json". A full preview id can push that single file
        // name past Windows' 255-character component limit, which surfaces as a
        // FileNotFoundException before the PNG is ever written. Capture under a short stable
        // hash and promote to the descriptive artifact name only after success.
        val captureStem = "p-" + previewId.sha256Hex().take(16)
        val temporary = File(WearPreviewInventory.outputDir, "$captureStem.partial-$jvmPid.png")
        val startedAt = System.nanoTime()
        val expected = ExpectedSize.fromDeviceSpec(info.device)

        val baseRecord = linkedMapOf<String, Any?>(
            "id" to previewId,
            "artifact" to artifact.relativeModulePath(),
            "declaringClass" to preview.declaringClass,
            "method" to preview.methodName,
            "previewName" to info.name,
            "group" to info.group,
            "device" to info.device,
            "parameter" to (preview.previewIndexDisplayName ?: preview.previewIndex),
            "sdk" to 35,
            "expectedSizePx" to expected?.label,
            "deviceDpi" to expected?.dpi,
            "jvmPid" to jvmPid,
        )
        var recorded = false

        artifact.parentFile?.mkdirs()
        // Clear only this JVM's own partial file; never touch the last successful artifact.
        deleteStalePartials(captureStem)
        if (temporary.exists() && !temporary.delete()) {
            val message = "Could not delete stale temporary artifact ${temporary.absolutePath}"
            WearPreviewInventory.appendManifest(baseRecord + failureFields(startedAt, message))
            throw AssertionError(message)
        }

        try {
            captureRoboImage(
                filePath = temporary.absolutePath,
                roborazziOptions = RoborazziOptions(taskType = RoborazziTaskType.Record),
                roborazziComposeOptions = preview.toRoborazziComposeOptions(),
            ) {
                CompositionLocalProvider(LocalInspectionMode provides true) { preview() }
            }

            val image = ImageIO.read(temporary)
                ?: throw AssertionError("Rendered artifact is not a readable image: ${temporary.absolutePath}")
            val actualSize = "${image.width}x${image.height}"
            val sizeMatches = expected == null ||
                (image.width == expected.widthPx && image.height == expected.heightPx)

            if (!sizeMatches) {
                val message = "Rendered size $actualSize does not match preview device $expected"
                WearPreviewInventory.appendManifest(
                    baseRecord + mapOf(
                        "status" to "failed",
                        "actualSizePx" to actualSize,
                        "durationMs" to elapsedMs(startedAt),
                        "capturedAt" to Instant.now().toString(),
                        "error" to message,
                    )
                )
                recorded = true
                throw AssertionError(message)
            }

            // Promote only after the image is proven readable and correctly sized.
            promote(temporary, artifact)
            WearPreviewInventory.appendManifest(
                baseRecord + mapOf(
                    "status" to "rendered",
                    "actualSizePx" to actualSize,
                    "artifactBytes" to artifact.length(),
                    "durationMs" to elapsedMs(startedAt),
                    "capturedAt" to Instant.now().toString(),
                )
            )
            recorded = true
        } catch (failure: Throwable) {
            temporary.delete()
            if (!recorded) {
                WearPreviewInventory.appendManifest(
                    baseRecord + failureFields(
                        startedAt,
                        failure.message ?: failure::class.java.name,
                    )
                )
            }
            throw failure
        } finally {
            if (temporary.exists()) temporary.delete()
        }
    }

    private fun deleteStalePartials(captureStem: String) {
        val dir = WearPreviewInventory.outputDir
        if (!dir.isDirectory) return
        dir.listFiles { file ->
            file.isFile && file.name.startsWith("$captureStem.partial-") && file.name.endsWith(".png")
        }?.forEach { stale ->
            if (stale.absolutePath != File(dir, "$captureStem.partial-${ProcessHandle.current().pid()}.png").absolutePath) {
                stale.delete()
            }
        }
    }

    private fun promote(temporary: File, artifact: File) {
        try {
            Files.move(
                temporary.toPath(),
                artifact.toPath(),
                StandardCopyOption.REPLACE_EXISTING,
                StandardCopyOption.ATOMIC_MOVE,
            )
        } catch (_: AtomicMoveNotSupportedException) {
            Files.move(temporary.toPath(), artifact.toPath(), StandardCopyOption.REPLACE_EXISTING)
        }
    }

    private fun failureFields(startedAt: Long, message: String): Map<String, Any?> = mapOf(
        "status" to "failed",
        "durationMs" to elapsedMs(startedAt),
        "capturedAt" to Instant.now().toString(),
        "error" to message,
    )

    private fun elapsedMs(startedAt: Long): Long = (System.nanoTime() - startedAt) / 1_000_000

    private data class ExpectedSize(
        val widthPx: Int,
        val heightPx: Int,
        val dpi: Int,
    ) {
        val label: String = "${widthPx}x${heightPx}px@${dpi}dpi"

        companion object {
            private val width = Regex("""width=(\d+)px""")
            private val height = Regex("""height=(\d+)px""")
            private val dpi = Regex("""dpi=(\d+)""")

            fun fromDeviceSpec(spec: String): ExpectedSize? {
                val widthPx = width.find(spec)?.groupValues?.get(1)?.toIntOrNull() ?: return null
                val heightPx = height.find(spec)?.groupValues?.get(1)?.toIntOrNull() ?: return null
                val dpiValue = dpi.find(spec)?.groupValues?.get(1)?.toIntOrNull() ?: 160
                return ExpectedSize(widthPx, heightPx, dpiValue)
            }
        }
    }

    companion object {
        @JvmStatic
        @ParameterizedRobolectricTestRunner.Parameters(name = "{0}")
        fun previews(): List<ComposablePreview<AndroidPreviewInfo>> {
            val rawFilter = System.getProperty("wearPreviewFilter").orEmpty()
            val allPreviews = WearPreviewInventory.scan()
            WearPreviewInventory.writeInventory(allPreviews)

            val exactIds = WearPreviewInventory.exactRequestedIds(rawFilter)
            val selected = if (exactIds != null) {
                val requested = exactIds.toSet()
                val matched = allPreviews.filter { WearPreviewInventory.safeId(it) in requested }
                val matchedIds = matched.map(WearPreviewInventory::safeId).toSet()
                val missing = exactIds.filterNot { it in matchedIds }
                println(
                    "WearPreviewRenderTest: exact batch requested ${exactIds.size}, " +
                        "matched ${matched.size}, missing ${missing.size}"
                )
                if (missing.isNotEmpty()) {
                    println("WearPreviewRenderTest: requested ids not found in scan:")
                    missing.forEach { println("  MISSING $it") }
                }
                matched
            } else {
                allPreviews.filter { preview ->
                    rawFilter.isBlank() ||
                        WearPreviewInventory.safeId(preview).contains(rawFilter, ignoreCase = true)
                }
            }

            println(
                "WearPreviewRenderTest: scanned ${allPreviews.size} preview variants; " +
                    "selected ${selected.size}" +
                    if (rawFilter.isBlank()) "" else "; filter='${rawFilter.take(80)}'"
            )
            check(selected.isNotEmpty()) {
                "WearPreviewRenderTest selected no previews. " +
                    "rawFilter='${rawFilter.take(200)}' scan=${allPreviews.size}"
            }
            return selected
        }
    }
}

/**
 * Single source of truth for preview discovery, ids, inventory output and manifest output.
 *
 * Shared by [WearPreviewRenderTest] (rendering) and `WearPreviewInventoryTest` (inventory-only
 * smoke check used by the batch script) so both use the same scanner and identity rules.
 */
internal object WearPreviewInventory {
    private val moduleRoot: File by lazy { File(System.getProperty("user.dir").orEmpty()) }
    val outputDir: File = File(moduleRoot, "build/outputs/roborazzi/wear-previews")
    val inventoryFile: File = File(outputDir, "wear-preview-scan.json")
    val manifestFile: File = File(outputDir, "render-manifest.jsonl")

    private const val INCLUDE_PACKAGE = "com.gabstra.myworkoutassistant"
    private const val EXCLUDE_PACKAGE = "com.gabstra.myworkoutassistant.motionrenderer"

    fun scan(): List<ComposablePreview<AndroidPreviewInfo>> =
        AndroidComposablePreviewScanner()
            .scanPackageTrees(include = listOf(INCLUDE_PACKAGE), exclude = listOf(EXCLUDE_PACKAGE))
            .includePrivatePreviews()
            .getPreviews()
            .sortedBy(::safeId)

    fun safeId(preview: ComposablePreview<AndroidPreviewInfo>): String =
        AndroidPreviewScreenshotIdBuilder(preview).encodeUnsafeCharacters().build()

    fun deviceTag(device: String): String = when {
        device.contains("396px") -> "Watch4_40mm_396x396"
        device.contains("480px") -> "Watch7_44mm_480x480"
        device.isBlank() -> "no_device"
        else -> device
    }

    /**
     * Decodes the `ids:<base64>` batch request used by the PowerShell runner. Returns `null`
     * when the filter is a legacy substring filter instead.
     */
    fun exactRequestedIds(rawFilter: String): List<String>? {
        if (!rawFilter.startsWith("ids:")) return null
        val encoded = rawFilter.removePrefix("ids:").trim()
        val decoded = String(Base64.getDecoder().decode(encoded), Charsets.UTF_8)
        return decoded.split('\n').map { it.trim() }.filter { it.isNotEmpty() }
    }

    /** Writes the unfiltered scan result so a filtered smoke run still proves full coverage. */
    fun writeInventory(previews: List<ComposablePreview<AndroidPreviewInfo>>): File {
        val body = buildString {
            append("[\n")
            previews.forEachIndexed { index, preview ->
                val info = preview.previewInfo
                append("  {")
                append("\"id\":\"").append(jsonEscape(safeId(preview))).append("\",")
                append("\"declaringClass\":\"").append(jsonEscape(preview.declaringClass)).append("\",")
                append("\"method\":\"").append(jsonEscape(preview.methodName)).append("\",")
                append("\"previewName\":\"").append(jsonEscape(info.name)).append("\",")
                append("\"group\":\"").append(jsonEscape(info.group)).append("\",")
                append("\"device\":\"").append(jsonEscape(info.device)).append("\",")
                append("\"deviceTag\":\"").append(jsonEscape(deviceTag(info.device))).append("\",")
                append("\"parameter\":\"")
                    .append(jsonEscape(preview.previewIndexDisplayName ?: preview.previewIndex?.toString().orEmpty()))
                    .append("\"")
                append("}")
                if (index != previews.lastIndex) append(',')
                append('\n')
            }
            append("]\n")
        }
        inventoryFile.parentFile?.mkdirs()
        inventoryFile.writeText(body)
        return inventoryFile
    }

    fun appendManifest(record: Map<String, Any?>) {
        val line = buildString {
            append('{')
            record.entries.forEachIndexed { index, (key, value) ->
                if (index > 0) append(',')
                append('"').append(jsonEscape(key)).append("\":")
                if (value == null) {
                    append("null")
                } else {
                    append('"').append(jsonEscape(value.toString())).append('"')
                }
            }
            append('}')
        }
        synchronized(this) {
            manifestFile.parentFile?.mkdirs()
            manifestFile.appendText(line + "\n")
        }
    }

    private fun jsonEscape(value: String): String = buildString {
        value.forEach { ch ->
            when (ch) {
                '\\' -> append("\\\\")
                '"' -> append("\\\"")
                '\n' -> append("\\n")
                '\r' -> append("\\r")
                '\t' -> append("\\t")
                else -> if (ch.code < 0x20) append("\\u%04x".format(ch.code)) else append(ch)
            }
        }
    }
}

private fun String.sha256Hex(): String =
    MessageDigest.getInstance("SHA-256")
        .digest(toByteArray(Charsets.UTF_8))
        .joinToString("") { byte -> "%02x".format(byte) }

private fun File.relativeModulePath(): String {
    val root = File(System.getProperty("user.dir").orEmpty()).toPath().toAbsolutePath().normalize()
    val path = toPath().toAbsolutePath().normalize()
    return (if (path.startsWith(root)) root.relativize(path) else path)
        .toString()
        .replace('\\', '/')
}


