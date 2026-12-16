package com.gabstra.myworkoutassistant

import androidx.compose.ui.unit.LayoutDirection
import com.gabstra.myworkoutassistant.composables.selectedWeekBorderCaps
import com.gabstra.myworkoutassistant.shared.WeeklyProgressOverride
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.temporal.WeekFields
import java.util.Locale
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test

class CalendarWeekTest {
    @Test
    fun localeWeekBoundsAgreeAcrossYearBoundary() {
        val date = LocalDate.of(2027, 1, 1)
        val sunday = WeekFields.of(Locale.US).firstDayOfWeek
        val monday = WeekFields.of(Locale.ITALY).firstDayOfWeek
        assertEquals(DayOfWeek.SUNDAY, sunday)
        assertEquals(DayOfWeek.MONDAY, monday)
        assertEquals(LocalDate.of(2026, 12, 27), getStartOfWeek(date, sunday))
        assertEquals(LocalDate.of(2027, 1, 2), getEndOfWeek(date, sunday))
        assertEquals(LocalDate.of(2026, 12, 28), getStartOfWeek(date, monday))
        assertEquals(LocalDate.of(2027, 1, 3), getEndOfWeek(date, monday))
    }

    @Test
    fun selectedWeekCapsFollowLocaleWeekAndLayoutDirection() {
        val selected = LocalDate.of(2027, 1, 1)
        val locales = listOf(Locale.US, Locale.ITALY, Locale("ar", "EG"))
        assertEquals(listOf(DayOfWeek.SUNDAY, DayOfWeek.MONDAY, DayOfWeek.SATURDAY),
            locales.map { WeekFields.of(it).firstDayOfWeek })
        for (locale in locales) {
            val firstDay = WeekFields.of(locale).firstDayOfWeek
            val start = getStartOfWeek(selected, firstDay)
            val end = getEndOfWeek(selected, firstDay)
            for (direction in LayoutDirection.entries) {
                val caps = (0L..6L).map { offset ->
                    val date = start.plusDays(offset)
                    selectedWeekBorderCaps(date == start, date == end, direction)
                }
                assertEquals(1, caps.count { it.first })
                assertEquals(1, caps.count { it.second })
                assertEquals(direction == LayoutDirection.Ltr, caps.first().first)
                assertEquals(direction == LayoutDirection.Rtl, caps.first().second)
                assertEquals(direction == LayoutDirection.Rtl, caps.last().first)
                assertEquals(direction == LayoutDirection.Ltr, caps.last().second)
            }
        }
    }

    @Test
    fun existingOverrideDatesAreMappedWithoutChangingStoredValues() {
        val monday = LocalDate.of(2026, 12, 7)
        val originalId = UUID(0, 1)
        val laterId = UUID(0, 2)
        val stored = listOf(
            WeeklyProgressOverride(monday, listOf(originalId)),
            WeeklyProgressOverride(monday.plusDays(2), listOf(laterId)),
        )
        val displayed = weeklyOverridesForLocale(stored, DayOfWeek.SUNDAY)
        assertEquals(listOf(WeeklyProgressOverride(monday.minusDays(1), listOf(laterId))), displayed)
        assertEquals(monday, stored.first().weekStart)
        assertEquals(listOf(originalId), stored.first().includedWorkoutGlobalIds)
    }

    @Test
    fun removingLocaleWeekKeepsOverridesInOtherWeeks() {
        val previous = WeeklyProgressOverride(LocalDate.of(2026, 11, 30), listOf(UUID(0, 1)))
        val legacyMonday = WeeklyProgressOverride(LocalDate.of(2026, 12, 7), listOf(UUID(0, 2)))
        val next = WeeklyProgressOverride(LocalDate.of(2026, 12, 13), listOf(UUID(0, 3)))
        assertEquals(
            listOf(previous, next),
            withoutWeeklyOverridesInWeek(listOf(previous, legacyMonday, next), LocalDate.of(2026, 12, 6), DayOfWeek.SUNDAY),
        )
    }
}
