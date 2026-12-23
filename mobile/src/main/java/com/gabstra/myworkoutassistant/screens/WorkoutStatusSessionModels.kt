package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHealthConnectSessionEntity
import java.time.LocalDate
import java.time.LocalDateTime
import java.util.UUID

enum class WorkoutCalendarActivityKind {
    NONE,
    APP_OR_MIXED,
    EXTERNAL_ONLY,
}

sealed interface WorkoutStatusSessionEntry {
    val date: LocalDate
    val startedAt: LocalDateTime
    /** False for imported sessions that only carry a calendar date, not a start time. */
    val startedAtKnown: Boolean get() = true
}

data class AppWorkoutStatusSessionEntry(
    val weeklyStatusWorkoutHistory: WeeklyStatusWorkoutHistory,
) : WorkoutStatusSessionEntry {
    override val date: LocalDate = weeklyStatusWorkoutHistory.workoutHistory.date
    override val startedAt: LocalDateTime = weeklyStatusWorkoutHistory.workoutHistory.startTime
    override val startedAtKnown: Boolean = weeklyStatusWorkoutHistory.workoutHistory.startTimeKnown

    val workoutId: UUID = weeklyStatusWorkoutHistory.workout.id
}

data class ExternalWorkoutStatusSessionEntry(
    val session: ExternalHealthConnectSessionEntity,
) : WorkoutStatusSessionEntry {
    override val date: LocalDate = session.date
    override val startedAt: LocalDateTime = session.startTime

    val dedupeKey: String = buildString {
        append(session.exerciseType)
        append('|')
        append(session.title?.trim().orEmpty().lowercase())
        append('|')
        append(session.startTime)
        append('|')
        append(session.endTime)
    }
}

/** A completed freeform watch recording, shown beside workouts in the calendar and history. */
data class FreeformWorkoutStatusSessionEntry(
    val sessionId: UUID,
    val profileId: String,
    override val startedAt: LocalDateTime,
    val endedAt: LocalDateTime?,
) : WorkoutStatusSessionEntry {
    override val date: LocalDate = startedAt.toLocalDate()
}

fun sortWorkoutStatusSessions(
    sessions: List<WorkoutStatusSessionEntry>,
): List<WorkoutStatusSessionEntry> = sessions
    .withIndex()
    .sortedWith(
        compareBy<IndexedValue<WorkoutStatusSessionEntry>> { it.value.date }
            .thenBy { if (it.value.startedAtKnown) 0 else 1 }
            .thenBy { it.value.startedAt }
            .thenBy { it.index }
    )
    .map { it.value }

/** Groups only chronological neighbours on the same day; uncertain timestamps stay separate. */
fun groupAdjacentWorkoutStatusSessions(
    sessions: List<WorkoutStatusSessionEntry>,
): List<List<WorkoutStatusSessionEntry>> {
    val groups = mutableListOf<MutableList<WorkoutStatusSessionEntry>>()
    for (session in sortWorkoutStatusSessions(sessions)) {
        val previous = groups.lastOrNull()?.lastOrNull()
        val sameType = when {
            previous is AppWorkoutStatusSessionEntry && session is AppWorkoutStatusSessionEntry ->
                previous.workoutId == session.workoutId
            previous is ExternalWorkoutStatusSessionEntry && session is ExternalWorkoutStatusSessionEntry ->
                previous.session.exerciseType == session.session.exerciseType &&
                    previous.session.exerciseTypeLabel == session.session.exerciseTypeLabel
            else -> false
        }
        if (previous != null && previous.date == session.date && previous.startedAtKnown &&
            session.startedAtKnown && sameType
        ) {
            groups.last().add(session)
        } else {
            groups.add(mutableListOf(session))
        }
    }
    return groups
}

fun deduplicateWorkoutStatusSessions(
    sessions: List<WorkoutStatusSessionEntry>,
): List<WorkoutStatusSessionEntry> {
    if (sessions.isEmpty()) {
        return emptyList()
    }

    val deduped = mutableListOf<WorkoutStatusSessionEntry>()
    val seenExternalKeys = mutableSetOf<String>()

    sessions.forEach { session ->
        when (session) {
            is AppWorkoutStatusSessionEntry -> deduped += session
            is FreeformWorkoutStatusSessionEntry -> deduped += session
            is ExternalWorkoutStatusSessionEntry -> {
                if (seenExternalKeys.add(session.dedupeKey)) {
                    deduped += session
                }
            }
        }
    }

    return deduped
}


fun resolveWorkoutCalendarActivityKind(
    sessionsByDate: Map<LocalDate, List<WorkoutStatusSessionEntry>>?,
    date: LocalDate,
): WorkoutCalendarActivityKind {
    val daySessions = sessionsByDate?.get(date).orEmpty()
    if (daySessions.isEmpty()) {
        return WorkoutCalendarActivityKind.NONE
    }

    return if (daySessions.all { it is ExternalWorkoutStatusSessionEntry }) {
        WorkoutCalendarActivityKind.EXTERNAL_ONLY
    } else {
        WorkoutCalendarActivityKind.APP_OR_MIXED
    }
}
