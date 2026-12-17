package com.gabstra.myworkoutassistant

import com.gabstra.myworkoutassistant.shared.FullBackup
import com.gabstra.myworkoutassistant.shared.FullBackupSettings
import com.gabstra.myworkoutassistant.shared.AppBackup
import com.gabstra.myworkoutassistant.shared.ProfileBackup
import com.gabstra.myworkoutassistant.shared.WorkoutStore
import com.gabstra.myworkoutassistant.shared.fromJSONToFullBackup
import com.gabstra.myworkoutassistant.shared.isFullBackupDocument
import com.gabstra.myworkoutassistant.shared.readFullBackup
import com.gabstra.myworkoutassistant.shared.writeFullBackupToJSON
import java.io.File
import java.io.IOException
import java.io.Writer
import java.util.Base64
import java.util.Random
import java.util.zip.GZIPInputStream
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class FullBackupStreamingTest {
    @Test(expected = IOException::class)
    fun outputFailureIsPropagated() {
        val root = kotlin.io.path.createTempDirectory("full-backup-error").toFile()
        try {
            val capture = File(root, "motion_capture")
            check(capture.mkdirs())
            File(capture, "recording.bin").writeBytes(ByteArray(1024))
            val writer = object : Writer() {
                override fun write(chars: CharArray, offset: Int, length: Int) { throw IOException("output failed") }
                override fun flush() = Unit
                override fun close() = Unit
            }
            writeMotionCaptureFiles(root, writer)
        } finally {
            root.deleteRecursively()
        }
    }

    @Test fun missingHistoriesAreNotAnEmptyReplacementSnapshot() {
        val incomplete = """{"format":"myworkoutassistant.fullBackup","formatVersion":1,
            "sharedStore":{"workouts":[]},"profiles":[{"backup":{"WorkoutStore":{},"SetHistories":[]}}]}"""
        org.junit.Assert.assertThrows(IllegalArgumentException::class.java) {
            readFullBackup(incomplete.reader()) {}
        }
    }

    @Test fun streamedBackupRoundTripsRecordingFiles() {
        val root = kotlin.io.path.createTempDirectory("full-backup").toFile()
        try {
            val capture = File(root, "motion_capture/session")
            check(capture.mkdirs())
            val first = File(capture, "caffè.bin")
            val second = File(capture, "empty.bin")
            val bytes = ByteArray(1024 * 1024).also { Random(4).nextBytes(it) }
            first.writeBytes(bytes)
            second.writeBytes(byteArrayOf())
            val store = WorkoutStore(birthDateYear = 1990, weightKg = 70.0, progressionPercentageAmount = 0.0)
            val profile = AppBackup(store, emptyList(), emptyList(), emptyList(), emptyList(), emptyList(), emptyList())
            val backup = FullBackup(
                sharedStore = store,
                activeProfileId = "profile-1",
                profiles = listOf(ProfileBackup("profile-1", "Test \"profile\"", profile)),
                settings = FullBackupSettings(customInstructions = "Line one\nLine two"),
            )
            val output = File(root, "backup.json")
            output.bufferedWriter(Charsets.UTF_8).use { writer ->
                writeFullBackupToJSON(backup, writer) { writeMotionCaptureFiles(root, it) }
            }
            val restored = fromJSONToFullBackup(output.readText())
            check(output.bufferedReader().use(::isFullBackupDocument))
            var stagedCount = 0
            val metadata = output.bufferedReader().use { reader ->
                readFullBackup(reader) { recording ->
                    assertEquals(restored.motionCaptureFiles[stagedCount++], recording)
                }
            }
            assertEquals(2, stagedCount)
            assertEquals(restored.copy(motionCaptureFiles = emptyList()), metadata)
            assertEquals(backup.sharedStore, restored.sharedStore)
            assertEquals(backup.activeProfileId, restored.activeProfileId)
            assertEquals(backup.profiles.single().profileName, restored.profiles.single().profileName)
            assertEquals(backup.settings, restored.settings)
            val files = restored.motionCaptureFiles.associateBy { it.relativePath }
            assertEquals(2, files.size)
            fun decoded(path: String): ByteArray = GZIPInputStream(
                Base64.getDecoder().decode(files.getValue(path).gzipBase64).inputStream(),
            ).use { it.readBytes() }
            assertArrayEquals(bytes, decoded("motion_capture/session/caffè.bin"))
            assertArrayEquals(byteArrayOf(), decoded("motion_capture/session/empty.bin"))
        } finally {
            root.deleteRecursively()
        }
    }
}
