package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.AppViewModel
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.HeartRateSessionCard
import com.gabstra.myworkoutassistant.composables.PrimarySurface
import com.gabstra.myworkoutassistant.composables.SecondarySurface
import com.gabstra.myworkoutassistant.formatTime
import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHealthConnectSessionDatabase
import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHealthConnectSessionEntity
import com.gabstra.myworkoutassistant.healthconnect.external.ExternalHeartRateSample
import com.gabstra.myworkoutassistant.healthconnect.external.normalizeExternalHeartRateSamples
import com.gabstra.myworkoutassistant.heart_rate.analyzeHeartRateSession
import com.gabstra.myworkoutassistant.heart_rate.HeartRateSessionAnalysis
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ExternalWorkoutSessionDetailScreen(
    appViewModel: AppViewModel,
    sessionId: String,
    onGoBack: () -> Unit,
) {
    val context = LocalContext.current
    val database = remember(context) { ExternalHealthConnectSessionDatabase.getDatabase(context) }
    var session by remember(sessionId) { mutableStateOf<ExternalHealthConnectSessionEntity?>(null) }
    var hasLoaded by remember(sessionId) { mutableStateOf(false) }

    LaunchedEffect(sessionId) {
        hasLoaded = false
        session = withContext(Dispatchers.IO) {
            database.externalHealthConnectSessionDao().getById(sessionId)
        }
        hasLoaded = true
    }

    val analysis = remember(
        session,
        appViewModel.userAge.value,
        appViewModel.workoutStore.measuredMaxHeartRate,
        appViewModel.workoutStore.restingHeartRate,
    ) {
        session?.let { currentSession ->
            analyzeHeartRateSession(
                heartRateSeries = normalizeExternalHeartRateSamples(
                    samples = currentSession.heartRateSamples,
                    durationSeconds = currentSession.durationSeconds,
                ),
                durationSeconds = currentSession.durationSeconds,
                userAge = appViewModel.userAge.value,
                measuredMaxHeartRate = appViewModel.workoutStore.measuredMaxHeartRate,
                restingHeartRate = appViewModel.workoutStore.restingHeartRate,
            )
        }
    }

    ExternalWorkoutSessionDetailScreenContent(
        session = session,
        analysis = analysis,
        hasLoaded = hasLoaded,
        userAge = appViewModel.userAge.value,
        measuredMaxHeartRate = appViewModel.workoutStore.measuredMaxHeartRate,
        restingHeartRate = appViewModel.workoutStore.restingHeartRate,
        onGoBack = onGoBack,
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ExternalWorkoutSessionDetailScreenContent(
    session: ExternalHealthConnectSessionEntity?,
    analysis: HeartRateSessionAnalysis?,
    hasLoaded: Boolean,
    userAge: Int,
    measuredMaxHeartRate: Int?,
    restingHeartRate: Int?,
    onGoBack: () -> Unit,
) {
    val context = LocalContext.current
    val currentLocale = LocalLocale.current.platformLocale
    val dateFormatter = remember(currentLocale) {
        DateTimeFormatter.ofLocalizedDate(FormatStyle.SHORT).withLocale(currentLocale)
    }
    val timeFormatter = remember(currentLocale) {
        DateTimeFormatter.ofPattern("HH:mm", currentLocale)
    }
    BreadcrumbScaffold(
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                    titleContentColor = MaterialTheme.colorScheme.onBackground,
                    navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                    actionIconContentColor = MaterialTheme.colorScheme.onBackground,
                ),
                title = {
                    Text(
                        modifier = Modifier.fillMaxWidth(),
                        textAlign = TextAlign.Center,
                        text = stringResource(R.string.loc_scr_external_session),
                        maxLines = 2,
                        style = MaterialTheme.typography.titleLarge,
                        color = MaterialTheme.colorScheme.onBackground,
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onGoBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.common_back),
                        )
                    }
                },
                actions = {
                    Box(modifier = Modifier.size(48.dp))
                },
            )
        },
    ) { paddingValues ->
        when {
            !hasLoaded -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(paddingValues),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(32.dp),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MediumDarkGray,
                    )
                }
            }

            session == null -> {
                Box(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(paddingValues),
                    contentAlignment = Alignment.Center,
                ) {
                    PrimarySurface(modifier = Modifier.padding(Spacing.md)) {
                        Text(
                            modifier = Modifier.padding(Spacing.md),
                            text = stringResource(R.string.loc_scr_external_session_not_found),
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }

            else -> {
                val currentSession = session!!
                val exerciseTypeLabel = localizedExternalExerciseTypeLabel(
                    context = context,
                    exerciseType = currentSession.exerciseType,
                    persistedLabel = currentSession.exerciseTypeLabel,
                )
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(paddingValues)
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = Spacing.md, vertical = Spacing.md),
                    verticalArrangement = Arrangement.spacedBy(Spacing.md),
                ) {
                    PrimarySurface {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(Spacing.md),
                            verticalArrangement = Arrangement.spacedBy(Spacing.md),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.Top,
                            ) {
                                Column(
                                    modifier = Modifier.weight(1f),
                                    verticalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Text(
                                        text = currentSession.title ?: exerciseTypeLabel,
                                        color = MaterialTheme.colorScheme.onBackground,
                                        style = MaterialTheme.typography.titleMedium,
                                        maxLines = 2,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    if (currentSession.title != null) {
                                        Text(
                                            text = exerciseTypeLabel,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                                            style = MaterialTheme.typography.bodyMedium,
                                        )
                                    }
                                }
                                Spacer(modifier = Modifier.width(Spacing.sm))
                                ExternalSessionBadge()
                            }

                            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                            Column(
                                modifier = Modifier.fillMaxWidth(),
                                verticalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                                    verticalAlignment = Alignment.Top,
                                ) {
                                    SessionDetailRow(
                                        modifier = Modifier.weight(1f),
                                        label = stringResource(R.string.workout_form_date_label),
                                        value = currentSession.startTime.format(dateFormatter),
                                    )
                                    SessionDetailRow(
                                        modifier = Modifier.weight(1f),
                                        label = stringResource(R.string.form_duration),
                                        value = formatTime(currentSession.durationSeconds),
                                    )
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                                    verticalAlignment = Alignment.Top,
                                ) {
                                    SessionDetailRow(
                                        modifier = Modifier.weight(1f),
                                        label = stringResource(R.string.loc_scr_start_time),
                                        value = currentSession.startTime.format(timeFormatter),
                                    )
                                    SessionDetailRow(
                                        modifier = Modifier.weight(1f),
                                        label = stringResource(R.string.loc_scr_end_time),
                                        value = currentSession.endTime.format(timeFormatter),
                                    )
                                }
                            }
                        }
                    }

                    if (analysis != null) {
                        HeartRateSessionCard(
                            title = stringResource(R.string.history_hr_during_workout),
                            analysis = analysis,
                            userAge = userAge,
                            measuredMaxHeartRate = measuredMaxHeartRate,
                            restingHeartRate = restingHeartRate,
                        )
                    } else {
                        PrimarySurface {
                            Text(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(Spacing.md),
                                text = stringResource(R.string.loc_scr_no_heart_rate_data),
                                color = MaterialTheme.colorScheme.onBackground,
                                style = MaterialTheme.typography.bodyMedium,
                                textAlign = TextAlign.Center,
                            )
                        }
                    }

                }
            }
        }
    }
}

private val previewExternalSession = ExternalHealthConnectSessionEntity(
    id = "preview-session",
    startTime = LocalDateTime.of(2025, 6, 14, 18, 30),
    endTime = LocalDateTime.of(2025, 6, 14, 19, 12),
    date = LocalDate.of(2025, 6, 14),
    time = LocalTime.of(18, 30),
    durationSeconds = 2_520,
    exerciseType = 0,
    exerciseTypeLabel = "Running",
    title = "Evening run",
    sourcePackageName = "com.example.fitness",
    sourceAppLabel = "Fitness",
    isAppOwned = false,
    lastSyncedAt = LocalDateTime.of(2025, 6, 14, 19, 13),
    averageHeartRate = 146,
    minHeartRate = 112,
    maxHeartRate = 174,
    heartRateSampleCount = 8,
    hasHeartRateData = true,
    heartRateSamples = listOf(
        ExternalHeartRateSample(0, 112),
        ExternalHeartRateSample(360, 132),
        ExternalHeartRateSample(720, 148),
        ExternalHeartRateSample(1_080, 156),
        ExternalHeartRateSample(1_440, 162),
        ExternalHeartRateSample(1_800, 174),
        ExternalHeartRateSample(2_160, 151),
        ExternalHeartRateSample(2_520, 128),
    ),
)

@Preview(name = "External workout detail - populated - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Dettaglio allenamento esterno - completo - Italiano", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExternalWorkoutSessionDetailPopulatedPreview() {
    MyWorkoutAssistantTheme {
        val session = previewExternalSession
        val analysis = remember {
            analyzeHeartRateSession(
                heartRateSeries = normalizeExternalHeartRateSamples(
                    samples = session.heartRateSamples,
                    durationSeconds = session.durationSeconds,
                ),
                durationSeconds = session.durationSeconds,
                userAge = 35,
                measuredMaxHeartRate = null,
                restingHeartRate = null,
            )
        }
        ExternalWorkoutSessionDetailScreenContent(
            session = session,
            analysis = analysis,
            hasLoaded = true,
            userAge = 35,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
            onGoBack = {},
        )
    }
}

@Preview(name = "External workout detail - no heart rate - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Dettaglio allenamento esterno - senza frequenza cardiaca - Italiano", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExternalWorkoutSessionDetailNoHeartRatePreview() {
    MyWorkoutAssistantTheme {
        ExternalWorkoutSessionDetailScreenContent(
            session = previewExternalSession.copy(
                title = null,
                heartRateSamples = emptyList(),
                heartRateSampleCount = 0,
                hasHeartRateData = false,
                averageHeartRate = null,
                minHeartRate = null,
                maxHeartRate = null,
            ),
            analysis = null,
            hasLoaded = true,
            userAge = 0,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
            onGoBack = {},
        )
    }
}

@Preview(name = "External workout detail - not found - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Dettaglio allenamento esterno - non trovato - Italiano", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ExternalWorkoutSessionDetailNotFoundPreview() {
    MyWorkoutAssistantTheme {
        ExternalWorkoutSessionDetailScreenContent(
            session = null,
            analysis = null,
            hasLoaded = true,
            userAge = 0,
            measuredMaxHeartRate = null,
            restingHeartRate = null,
            onGoBack = {},
        )
    }
}

@Composable
private fun ExternalSessionBadge() {
    SecondarySurface {
        Text(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
            text = stringResource(R.string.loc_scr_health_connect),
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = MaterialTheme.typography.labelMedium,
        )
    }
}

@Composable
private fun SessionDetailRow(
    modifier: Modifier = Modifier,
    label: String,
    value: String,
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Text(
            text = label,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = MaterialTheme.typography.labelMedium,
        )
        Text(
            text = value,
            color = MaterialTheme.colorScheme.onBackground,
            style = MaterialTheme.typography.bodyLarge,
        )
    }
}
