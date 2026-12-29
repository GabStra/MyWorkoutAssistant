package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.shared.workout.presentation.sessionDisplayName
import com.gabstra.myworkoutassistant.composables.styledMetricSuffixes
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent

import androidx.compose.foundation.background
import androidx.compose.foundation.selection.triStateToggleable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.state.ToggleableState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.TriStateCheckbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.key
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.WorkoutTypes
import com.gabstra.myworkoutassistant.composables.AppSecondaryButton
import com.gabstra.myworkoutassistant.composables.ExpandableContainer
import com.gabstra.myworkoutassistant.composables.ExternalWorkoutSessionCard
import com.gabstra.myworkoutassistant.composables.FreeformSessionCard
import com.gabstra.myworkoutassistant.composables.ObjectiveProgressBar
import com.gabstra.myworkoutassistant.composables.SessionInfoPill
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.WorkoutHistoryCard
import com.gabstra.myworkoutassistant.composables.WorkoutsCalendar
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.isReservedWorkoutPlanName
import com.gabstra.myworkoutassistant.shared.DailyWorkoutGoal
import com.gabstra.myworkoutassistant.shared.WeeklyProgressSnapshot
import com.gabstra.myworkoutassistant.shared.Workout
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.WorkoutPlan
import com.gabstra.myworkoutassistant.composables.labelRes
import com.gabstra.myworkoutassistant.shared.Yellow
import com.gabstra.myworkoutassistant.shared.workout.model.WorkoutSessionStatus
import com.kizitonwose.calendar.compose.CalendarState
import com.kizitonwose.calendar.core.CalendarDay
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.UUID

data class WeeklyStatusWorkoutHistory(
    val workoutHistory: WorkoutHistory,
    val workout: Workout,
    val isExcludedFromWeeklyProgress: Boolean,
)

private fun <T> weeklyPlanSections(
    plans: List<WorkoutPlan>,
    rows: Collection<T>,
    workout: (T) -> Workout,
): List<Map.Entry<WorkoutPlan?, List<T>>> {
    val byId = plans.filterNot { isReservedWorkoutPlanName(it.name) }.associateBy { it.id }
    return rows.groupBy { byId[workout(it).workoutPlanId] }.entries
        .sortedBy { it.key?.order ?: Int.MAX_VALUE }
}

@Composable
private fun DailyGoalCard(date: LocalDate, goal: DailyWorkoutGoal, modifier: Modifier) {
    val locale = LocalLocale.current.platformLocale
    val today = LocalDate.now()
    StyledCard {
        Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
            Text(
                stringResource(R.string.day_goal_title, date.format(DateTimeFormatter.ofPattern("EEE d MMM", locale))),
                style = MaterialTheme.typography.titleMedium,
            )
            Text(
                stringResource(R.string.day_goal_count, goal.completedCount, goal.sessions.size),
                style = MaterialTheme.typography.bodyMedium,
            )
            for (session in goal.sessions) {
                val status = when {
                    session.completed -> R.string.day_goal_completed
                    date < today -> R.string.day_goal_missed
                    date == today -> R.string.day_goal_due
                    else -> R.string.day_goal_planned
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(session.workout.sessionDisplayName(), modifier = Modifier.weight(1f))
                    Text(
                        stringResource(status),
                        style = MaterialTheme.typography.labelLarge,
                        color = when {
                            session.completed -> MaterialTheme.colorScheme.primary
                            date < today -> MaterialTheme.colorScheme.error
                            else -> MaterialTheme.colorScheme.onSurfaceVariant
                        },
                    )
                }
            }
        }
    }
}

@Composable
fun WorkoutsStatusTab(
    isLoading: Boolean,
    hasObjectives: Boolean,
    selectedDate: CalendarDay,
    selectedWeekStart: LocalDate,
    selectedWeekEnd: LocalDate,
    completedWeekStarts: Set<LocalDate>,
    selectedWeekSessionsByDate: Map<LocalDate, List<WorkoutStatusSessionEntry>>?,
    weeklyProgressSnapshot: WeeklyProgressSnapshot,
    appViewModel: AppViewModel,
    onDayClicked: (CalendarState, CalendarDay) -> Unit,
    activityKindForDay: (CalendarDay) -> WorkoutCalendarActivityKind,
    onSaveWeeklyProgressSelection: (Set<UUID>) -> Unit,
    onClearWeeklyProgressSelection: () -> Unit,
    activityDates: Set<LocalDate> = emptySet(),
    dailyGoals: Map<LocalDate, DailyWorkoutGoal> = emptyMap(),
    workoutHistorySessionStatuses: Map<UUID, WorkoutSessionStatus?>? = null,
    hasHistorySyncConflict: Boolean = false,
    onReviewHistorySyncConflict: (() -> Unit)? = null,
    workoutPlans: List<WorkoutPlan> = emptyList(),
) {
    val scrollState = rememberScrollState()
    val currentLocale = LocalLocale.current.platformLocale
    val timeFormatter = remember(currentLocale) {
        DateTimeFormatter.ofPattern("HH:mm", currentLocale)
    }
    var showWeeklyProgressDialog by remember(selectedWeekStart, weeklyProgressSnapshot.eligibleSessions) { mutableStateOf(false) }
    var pendingIncludedWorkoutGlobalIds by remember { mutableStateOf<Set<UUID>>(emptySet()) }

    val selectedWeekLabel = remember(selectedWeekStart, selectedWeekEnd, currentLocale) {
        val startWeekDate = selectedWeekStart
        val startWeekMonth = startWeekDate.format(DateTimeFormatter.ofPattern("MMM", currentLocale))
        val endWeekDate = selectedWeekEnd
        val endWeekMonth = endWeekDate.format(DateTimeFormatter.ofPattern("MMM", currentLocale))

        if (startWeekMonth == endWeekMonth) {
            "${startWeekDate.dayOfMonth} - ${endWeekDate.dayOfMonth} $startWeekMonth"
        } else {
            "${startWeekDate.dayOfMonth} $startWeekMonth - ${endWeekDate.dayOfMonth} $endWeekMonth"
        }
    }

    if (showWeeklyProgressDialog) {
        StandardDialog(
            onDismissRequest = { showWeeklyProgressDialog = false },
            title = stringResource(R.string.loc_scr_weekly_progress_settings),
            body = {
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Text(
                        text = stringResource(R.string.loc_scr_weekly_progress_settings_body, selectedWeekLabel),
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodyMedium,
                    )

                    if (weeklyProgressSnapshot.isOverrideBoundary) {
                        AppSecondaryButton(
                            modifier = Modifier.fillMaxWidth(),
                            text = stringResource(R.string.loc_scr_remove_saved_start_week),
                            onClick = {
                                showWeeklyProgressDialog = false
                                onClearWeeklyProgressSelection()
                            },
                            minHeight = 40.dp,
                        )
                    }

                    if (weeklyProgressSnapshot.eligibleSessions.isEmpty()) {
                        Text(
                            text = stringResource(R.string.loc_scr_no_weekly_target_workouts),
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    } else {
                        Column(
                            modifier = Modifier.fillMaxWidth(),
                            verticalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            val sections = weeklyPlanSections(workoutPlans, weeklyProgressSnapshot.eligibleSessions) { it.workout }
                            sections.forEach { (plan, goals) ->
                                if (plan == null) {
                                    Text(
                                        text = stringResource(R.string.settings_workouts_without_plan),
                                        style = MaterialTheme.typography.titleSmall,
                                    )
                                } else {
                                    val selectedCount = goals.count { it.includedBy(pendingIncludedWorkoutGlobalIds) }
                                    val state = when (selectedCount) {
                                        0 -> ToggleableState.Off
                                        goals.size -> ToggleableState.On
                                        else -> ToggleableState.Indeterminate
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth()
                                            .clip(MaterialTheme.shapes.small)
                                            .triStateToggleable(state = state, role = Role.Checkbox, onClick = {
                                                val ids = goals.flatMap { it.globalIds }
                                                pendingIncludedWorkoutGlobalIds = if (state == ToggleableState.On) {
                                                    pendingIncludedWorkoutGlobalIds - ids.toSet()
                                                } else {
                                                    pendingIncludedWorkoutGlobalIds + ids
                                                }
                                            })
                                            .heightIn(min = 48.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                                    ) {
                                        TriStateCheckbox(state = state, onClick = null)
                                        Text(
                                            text = plan.name,
                                            style = MaterialTheme.typography.titleSmall,
                                            color = MaterialTheme.colorScheme.primary,
                                        )
                                    }
                                }
                                goals.forEach { goal ->
                                    val isChecked = goal.includedBy(pendingIncludedWorkoutGlobalIds)
                                    val toggle = {
                                        pendingIncludedWorkoutGlobalIds = if (isChecked) {
                                            pendingIncludedWorkoutGlobalIds - goal.globalIds
                                        } else {
                                            pendingIncludedWorkoutGlobalIds + goal.globalIds
                                        }
                                    }
                                    Row(
                                        modifier = Modifier.fillMaxWidth()
                                            .clip(MaterialTheme.shapes.small)
                                            .toggleable(value = isChecked, role = Role.Checkbox) { toggle() }
                                            .heightIn(min = 48.dp)
                                            .padding(start = Spacing.lg, top = 4.dp, bottom = 4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                                    ) {
                                        Checkbox(checked = isChecked, onCheckedChange = null)
                                        Column(
                                            modifier = Modifier.weight(1f),
                                            verticalArrangement = Arrangement.spacedBy(2.dp)
                                        ) {
                                            Text(
                                                text = goal.workout.sessionDisplayName(),
                                                color = MaterialTheme.colorScheme.onSurface,
                                                style = MaterialTheme.typography.bodyLarge,
                                            )
                                            Text(
                                                text = stringResource(
                                                    R.string.loc_scr_weekly_target,
                                                    goal.target
                                                ),
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                style = MaterialTheme.typography.bodySmall,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            },
            confirmText = stringResource(R.string.common_save),
            onConfirm = {
                showWeeklyProgressDialog = false
                onSaveWeeklyProgressSelection(pendingIncludedWorkoutGlobalIds)
            },
            dismissText = stringResource(R.string.common_cancel),
            onDismissButton = { showWeeklyProgressDialog = false },
        )
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = Spacing.sm)
            .verticalScroll(scrollState)
            .padding(horizontal = Spacing.md),
        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
    ) {
        if (hasHistorySyncConflict) {
            StyledCard {
                Column(modifier = Modifier.fillMaxWidth().padding(Spacing.md)) {
                    Text(
                        text = stringResource(R.string.history_sync_mismatch),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onBackground,
                    )
                    if (onReviewHistorySyncConflict != null) {
                        TextButton(onClick = onReviewHistorySyncConflict) {
                            Text(stringResource(R.string.history_sync_review))
                        }
                    }
                }
            }
        }
        val overrideStartLabel = remember(weeklyProgressSnapshot.effectiveOverrideWeekStart, currentLocale) {
            weeklyProgressSnapshot.effectiveOverrideWeekStart?.format(
                DateTimeFormatter.ofPattern("d MMM yyyy", currentLocale)
            )
        }
        StyledCard {
            WorkoutsCalendar(
                selectedDate = selectedDate,
                selectedWeekStart = selectedWeekStart,
                selectedWeekEnd = selectedWeekEnd,
                completedWeekStarts = completedWeekStarts,
                onDayClicked = { calendarState, day ->
                    onDayClicked(calendarState, day)
                },
                activityKindForDay = { day -> activityKindForDay(day) },
                activityDates = activityDates,
                dailyGoals = dailyGoals,
            )
        }
            if (isLoading) {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(Spacing.md),
                    contentAlignment = Alignment.Center
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(32.dp),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                }
            } else {
                val sectionModifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = Spacing.md, vertical = Spacing.sm)
                dailyGoals[selectedDate.date]?.let { goal ->
                    DailyGoalCard(selectedDate.date, goal, sectionModifier)
                }
                if (hasObjectives) {
                    StyledCard {
                        Column(
                            modifier = sectionModifier,
                            verticalArrangement = Arrangement.spacedBy(Spacing.xs),
                        ) {
                            Text(
                                text = stringResource(R.string.loc_scr_weekly_progress_title, selectedWeekLabel),
                                style = MaterialTheme.typography.titleMedium,
                                color = MaterialTheme.colorScheme.onBackground,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            ExpandableContainer(
                                isOpen = false,
                                expandIconModifier = Modifier.padding(start = Spacing.md),
                                title = { modifier ->
                                    Row(
                                        modifier = modifier.fillMaxWidth().heightIn(min = 40.dp),
                                        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Text(
                                            text = styledMetricSuffixes("${(weeklyProgressSnapshot.objectiveProgress * 100).toInt()}%", MaterialTheme.colorScheme.tertiaryContent, "%"),
                                            style = MaterialTheme.typography.titleMedium,
                                            color = MaterialTheme.colorScheme.onBackground,
                                        )
                                        ObjectiveProgressBar(
                                            Modifier.weight(1f),
                                            progress = weeklyProgressSnapshot.objectiveProgress.toFloat(),
                                            color = if (weeklyProgressSnapshot.objectiveProgress >= 1f) Yellow
                                                else MaterialTheme.colorScheme.primary,
                                        )
                                    }
                                },
                                content = {
                                    Column(
                                        modifier = Modifier.fillMaxWidth().padding(top = Spacing.xs),
                                        verticalArrangement = Arrangement.spacedBy(Spacing.xs),
                                    ) {
                                        if (weeklyProgressSnapshot.weeklyWorkoutsByActualTarget.isEmpty()) {
                                            Text(
                                                modifier = Modifier.fillMaxWidth().padding(Spacing.sm),
                                                text = stringResource(R.string.loc_scr_no_workouts_selected_weekly),
                                                color = MaterialTheme.colorScheme.onBackground,
                                                style = MaterialTheme.typography.bodyMedium,
                                                textAlign = TextAlign.Center,
                                            )
                                        } else {
                                            val sections = weeklyPlanSections(
                                                workoutPlans, weeklyProgressSnapshot.weeklyWorkoutsByActualTarget.entries
                                            ) { it.key }
                                            sections.forEach { (plan, rows) ->
                                                val showHeading = plan != null || sections.size > 1
                                                if (showHeading) {
                                                    Text(
                                                        text = plan?.name ?: stringResource(R.string.settings_workouts_without_plan),
                                                        style = MaterialTheme.typography.titleSmall,
                                                        color = MaterialTheme.colorScheme.primary,
                                                    )
                                                }
                                                rows.forEach { (workout, pair) ->
                                                    Row(
                                                        modifier = Modifier.fillMaxWidth()
                                                            .padding(start = if (showHeading) Spacing.md else 0.dp),
                                                        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                                                        verticalAlignment = Alignment.CenterVertically,
                                                    ) {
                                                        Text(
                                                            text = workout.sessionDisplayName(),
                                                            modifier = Modifier.weight(1f),
                                                            color = MaterialTheme.colorScheme.onBackground,
                                                            style = MaterialTheme.typography.bodyLarge,
                                                        )
                                                        Text(
                                                            text = "${pair.first}/${pair.second}",
                                                            color = MaterialTheme.colorScheme.onBackground,
                                                            style = MaterialTheme.typography.bodyLarge,
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                        AppSecondaryButton(
                                            modifier = Modifier.fillMaxWidth(),
                                            text = stringResource(R.string.choose_weekly_workouts),
                                            textAlign = TextAlign.Center,
                                            onClick = {
                                                pendingIncludedWorkoutGlobalIds = weeklyProgressSnapshot.includedWorkoutGlobalIds
                                                showWeeklyProgressDialog = true
                                            },
                                        )
                                    }
                                },
                            )
                        }
                    }
                }

                StyledCard {
                    Column(
                        modifier = sectionModifier,
                        verticalArrangement = Arrangement.spacedBy(Spacing.xs)
                    ) {
                        Text(
                            modifier = Modifier.fillMaxWidth(),
                            text = stringResource(R.string.loc_scr_workout_history_title, selectedWeekLabel),
                            style = MaterialTheme.typography.titleMedium,
                            color = MaterialTheme.colorScheme.onBackground,
                        )

                        if (selectedWeekSessionsByDate.isNullOrEmpty()) {
                            Box(
                                modifier = Modifier.fillMaxSize(),
                                contentAlignment = Alignment.Center
                            ) {
                                Text(
                                    modifier = Modifier.padding(vertical = Spacing.sm),
                                    text = stringResource(R.string.loc_scr_no_workouts_this_week),
                                    textAlign = TextAlign.Center,
                                    color = MaterialTheme.colorScheme.onBackground,
                                )
                            }
                        } else {
                            val dayFormatter = DateTimeFormatter.ofPattern("EEE d MMM", currentLocale)
                            Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                                selectedWeekSessionsByDate.entries
                                    .sortedBy { it.key }
                                    .forEach { (date, daySessions) ->
                                    Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                                    Text(
                                        modifier = Modifier.fillMaxWidth(),
                                        text = date.format(dayFormatter),
                                        style = MaterialTheme.typography.titleSmall,
                                        textAlign = TextAlign.Start,
                                        color = MaterialTheme.colorScheme.onBackground
                                    )
                                    WorkoutHistoriesByWorkoutGroup(
                                        daySessions = daySessions,
                                        appViewModel = appViewModel,
                                        timeFormatter = timeFormatter,
                                        sessionStatusesByHistoryId = workoutHistorySessionStatuses,
                                    )
                                }
                                }
                            }
                        }
                    }
                }
        }
    }
}

@Composable
private fun WorkoutHistoriesByWorkoutGroup(
    daySessions: List<WorkoutStatusSessionEntry>,
    appViewModel: AppViewModel,
    timeFormatter: DateTimeFormatter,
    sessionStatusesByHistoryId: Map<UUID, WorkoutSessionStatus?>?,
) {
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        groupAdjacentWorkoutStatusSessions(daySessions).forEach { group ->
            val first = group.first()
            val stableKey = when (first) {
                is AppWorkoutStatusSessionEntry -> "app:${first.weeklyStatusWorkoutHistory.workoutHistory.id}"
                is ExternalWorkoutStatusSessionEntry -> "external:${first.session.id}"
                is FreeformWorkoutStatusSessionEntry -> "freeform:${first.sessionId}"
            }
            key(stableKey) {
                if (group.size == 1) {
                    WorkoutStatusSessionRow(first, appViewModel, timeFormatter, sessionStatusesByHistoryId)
                } else {
                    val name = when (first) {
                        is AppWorkoutStatusSessionEntry -> first.weeklyStatusWorkoutHistory.workout.name
                        is ExternalWorkoutStatusSessionEntry ->
                            WorkoutTypes.GetStringResourceFromInt(first.session.exerciseType)
                                ?.let { stringResource(it) } ?: first.session.exerciseTypeLabel
                        is FreeformWorkoutStatusSessionEntry -> stringResource(R.string.sensor_freeform_type)
                    }
                    ExpandableContainer(
                        modifier = Modifier.fillMaxWidth(),
                        title = { modifier ->
                            Column(modifier = modifier.padding(start = Spacing.sm)) {
                                Text(name, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onBackground)
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        text = pluralStringResource(R.plurals.weekly_history_session_count, group.size, group.size),
                                        modifier = Modifier.weight(1f),
                                        style = MaterialTheme.typography.bodyMedium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    )
                                    val sourceLabels = group.map { session ->
                                        when (session) {
                                            is ExternalWorkoutStatusSessionEntry -> stringResource(R.string.loc_scr_health_connect)
                                            is FreeformWorkoutStatusSessionEntry -> stringResource(R.string.sensor_freeform_type)
                                            is AppWorkoutStatusSessionEntry -> stringResource(
                                                session.weeklyStatusWorkoutHistory.workoutHistory.origin.labelRes()
                                            )
                                        }
                                    }.distinct()
                                    sourceLabels.forEach { label ->
                                        SessionInfoPill(
                                            text = label,
                                            backgroundColor = MaterialTheme.colorScheme.tertiaryContainer,
                                            contentColor = MaterialTheme.colorScheme.onTertiaryContainer,
                                        )
                                    }
                                }
                            }
                        },
                        content = {
                            Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                                group.forEach { session ->
                                    WorkoutStatusSessionRow(session, appViewModel, timeFormatter, sessionStatusesByHistoryId)
                                }
                            }
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun WorkoutStatusSessionRow(
    session: WorkoutStatusSessionEntry,
    appViewModel: AppViewModel,
    timeFormatter: DateTimeFormatter,
    sessionStatusesByHistoryId: Map<UUID, WorkoutSessionStatus?>?,
) {
    when (session) {
        is AppWorkoutStatusSessionEntry -> {
            val dayWorkout = session.weeklyStatusWorkoutHistory
            WorkoutHistoryCard(
                workoutHistory = dayWorkout.workoutHistory,
                workout = dayWorkout.workout,
                appViewModel = appViewModel,
                timeFormatter = timeFormatter,
                sessionStatus = sessionStatusesByHistoryId?.get(dayWorkout.workoutHistory.id),
                statusBadgeText = if (dayWorkout.isExcludedFromWeeklyProgress) {
                    stringResource(R.string.loc_scr_not_counted)
                } else null,
            )
        }
        is ExternalWorkoutStatusSessionEntry -> ExternalWorkoutSessionCard(
            session = session.session,
            appViewModel = appViewModel,
            timeFormatter = timeFormatter,
        )
        is FreeformWorkoutStatusSessionEntry -> FreeformSessionCard(
            sessionId = session.sessionId,
            profileId = session.profileId,
            startedAt = session.startedAt,
            endedAt = session.endedAt,
            appViewModel = appViewModel,
            timeFormatter = timeFormatter,
        )
    }
}
