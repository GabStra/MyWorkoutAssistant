package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalInspectionMode
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.MaterialTheme
import com.gabstra.myworkoutassistant.motionrenderer.SkeletonMotionPreview

@Composable
fun WearSkeletonMotionPreview(
    skeletonJson: String,
    modifier: Modifier = Modifier,
    animated: Boolean = true,
    viewYawDegrees: Float = -28f,
    viewPitchDegrees: Float = 15f,
    orbitView: Boolean = false,
    loopRestartFadeMillis: Int = 0,
    dragRotationEnabled: Boolean = true,
    dragRotationDegreesPerPixel: Float = 0.45f,
    dragRotationHorizontalInset: Dp = 0.dp,
    isRenderingActive: Boolean = true,
    segmentPlayback: com.gabstra.myworkoutassistant.motionrenderer.WearMovementPlayback? = null,
) {
    if (LocalInspectionMode.current) {
        // Filament needs the Android JNI library and a GL surface, neither of which exists in
        // Studio preview or Robolectric. Render a static projection of the same skeleton input
        // in inspection mode so previews stay representative without changing runtime rendering.
        StaticSkeletonPreview(
            skeletonJson = skeletonJson,
            modifier = modifier,
            backgroundColor = MaterialTheme.colorScheme.background,
            primaryFill = MaterialTheme.colorScheme.primary,
            viewYawDegrees = viewYawDegrees,
            viewPitchDegrees = viewPitchDegrees,
        )
        return
    }

    SkeletonMotionPreview(
        skeletonJson = skeletonJson,
        modifier = modifier,
        backgroundColor = MaterialTheme.colorScheme.background,
        primaryFill = MaterialTheme.colorScheme.primary,
        animated = animated,
        viewYawDegrees = viewYawDegrees,
        viewPitchDegrees = viewPitchDegrees,
        orbitView = orbitView,
        loopRestartFadeMillis = loopRestartFadeMillis,
        dragRotationEnabled = dragRotationEnabled,
        dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
        dragRotationHorizontalInset = dragRotationHorizontalInset,
        isRenderingActive = isRenderingActive,
        segmentPlayback = segmentPlayback,
    )
}
