package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Static 2D projection of the first skeleton frame for preview surfaces.
 *
 * Filament cannot initialize in Android Studio previews or Robolectric because it needs the
 * Android JNI library and a GL surface. This composable keeps those previews meaningful (and
 * renderable) by drawing the same skeleton JSON without native rendering. Runtime rendering in
 * [WearSkeletonMotionPreview] is unaffected.
 */
@Composable
internal fun StaticSkeletonPreview(
    skeletonJson: String,
    modifier: Modifier = Modifier,
    backgroundColor: Color,
    primaryFill: Color,
    viewYawDegrees: Float,
    viewPitchDegrees: Float,
) {
    val skeleton = remember(skeletonJson) { runCatching { StaticSkeleton.parse(skeletonJson) }.getOrNull() }
    Canvas(
        modifier = modifier
            .fillMaxSize()
            .background(backgroundColor)
    ) {
        val current = skeleton ?: return@Canvas
        val yaw = Math.toRadians(viewYawDegrees.toDouble())
        val pitch = Math.toRadians(viewPitchDegrees.toDouble())
        val cosYaw = cos(yaw)
        val sinYaw = sin(yaw)
        val cosPitch = cos(pitch)
        val sinPitch = sin(pitch)

        fun project(joint: StaticJoint): Offset {
            val x = joint.x * cosYaw + joint.z * sinYaw
            val depth = -joint.x * sinYaw + joint.z * cosYaw
            val y = joint.y * cosPitch - depth * sinPitch
            return Offset(x.toFloat(), -y.toFloat())
        }

        val projected = current.joints.mapValues { (_, joint) -> project(joint) }
        if (projected.size < 2) return@Canvas

        var minX = Float.MAX_VALUE
        var maxX = -Float.MAX_VALUE
        var minY = Float.MAX_VALUE
        var maxY = -Float.MAX_VALUE
        projected.values.forEach { point ->
            minX = min(minX, point.x)
            maxX = max(maxX, point.x)
            minY = min(minY, point.y)
            maxY = max(maxY, point.y)
        }
        val padding = 16.dp.toPx()
        val availableWidth = (size.width - padding * 2f).coerceAtLeast(1f)
        val availableHeight = (size.height - padding * 2f).coerceAtLeast(1f)
        val spanX = (maxX - minX).coerceAtLeast(1e-3f)
        val spanY = (maxY - minY).coerceAtLeast(1e-3f)
        val scale = min(availableWidth / spanX, availableHeight / spanY)
        val offsetX = (size.width - spanX * scale) / 2f - minX * scale
        val offsetY = (size.height - spanY * scale) / 2f - minY * scale

        fun place(point: Offset): Offset = Offset(point.x * scale + offsetX, point.y * scale + offsetY)

        val strokeWidth = (size.minDimension * 0.028f).coerceAtLeast(1f)
        current.bones.forEach { (startName, endName) ->
            val start = projected[startName] ?: return@forEach
            val end = projected[endName] ?: return@forEach
            drawLine(
                color = primaryFill,
                start = place(start),
                end = place(end),
                strokeWidth = strokeWidth,
                cap = StrokeCap.Round,
            )
        }
        val jointRadius = strokeWidth * 1.15f
        projected.values.forEach { point ->
            drawCircle(color = primaryFill, radius = jointRadius, center = place(point))
        }
    }
}

private data class StaticJoint(val x: Float, val y: Float, val z: Float)

private class StaticSkeleton(
    val joints: Map<String, StaticJoint>,
    val bones: List<Pair<String, String>>,
) {
    companion object {
        private val bones = listOf(
            "pelvis" to "neck",
            "neck" to "head",
            "neck" to "left_shoulder",
            "neck" to "right_shoulder",
            "left_shoulder" to "left_elbow",
            "left_elbow" to "left_wrist",
            "right_shoulder" to "right_elbow",
            "right_elbow" to "right_wrist",
            "pelvis" to "left_hip",
            "pelvis" to "right_hip",
            "left_hip" to "left_knee",
            "left_knee" to "left_ankle",
            "right_hip" to "right_knee",
            "right_knee" to "right_ankle",
        )

        fun parse(json: String): StaticSkeleton? {
            val root = JSONObject(json)
            val frames = root.optJSONArray("frames") ?: return null
            if (frames.length() == 0) return null
            val jointsJson = frames.getJSONObject(0).optJSONObject("joints") ?: return null
            val joints = buildMap {
                jointsJson.keys().forEach { name ->
                    val values = jointsJson.optJSONArray(name) ?: return@forEach
                    if (values.length() < 3) return@forEach
                    put(
                        name,
                        StaticJoint(
                            x = values.optDouble(0).toFloat(),
                            y = values.optDouble(1).toFloat(),
                            z = values.optDouble(2).toFloat(),
                        ),
                    )
                }
            }
            if (joints.isEmpty()) return null
            return StaticSkeleton(
                joints = joints,
                bones = bones.filter { (start, end) -> start in joints && end in joints },
            )
        }
    }
}
