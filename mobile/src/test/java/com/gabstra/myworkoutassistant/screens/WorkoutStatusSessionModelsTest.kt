package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHealthConnectSessionEntity
import com.gabstra.myworkoutassistant.shared.HeartRateSource
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.UUID

class WorkoutStatusSessionModelsTest {
    @Test
    fun sortWorkoutStatusSessions_keepsChronologicalOrderingWithExternalSessions() {
        val workout = testWorkout()
        val date = LocalDate.of(2026, 5, 20)

        val sessions = listOf(
            AppWorkoutStatusSessionEntry(
                WeeklyStatusWorkoutHistory(
                    workoutHistory = testWorkoutHistory(workout, date, LocalTime.of(10, 0)),
                    workout = workout,
                    isExcludedFromWeeklyProgress = false,
                )
            ),
            ExternalWorkoutStatusSessionEntry(
                session = testExternalSession(
                    id = "external-1",
                    date = date,
                    time = LocalTime.of(11, 0),
                )
            ),
            AppWorkoutStatusSessionEntry(
                WeeklyStatusWorkoutHistory(
                    workoutHistory = testWorkoutHistory(workout, date, LocalTime.of(12, 0)),
                    workout = workout,
                    isExcludedFromWeeklyProgress = false,
                )
            ),
        )

        val sorted = sortWorkoutStatusSessions(sessions)

        assertEquals(3, sorted.size)
        assertEquals("10:00", sorted[0].startedAt.toLocalTime().toString().substring(0, 5))
        assertEquals("external-1", (sorted[1] as ExternalWorkoutStatusSessionEntry).session.id)
        assertEquals("12:00", sorted[2].startedAt.toLocalTime().toString().substring(0, 5))
    }

    @Test
    fun sortWorkoutStatusSessions_keepsRepeatedWorkoutsAsIndividualSessions() {
        val workout = testWorkout()
        val date = LocalDate.of(2026, 5, 20)

        val sorted = sortWorkoutStatusSessions(
            listOf(
                AppWorkoutStatusSessionEntry(
                    WeeklyStatusWorkoutHistory(
                        workoutHistory = testWorkoutHistory(workout, date, LocalTime.of(12, 0)),
                        workout = workout,
                        isExcludedFromWeeklyProgress = false,
                    )
                ),
                AppWorkoutStatusSessionEntry(
                    WeeklyStatusWorkoutHistory(
                        workoutHistory = testWorkoutHistory(workout, date, LocalTime.of(11, 0)),
                        workout = workout,
                        isExcludedFromWeeklyProgress = false,
                    )
                ),
            )
        )

        assertEquals(2, sorted.size)
        assertEquals(LocalTime.of(11, 0), sorted[0].startedAt.toLocalTime())
        assertEquals(LocalTime.of(12, 0), sorted[1].startedAt.toLocalTime())
    }

    @Test
    fun sortWorkoutStatusSessions_placesUnknownStartTimeAfterKnownSameDaySessions() {
        val workout = testWorkout()
        val date = LocalDate.of(2026, 5, 20)

        val sorted = sortWorkoutStatusSessions(
            listOf(
                AppWorkoutStatusSessionEntry(
                    WeeklyStatusWorkoutHistory(
                        workoutHistory = testWorkoutHistory(
                            workout = workout,
                            date = date,
                            time = LocalTime.MIDNIGHT,
                            startTimeKnown = false,
                        ),
                        workout = workout,
                        isExcludedFromWeeklyProgress = false,
                    )
                ),
                AppWorkoutStatusSessionEntry(
                    WeeklyStatusWorkoutHistory(
                        workoutHistory = testWorkoutHistory(workout, date, LocalTime.of(10, 0)),
                        workout = workout,
                        isExcludedFromWeeklyProgress = false,
                    )
                ),
            )
        )

        assertEquals(2, sorted.size)
        assertEquals(true, sorted[0].startedAtKnown)
        assertEquals(LocalTime.of(10, 0), sorted[0].startedAt.toLocalTime())
        assertEquals(false, sorted[1].startedAtKnown)
    }

    @Test
    fun deduplicateWorkoutStatusSessions_collapsesRepeatedExternalEntries() {
        val date = LocalDate.of(2026, 5, 20)
        val externalOne = ExternalWorkoutStatusSessionEntry(
            session = testExternalSession(
                id = "external-1",
                date = date,
                time = LocalTime.of(11, 0),
                sourcePackageName = "com.example.one",
            )
        )
        val externalDuplicate = ExternalWorkoutStatusSessionEntry(
            session = testExternalSession(
                id = "external-2",
                date = date,
                time = LocalTime.of(11, 0),
                sourcePackageName = "com.example.two",
            )
        )

        val result = deduplicateWorkoutStatusSessions(listOf(externalOne, externalDuplicate))

        assertEquals(1, result.size)
        assertTrue(result.single() is ExternalWorkoutStatusSessionEntry)
    }

    @Test
    fun resolveWorkoutCalendarActivityKind_marksExternalOnlyDays() {
        val date = LocalDate.of(2026, 5, 20)
        val externalSession = ExternalWorkoutStatusSessionEntry(
            session = testExternalSession(
                id = "external-1",
                date = date,
                time = LocalTime.of(11, 0),
            )
        )

        val result = resolveWorkoutCalendarActivityKind(
            sessionsByDate = mapOf(date to listOf(externalSession)),
            date = date,
        )

        assertEquals(WorkoutCalendarActivityKind.EXTERNAL_ONLY, result)
    }

    @Test
    fun groupAdjacentWorkoutStatusSessions_preservesOrderAndBoundaries() {
        val date = LocalDate.of(2026, 5, 20)
        fun external(id: String, hour: Int, type: Int = 56, day: LocalDate = date) =
            ExternalWorkoutStatusSessionEntry(
                testExternalSession(id, day, LocalTime.of(hour, 0)).copy(exerciseType = type)
            )
        val workout = testWorkout()
        val unknown = AppWorkoutStatusSessionEntry(
            WeeklyStatusWorkoutHistory(
                testWorkoutHistory(workout, date, LocalTime.MIDNIGHT, startTimeKnown = false),
                workout,
                false,
            )
        )
        val input = listOf(
            external("later", 14), external("first", 10), external("second", 11),
            external("other", 12, 57), external("last", 15, day = date.plusDays(1)), unknown,
        )

        val groups = groupAdjacentWorkoutStatusSessions(input)
        assertEquals(listOf(2, 1, 1, 1, 1), groups.map { it.size })
        assertEquals(listOf("first", "second"), groups.first().map { (it as ExternalWorkoutStatusSessionEntry).session.id })
        assertEquals(input.size, groups.sumOf { it.size })
        assertEquals(unknown, groups[3].single())
    }

    private fun testWorkout(): Workout {
        return Workout(
            id = UUID.randomUUID(),
            name = "Upper A",
            description = "",
            workoutComponents = emptyList(),
            order = 0,
            enabled = true,
            heartRateSource = HeartRateSource.WATCH_SENSOR,
            creationDate = LocalDate.of(2026, 1, 1),
            isActive = true,
            timesCompletedInAWeek = null,
            globalId = UUID.randomUUID(),
            nextVersionId = null,
            type = 56,
            workoutPlanId = null,
        )
    }

    private fun testWorkoutHistory(
        workout: Workout,
        date: LocalDate,
        time: LocalTime,
        startTimeKnown: Boolean = true,
    ): WorkoutHistory {
        return WorkoutHistory(
            id = UUID.randomUUID(),
            workoutId = workout.id,
            date = date,
            time = time,
            startTime = LocalDateTime.of(date, time),
            duration = 1200,
            heartBeatRecords = emptyList(),
            isDone = true,
            hasBeenSentToHealth = false,
            globalId = UUID.randomUUID(),
            version = 0u,
            startTimeKnown = startTimeKnown,
        )
    }

    private fun testExternalSession(
        id: String,
        date: LocalDate,
        time: LocalTime,
        sourcePackageName: String = "com.example",
    ): ExternalHealthConnectSessionEntity {
        val start = LocalDateTime.of(date, time)
        return ExternalHealthConnectSessionEntity(
            id = id,
            startTime = start,
            endTime = start.plusMinutes(30),
            date = date,
            time = time,
            durationSeconds = 1800,
            exerciseType = 56,
            exerciseTypeLabel = "Running",
            title = "Lunch Run",
            sourcePackageName = sourcePackageName,
            sourceAppLabel = "Example",
            isAppOwned = false,
            lastSyncedAt = start.plusHours(1),
            averageHeartRate = 135,
            minHeartRate = 120,
            maxHeartRate = 150,
            heartRateSampleCount = 3,
            hasHeartRateData = true,
            heartRateSamples = emptyList(),
        )
    }
}
