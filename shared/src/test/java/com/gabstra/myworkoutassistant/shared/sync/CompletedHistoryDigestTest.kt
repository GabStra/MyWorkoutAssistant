package com.gabstra.myworkoutassistant.shared.sync

import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CompletedHistoryDigestTest {
    @Test fun `phone samples cover a matching sampleless watch without hiding watch-only samples`() {
        val date = LocalDate.of(2026, 12, 14)
        val watch = WorkoutHistory(UUID.randomUUID(), UUID.randomUUID(), date, LocalTime.NOON,
            LocalDateTime.of(date, LocalTime.NOON), 100, emptyList(), isDone = true,
            hasBeenSentToHealth = false, globalId = UUID.randomUUID())
        val phone = watch.copy(heartBeatRecords = listOf(70, 80))
        val full = CompletedHistoryDigest.of(phone, emptyList(), emptyList(), emptyList())
        val compact = CompletedHistoryDigest.withoutSamples(phone, emptyList(), emptyList(), emptyList())
        assertTrue(CompletedHistoryDigest.isCovered(watch, emptyList(), emptyList(), emptyList(), full, compact))
        val watchWithDifferentSamples = watch.copy(heartBeatRecords = listOf(90))
        assertFalse(CompletedHistoryDigest.isCovered(watchWithDifferentSamples, emptyList(), emptyList(), emptyList(), full, compact))
        assertFalse(CompletedHistoryDigest.isCovered(watch.copy(duration = 101), emptyList(), emptyList(), emptyList(), full, compact))
        assertFalse(CompletedHistoryDigest.isCovered(watch, emptyList(), emptyList(), emptyList(), full, null))
    }

    @Test fun `component receipts recognize a phone superset without hiding watch only data`() {
        val date = LocalDate.of(2026, 12, 14)
        val watch = WorkoutHistory(UUID.randomUUID(), UUID.randomUUID(), date, LocalTime.NOON,
            date.atTime(LocalTime.NOON), 100, emptyList(), ibiRecords = listOf(listOf(800)),
            isDone = true, hasBeenSentToHealth = false, globalId = UUID.randomUUID())
        val phone = watch.copy(heartBeatRecords = listOf(70, 80))
        val full = CompletedHistoryDigest.of(phone, emptyList(), emptyList(), emptyList())
        val compact = CompletedHistoryDigest.withoutSamples(phone, emptyList(), emptyList(), emptyList())
        val components = CompletedHistoryDigest.sampleComponents(phone)
        assertTrue(CompletedHistoryDigest.isCovered(watch, emptyList(), emptyList(), emptyList(), full, compact, components))
        assertFalse(CompletedHistoryDigest.isCovered(watch, emptyList(), emptyList(), emptyList(), full, compact, null))
        assertFalse(CompletedHistoryDigest.isCovered(watch.copy(ibiRecords = listOf(listOf(801))), emptyList(), emptyList(), emptyList(), full, compact, components))
        assertFalse(CompletedHistoryDigest.isCovered(watch.copy(heartRateStreams = mapOf("watch" to listOf(70))), emptyList(), emptyList(), emptyList(), full, compact, components))
    }
}
