package com.gabstra.myworkoutassistant.composables

import android.annotation.SuppressLint
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.foundation.lazy.TransformingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberTransformingLazyColumnState
import androidx.wear.compose.material3.ButtonDefaults
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.SurfaceTransformation
import androidx.wear.compose.material3.Text
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.presentation.theme.tertiaryContent
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.R as SharedR
import com.gabstra.myworkoutassistant.shared.WorkoutHistory
import com.gabstra.myworkoutassistant.shared.workout.history.knownDurationSecondsOrNull
import com.gabstra.myworkoutassistant.shared.workout.model.IncompleteWorkout
import com.gabstra.myworkoutassistant.shared.workout.recovery.CalibrationRecoveryChoice
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryPromptUiState
import com.gabstra.myworkoutassistant.shared.workout.recovery.RecoveryResumeOptions
import com.gabstra.myworkoutassistant.shared.workout.recovery.TimerRecoveryChoice
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.UUID

@Composable
internal fun RecoveryDialog(
    show: Boolean,
    workout: IncompleteWorkout?,
    uiState: RecoveryPromptUiState,
    onDismiss: () -> Unit,
    onResume: (IncompleteWorkout, RecoveryResumeOptions) -> Unit,
    onDiscard: (IncompleteWorkout) -> Unit
) {
    if (!show || workout == null) return

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnBackPress = true,
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false
        )
    ) {
        RecoveryDialogContent(workout, uiState, onDismiss, onResume, onDiscard)
    }
}

@Composable
private fun RecoveryDialogContent(
    workout: IncompleteWorkout,
    uiState: RecoveryPromptUiState,
    onDismiss: () -> Unit,
    onResume: (IncompleteWorkout, RecoveryResumeOptions) -> Unit,
    onDiscard: (IncompleteWorkout) -> Unit
) {
    val showTimerChoice = uiState.showTimerOptions
    val showCalibrationChoice = uiState.showCalibrationOptions
    val showResumeButton = uiState.showResumeButton
    val resolvedWorkoutName = uiState.workoutName.ifBlank { workout.workoutName }
    val resolvedExerciseName = uiState.exerciseName
    val startedText = uiState.workoutStartTime?.format(
        DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT)
            .withLocale(LocalLocale.current.platformLocale)
    ).orEmpty()
    val context = LocalContext.current
    val elapsedText = formatElapsedDuration(
        seconds = workout.workoutHistory.knownDurationSecondsOrNull() ?: 0,
        context = context,
    )
    val details = listOf(
        stringResource(R.string.page_recovery_label_exercise) to resolvedExerciseName,
        stringResource(R.string.page_recovery_label_elapsed) to elapsedText,
        stringResource(R.string.page_recovery_label_started) to startedText
    ).filter { it.second.isNotBlank() }
    var timerChoice by remember(workout.workoutHistory.id) { mutableStateOf(TimerRecoveryChoice.CONTINUE) }
    var calibrationChoice by remember(workout.workoutHistory.id) { mutableStateOf(CalibrationRecoveryChoice.CONTINUE) }
    val resumeWithChoices: (TimerRecoveryChoice, CalibrationRecoveryChoice) -> Unit = { timer, calibration ->
        onResume(
            workout,
            RecoveryResumeOptions(
                timerChoice = timer,
                calibrationChoice = calibration
            )
        )
    }

    val state = rememberTransformingLazyColumnState()
    val spec = rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.75f)
        ),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.6f)
        )
    )

    val screen = LocalConfiguration.current
    ScreenScaffold(
        contentPadding = PaddingValues(
            horizontal = screen.screenWidthDp.dp * 0.10f,
            vertical = screen.screenHeightDp.dp * (if (screen.screenHeightDp >= 225) 0.14f else 0.12f)
        ),
        modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background),
        scrollState = state,
        scrollIndicator = {
            ScrollIndicator(
                state = state,
                colors = ScrollIndicatorDefaults.colors(
                    indicatorColor = MaterialTheme.colorScheme.onBackground,
                    trackColor = MediumDarkGray
                )
            )
        }
    ) { contentPadding ->
        TransformingLazyColumn(
            modifier = Modifier.fillMaxSize(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
            contentPadding = contentPadding,
            state = state,
        ) {
            item {
                Text(
                    text = resolvedWorkoutName.ifBlank { stringResource(SharedR.string.incomplete_workout_singular) },
                    modifier = Modifier.fillMaxWidth(0.78f),
                    style = MaterialTheme.typography.titleMedium,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onBackground
                )
            }
            item {
                Text(
                    text = stringResource(SharedR.string.recovery_resume_or_discard_body),
                    modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp),
                    style = MaterialTheme.typography.bodySmall,
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.tertiaryContent
                )
            }

            if (showResumeButton) {
                item {
                    RecoveryChoiceButton(
                        modifier = Modifier.transformedHeight(this, spec).height(48.dp),
                        transformation = SurfaceTransformation(spec),
                        contentDescription = stringResource(R.string.page_recovery_cd_resume),
                        text = stringResource(R.string.page_recovery_resume),
                        colors = ButtonDefaults.buttonColors(),
                        onClick = {
                            resumeWithChoices(timerChoice, calibrationChoice)
                        }
                    )
                }
            }

            if (showTimerChoice) {
                item {
                    RecoverySectionHeader(
                        text = stringResource(SharedR.string.recovery_section_timer),
                        modifier = Modifier
                            .fillMaxWidth()
                            .transformedHeight(this, spec)
                            .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }
                    )
                }
                item {
                    RecoveryChoiceButton(
                        modifier = Modifier.transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        contentDescription = stringResource(R.string.page_recovery_cd_timer_continue),
                        text = stringResource(R.string.page_recovery_continue),
                        colors = ButtonDefaults.buttonColors(),
                        onClick = {
                            timerChoice = TimerRecoveryChoice.CONTINUE
                            resumeWithChoices(TimerRecoveryChoice.CONTINUE, calibrationChoice)
                        }
                    )
                }
                item {
                    RecoveryChoiceButton(
                        modifier = Modifier.transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        contentDescription = stringResource(R.string.page_recovery_cd_timer_restart),
                        text = stringResource(R.string.page_recovery_restart),
                        onClick = {
                            timerChoice = TimerRecoveryChoice.RESTART
                            resumeWithChoices(TimerRecoveryChoice.RESTART, calibrationChoice)
                        }
                    )
                }
            }

            if (showCalibrationChoice) {
                item {
                    RecoverySectionHeader(
                        text = stringResource(SharedR.string.recovery_section_calibration),
                        modifier = Modifier
                            .fillMaxWidth()
                            .transformedHeight(this, spec)
                            .graphicsLayer { with(spec) { applyContainerTransformation(scrollProgress) } }
                    )
                }
                item {
                    RecoveryChoiceButton(
                        modifier = Modifier.transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        contentDescription = stringResource(R.string.page_recovery_cd_calibration_continue),
                        text = stringResource(R.string.page_recovery_continue),
                        colors = ButtonDefaults.buttonColors(),
                        onClick = {
                            calibrationChoice = CalibrationRecoveryChoice.CONTINUE
                            resumeWithChoices(timerChoice, CalibrationRecoveryChoice.CONTINUE)
                        }
                    )
                }
                item {
                    RecoveryChoiceButton(
                        modifier = Modifier.transformedHeight(this, spec),
                        transformation = SurfaceTransformation(spec),
                        contentDescription = stringResource(R.string.page_recovery_cd_calibration_restart),
                        text = stringResource(R.string.page_recovery_restart),
                        onClick = {
                            calibrationChoice = CalibrationRecoveryChoice.RESTART
                            resumeWithChoices(timerChoice, CalibrationRecoveryChoice.RESTART)
                        }
                    )
                }
            }

            details.forEach { (label, value) ->
                item {
                    Column(
                        modifier = Modifier.fillMaxWidth(0.9f).padding(top = 4.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.tertiaryContent,
                            textAlign = TextAlign.Center
                        )
                        Text(
                            text = value,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onBackground,
                            textAlign = TextAlign.Center
                        )
                    }
                }
            }

            item {
                RecoveryChoiceButton(
                    modifier = Modifier.padding(top = 4.dp).transformedHeight(this, spec),
                    transformation = SurfaceTransformation(spec),
                    contentDescription = stringResource(R.string.page_recovery_cd_discard),
                    text = stringResource(SharedR.string.incomplete_workout_discard),
                    onClick = { onDiscard(workout) }
                )
            }

            item {
                RecoveryChoiceButton(
                    modifier = Modifier.transformedHeight(this, spec),
                    transformation = SurfaceTransformation(spec),
                    contentDescription = stringResource(R.string.page_recovery_cd_dismiss),
                    text = stringResource(SharedR.string.incomplete_workout_dismiss),
                    onClick = onDismiss
                )
            }
        }
    }
}

@Composable
private fun RecoverySectionHeader(
    text: String,
    modifier: Modifier = Modifier
) {
    val currentLocale = LocalLocale.current.platformLocale
    Text(
        text = text.uppercase(currentLocale),
        modifier = modifier.padding(horizontal = 25.dp),
        style = workoutSectionLabelTextStyle(),
        color = MaterialTheme.colorScheme.onBackground,
        textAlign = TextAlign.Center
    )
}

@Composable
private fun RecoveryChoiceButton(
    modifier: Modifier = Modifier,
    transformation: SurfaceTransformation? = null,
    contentDescription: String,
    text: String,
    colors: androidx.wear.compose.material3.ButtonColors = ButtonDefaults.filledTonalButtonColors(),
    onClick: () -> Unit
) {
    ButtonWithText(
        modifier = modifier
            .semantics { this.contentDescription = contentDescription }
            .fillMaxWidth(),
        transformation = transformation,
        text = text,
        colors = colors,
        onClick = onClick
    )
}

@SuppressLint("DefaultLocale")
private fun formatElapsedDuration(seconds: Int, context: android.content.Context): String {
    if (seconds <= 0) return ""
    val duration = Duration.ofSeconds(seconds.toLong())
    val totalHours = duration.toHours()
    val minutes = duration.toMinutesPart()
    val remainingSeconds = duration.toSecondsPart()
    return if (totalHours > 0) {
        context.getString(R.string.components_duration_hours_minutes, totalHours, minutes)
    } else {
        context.getString(R.string.components_duration_minutes_seconds, minutes, remainingSeconds)
    }
}

@WearDevicePreviews
@Composable
private fun ResumeSessionPreview() = RecoveryPreview()

@WearDevicePreviews
@Composable
private fun ResumeTimerPreview() = RecoveryPreview(timer = true)

@WearDevicePreviews
@Composable
private fun ResumeCalibrationPreview() = RecoveryPreview(calibration = true)

@Composable
private fun RecoveryPreview(timer: Boolean = false, calibration: Boolean = false) {
    val previewStartedAt = LocalDateTime.of(2026, 4, 7, 18, 15)
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline
    ) {
        RecoveryDialogContent(
            workout = IncompleteWorkout(
                workoutHistory = WorkoutHistory(
                    id = UUID.fromString("11111111-1111-1111-1111-111111111111"),
                    workoutId = UUID.fromString("22222222-2222-2222-2222-222222222222"),
                    date = LocalDate.of(2026, 4, 7),
                    time = LocalTime.of(18, 15),
                    startTime = previewStartedAt,
                    duration = 4_582,
                    heartBeatRecords = emptyList(),
                    isDone = false,
                    hasBeenSentToHealth = false,
                    globalId = UUID.fromString("33333333-3333-3333-3333-333333333333")
                ),
                workoutName = "Push Day A",
                workoutId = UUID.fromString("22222222-2222-2222-2222-222222222222")
            ),
            uiState = RecoveryPromptUiState(
                workoutName = "Push Day A",
                exerciseName = "Incline Dumbbell Press",
                workoutStartTime = previewStartedAt,
                showTimerOptions = timer,
                showCalibrationOptions = calibration
            ),
            onDismiss = {},
            onResume = { _, _ -> },
            onDiscard = {}
        )
    }
}
