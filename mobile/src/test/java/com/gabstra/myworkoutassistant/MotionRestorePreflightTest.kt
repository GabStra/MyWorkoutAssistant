package com.gabstra.myworkoutassistant

import org.junit.Assert.assertThrows
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class MotionRestorePreflightTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun `allows new and identical recordings but rejects replacement of different bytes`() {
        val live = folder.newFolder("live")
        val staged = folder.newFolder("staged")
        val relative = "motion_capture/sessions/sample/events.csv"
        val incoming = File(staged, relative).apply { parentFile!!.mkdirs(); writeText("first") }
        validateMotionCaptureRestore(live, staged)
        val existing = File(live, relative).apply { parentFile!!.mkdirs(); writeText("first") }
        validateMotionCaptureRestore(live, staged)
        existing.writeText("other") // Same length, so the content comparison must still run.
        assertThrows(IllegalArgumentException::class.java) { validateMotionCaptureRestore(live, staged) }
        assertEquals("first", incoming.readText())
        assertEquals("other", existing.readText())
    }
}
