package com.gabstra.myworkoutassistant.composables.workout.pages

import com.gabstra.myworkoutassistant.composables.WearSkeletonMotionPreview

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearPreviewDevices
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.wear.compose.material3.CircularProgressIndicator
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.motionrenderer.WearMovementBundlePreview
import com.gabstra.myworkoutassistant.motionrenderer.loadWearMovementBundle
import com.gabstra.myworkoutassistant.presentation.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import com.gabstra.myworkoutassistant.shared.workoutcomponents.Exercise
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

@Composable
fun ExerciseAnimationPage(
    exercise: Exercise,
    modifier: Modifier = Modifier,
    isActive: Boolean = true,
    dragRotationHorizontalInset: Dp = 0.dp,
    dragRotationEnabled: Boolean = true,
    dragRotationDegreesPerPixel: Float = 0.45f,
) {
    val movementRef = exercise.movementRef
    if (movementRef == null) {
        MovementStatusMessage(
            text = stringResource(R.string.components_no_movement),
            modifier = modifier,
        )
        return
    }

    val context = LocalContext.current
    val isInspectionMode = LocalInspectionMode.current
    if (isInspectionMode) {
        WearSkeletonMotionPreview(
            skeletonJson = rememberInspectionSkeletonJson(),
            modifier = modifier.fillMaxSize(),
            animated = true,
            orbitView = false,
            dragRotationHorizontalInset = dragRotationHorizontalInset,
            isRenderingActive = isActive,
        )
        return
    }

    val movementJson by produceState<String?>(initialValue = null, movementRef) {
        while (true) {
            val loadedJson = withContext(Dispatchers.IO) {
                ExerciseMovementStorage.readMovementJson(context, movementRef)
            }
            if (loadedJson != null) {
                value = loadedJson
                return@produceState
            }
            delay(1_000)
        }
    }

    when {
        movementJson != null -> {
            val expectsBundle = movementRef.format ==
                com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON
            val bundle = remember(movementJson) {
                if (!expectsBundle) null else runCatching {
                    loadWearMovementBundle(movementJson.orEmpty())
                }.getOrNull()
            }
            if (bundle != null) {
                var selectedSegmentId by remember(movementJson) {
                    mutableStateOf(bundle.segments.first().id)
                }
                Column(modifier = modifier.fillMaxSize()) {
                    if (bundle.segments.size > 1) {
                        Row(
                            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = androidx.compose.foundation.layout.Arrangement.Center,
                        ) {
                            bundle.segments.forEach { segment ->
                                Text(
                                    text = segment.label,
                                    modifier = Modifier
                                        .semantics {
                                            selected = segment.id == selectedSegmentId
                                            role = Role.RadioButton
                                        }
                                        .clickable { selectedSegmentId = segment.id }
                                        .padding(horizontal = 8.dp, vertical = 6.dp),
                                    color = if (segment.id == selectedSegmentId) {
                                        MaterialTheme.colorScheme.primary
                                    } else MaterialTheme.colorScheme.onSurface,
                                    style = MaterialTheme.typography.labelSmall,
                                )
                            }
                        }
                    }
                    WearMovementBundlePreview(
                        bundleJson = movementJson.orEmpty(),
                        segmentId = selectedSegmentId,
                        modifier = Modifier.weight(1f).fillMaxWidth(),
                        backgroundColor = MaterialTheme.colorScheme.background,
                        primaryFill = MaterialTheme.colorScheme.primary,
                        animated = true,
                        orbitView = false,
                        dragRotationEnabled = dragRotationEnabled,
                        dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
                        dragRotationHorizontalInset = dragRotationHorizontalInset,
                        isRenderingActive = isActive,
                    )
                }
            } else if (expectsBundle || runCatching {
                    com.google.gson.JsonParser.parseString(movementJson.orEmpty()).asJsonObject.has("segments")
                }.getOrDefault(false)) {
                MovementStatusMessage(
                    text = stringResource(R.string.components_no_movement),
                    modifier = modifier,
                )
            } else WearSkeletonMotionPreview(
                skeletonJson = movementJson.orEmpty(),
                modifier = modifier.fillMaxSize(),
                animated = true,
                orbitView = false,
                dragRotationHorizontalInset = dragRotationHorizontalInset,
                dragRotationEnabled = dragRotationEnabled,
                dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
                isRenderingActive = isActive,
            )
        }

        else -> {
            val syncing = stringResource(R.string.components_movement_syncing)
            Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(
                    modifier = Modifier.size(32.dp).semantics { contentDescription = syncing },
                    strokeWidth = 4.dp,
                )
            }
        }
    }
}

@Composable
private fun rememberInspectionSkeletonJson(): String {
    val resources = LocalResources.current
    return remember(resources) {
        runCatching {
            resources.openRawResource(R.raw.pull_up_preview_skeleton)
                .bufferedReader()
                .use { it.readText() }
        }.getOrDefault(InspectionSkeletonJson)
    }
}

private const val InspectionSkeletonJson = """
{
  "fps": 3,
  "bounds": { "minX": -0.55, "maxX": 0.55, "minY": 0.0, "maxY": 1.8, "minZ": -0.35, "maxZ": 0.35 },
  "frames": [
    {
      "joints": {
        "pelvis": [0.0, 0.9, 0.0],
        "neck": [0.0, 1.45, 0.0],
        "head": [0.0, 1.68, 0.02],
        "left_shoulder": [-0.22, 1.36, 0.0],
        "right_shoulder": [0.22, 1.36, 0.0],
        "left_elbow": [-0.32, 1.05, 0.0],
        "right_elbow": [0.32, 1.05, 0.0],
        "left_wrist": [-0.34, 0.78, 0.0],
        "right_wrist": [0.34, 0.78, 0.0],
        "left_hip": [-0.13, 0.82, 0.0],
        "right_hip": [0.13, 0.82, 0.0],
        "left_knee": [-0.14, 0.44, 0.02],
        "right_knee": [0.14, 0.44, 0.02],
        "left_ankle": [-0.14, 0.08, 0.0],
        "right_ankle": [0.14, 0.08, 0.0]
      }
    },
    {
      "joints": {
        "pelvis": [0.0, 0.78, 0.02],
        "neck": [0.0, 1.30, 0.06],
        "head": [0.0, 1.54, 0.08],
        "left_shoulder": [-0.22, 1.22, 0.06],
        "right_shoulder": [0.22, 1.22, 0.06],
        "left_elbow": [-0.32, 0.98, 0.03],
        "right_elbow": [0.32, 0.98, 0.03],
        "left_wrist": [-0.34, 0.78, 0.0],
        "right_wrist": [0.34, 0.78, 0.0],
        "left_hip": [-0.13, 0.72, 0.02],
        "right_hip": [0.13, 0.72, 0.02],
        "left_knee": [-0.16, 0.42, 0.15],
        "right_knee": [0.16, 0.42, 0.15],
        "left_ankle": [-0.14, 0.08, 0.0],
        "right_ankle": [0.14, 0.08, 0.0]
      }
    },
    {
      "joints": {
        "pelvis": [0.0, 0.66, 0.04],
        "neck": [0.0, 1.15, 0.12],
        "head": [0.0, 1.40, 0.13],
        "left_shoulder": [-0.23, 1.08, 0.12],
        "right_shoulder": [0.23, 1.08, 0.12],
        "left_elbow": [-0.33, 0.92, 0.08],
        "right_elbow": [0.33, 0.92, 0.08],
        "left_wrist": [-0.34, 0.78, 0.0],
        "right_wrist": [0.34, 0.78, 0.0],
        "left_hip": [-0.13, 0.62, 0.04],
        "right_hip": [0.13, 0.62, 0.04],
        "left_knee": [-0.18, 0.38, 0.24],
        "right_knee": [0.18, 0.38, 0.24],
        "left_ankle": [-0.14, 0.08, 0.0],
        "right_ankle": [0.14, 0.08, 0.0]
      }
    },
    {
      "joints": {
        "pelvis": [0.0, 0.78, 0.02],
        "neck": [0.0, 1.30, 0.06],
        "head": [0.0, 1.54, 0.08],
        "left_shoulder": [-0.22, 1.22, 0.06],
        "right_shoulder": [0.22, 1.22, 0.06],
        "left_elbow": [-0.32, 0.98, 0.03],
        "right_elbow": [0.32, 0.98, 0.03],
        "left_wrist": [-0.34, 0.78, 0.0],
        "right_wrist": [0.34, 0.78, 0.0],
        "left_hip": [-0.13, 0.72, 0.02],
        "right_hip": [0.13, 0.72, 0.02],
        "left_knee": [-0.16, 0.42, 0.15],
        "right_knee": [0.16, 0.42, 0.15],
        "left_ankle": [-0.14, 0.08, 0.0],
        "right_ankle": [0.14, 0.08, 0.0]
      }
    },
    {
      "joints": {
        "pelvis": [0.0, 0.9, 0.0],
        "neck": [0.0, 1.45, 0.0],
        "head": [0.0, 1.68, 0.02],
        "left_shoulder": [-0.22, 1.36, 0.0],
        "right_shoulder": [0.22, 1.36, 0.0],
        "left_elbow": [-0.32, 1.05, 0.0],
        "right_elbow": [0.32, 1.05, 0.0],
        "left_wrist": [-0.34, 0.78, 0.0],
        "right_wrist": [0.34, 0.78, 0.0],
        "left_hip": [-0.13, 0.82, 0.0],
        "right_hip": [0.13, 0.82, 0.0],
        "left_knee": [-0.14, 0.44, 0.02],
        "right_knee": [0.14, 0.44, 0.02],
        "left_ankle": [-0.14, 0.08, 0.0],
        "right_ankle": [0.14, 0.08, 0.0]
      }
    }
  ]
}
"""

@Preview(
    name = "Wear Movement Preview [Watch4 40mm]",
    group = "Exercise Animation",
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = "Wear Movement Preview [Watch7 44mm]",
    group = "Exercise Animation",
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
@Composable
private fun ExerciseAnimationPageWearPreview() {
    MyWorkoutAssistantTheme {
        WearSkeletonMotionPreview(
            skeletonJson = rememberInspectionSkeletonJson(),
            modifier = Modifier.fillMaxSize(),
            animated = true,
            orbitView = false,
        )
    }
}

@Composable
private fun MovementStatusMessage(
    text: String,
    modifier: Modifier = Modifier,
) {
    Box(
        // Away from the edges, where a round screen cuts the text off.
        modifier = modifier.fillMaxSize().padding(horizontal = 20.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.bodyMedium,
            textAlign = TextAlign.Center,
        )
    }
}
