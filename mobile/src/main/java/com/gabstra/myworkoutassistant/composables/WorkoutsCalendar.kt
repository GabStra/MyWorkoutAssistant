package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.getStartOfWeek
import com.gabstra.myworkoutassistant.optionalClip
import com.gabstra.myworkoutassistant.screens.WorkoutCalendarActivityKind
import com.gabstra.myworkoutassistant.shared.DailyWorkoutGoal
import com.gabstra.myworkoutassistant.shared.DisabledContentGray
import com.gabstra.myworkoutassistant.shared.Yellow
import com.kizitonwose.calendar.compose.CalendarState
import com.kizitonwose.calendar.compose.HorizontalCalendar
import com.kizitonwose.calendar.compose.rememberCalendarState
import com.kizitonwose.calendar.core.CalendarDay
import com.kizitonwose.calendar.core.DayPosition
import com.kizitonwose.calendar.core.OutDateStyle
import com.kizitonwose.calendar.core.daysOfWeek
import com.kizitonwose.calendar.core.nextMonth
import com.kizitonwose.calendar.core.previousMonth
import kotlinx.coroutines.launch
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.Month
import java.time.YearMonth
import java.time.format.TextStyle
import java.time.temporal.WeekFields
import java.util.Locale

fun YearMonth.displayText(short: Boolean = false, locale: Locale = Locale.getDefault()): String {
    return "${this.month.displayText(short = short, locale = locale).replaceFirstChar { it.titlecase(locale) }} ${this.year}"
}

fun Month.displayText(short: Boolean = true, locale: Locale = Locale.getDefault()): String {
    val style = if (short) TextStyle.SHORT else TextStyle.FULL
    return getDisplayName(style, locale)
}

fun DayOfWeek.displayText(uppercase: Boolean = false, locale: Locale = Locale.getDefault()): String {
    return getDisplayName(TextStyle.SHORT, locale).let { value ->
        if (uppercase) value.uppercase(locale) else value
    }
}

@Composable
fun MonthHeader(
    modifier: Modifier = Modifier,
    daysOfWeek: List<DayOfWeek> = emptyList(),
) {
    val locale = LocalLocale.current.platformLocale
    Row(modifier.fillMaxWidth().padding(bottom = 2.dp)) {
        for (dayOfWeek in daysOfWeek) {
            Text(
                modifier = Modifier.weight(1f),
                textAlign = TextAlign.Center,
                color = MaterialTheme.colorScheme.onBackground,
                text = dayOfWeek.displayText(locale = locale),
                style = MaterialTheme.typography.bodyLarge,
            )
        }
    }
}

/** Physical left/right edges of a selected week, accounting for the row's layout direction. */
internal fun selectedWeekBorderCaps(
    isWeekStart: Boolean,
    isWeekEnd: Boolean,
    layoutDirection: LayoutDirection,
): Pair<Boolean, Boolean> = if (layoutDirection == LayoutDirection.Ltr) {
    isWeekStart to isWeekEnd
} else {
    isWeekEnd to isWeekStart
}

@Composable
private fun Day(
    day: CalendarDay,
    currentDate: LocalDate,
    firstDayOfWeek: DayOfWeek,
    isInSelectedWeek: Boolean = false,
    isSelectedWeekStart: Boolean = false,
    isSelectedWeekEnd: Boolean = false,
    isInCompletedWeek: Boolean = false,
    goal: DailyWorkoutGoal?,
    showDayProgress: Boolean,
    selected: Boolean,
    activityKind: WorkoutCalendarActivityKind = WorkoutCalendarActivityKind.NONE,
    onClick: (CalendarDay) -> Unit = {},
) {
    val layoutDirection = LocalLayoutDirection.current
    val borderCaps = selectedWeekBorderCaps(isSelectedWeekStart, isSelectedWeekEnd, layoutDirection)
    val primaryColor = MaterialTheme.colorScheme.primary
    val onBackgroundColor = MaterialTheme.colorScheme.onBackground

    val isOutOfBounds = day.position in listOf(DayPosition.InDate, DayPosition.OutDate)
    val isAfterToday = day.date > currentDate
    val currentWeekStart = remember(currentDate, firstDayOfWeek) { getStartOfWeek(currentDate, firstDayOfWeek) }
    val currentWeekEnd = remember(currentWeekStart) { currentWeekStart.plusDays(6) }
    val isFutureInCurrentWeek = remember(day, currentWeekStart, currentWeekEnd, currentDate) {
        day.date.isAfter(currentDate) && !day.date.isBefore(currentWeekStart) && !day.date.isAfter(currentWeekEnd)
    }
    val isClickEnabled = !isAfterToday || isFutureInCurrentWeek || goal != null
    val progressDescription = goal?.let {
        stringResource(R.string.day_goal_count, it.completedCount, it.sessions.size)
    }

    val isExternalOnly = activityKind == WorkoutCalendarActivityKind.EXTERNAL_ONLY
    val shouldHighlight = activityKind != WorkoutCalendarActivityKind.NONE
    Box(
        Modifier
            .fillMaxWidth()
            .padding(
                horizontal = 0.dp,
                vertical = 1.dp
            )
            .drawBehind {
                if (isInSelectedWeek) {
                    val strokeWidth = 2f
                    val half = strokeWidth / 2f
                    val borderColor = when {
                        isInCompletedWeek -> Yellow
                        else -> primaryColor
                    }
                    val backgroundColor = when {
                        isInCompletedWeek -> Yellow.copy(alpha = 0.25f)
                        else -> primaryColor.copy(alpha = 0.25f)
                    }

                    //drawRect(color = backgroundColor)
                    // Horizontal lines: inset by half stroke so full stroke is drawn (pixel-perfect)
                    drawLine(
                        color = borderColor,
                        start = Offset(0f, half),
                        end = Offset(size.width, half),
                        strokeWidth = strokeWidth
                    )
                    drawLine(
                        color = borderColor,
                        start = Offset(0f, size.height - half),
                        end = Offset(size.width, size.height - half),
                        strokeWidth = strokeWidth
                    )
                    // Vertical lines: inset by half stroke so full stroke is drawn (same thickness as horizontal)
                    if (borderCaps.first) {
                        drawLine(
                            color = borderColor,
                            start = Offset(half, 0f),
                            end = Offset(half, size.height),
                            strokeWidth = strokeWidth
                        )
                    }
                    if (borderCaps.second) {
                        drawLine(
                            color = borderColor,
                            start = Offset(size.width - half, 0f),
                            end = Offset(size.width - half, size.height),
                            strokeWidth = strokeWidth
                        )
                    }
                }
            }
    , contentAlignment = Alignment.Center) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            modifier = Modifier
                .fillMaxWidth()
                .semantics { if (progressDescription != null) stateDescription = progressDescription }
                .clickable(
                    interactionSource = remember { MutableInteractionSource() },
                    indication = null,
                    enabled = isClickEnabled,
                    onClick = {
                        onClick(day)
                    },
                )
                .padding(vertical = if (showDayProgress) 3.dp else 5.dp)
        ) {

            val highlightBackgroundColor = when {
                isOutOfBounds && isInCompletedWeek -> Yellow.copy(0.5f)
                isOutOfBounds -> MaterialTheme.colorScheme.primary.copy(0.5f)
                isInCompletedWeek -> Yellow
                else ->  MaterialTheme.colorScheme.primary
            }

            val textColor = when {
                isExternalOnly && isOutOfBounds -> onBackgroundColor.copy(alpha = 0.5f)
                isExternalOnly -> onBackgroundColor
                shouldHighlight -> MaterialTheme.colorScheme.background
                isOutOfBounds -> DisabledContentGray
                isAfterToday && goal == null -> DisabledContentGray
                else -> MaterialTheme.colorScheme.onBackground
            }

            val shape = if(shouldHighlight) CircleShape else null

            Box {
                Box(
                    modifier = Modifier
                        .then(
                            if (selected && showDayProgress) Modifier.border(2.dp, primaryColor, CircleShape)
                            else Modifier
                        )
                        .optionalClip(shape)
                        .size(30.dp)
                        .then(
                            if (shouldHighlight && shape != null && !isExternalOnly) {
                                Modifier.background(
                                    color = highlightBackgroundColor,
                                    shape = shape
                                )
                            } else if (isExternalOnly && shape != null) {
                                Modifier.border(
                                    width = 1.dp,
                                    color = textColor,
                                    shape = shape
                                )
                            } else {
                                Modifier
                            }
                        ),
                    contentAlignment = Alignment.Center
                ){
                    Text(
                        modifier = Modifier.fillMaxWidth(),
                        text = day.date.dayOfMonth.toString(),
                        color = textColor,
                        textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.titleMedium
                    )
                }
                if (showDayProgress && goal != null && !isAfterToday) {
                    val met = goal.completedCount == goal.sessions.size
                    if (met || day.date < currentDate) {
                        val colors = MaterialTheme.colorScheme
                        Icon(
                            imageVector = if (met) Icons.Filled.Check else Icons.Filled.Close,
                            contentDescription = null,
                            tint = if (met) colors.onSecondary else colors.onError,
                            modifier = Modifier
                                .align(Alignment.BottomEnd)
                                .offset(x = 7.dp, y = 3.dp)
                                .size(15.dp)
                                .background(colors.background, CircleShape)
                                .padding(1.5.dp)
                                .background(if (met) colors.secondary else colors.error, CircleShape)
                                .padding(1.dp),
                        )
                    }
                }
            }

            if (showDayProgress) {
                Text(
                    text = if (goal == null) "" else "${goal.completedCount}/${goal.sessions.size}",
                    style = MaterialTheme.typography.labelSmall,
                    color = if (isAfterToday) MaterialTheme.colorScheme.onSurfaceVariant else onBackgroundColor,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
fun SimpleCalendarTitle(
    calendarState: CalendarState,
    currentMonth: YearMonth, // Assuming this is the actual current real-world month
    startMonth: YearMonth,
    endMonth: YearMonth
) {
    val locale = LocalLocale.current.platformLocale

    val scope = rememberCoroutineScope()

    // Use the Month from the state, not the initial currentMonth param for comparison logic
    var currentVisibleMonthYearMonth by remember(calendarState.firstVisibleMonth.yearMonth) { mutableStateOf(calendarState.firstVisibleMonth.yearMonth) }

    // Check if we can navigate backward (previous month >= startMonth)
    val canGoBack = remember(currentVisibleMonthYearMonth, startMonth) {
        currentVisibleMonthYearMonth.previousMonth >= startMonth
    }

    // Check if we can navigate forward (next month <= endMonth)
    val canGoForward = remember(currentVisibleMonthYearMonth, endMonth) {
        currentVisibleMonthYearMonth.nextMonth <= endMonth
    }

    Row(
        verticalAlignment = Alignment.CenterVertically,
        modifier = Modifier.fillMaxWidth() // Good practice for Rows like this
    ) {
        val navIconColors = IconButtonDefaults.iconButtonColors(
            contentColor = MaterialTheme.colorScheme.onBackground,
            disabledContentColor = DisabledContentGray
        )
        Box(
            modifier = Modifier.size(48.dp),
            contentAlignment = Alignment.Center
        ) {
            if (canGoBack) {
                IconButton(
                    onClick = {
                        scope.launch {
                            currentVisibleMonthYearMonth = calendarState.firstVisibleMonth.yearMonth.previousMonth
                            calendarState.scrollToMonth(calendarState.firstVisibleMonth.yearMonth.previousMonth)
                        }
                    },
                    colors = navIconColors
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                        contentDescription = stringResource(R.string.loc_previous_month)
                    )
                }
            }
        }

        Text(
            modifier = Modifier.weight(1f),
            text = currentVisibleMonthYearMonth.displayText(locale = locale), // Use the animated month
            style = MaterialTheme.typography.titleMedium,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.onBackground
        )

        Box(
            modifier = Modifier.size(48.dp),
            contentAlignment = Alignment.Center
        ) {
            if (canGoForward) {
                IconButton(
                    onClick = {
                        scope.launch {
                            currentVisibleMonthYearMonth = calendarState.firstVisibleMonth.yearMonth.nextMonth
                            calendarState.scrollToMonth(calendarState.firstVisibleMonth.yearMonth.nextMonth)
                        }
                    },
                    colors = navIconColors
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Filled.ArrowForward,
                        contentDescription = stringResource(R.string.loc_next_month)
                    )
                }
            }
        }
    }


}

@Composable
fun WorkoutsCalendar(
    modifier: Modifier = Modifier,
    selectedDate: CalendarDay,
    selectedWeekStart: LocalDate,
    selectedWeekEnd: LocalDate,
    completedWeekStarts: Set<LocalDate> = emptySet(),
    onDayClicked: (CalendarState,CalendarDay) -> Unit,
    activityKindForDay: (CalendarDay) -> WorkoutCalendarActivityKind,
    activityDates: Set<LocalDate> = emptySet(),
    dailyGoals: Map<LocalDate, DailyWorkoutGoal> = emptyMap(),
    currentDate: LocalDate = LocalDate.now(),
){
    val currentMonth = YearMonth.from(currentDate)

    // Calculate available months from all activity dates.
    val availableMonths = remember(activityDates, dailyGoals) {
        (activityDates + dailyGoals.keys)
            .map { YearMonth.from(it) }
            .distinct()
            .sorted()
    }

    val startMonth = remember(availableMonths, currentMonth) {
        minOf(availableMonths.firstOrNull() ?: currentMonth, currentMonth)
    }
    val endMonth = remember(availableMonths, currentMonth) {
        maxOf(availableMonths.lastOrNull() ?: currentMonth, currentMonth)
    }

    val locale = LocalLocale.current.platformLocale
    val firstDayOfWeek = remember(locale) { WeekFields.of(locale).firstDayOfWeek }
    val daysOfWeek = remember(firstDayOfWeek) { daysOfWeek(firstDayOfWeek) }

    // Keep cells aligned within a week without reserving a counter line in unrelated weeks.
    val weeksWithGoals = remember(dailyGoals, firstDayOfWeek) {
        dailyGoals.keys.mapTo(mutableSetOf()) { getStartOfWeek(it, firstDayOfWeek) }
    }

    val calendarState = rememberCalendarState(
        startMonth = startMonth,
        endMonth = endMonth,
        firstVisibleMonth = currentMonth,
        firstDayOfWeek = firstDayOfWeek,
        outDateStyle = OutDateStyle.EndOfRow,
    )

    Column(
        modifier = modifier,
    ){
        SimpleCalendarTitle(
            calendarState = calendarState,
            currentMonth = currentMonth,
            startMonth = startMonth,
            endMonth = endMonth
        )
        HorizontalCalendar(
            modifier = Modifier.padding(5.dp).padding(horizontal = 5.dp),
            state = calendarState,
            calendarScrollPaged = false,
            userScrollEnabled = false,
            dayContent = { day ->
                val dayWeekStart = getStartOfWeek(day.date, firstDayOfWeek)
                val isCompletedWeek = completedWeekStarts.contains(dayWeekStart)
                Day(
                    day = day,
                    currentDate = currentDate,
                    firstDayOfWeek = firstDayOfWeek,
                    isInSelectedWeek = !day.date.isBefore(selectedWeekStart) && !day.date.isAfter(selectedWeekEnd),
                    isSelectedWeekStart = day.date == selectedWeekStart,
                    isSelectedWeekEnd = day.date == selectedWeekEnd,
                    isInCompletedWeek = isCompletedWeek,
                    goal = dailyGoals[day.date],
                    showDayProgress = dayWeekStart in weeksWithGoals,
                    selected = selectedDate.date == day.date,
                    activityKind = activityKindForDay(day),
                ) { selectedCalendarDay ->
                    onDayClicked(calendarState,selectedCalendarDay)
                }
            },
            monthHeader = {
                MonthHeader(daysOfWeek = daysOfWeek)
            },
        )
    }


}
