package com.gabstra.myworkoutassistant.shared.motion

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class MotionCaptureSessionFilesTest {
    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `materialize replaces referenced files and preserves unrelated recordings`() {
        val payload = tempFolder.newFolder("payload")
        val target = tempFolder.newFolder("session")
        File(payload, "chunk_00001.csv.gz").writeBytes(byteArrayOf(1, 2, 3))
        File(payload, "events.csv").writeText("new")
        File(target, "chunk_00001.csv.gz").writeBytes(byteArrayOf(9))
        File(target, "old-analysis.json").writeText("keep")

        MotionCaptureSessionFiles.materialize(
            payloadDirectory = payload,
            sessionDirectory = target,
            relativeFileNames = listOf("chunk_00001.csv.gz", "events.csv")
        )

        assertArrayEquals(byteArrayOf(1, 2, 3), File(target, "chunk_00001.csv.gz").readBytes())
        assertEquals("new", File(target, "events.csv").readText())
        assertEquals("keep", File(target, "old-analysis.json").readText())
        assertFalse(target.listFiles().orEmpty().any { it.name.endsWith(".tmp") })
    }

    @Test
    fun `materialize validates every source before changing the target`() {
        val payload = tempFolder.newFolder("payload")
        val target = tempFolder.newFolder("session")
        File(payload, "events.csv").writeText("new")
        File(target, "events.csv").writeText("existing")

        try {
            MotionCaptureSessionFiles.materialize(
                payloadDirectory = payload,
                sessionDirectory = target,
                relativeFileNames = listOf("events.csv", "chunk_missing.csv.gz")
            )
            fail("Expected missing payload file to fail")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("chunk_missing.csv.gz"))
        }

        assertEquals("existing", File(target, "events.csv").readText())
    }

    @Test
    fun `materialize rejects paths that escape the payload directory`() {
        val payload = tempFolder.newFolder("payload")
        val target = tempFolder.newFolder("session")
        File(payload.parentFile, "escape.csv").writeText("escape")

        try {
            MotionCaptureSessionFiles.materialize(
                payloadDirectory = payload,
                sessionDirectory = target,
                relativeFileNames = listOf("../escape.csv")
            )
            fail("Expected unsafe path to fail")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("../escape.csv"))
        }
    }
}
