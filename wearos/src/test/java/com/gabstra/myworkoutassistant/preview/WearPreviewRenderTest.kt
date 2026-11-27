package com.gabstra.myworkoutassistant.preview

import android.app.Application
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalInspectionMode
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.RoborazziTaskType
import com.github.takahirom.roborazzi.captureRoboImage
import com.github.takahirom.roborazzi.toRoborazziComposeOptions
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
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
 * variant ids through a private request file whose path the runner passes in the
 * [WearPreviewInventory.REQUEST_FILE_ENV] environment variable, or, for manual runs, by passing
 * `-PwearPreviewFilter=ids:<base64 of newline-separated ids>`; otherwise the filter is treated as
 * a case-insensitive id substring. A per-attempt request path keeps runs from consuming each
 * other's ids and keeps the batch filter out of the Gradle configuration-cache inputs: a changing
 * `-P` property forces a full reconfiguration for every batch, which costs far more than the
 * render itself. Rendering to a temporary file and atomically
 * promoting it on success means a timed-out re-render never destroys a previously successful PNG.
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
        val attemptToken = WearPreviewInventory.resolveAttemptToken()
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
            // Ties every record to the exact runner attempt. The manifest is shared and
            // append-only, so the runner must never accept another concurrent attempt's record
            // for the same variant id as evidence for this one.
            "attemptToken" to attemptToken,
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
            val rawFilter = WearPreviewInventory.resolveRequestedFilter()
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

    /**
     * Environment variable set by `scripts/render_wear_previews.ps1` for exactly one render
     * attempt. Its value is the absolute path of that attempt's private request file.
     *
     * A single shared request path let a concurrent run overwrite or clear another run's ids, and
     * let a direct Gradle invocation consume a request left behind by a killed runner. With this
     * per-attempt path, two runs never share a file and an invocation without the variable never
     * reads a request file at all.
     */
    const val REQUEST_FILE_ENV = "WEAR_PREVIEW_REQUEST_FILE"

    /**
     * Environment variable set by `scripts/render_wear_previews.ps1` for exactly one render
     * attempt. Its value is copied into every manifest record so the runner can attribute a
     * record to the attempt that wrote it. The manifest is shared and append-only, so a record
     * from a concurrent run for the same variant id must not be mistaken for this attempt's.
     *
     * Empty for direct/manual invocations; the runner then fails closed instead of trusting an
     * untagged record.
     */
    const val ATTEMPT_TOKEN_ENV = "WEAR_PREVIEW_ATTEMPT_TOKEN"

    /**
     * Resolves the exact batch request for this test JVM.
     *
     * The runner hands the ids over through [REQUEST_FILE_ENV] instead of a Gradle project
     * property. Gradle records `-P` values that are read during configuration in the
     * configuration-cache key, so a per-batch `-PwearPreviewFilter` would invalidate the cache for
     * every batch and force a full AGP reconfiguration (tens of seconds, occasionally minutes
     * under load) before any preview could render. An environment variable read at test execution
     * keeps the cache reusable.
     *
     * When the variable is absent - for example a manual `./gradlew` invocation - only the
     * `wearPreviewFilter` system property is honoured. No fixed shared file is ever read, so a
     * stale request from an interrupted runner cannot silently filter an independent run.
     *
     * @param environment process environment, injectable so the lifecycle can be tested directly.
     */
    fun resolveRequestedFilter(environment: Map<String, String> = System.getenv()): String {
        val requestPath = environment[REQUEST_FILE_ENV]?.trim().orEmpty()
        if (requestPath.isEmpty()) {
            return System.getProperty("wearPreviewFilter").orEmpty()
        }
        val requestFile = File(requestPath)
        check(requestFile.isFile) {
            "$REQUEST_FILE_ENV points to a missing request file: $requestPath. " +
                "Refusing to fall back to the full preview set because that would render the wrong variants."
        }
        val ids = requestFile.readLines().map { it.trim() }.filter { it.isNotEmpty() }
        check(ids.isNotEmpty()) { "Request file is empty: $requestPath" }
        val encoded = Base64.getEncoder().encodeToString(ids.joinToString("\n").toByteArray(Charsets.UTF_8))
        return "ids:$encoded"
    }

    /**
     * Resolves this JVM's attempt token. Never invents one: a missing value stays empty so the
     * runner can fail closed rather than accept an untagged record.
     *
     * @param environment process environment, injectable so identity resolution can be tested.
     */
    fun resolveAttemptToken(environment: Map<String, String> = System.getenv()): String =
        environment[ATTEMPT_TOKEN_ENV]?.trim().orEmpty()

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


/**
 * Non-rendering contract tests for [WearPreviewInventory.resolveRequestedFilter] and
 * [WearPreviewInventory.resolveAttemptToken].
 *
 * These launch neither Gradle nor Robolectric. They pin the request/attempt identity rules that
 * keep independent runs from consuming each other's ids or certifying each other's artifacts:
 *  - the request is read only from the path injected through [WearPreviewInventory.REQUEST_FILE_ENV];
 *  - a direct invocation (no variable) never reads a file, not even a legacy shared one;
 *  - two request files resolve independently, so concurrent runs cannot cross-select;
 *  - a missing or empty request fails loudly instead of rendering the full preview set.
 */
class WearPreviewRequestResolutionTest {

    private fun withTempDir(block: (File) -> Unit) {
        val dir = Files.createTempDirectory("wear-preview-request-test").toFile()
        try {
            block(dir)
        } finally {
            dir.deleteRecursively()
        }
    }

    private fun writeRequest(dir: File, name: String, ids: List<String>): File =
        File(dir, name).apply { writeText(ids.joinToString("\n")) }

    @Test
    fun perRunRequestFilesResolveIndependently() = withTempDir { dir ->
        val first = writeRequest(dir, "run-a-batch-0001.txt", listOf("id-a-1", "id-a-2"))
        val second = writeRequest(dir, "run-b-batch-0001.txt", listOf("id-b-1"))

        val firstFilter = WearPreviewInventory.resolveRequestedFilter(
            mapOf(WearPreviewInventory.REQUEST_FILE_ENV to first.absolutePath)
        )
        val secondFilter = WearPreviewInventory.resolveRequestedFilter(
            mapOf(WearPreviewInventory.REQUEST_FILE_ENV to second.absolutePath)
        )

        assertEquals(listOf("id-a-1", "id-a-2"), WearPreviewInventory.exactRequestedIds(firstFilter))
        assertEquals(listOf("id-b-1"), WearPreviewInventory.exactRequestedIds(secondFilter))
    }

    @Test
    fun directInvocationIgnoresAnyRequestFile() = withTempDir { dir ->
        // A legacy fixed-name file with bogus ids must not be picked up without the variable.
        writeRequest(dir, "wear-preview-request.txt", listOf("stale-id-from-killed-run"))
        val previous = System.getProperty("wearPreviewFilter")
        System.setProperty("wearPreviewFilter", "WorkoutDetailScreenPreview")
        try {
            assertEquals(
                "WorkoutDetailScreenPreview",
                WearPreviewInventory.resolveRequestedFilter(emptyMap()),
            )
        } finally {
            if (previous == null) System.clearProperty("wearPreviewFilter")
            else System.setProperty("wearPreviewFilter", previous)
        }
    }

    @Test
    fun attemptTokenIsReadFromOnlyTheInjectedEnvironment() {
        assertEquals(
            "run-a:batch-0001",
            WearPreviewInventory.resolveAttemptToken(
                mapOf(WearPreviewInventory.ATTEMPT_TOKEN_ENV to "  run-a:batch-0001  ")
            ),
        )
        assertEquals("", WearPreviewInventory.resolveAttemptToken(emptyMap()))
        assertEquals(
            "",
            WearPreviewInventory.resolveAttemptToken(
                mapOf(WearPreviewInventory.ATTEMPT_TOKEN_ENV to "   ")
            ),
        )
    }

    @Test
    fun concurrentAttemptsForTheSameIdsCarryDistinctTokens() {
        val first = WearPreviewInventory.resolveAttemptToken(
            mapOf(WearPreviewInventory.ATTEMPT_TOKEN_ENV to "run-a:batch-0001")
        )
        val second = WearPreviewInventory.resolveAttemptToken(
            mapOf(WearPreviewInventory.ATTEMPT_TOKEN_ENV to "run-b:batch-0001")
        )
        assertEquals("run-a:batch-0001", first)
        assertEquals("run-b:batch-0001", second)
        assertNotEquals(first, second)
    }

    @Test
    fun missingOrEmptyRequestFailsLoudly() = withTempDir { dir ->
        val missing = File(dir, "does-not-exist.txt")
        assertThrows(IllegalStateException::class.java) {
            WearPreviewInventory.resolveRequestedFilter(
                mapOf(WearPreviewInventory.REQUEST_FILE_ENV to missing.absolutePath)
            )
        }
        val empty = File(dir, "empty.txt").apply { writeText("") }
        assertThrows(IllegalStateException::class.java) {
            WearPreviewInventory.resolveRequestedFilter(
                mapOf(WearPreviewInventory.REQUEST_FILE_ENV to empty.absolutePath)
            )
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


