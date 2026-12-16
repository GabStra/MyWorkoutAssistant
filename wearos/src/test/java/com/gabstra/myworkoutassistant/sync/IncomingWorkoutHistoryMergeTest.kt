package com.gabstra.myworkoutassistant.sync

import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class IncomingWorkoutHistoryMergeTest {
    private data class Row(val id: UUID, val version: UInt, val value: String)

    @Test
    fun unchangedAndOlderRowsAreSkippedButEqualVersionEditsAndInsertsSurvive() {
        val original = Row(UUID.randomUUID(), 4u, "original")
        val edit = original.copy(value = "corrected")
        val insert = original.copy(id = UUID.randomUUID())
        val incoming = listOf(original, edit.copy(version = 3u), edit, insert)
        assertEquals(listOf(edit, insert), changedHistoryRows(incoming, listOf(original), Row::id, Row::version))
    }
}
