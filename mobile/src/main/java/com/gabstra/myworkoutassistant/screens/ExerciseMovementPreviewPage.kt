package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.clickable
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.motionrenderer.SkeletonMotionPreview
import com.gabstra.myworkoutassistant.motionrenderer.WearMovementBundlePreview
import com.gabstra.myworkoutassistant.motionrenderer.loadWearMovementBundle
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

private const val InitialMovementRetryDelayMillis = 100L
private const val MaximumMovementRetryDelayMillis = 1_000L
private const val MaximumMovementLoadAttempts = 6

private sealed interface MovementLoadState {
    data object Loading : MovementLoadState
    data object Unavailable : MovementLoadState
    data class Available(val json: String, val isBundle: Boolean) : MovementLoadState
}

@Composable
fun ExerciseMovementAction(
    exercise: Exercise,
    modifier: Modifier = Modifier,
    title: String? = null,
) {
    val movementRef = exercise.movementRef ?: return
    val resolvedTitle = title ?: stringResource(R.string.exercise_movement)
    var showPreview by remember(exercise.id) { mutableStateOf(false) }

    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable { showPreview = true }
                .padding(vertical = Spacing.md),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = resolvedTitle,
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    text = stringResource(R.string.library_view_movement),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent,
                )
            }
            Icon(
                imageVector = Icons.AutoMirrored.Filled.ArrowForward,
                contentDescription = stringResource(R.string.loc_ex_view_named_cd, resolvedTitle),
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
    }

    if (showPreview) {
        StandardDialog(
            onDismissRequest = { showPreview = false },
            title = resolvedTitle,
            body = {
                ExerciseMovementPreviewPage(
                    exercise = exercise,
                    modifier = Modifier
                        .fillMaxWidth()
                        .aspectRatio(1f),
                )
            },
            dismissText = stringResource(R.string.common_close),
            onDismissButton = { showPreview = false },
            showConfirm = false,
            showDismiss = true,
        )
    }
}

@Composable
fun ExerciseMovementPreviewPage(
    exercise: Exercise,
    modifier: Modifier = Modifier,
) {
    ExerciseMovementPreviewPage(
        movementRef = exercise.movementRef,
        modifier = modifier,
    )
}

@Composable
fun ExerciseMovementPreviewPage(
    movementRef: ExerciseMovementRef?,
    modifier: Modifier = Modifier,
    dragRotationEnabled: Boolean = true,
    compactStatusIcons: Boolean = false,
    dragRotationDegreesPerPixel: Float = 0.45f,
) {
    if (movementRef == null) {
        MovementStatus(
            text = stringResource(R.string.loc_ex_no_movement_available),
            loading = false,
            compactStatusIcons = compactStatusIcons,
            modifier = modifier,
        )
        return
    }

    val context = LocalContext.current
    val movementState by produceState<MovementLoadState>(MovementLoadState.Loading, movementRef) {
        var retryDelayMillis = InitialMovementRetryDelayMillis
        repeat(MaximumMovementLoadAttempts) { attempt ->
            val loadedJson = withContext(Dispatchers.IO) {
                ExerciseMovementStorage.readMovementJson(context, movementRef)
            }
            if (loadedJson != null) {
                value = MovementLoadState.Available(
                    loadedJson,
                    movementRef.format == ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON,
                )
                return@produceState
            }
            if (attempt == MaximumMovementLoadAttempts - 1) return@repeat
            delay(retryDelayMillis)
            retryDelayMillis = (retryDelayMillis * 2).coerceAtMost(MaximumMovementRetryDelayMillis)
        }
        value = MovementLoadState.Unavailable
    }
    when (val state = movementState) {
        MovementLoadState.Loading -> MovementStatus(
            text = stringResource(R.string.loc_ex_loading_movement),
            loading = true,
            compactStatusIcons = compactStatusIcons,
            modifier = modifier,
        )
        MovementLoadState.Unavailable -> MovementStatus(
            text = stringResource(R.string.loc_ex_movement_unavailable),
            loading = false,
            compactStatusIcons = compactStatusIcons,
            modifier = modifier,
        )
        is MovementLoadState.Available -> ExerciseMovementPreviewPage(
            movementJson = state.json,
            modifier = modifier,
            dragRotationEnabled = dragRotationEnabled,
            dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
            isBundle = state.isBundle,
        )
    }
}

@Composable
private fun MovementStatus(
    text: String,
    loading: Boolean,
    compactStatusIcons: Boolean,
    modifier: Modifier = Modifier,
) {
    if (!compactStatusIcons) {
        MovementStatusMessage(text, modifier)
        return
    }
    Box(modifier = modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        if (loading) {
            CircularProgressIndicator(
                modifier = Modifier.size(22.dp),
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                strokeWidth = 2.dp,
            )
        } else {
            MovementUnavailablePlaceholder(
                contentDescription = text,
                modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun ExerciseMovementPreviewPage(
    movementJson: String?,
    modifier: Modifier = Modifier,
    dragRotationEnabled: Boolean = true,
    isBundle: Boolean? = null,
    dragRotationDegreesPerPixel: Float = 0.45f,
) {
    val backgroundColor = MaterialTheme.colorScheme.background
    val primaryFill = MaterialTheme.colorScheme.primary

    if (movementJson != null) {
        val parsedBundle = remember(movementJson, isBundle) {
            if (isBundle == false) null else runCatching { loadWearMovementBundle(movementJson) }.getOrNull()
        }
        if (parsedBundle != null) {
            var selectedSegmentId by remember(movementJson) {
                mutableStateOf(parsedBundle.segments.first().id)
            }
            Column(modifier = modifier.fillMaxSize()) {
                if (parsedBundle.segments.size > 1) {
                    var expanded by remember { mutableStateOf(false) }
                    Box {
                        Text(
                            text = parsedBundle.segments.first { it.id == selectedSegmentId }.label,
                            modifier = Modifier
                                .fillMaxWidth()
                                .semantics { role = Role.Button }
                                .clickable { expanded = true }
                                .padding(8.dp),
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.labelLarge,
                        )
                        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                            parsedBundle.segments.forEach { segment ->
                                DropdownMenuItem(
                                    text = { Text(segment.label) },
                                    onClick = {
                                        selectedSegmentId = segment.id
                                        expanded = false
                                    },
                                    modifier = Modifier.semantics {
                                        selected = segment.id == selectedSegmentId
                                        role = Role.RadioButton
                                    },
                                )
                            }
                        }
                    }
                }
                WearMovementBundlePreview(
                    bundleJson = movementJson,
                    segmentId = selectedSegmentId,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    backgroundColor = backgroundColor,
                    primaryFill = primaryFill,
                    animated = true,
                    orbitView = false,
                    dragRotationEnabled = dragRotationEnabled,
                    dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
                )
            }
        } else if (isBundle == true || runCatching { com.google.gson.JsonParser.parseString(movementJson).asJsonObject.has("segments") }.getOrDefault(false)) {
            MovementStatusMessage(
                text = stringResource(R.string.loc_ex_movement_unavailable),
                modifier = modifier,
            )
        } else SkeletonMotionPreview(
            skeletonJson = movementJson.orEmpty(),
            modifier = modifier.fillMaxSize(),
            backgroundColor = backgroundColor,
            primaryFill = primaryFill,
            animated = true,
            orbitView = false,
            dragRotationEnabled = dragRotationEnabled,
            dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
            // Non-looping movements stop on their final sample and expose Replay.
            loopRestartFadeMillis = 0,
        )
    } else {
        MovementStatusMessage(
            text = stringResource(R.string.loc_ex_movement_unavailable),
            modifier = modifier,
        )
    }
}

@Composable
private fun MovementStatusMessage(
    text: String,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier.fillMaxSize(),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.bodyMedium,
            textAlign = TextAlign.Center,
        )
    }
}
