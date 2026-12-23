package com.gabstra.myworkoutassistant.motionrenderer

import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Log
import android.view.Choreographer
import android.view.Surface
import android.view.SurfaceView
import android.view.TextureView
import android.view.View
import android.widget.FrameLayout
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.BasicText
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitHorizontalTouchSlopOrCancellation
import androidx.compose.foundation.gestures.horizontalDrag
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChange
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.gabstra.myworkoutassistant.shared.MediumGray
import com.gabstra.myworkoutassistant.shared.MediumLightGray
import com.gabstra.myworkoutassistant.shared.MediumLighterGray
import com.gabstra.myworkoutassistant.shared.Orange
import com.google.android.filament.Camera
import com.google.android.filament.Engine
import com.google.android.filament.EntityManager
import com.google.android.filament.BufferObject
import com.google.android.filament.Filament
import com.google.android.filament.IndexBuffer
import com.google.android.filament.Material
import com.google.android.filament.MaterialInstance
import com.google.android.filament.RenderableManager
import com.google.android.filament.Renderer
import com.google.android.filament.Scene
import com.google.android.filament.SwapChain
import com.google.android.filament.Texture
import com.google.android.filament.VertexBuffer
import com.google.android.filament.Viewport
import com.google.android.filament.android.UiHelper
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementBundleCodec
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementPlayback
import java.util.concurrent.Executors
import java.util.concurrent.Semaphore
import java.io.BufferedOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.nio.ShortBuffer
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt
import com.google.android.filament.Box as FilamentBox
import com.google.android.filament.View as FilamentView

private const val OrbitDegreesPerSecond = 18f
// Position as three floats, then the normal in four bytes.
private const val BodyPoseStrideBytes = 16
private const val MaxCachedPoseBytes = 64 * 1024 * 1024
// Poses per second that stay on a 60 Hz screen for a whole number of refreshes each.
private val EvenPoseRates = intArrayOf(60, 30, 20, 15)
// The crown above the head joint and the heel below the ankle, as a share of the bones between them.
private const val HeadAndHeelShare = 1.15f
// The watch's floor: a disc at least this wide, so a standing figure is not left on a coin.
private const val MinFloorDiscRadius = 0.55f
private const val FloorDiscMargin = 0.2f
// A round screen curves in over the corners of the view, where a wide floor would be cut off.
private const val RoundScreenWidthMargin = 1.2f
private const val FloorDiscThickness = 0.04f
private const val FloorDiscSegments = 48
private const val FloorDiscTopGrey = 0.22f
private const val FloorDiscRimGrey = 0.38f
// Every nth prepared pose loads first, so the whole loop moves before every pose is there.
private const val CoarsePoseStride = 4
private const val FilamentPoseFloatCount = 7
private const val FilamentPoseStrideBytes = FilamentPoseFloatCount * 4
private const val FilamentPositionOffsetBytes = 0
private const val FilamentNormalOffsetBytes = 3 * 4
private const val FilamentColorFloatCount = 4
private const val FilamentColorStrideBytes = FilamentColorFloatCount * 4
private const val DragRotationDegreesPerPixel = 0.45f
private const val SkeletonPreviewContentDescription = "Exercise movement preview"
private const val SkeletonKeyLightYawOffsetDegrees = -25f
private const val SkeletonKeyLightElevationDegrees = 50f
private const val SkeletonAmbientLightLevel = 0.48f
private const val SkeletonKeyLightStrength = 0.32f
private const val SkeletonFillLightStrength = 0.15f
private const val SkeletonHemisphereLightStrength = 0.05f

private val SkeletonFallbackBackground = Color.Black

private data class SkeletonPalette(
    val limbFill: Color,
    val coreFill: Color,
    val headFill: Color,
    val jointFill: Color,
)

private fun createSkeletonPalette(primaryFill: Color): SkeletonPalette {
    return SkeletonPalette(
        limbFill = primaryFill,
        coreFill = primaryFill,
        headFill = primaryFill,
        jointFill = MediumGray,
    )
}

private fun Float.srgbToLinearChannel(): Float {
    val channel = coerceIn(0f, 1f)
    return if (channel <= 0.04045f) {
        channel / 12.92f
    } else {
        Math.pow(((channel + 0.055f) / 1.055f).toDouble(), 2.4).toFloat()
    }
}

private data class WearSkeleton(
    val fps: Float,
    val loopable: Boolean,
    val frames: List<WearSkeletonFrame>,
    val bounds: WearSkeletonBounds,
    val display: WearSkeletonDisplay,
    val renderFloorY: Float? = null,
    val groundContactMode: String? = null,
    val limbSidesByFrame: List<Map<LimbKey, WearSkeletonVec3>>,
    val bodyAxesByFrame: List<BodyAxes>,
    val fixedRig: FixedRigPlayback? = null,
    val displayTransform: WearSkeletonDisplayCoordinateTransform = WearSkeletonDisplayCoordinateTransform.None,
    val footRestPitchRadians: Map<String, Float> = emptyMap(),
    val nativeFootGeometry: WearNativeFootGeometry? = null,
    val sharedObject: SharedObjectPlayback? = null,
) {
    val bodyProportions by lazy { computeBodyProportions() }
}

enum class WearMovementPlayback { LOOP, ONCE, HOLD }

data class WearMovementSegment(
    val id: String,
    val label: String,
    val role: String,
    val playback: WearMovementPlayback,
    val skeletonJson: String,
    val sourceEvidence: com.google.gson.JsonElement,
)

data class WearMovementBundle(
    val contractSha256: String,
    val policyVersion: Int,
    val requiredRoles: List<String>,
    val segments: List<WearMovementSegment>,
)

/** Fully validates the envelope and every embedded skeleton before returning any segment. */
fun loadWearMovementBundle(bundleJson: String): WearMovementBundle {
    val decoded = ExerciseMovementBundleCodec.decode(bundleJson)
    val segments = decoded.segments.map { segment ->
        val skeleton = JsonParser.parseString(segment.skeletonJson)
        require(skeleton.isJsonObject && skeleton.asJsonObject.has("frames") &&
            skeleton.asJsonObject.get("frames").isJsonArray) {
            "Segment skeleton must contain a frame array."
        }
        validateWearSkeletonForBundle(segment.skeletonJson, segment.playback)
        WearMovementSegment(
            id = segment.id,
            label = segment.label,
            role = segment.role.name,
            playback = when (segment.playback) {
                ExerciseMovementPlayback.loop -> WearMovementPlayback.LOOP
                ExerciseMovementPlayback.once -> WearMovementPlayback.ONCE
                ExerciseMovementPlayback.hold -> WearMovementPlayback.HOLD
            },
            skeletonJson = segment.skeletonJson,
            sourceEvidence = checkNotNull(segment.sourceEvidence).deepCopy(),
        )
    }
    return WearMovementBundle(
        decoded.contract.sha256,
        decoded.contract.policyVersion,
        decoded.requiredRoles.map { it.name },
        segments,
    )
}

private fun validateWearSkeletonForBundle(
    skeletonJson: String,
    playback: ExerciseMovementPlayback,
) {
    val skeletonRoot = JsonParser.parseString(skeletonJson).asJsonObject
    val nestedLoopable = skeletonRoot.optionalJsonObject("loop")?.optionalBoolean("enabled") ?: true
    val requiredLoopable = playback == ExerciseMovementPlayback.loop
    require(nestedLoopable == requiredLoopable) {
        "Segment playback conflicts with skeleton loop.enabled."
    }
    parseWearSkeleton(skeletonJson)
}

internal data class WearNativeFootGeometry(
    val modelSha256: String,
    val left: WearNativeFootSideGeometry,
    val right: WearNativeFootSideGeometry,
)

internal data class WearNativeFootSideGeometry(
    val ankleToFootJointLengthMeters: Float,
    val heelFromAnkleLocalMeters: WearSkeletonVec3,
    val toeFromAnkleLocalMeters: WearSkeletonVec3,
    /** Optional explicit producer width; absent receipts keep the legacy cage. */
    val footProfile: WearNativeFootProfile? = null,
)

internal data class WearNativeFootProfile(
    val version: Int,
    val widthMeters: Float,
)

internal const val DISPLAY_FOOT_PROFILE_VERSION = 4

/**
 * Version used only for the visible shell. The stored profile still owns the
 * physical cage (sole contact and material binding). A valid native geometry
 * without a stored profile also renders the approved shared shell: missing
 * width metadata is not permission to show the legacy upper. Older valid
 * profiles render the approved shell without being migrated, while an
 * explicitly invalid version keeps the legacy display safely.
 */
internal fun displayFootProfileVersion(profile: WearNativeFootProfile?): Int =
    if (profile == null) DISPLAY_FOOT_PROFILE_VERSION
    else if (profile.version < 1) 0
    else maxOf(profile.version, DISPLAY_FOOT_PROFILE_VERSION)

internal data class WearNativeFootMeshVertices(
    val rings: List<List<WearSkeletonVec3>>,
    val rearTip: WearSkeletonVec3,
    val toeTip: WearSkeletonVec3,
)

private data class WearSkeletonDisplay(
    val viewYawDegrees: Float? = null,
    val viewPitchDegrees: Float? = null,
)

private data class WearSkeletonBounds(
    val minX: Float,
    val maxX: Float,
    val minY: Float,
    val maxY: Float,
    val minZ: Float,
    val maxZ: Float,
)

private data class WearSkeletonFrame(
    val joints: Map<String, WearSkeletonVec3>,
    val boneSides: Map<LimbKey, WearSkeletonVec3> = emptyMap(),
    val shoeOrientation: Map<String, WearSkeletonShoeOrientation> = emptyMap(),
    val contactSides: Map<LimbKey, WearSkeletonVec3> = emptyMap(),
)

private data class WearSkeletonShoeOrientation(
    val forward: WearSkeletonVec3,
    val side: WearSkeletonVec3,
)

private data class StableBodyProportions(
    val hipWidth: Float,
    val shoulderWidth: Float,
    val segmentLengths: Map<LimbKey, Float>,
)

internal data class SkeletonLoopPlayback(
    val frameIndex: Int,
    val visibility: Float,
    val motionElapsedSeconds: Double,
    val frameCursor: Double = frameIndex.toDouble(),
)

internal data class WearSkeletonVec3(
    val x: Float,
    val y: Float,
    val z: Float,
) {
    operator fun plus(other: WearSkeletonVec3) = WearSkeletonVec3(x + other.x, y + other.y, z + other.z)
    operator fun minus(other: WearSkeletonVec3) = WearSkeletonVec3(x - other.x, y - other.y, z - other.z)
    operator fun times(value: Float) = WearSkeletonVec3(x * value, y * value, z * value)

    fun length(): Float = sqrt(x * x + y * y + z * z)
    fun lerp(other: WearSkeletonVec3, amount: Float): WearSkeletonVec3 = this * (1f - amount) + other * amount
    fun normalizedOr(fallback: WearSkeletonVec3): WearSkeletonVec3 {
        val vectorLength = length()
        return if (vectorLength <= 0.0001f) fallback else this * (1f / vectorLength)
    }
    fun cross(other: WearSkeletonVec3): WearSkeletonVec3 = WearSkeletonVec3(
        x = y * other.z - z * other.y,
        y = z * other.x - x * other.z,
        z = x * other.y - y * other.x,
    )
    fun dot(other: WearSkeletonVec3): Float = x * other.x + y * other.y + z * other.z
}

internal fun nativeFootShoeVertices(
    ankle: WearSkeletonVec3,
    foot: WearSkeletonVec3,
    sideAxis: WearSkeletonVec3,
    fallbackSide: WearSkeletonVec3,
    geometry: WearNativeFootSideGeometry,
    footScale: Float,
    ankleRadius: Float = 0f,
): WearNativeFootMeshVertices {
    val bone = foot - ankle
    val boneLength = bone.length()
    require(boneLength > 0.0001f && geometry.ankleToFootJointLengthMeters > 0f) {
        "Native shoe geometry requires a nonzero ankle-to-foot bone."
    }
    val forward = bone * (1f / boneLength)
    val lateral = (sideAxis - forward * sideAxis.dot(forward))
        .normalizedOr(fallbackSide.projectOntoPlane(forward).normalizedOr(fallbackSide))
    val up = lateral.cross(forward).normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
    val factor = boneLength / geometry.ankleToFootJointLengthMeters
    val heel = geometry.heelFromAnkleLocalMeters * factor
    val toe = geometry.toeFromAnkleLocalMeters * factor
    val profile = geometry.footProfile
    // Profile v2 width is the producer's measured sole span; legacy receipts
    // keep the original bone/foot-scale cage until explicitly rebound.
    val halfWidth = if (profile != null) {
        factor * (0.5f * profile.widthMeters)
    } else {
        max(boneLength * 0.26f, footScale * 0.15f)
    }
    val height = max(boneLength * 0.28f, footScale * 0.15f)
    val stations = if (profile != null) {
        listOf(
            floatArrayOf(0f, -0.05f, 0.68f, 0.55f),
            floatArrayOf(0.60f, 0.12f, 1f, 0.72f),
            floatArrayOf(1f, -0.25f, 0.80f, 0.35f),
        )
    } else {
        listOf(
            floatArrayOf(0f, -0.05f, 0.78f, 0.55f),
            floatArrayOf(0.36f, 0.12f, 1f, 0.72f),
            floatArrayOf(1f, -0.25f, 0.76f, 0.35f),
        )
    }
    val rings = stations.map { (fraction, upScale, widthScale, heightScale) ->
        val local = heel.lerp(toe, fraction)
        val center = ankle + forward * local.x + lateral * local.y +
            up * (local.z + height * (upScale + 0.60f))
        val width = lateral * (halfWidth * widthScale)
        val depth = up * (height * heightScale)
        val topWidth = width * 0.88f
        val corners = listOf(
            center + topWidth + depth,
            center - topWidth + depth,
            center - width - depth,
            center + width - depth,
        )
        corners.indices.flatMap { index ->
            listOf(
                corners[index].lerp(corners[(index + corners.size - 1) % corners.size], 0.30f),
                corners[index].lerp(corners[(index + 1) % corners.size], 0.30f),
            )
        }.toMutableList()
    }.toMutableList()
    if (profile != null && profile.version >= 3) {
        // v3 visible form. Bottom vertices 5/6 keep the v2 sole contact
        // positions exactly; the remaining six points define one flat upper
        // plane with a sloped side to a low rounded toe in the measured sole
        // frame. Real contact and material bindings therefore stay unchanged.
        val heelWorld = ankle + forward * heel.x + lateral * heel.y + up * heel.z
        val toeWorld = ankle + forward * toe.x + lateral * toe.y + up * toe.z
        val soleVector = toeWorld - heelWorld
        val soleLength = soleVector.length()
        val soleForward = soleVector.normalizedOr(forward)
        val soleSide = (lateral - soleForward * soleForward.dot(lateral)).normalizedOr(lateral)
        var soleUp = soleSide.cross(soleForward).normalizedOr(up)
        if (soleUp.dot(up) < 0f) soleUp *= -1f
        val ankleHeight = max(0.001f, (ankle - heelWorld).dot(soleUp))
        val ankleLateral = (ankle - heelWorld).dot(soleSide)
        val section = listOf(
            .92f to .78f, .55f to .96f, -.55f to .96f, -.92f to .78f,
            -1.00f to .42f, -.40f to 0f, .40f to 0f, 1.00f to .42f,
        )
        // Stations: (longitudinal fraction, half-width scale, crown scale,
        // top inset, welt-height scale). The welt keeps its own height scale so
        // the low toe crown tapers without collapsing the side wall.
        val stations = listOf(
            floatArrayOf(0f, .42f, 1.60f, .02f, 1.0f),
            floatArrayOf(.60f, .95f, .95f, 0f, 1.0f),
            floatArrayOf(1f, .74f, .50f, -.01f, .92f),
        )
        val socketRadius = height * 0.64f
        val socketTop = max(ankleHeight * 0.55f, ankleHeight - 0.50f * socketRadius)
        val socketHalfWidth = min(halfWidth, 0.95f * socketRadius)
        rings.forEachIndexed ringLoop@ { ringIndex, ring ->
            val (_, widthScale, heightScale, topInset, weltScale) = stations[ringIndex]
            val bottomCenter = (ring[5] + ring[6]) * 0.5f
            if (ringIndex == 0) {
                // Radius-based ankle socket. Only the non-contact crown of the
                // heel ring moves; vertices 5/6 stay exactly on the measured
                // sole. The crest opens below the joint equator and narrows to
                // the joint cap width so the shared ankle sphere is buried
                // symmetrically into foot and shin and reads at the sides.
                val socketCrest = listOf(
                    0.86f to socketTop - 0.10f * socketRadius,
                    0.50f to socketTop,
                    -0.50f to socketTop,
                    -0.86f to socketTop - 0.10f * socketRadius,
                )
                socketCrest.forEachIndexed { corner, (lateralScale, crestHeight) ->
                    ring[corner] = bottomCenter +
                        soleForward * (soleLength * topInset) +
                        soleSide * (ankleLateral + lateralScale * socketHalfWidth) +
                        soleUp * crestHeight
                }
                ring[7] = bottomCenter +
                    soleSide * (ankleLateral + halfWidth * widthScale) +
                    soleUp * (0.42f * ankleHeight * weltScale)
                ring[4] = bottomCenter +
                    soleSide * (ankleLateral - halfWidth * widthScale) +
                    soleUp * (0.42f * ankleHeight * weltScale)
                return@ringLoop
            }
            section.forEachIndexed { corner, (lateralScale, vertical) ->
                if (corner == 5 || corner == 6) return@forEachIndexed
                val shift = if (corner < 4) topInset else 0f
                val scale = if (corner < 4) heightScale else weltScale
                ring[corner] = bottomCenter +
                    soleForward * (soleLength * shift) +
                    soleSide * (ankleLateral + lateralScale * halfWidth * widthScale) +
                    soleUp * (vertical * ankleHeight * scale)
            }
        }
        return WearNativeFootMeshVertices(
            rings = rings,
            rearTip = heelWorld + soleSide * ankleLateral + soleUp * (ankleHeight * .45f),
            toeTip = toeWorld + soleSide * ankleLateral + soleUp * (ankleHeight * .11f),
        )
    }
    // Low-poly tapered foot crown, matching the Python/JS native mesh: tall
    // rounded heel (meeting the ankle), short instep plateau, low rounded toe.
    // Only upper vertices (0-3) move; lower bevel/sole vertices (4-7) keep the
    // authoritative contact surface, so material binding, floor contact and
    // longitudinal extrema are unchanged. The two end crowns are inset
    // longitudinally to match the sloped heel/toe caps.
    val taper = floatArrayOf(0.58f, 0.72f, 0.40f)
    val rise = floatArrayOf(1f, 0.78f, 0.26f)
    val widthScales = stations.map { it[2] }
    val socketCenter = if (profile != null && profile.version >= 2) ankle else null
    rings.forEachIndexed { index, ring ->
        val soleCenter = (ring[5] + ring[6]) * 0.5f
        var roofCenter = if (socketCenter != null && index < 2) {
            soleCenter + lateral * (socketCenter - soleCenter).dot(lateral)
        } else {
            soleCenter
        }
        if (index == 0) {
            roofCenter += forward * (height * 0.55f)
        } else if (index == rings.lastIndex) {
            roofCenter -= forward * (height * 0.55f)
        }
        val w = lateral * (halfWidth * widthScales[index])
        val topRight = roofCenter + w * taper[index] + up * (2f * height * rise[index])
        val topLeft = roofCenter - w * taper[index] + up * (2f * height * rise[index])
        ring[0] = topRight * 0.7f + (soleCenter + w) * 0.3f
        ring[1] = topRight * 0.7f + topLeft * 0.3f
        ring[2] = topLeft * 0.7f + topRight * 0.3f
        ring[3] = topLeft * 0.7f + (soleCenter - w) * 0.3f
    }
    return WearNativeFootMeshVertices(
        rings = rings,
        rearTip = (rings.first()[5] + rings.first()[6]) * 0.5f,
        toeTip = (rings.last()[5] + rings.last()[6]) * 0.5f,
    )
}

private val NATIVE_FOOT_SHELL_FRACTIONS =
    floatArrayOf(.30f, .65f, 1f, 1.32f, 1.65f, 2f, 2.35f, 2.7f, 3f)


private fun catmullRomFootPoint(
    p0: WearSkeletonVec3,
    p1: WearSkeletonVec3,
    p2: WearSkeletonVec3,
    p3: WearSkeletonVec3,
    t: Float,
): WearSkeletonVec3 {
    val t2 = t * t
    val t3 = t2 * t
    return (p1 * 2f + (p2 - p0) * t + (p0 * 2f - p1 * 5f + p2 * 4f - p3) * t2 +
        (p1 * 3f - p0 - p2 * 3f + p3) * t3) * .5f
}

internal fun nativeFootShellVertices(
    mesh: WearNativeFootMeshVertices,
    ankle: WearSkeletonVec3,
    foot: WearSkeletonVec3,
    sideAxis: WearSkeletonVec3,
    fallbackSide: WearSkeletonVec3,
    halfWidth: Float,
    ankleRadius: Float,
    bluntCaps: Boolean = false,
): WearNativeFootMeshVertices {
    val cage = mesh.rings
    if (!bluntCaps) {
        val sampled = NATIVE_FOOT_SHELL_FRACTIONS.map { arrayOfNulls<WearSkeletonVec3>(8) }
        for (corner in 0 until 8) {
            val track = listOf(
                mesh.rearTip,
                cage[0][corner], cage[1][corner], cage[2][corner],
                mesh.toeTip,
            )
            NATIVE_FOOT_SHELL_FRACTIONS.forEachIndexed { ringIndex, t ->
                val base = t.toInt().coerceIn(0, 3)
                sampled[ringIndex][corner] = catmullRomFootPoint(
                    track[(base - 1).coerceAtLeast(0)], track[base], track[base + 1],
                    track[(base + 2).coerceAtMost(4)], t - base,
                )
            }
        }
        return WearNativeFootMeshVertices(
            rings = sampled.map { ring -> ring.map { checkNotNull(it) } },
            rearTip = mesh.rearTip,
            toeTip = mesh.toeTip,
        )
    }
    // v4 display-only last: the physical cage keeps the measured contact; the
    // visible volume is rebuilt with its own rounded/faceted stations. Only
    // vertices 5/6 of each station stay on the measured contact polyline.
    val bone = foot - ankle
    val forward = bone.normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
    val lateral = (sideAxis - forward * forward.dot(sideAxis))
        .normalizedOr(fallbackSide.projectOntoPlane(forward).normalizedOr(fallbackSide))
    val shoeUp = lateral.cross(forward).normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
    val centers = cage.map { (it[5] + it[6]) * 0.5f }
    val soleVector = centers[2] - centers[0]
    val soleForward = soleVector.normalizedOr(forward)
    val soleSide = (lateral - soleForward * soleForward.dot(lateral)).normalizedOr(lateral)
    var soleUp = soleSide.cross(soleForward).normalizedOr(shoeUp)
    if (soleUp.dot(shoeUp) < 0f) soleUp *= -1f
    val ankleHeight = max(0.001f, (ankle - centers[0]).dot(soleUp))
    val ankleLateral = (ankle - centers[0]).dot(soleSide)
    val radius = if (ankleRadius > 0f) ankleRadius else halfWidth * 0.72f
    val soleLength = (centers[2] - centers[0]).length()
    val ankleFraction = (ankle - centers[0]).dot(soleForward) / soleLength
    // Scale one outward profile rather than carving a joint depression.
    fun crownProfile(fraction: Float): Float {
        // Broader rear arc keeps a full heel behind the unchanged ankle.
        val arcLength = if (fraction < .60f) .95f else .64f
        val offset = (fraction - .60f) / arcLength
        return max(.08f, 1f - .75f * offset * offset)
    }
    val crownHeight = min(max(soleLength * .30f, halfWidth * 1.65f),
        (ankleHeight + radius * .15f) / crownProfile(ankleFraction))
    val stations = mutableListOf(
        floatArrayOf(0f, .85f), floatArrayOf(.10f, .94f),
        floatArrayOf(.28f, .97f), floatArrayOf(.48f, .99f),
        floatArrayOf(.66f, 1f), floatArrayOf(.82f, .96f),
        floatArrayOf(.94f, .80f), floatArrayOf(1f, .55f),
    )
    for (sampleFraction in listOf(ankleFraction, .60f)) {
        if (sampleFraction <= 0f || sampleFraction >= 1f ||
            stations.any { abs(it[0] - sampleFraction) <= 1e-6f }) continue
        val below = stations.filter { it[0] < sampleFraction }
        val above = stations.filter { it[0] > sampleFraction }
        val lo = below.maxByOrNull { it[0] } ?: stations.first()
        val hi = above.minByOrNull { it[0] } ?: stations.last()
        val t = (sampleFraction - lo[0]) / (hi[0] - lo[0])
        val widthAt = lo[1] + t * (hi[1] - lo[1])
        val merged = (below + floatArrayOf(sampleFraction, widthAt) + above)
            .sortedBy { it[0] }
        stations.clear()
        stations.addAll(merged)
    }
    // Twelve-point rounded cross-section in one consistent perimeter loop, with
    // indices 5/6 the sole contact pair and a single broad top facet.
    val section = listOf(
        -.22f to 1f, -.55f to .94f, -.82f to .78f, -1f to .50f,
        -.94f to .20f, -.45f to 0f, .45f to 0f, .94f to .20f,
        1f to .50f, .82f to .78f, .55f to .94f, .22f to 1f,
    )
    fun knot(values: List<WearSkeletonVec3>, fraction: Float): WearSkeletonVec3 =
        if (fraction <= .6f) {
            values[0].lerp(values[1], fraction / .6f)
        } else {
            values[1].lerp(values[2], (fraction - .6f) / .4f)
        }
    val soleLeft = cage.map { it[5] }
    val soleRight = cage.map { it[6] }
    val soleFloor = (soleLeft + soleRight).minOf { it.y }
    val display = stations.map { station ->
        val fraction = station[0]
        // Continuous convex upper intersects the ankle directly: no socket.
        val top = max(.008f, crownHeight * crownProfile(fraction))
        val center = knot(centers, fraction) + soleSide * ankleLateral
        val left = knot(soleLeft, fraction)
        val right = knot(soleRight, fraction)
        val soleExtent = max(abs((left - center).dot(soleSide)), abs((right - center).dot(soleSide)))
        val width = max(halfWidth * station[1], soleExtent / .9f)
        val ring = section.map { (lat, vertical) ->
            val transverse = lat * width
            val height = vertical * top
            val point = center + soleSide * transverse + soleUp * max(0f, height)
            // Minimum-distance projection onto the existing sole envelope;
            // a near-horizontal shoe-up axis must not extrude the display mesh.
            // The physical contact vertices are restored unchanged below.
            if (soleUp.y > 1e-6f) {
                point + WearSkeletonVec3(0f, max(0f, soleFloor + .05f * radius - point.y), 0f)
            } else {
                point
            }
        }.toMutableList()
        ring[5] = left
        ring[6] = right
        ring
    }
    return WearNativeFootMeshVertices(
        rings = display,
        rearTip = display.first().fold(WearSkeletonVec3(0f, 0f, 0f)) { a, b -> a + b }
            * (1f / display.first().size),
        toeTip = display.last().fold(WearSkeletonVec3(0f, 0f, 0f)) { a, b -> a + b }
            * (1f / display.last().size),
    )
}

private enum class WearSkeletonDisplayCoordinateTransform {
    None,
    RotateXPi;

    fun apply(point: WearSkeletonVec3): WearSkeletonVec3 = when (this) {
        None -> point
        RotateXPi -> WearSkeletonVec3(point.x, -point.y, -point.z)
    }

    /** Every configured display transform is an involution, so apply is its own inverse. */
    fun inverseApply(point: WearSkeletonVec3): WearSkeletonVec3 = apply(point)

    fun apply(bounds: WearSkeletonBounds): WearSkeletonBounds = when (this) {
        None -> bounds
        RotateXPi -> bounds.copy(
            minY = -bounds.maxY,
            maxY = -bounds.minY,
            minZ = -bounds.maxZ,
            maxZ = -bounds.minZ,
        )
    }
}

private data class LimbSpec(
    val startName: String,
    val endName: String,
    val profile: LimbProfile,
)

private data class LimbKey(
    val startName: String,
    val endName: String,
)

private data class BodyAxes(
    val side: WearSkeletonVec3,
    val up: WearSkeletonVec3,
    val forward: WearSkeletonVec3,
)

// Faces live in flat arrays: a face object, its index list and boxed indices per
// polygon made up much of the cost of building a pose on a watch.
private class GeneratedLowPolyMesh {
    val vertices: MutableList<WearSkeletonVec3> = ArrayList(4096)

    // Four indices per face; the last is -1 for a triangle.
    var faceIndices = IntArray(4096 * 4)
        private set
    var faceFills = LongArray(4096)
        private set
    var faceCount = 0
        private set

    fun addTriangle(a: Int, b: Int, c: Int, fill: Color) = addQuad(a, b, c, -1, fill)

    fun addQuad(a: Int, b: Int, c: Int, d: Int, fill: Color) {
        if (faceCount == faceFills.size) {
            faceIndices = faceIndices.copyOf(faceIndices.size * 2)
            faceFills = faceFills.copyOf(faceFills.size * 2)
        }
        val at = faceCount * 4
        faceIndices[at] = a
        faceIndices[at + 1] = b
        faceIndices[at + 2] = c
        faceIndices[at + 3] = d
        faceFills[faceCount++] = fill.value.toLong()
    }
}

private val ZeroVec3 = WearSkeletonVec3(0f, 0f, 0f)

// Read-only. Eight (side, depth) elliptical facets keep volume without the beveled box's broad flat front.
private val RoundedRingProfile = floatArrayOf(
    0.94f, 0.34f, 0.15f, 0.99f, -0.15f, 0.99f, -0.94f, 0.34f,
    -0.94f, -0.34f, -0.15f, -0.99f, 0.15f, -0.99f, 0.94f, -0.34f,
)

private val VisibleJointCapNames = setOf(
    "left_hip",
    "right_hip",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)

private val SkeletonLimbs = arrayOf(
    LimbSpec("left_hip", "left_knee", LimbProfile(0.27f, 0.215f, 0.46f, 1.38f, 0.34f)),
    LimbSpec("left_knee", "left_ankle", LimbProfile(0.225f, 0.135f, 0.44f, 1.18f, 0.46f)),
    LimbSpec("right_hip", "right_knee", LimbProfile(0.27f, 0.215f, 0.46f, 1.38f, 0.34f)),
    LimbSpec("right_knee", "right_ankle", LimbProfile(0.225f, 0.135f, 0.44f, 1.18f, 0.46f)),
    LimbSpec("left_shoulder", "left_elbow", LimbProfile(0.30f, 0.225f, 0.44f, 1.42f, 0.30f)),
    LimbSpec("left_elbow", "left_wrist", LimbProfile(0.235f, 0.175f, 0.42f, 1.16f, 0.40f)),
    LimbSpec("right_shoulder", "right_elbow", LimbProfile(0.30f, 0.225f, 0.44f, 1.42f, 0.30f)),
    LimbSpec("right_elbow", "right_wrist", LimbProfile(0.235f, 0.175f, 0.42f, 1.16f, 0.40f)),
)

@Composable
fun SkeletonMotionPreview(
    skeletonJson: String,
    modifier: Modifier = Modifier,
    backgroundColor: Color,
    primaryFill: Color,
    animated: Boolean = true,
    viewYawDegrees: Float = -28f,
    viewPitchDegrees: Float = 15f,
    orbitView: Boolean = false,
    loopRestartFadeMillis: Int = 0,
    dragRotationEnabled: Boolean = false,
    dragRotationDegreesPerPixel: Float = DragRotationDegreesPerPixel,
    dragRotationHorizontalInset: Dp = 0.dp,
    isRenderingActive: Boolean = true,
    segmentPlayback: WearMovementPlayback? = null,
) {
    val skeleton = remember(skeletonJson) {
        parseWearSkeleton(skeletonJson)
    }
    val effectiveLoopable = when (segmentPlayback) {
        WearMovementPlayback.ONCE, WearMovementPlayback.HOLD -> false
        WearMovementPlayback.LOOP -> true
        null -> skeleton.loopable
    }
    val baseViewYawDegrees = skeleton.display.viewYawDegrees ?: viewYawDegrees
    val baseViewPitchDegrees = skeleton.display.viewPitchDegrees ?: viewPitchDegrees
    val keyLightDirection = remember(baseViewYawDegrees) {
        skeletonKeyLightDirection(baseViewYawDegrees)
    }
    val palette = remember(primaryFill) { createSkeletonPalette(primaryFill) }
    val preparedKey = remember(skeletonJson, primaryFill, baseViewPitchDegrees) {
        preparedMovementKey(skeletonJson, primaryFill, baseViewPitchDegrees)
    }
    // Built once per movement: this body runs on every frame and the document is large.
    val playbackKey = remember(skeletonJson, segmentPlayback) {
        "${skeletonJson.hashCode()}:${segmentPlayback?.name.orEmpty()}"
    }
    var playbackVisibility by rememberSaveable(playbackKey) { mutableStateOf(1f) }
    var frameIndex by rememberSaveable(playbackKey, animated) {
        mutableStateOf(if (animated) 0 else min(12, skeleton.frames.lastIndex))
    }
    var frameCursor by rememberSaveable(playbackKey, animated) { mutableStateOf(frameIndex.toDouble()) }
    var replayNonce by rememberSaveable(playbackKey) { mutableIntStateOf(0) }
    var orbitYawDegrees by rememberSaveable(skeletonJson, baseViewYawDegrees) {
        mutableStateOf(baseViewYawDegrees)
    }
    var playbackElapsedSeconds by rememberSaveable(playbackKey) { mutableStateOf(0f) }
    var orbitElapsedSeconds by rememberSaveable(skeletonJson, baseViewYawDegrees) { mutableStateOf(0f) }
    var dragYawOffsetDegrees by remember(skeletonJson, baseViewYawDegrees) { mutableFloatStateOf(0f) }
    var orbitPausedByTouch by remember { mutableStateOf(false) }
    val movementInteractionModifier = if (dragRotationEnabled) {
        Modifier.pointerInput(skeletonJson, dragRotationDegreesPerPixel, dragRotationHorizontalInset) {
            awaitEachGesture {
                val down = awaitFirstDown(requireUnconsumed = false)
                val horizontalInsetPx = dragRotationHorizontalInset.toPx()
                if (down.position.x < horizontalInsetPx || down.position.x > size.width - horizontalInsetPx) {
                    return@awaitEachGesture
                }
                var slop = 0f
                val started = awaitHorizontalTouchSlopOrCancellation(down.id) { change, over ->
                    change.consume()
                    slop = over
                } ?: return@awaitEachGesture
                orbitPausedByTouch = true
                dragYawOffsetDegrees -= slop * dragRotationDegreesPerPixel
                try {
                    horizontalDrag(started.id) { change ->
                        dragYawOffsetDegrees -= change.positionChange().x * dragRotationDegreesPerPixel
                        change.consume()
                    }
                } finally {
                    orbitPausedByTouch = false
                }
            }
        }
    } else if (orbitView) {
        Modifier.pointerInput(Unit) {
            try {
                awaitPointerEventScope {
                    while (true) {
                        val event = awaitPointerEvent()
                        orbitPausedByTouch = event.changes.any { change -> change.pressed }
                    }
                }
            } finally {
                orbitPausedByTouch = false
            }
        }
    } else {
        Modifier
    }

    // A looping rig is sampled by the view on each display frame, so playing it recomposes nothing.
    val viewClock: ((Double) -> SkeletonLoopPlayback)? =
        remember(skeleton, segmentPlayback, loopRestartFadeMillis, animated, effectiveLoopable) {
            if (!animated || skeleton.fixedRig == null || !effectiveLoopable) null
            else { seconds: Double ->
                if (segmentPlayback != null) {
                    resolveSegmentPlayback(segmentPlayback, seconds, skeleton.frames.size, skeleton.fps)
                } else {
                    resolveLoopPlayback(seconds, skeleton.frames.size, skeleton.fps, loopRestartFadeMillis, loopable = true)
                }
            }
        }
    LaunchedEffect(
        replayNonce,
        animated,
        orbitView,
        isRenderingActive,
        skeleton.fps,
        skeleton.frames.size,
        baseViewYawDegrees,
        loopRestartFadeMillis,
        segmentPlayback,
    ) {
        if (!isRenderingActive) {
            return@LaunchedEffect
        }
        if (!animated && !orbitView) {
            playbackVisibility = 1f
            return@LaunchedEffect
        }
        playbackElapsedSeconds = 0f
        frameIndex = 0
        frameCursor = 0.0
        var previousFrameTimeNanos: Long? = null
        while (true) {
            val frameTimeNanos = withFrameNanos { it }
            val previousFrameTime = previousFrameTimeNanos
            if (previousFrameTime != null) {
                val deltaSeconds = (frameTimeNanos - previousFrameTime) / 1_000_000_000f
                if (animated) {
                    playbackElapsedSeconds += deltaSeconds
                }
                if (orbitView && !orbitPausedByTouch) {
                    orbitElapsedSeconds += deltaSeconds
                }
            }
            previousFrameTimeNanos = frameTimeNanos
            if (animated && viewClock == null && skeleton.frames.isNotEmpty()) {
                val playback = if (segmentPlayback != null) {
                    resolveSegmentPlayback(segmentPlayback, playbackElapsedSeconds.toDouble(), skeleton.frames.size, skeleton.fps)
                } else {
                    resolveLoopPlayback(
                        elapsedSeconds = playbackElapsedSeconds.toDouble(),
                        frameCount = skeleton.frames.size,
                        fps = skeleton.fps,
                        loopRestartFadeMillis = if (effectiveLoopable) loopRestartFadeMillis else 0,
                        loopable = effectiveLoopable,
                    )
                }
                val resolvedPlayback = playback
                frameCursor = if (skeleton.fixedRig != null) resolvedPlayback.frameCursor else resolvedPlayback.frameIndex.toDouble()
                if (frameIndex != resolvedPlayback.frameIndex) {
                    frameIndex = resolvedPlayback.frameIndex
                }
                if (playbackVisibility != resolvedPlayback.visibility) {
                    playbackVisibility = resolvedPlayback.visibility
                }
                if (!effectiveLoopable &&
                    resolvedPlayback.frameIndex == skeleton.frames.lastIndex &&
                    resolvedPlayback.motionElapsedSeconds >= (skeleton.frames.lastIndex / skeleton.fps.coerceAtLeast(1f))
                ) {
                    playbackElapsedSeconds = resolvedPlayback.motionElapsedSeconds.toFloat()
                }
            }
            if (orbitView) {
                orbitYawDegrees =
                    baseViewYawDegrees + (orbitElapsedSeconds * OrbitDegreesPerSecond) % 360f
            }
        }
    }

    val resolvedYawDegrees = if (orbitView) {
        orbitYawDegrees
    } else {
        baseViewYawDegrees
    } + dragYawOffsetDegrees
    Box(modifier = modifier.fillMaxSize()) {
        WearSkeletonRenderer(
            skeleton = skeleton,
            frameIndex = frameIndex,
            frameCursor = frameCursor,
            viewYawDegrees = resolvedYawDegrees,
            viewPitchDegrees = baseViewPitchDegrees,
            palette = palette,
            visibility = playbackVisibility,
            backgroundColor = backgroundColor,
            keyLightDirection = keyLightDirection,
            isRenderingActive = isRenderingActive,
            clock = viewClock,
            preparedKey = preparedKey,
            modifier = Modifier.fillMaxSize(),
        )
        if (animated && !effectiveLoopable && frameIndex == skeleton.frames.lastIndex) {
            Box(
                modifier = Modifier
                    .align(androidx.compose.ui.Alignment.BottomCenter)
                    .clickable { replayNonce += 1 }
                    .background(Color.Black.copy(alpha = 0.72f))
                    .padding(horizontal = 16.dp, vertical = 10.dp),
            ) {
                BasicText(
                    text = "Replay",
                    modifier = Modifier.semantics {
                        contentDescription = "Replay movement"
                    },
                    style = androidx.compose.ui.text.TextStyle(color = Color.White),
                )
            }
        }
        if (orbitView || dragRotationEnabled) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .then(movementInteractionModifier),
            )
        }
    }
}

@Composable
fun WearMovementBundlePreview(
    bundleJson: String,
    segmentId: String,
    modifier: Modifier = Modifier,
    backgroundColor: Color,
    primaryFill: Color,
    animated: Boolean = true,
    viewYawDegrees: Float = -28f,
    viewPitchDegrees: Float = 15f,
    orbitView: Boolean = false,
    dragRotationEnabled: Boolean = false,
    dragRotationDegreesPerPixel: Float = DragRotationDegreesPerPixel,
    dragRotationHorizontalInset: Dp = 0.dp,
    isRenderingActive: Boolean = true,
) {
    val bundle = remember(bundleJson) { loadWearMovementBundle(bundleJson) }
    val segment = bundle.segments.firstOrNull { it.id == segmentId }
        ?: error("Unknown movement segment: $segmentId")
    key(bundleJson, segment.id) {
        SkeletonMotionPreview(
            skeletonJson = segment.skeletonJson,
            modifier = modifier,
            backgroundColor = backgroundColor,
            primaryFill = primaryFill,
            animated = animated,
            viewYawDegrees = viewYawDegrees,
            viewPitchDegrees = viewPitchDegrees,
            orbitView = orbitView,
            dragRotationEnabled = dragRotationEnabled,
            dragRotationDegreesPerPixel = dragRotationDegreesPerPixel,
            dragRotationHorizontalInset = dragRotationHorizontalInset,
            isRenderingActive = isRenderingActive,
            segmentPlayback = segment.playback,
        )
    }
}

internal fun resolveLoopPlayback(
    elapsedSeconds: Double,
    frameCount: Int,
    fps: Float,
    loopRestartFadeMillis: Int,
    loopable: Boolean = true,
): SkeletonLoopPlayback {
    if (frameCount <= 0) {
        return SkeletonLoopPlayback(frameIndex = 0, visibility = 1f, motionElapsedSeconds = elapsedSeconds)
    }
    val safeFps = fps.coerceAtLeast(1f).toDouble()
    if (!loopable) {
        return SkeletonLoopPlayback(
            frameIndex = (elapsedSeconds * safeFps).toInt().coerceIn(0, frameCount - 1),
            visibility = 1f,
            motionElapsedSeconds = elapsedSeconds.coerceIn(0.0, (frameCount - 1) / safeFps),
            frameCursor = (elapsedSeconds * safeFps).coerceIn(0.0, frameCount - 1.0),
        )
    }
    val fadeSeconds = if (loopRestartFadeMillis > 0 && frameCount > 1) {
        loopRestartFadeMillis / 1_000.0
    } else {
        0.0
    }
    if (fadeSeconds <= 0.0) {
        return SkeletonLoopPlayback(
            frameIndex = ((elapsedSeconds * safeFps).toInt()).floorMod(frameCount),
            visibility = 1f,
            motionElapsedSeconds = elapsedSeconds,
            frameCursor = (elapsedSeconds * safeFps) % frameCount,
        )
    }

    val motionSeconds = frameCount / safeFps
    val cycleSeconds = motionSeconds + fadeSeconds * 2.0
    val phaseSeconds = elapsedSeconds % cycleSeconds
    val completedCycles = kotlin.math.floor(elapsedSeconds / cycleSeconds)
    val motionElapsedSeconds = completedCycles * motionSeconds + min(phaseSeconds, motionSeconds)
    return when {
        phaseSeconds < motionSeconds -> SkeletonLoopPlayback(
            frameIndex = min((phaseSeconds * safeFps).toInt(), frameCount - 1),
            visibility = 1f,
            motionElapsedSeconds = motionElapsedSeconds,
            frameCursor = (phaseSeconds * safeFps).coerceAtMost(frameCount - 1.0),
        )

        phaseSeconds < motionSeconds + fadeSeconds -> SkeletonLoopPlayback(
            frameIndex = frameCount - 1,
            visibility = (1.0 - ((phaseSeconds - motionSeconds) / fadeSeconds)).toFloat()
                .coerceIn(0f, 1f),
            motionElapsedSeconds = motionElapsedSeconds,
        )

        else -> SkeletonLoopPlayback(
            frameIndex = 0,
            visibility = ((phaseSeconds - motionSeconds - fadeSeconds) / fadeSeconds).toFloat()
                .coerceIn(0f, 1f),
            motionElapsedSeconds = motionElapsedSeconds,
        )
    }
}

internal fun resolveSegmentPlayback(
    playback: WearMovementPlayback,
    elapsedSeconds: Double,
    frameCount: Int,
    fps: Float,
): SkeletonLoopPlayback {
    if (playback == WearMovementPlayback.HOLD && elapsedSeconds <= 0.0 && frameCount > 0) {
        return SkeletonLoopPlayback(
            frameIndex = 0,
            visibility = 1f,
            motionElapsedSeconds = 0.0,
            frameCursor = 0.0,
        )
    }
    return resolveLoopPlayback(
        elapsedSeconds = elapsedSeconds,
        frameCount = frameCount,
        fps = fps,
        loopRestartFadeMillis = 0,
        loopable = playback == WearMovementPlayback.LOOP,
    )
}

@Composable
private fun WearSkeletonRenderer(
    skeleton: WearSkeleton,
    frameIndex: Int,
    frameCursor: Double = frameIndex.toDouble(),
    viewYawDegrees: Float,
    viewPitchDegrees: Float,
    palette: SkeletonPalette,
    visibility: Float,
    backgroundColor: Color,
    keyLightDirection: WearSkeletonVec3,
    isRenderingActive: Boolean,
    clock: ((Double) -> SkeletonLoopPlayback)? = null,
    preparedKey: String? = null,
    modifier: Modifier = Modifier,
) {
    AndroidView(
        modifier = modifier
            .fillMaxSize()
            .background(backgroundColor)
            .semantics { contentDescription = SkeletonPreviewContentDescription },
        factory = { context ->
            WearSkeletonFilamentView(context).apply {
                skeletonRenderer.preparedKey = preparedKey
                setClock(clock)
                setRenderingActive(isRenderingActive)
                updateSkeletonState(
                    skeleton = skeleton,
                    frameIndex = frameIndex,
                    frameCursor = frameCursor,
                    viewYawDegrees = viewYawDegrees,
                    viewPitchDegrees = viewPitchDegrees,
                    palette = palette,
                    visibility = visibility,
                    backgroundColor = backgroundColor,
                    keyLightDirection = keyLightDirection,
                )
            }
        },
        update = { view ->
            view.skeletonRenderer.preparedKey = preparedKey
            view.setClock(clock)
            view.setRenderingActive(isRenderingActive)
            view.updateSkeletonState(
                skeleton = skeleton,
                frameIndex = frameIndex,
                frameCursor = frameCursor,
                viewYawDegrees = viewYawDegrees,
                viewPitchDegrees = viewPitchDegrees,
                palette = palette,
                visibility = visibility,
                backgroundColor = backgroundColor,
                keyLightDirection = keyLightDirection,
            )
        },
        onRelease = { view ->
            view.release()
        },
    )
}

private class WearSkeletonFilamentView(
    context: Context,
) : FrameLayout(context), Choreographer.FrameCallback {
    // A SurfaceView is composed by the display hardware, so a new frame does not redraw the app
    // window as a TextureView does. Elsewhere the preview scrolls with its page and stays a texture.
    private val renderView: View =
        if (context.packageManager.hasSystemFeature(PackageManager.FEATURE_WATCH)) SurfaceView(context)
        else TextureView(context)
    private val choreographer = Choreographer.getInstance()
    val skeletonRenderer = WearSkeletonFilamentRenderer(context)
    private var rendering = false
    private var attached = false
    private var renderingRequested = true
    private var released = false
    private var clock: ((Double) -> SkeletonLoopPlayback)? = null
    private var clockStartNanos = 0L

    fun setClock(next: ((Double) -> SkeletonLoopPlayback)?) {
        if (clock === next) return
        clock = next
        clockStartNanos = 0L
        skeletonRenderer.clockDriven = next != null
    }

    init {
        setBackgroundColor(SkeletonFallbackBackground.toArgb())
        contentDescription = SkeletonPreviewContentDescription
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
        addView(
            renderView,
            LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT),
        )
        skeletonRenderer.attachTo(renderView)
    }

    fun updateSkeletonState(
        skeleton: WearSkeleton,
        frameIndex: Int,
        frameCursor: Double = frameIndex.toDouble(),
        viewYawDegrees: Float,
        viewPitchDegrees: Float,
        palette: SkeletonPalette,
        visibility: Float,
        backgroundColor: Color,
        keyLightDirection: WearSkeletonVec3,
    ) {
        if (released || !renderingRequested) {
            return
        }
        setBackgroundColor(backgroundColor.toArgb())
        skeletonRenderer.updateScene(
            skeleton = skeleton,
            frameIndex = frameIndex,
            frameCursor = frameCursor,
            viewYawDegrees = viewYawDegrees,
            viewPitchDegrees = viewPitchDegrees,
            palette = palette,
            visibility = visibility,
            backgroundColor = backgroundColor,
            keyLightDirection = keyLightDirection,
        )
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        attached = true
        updateRenderingState()
    }

    override fun onDetachedFromWindow() {
        attached = false
        updateRenderingState()
        super.onDetachedFromWindow()
    }

    fun setRenderingActive(active: Boolean) {
        renderingRequested = active
        updateRenderingState()
    }

    private fun updateRenderingState() {
        val shouldRender = attached && renderingRequested && !released
        if (shouldRender && !rendering) {
            rendering = true
            choreographer.postFrameCallback(this)
        } else if (!shouldRender && rendering) {
            rendering = false
            choreographer.removeFrameCallback(this)
        }
    }

    override fun doFrame(frameTimeNanos: Long) {
        if (released || !rendering) {
            return
        }
        skeletonRenderer.render(frameTimeNanos)
        if (skeletonRenderer.awaitingPoses) clockStartNanos = 0L
        clock?.let { playbackAt ->
            if (clockStartNanos == 0L) clockStartNanos = frameTimeNanos
            // Build the pose for the next display frame, which is when it can first be shown.
            val seconds = (frameTimeNanos - clockStartNanos) / 1_000_000_000.0 + 1.0 / 60.0
            val playback = playbackAt(seconds)
            skeletonRenderer.showPlayback(playback.frameIndex, playback.frameCursor, playback.visibility)
        }
        choreographer.postFrameCallback(this)
    }

    fun release() {
        if (released) {
            return
        }
        released = true
        rendering = false
        choreographer.removeFrameCallback(this)
        skeletonRenderer.destroy()
    }
}

private class WearSkeletonFilamentRenderer(
    private val context: Context,
) {
    private val uiHelper = UiHelper(UiHelper.ContextErrorPolicy.DONT_CHECK)
    private val engine: Engine
    private val renderer: Renderer
    private val scene: Scene
    private val view: FilamentView
    private val cameraEntity: Int
    private val camera: Camera
    private val material: Material
    private val materialInstance: MaterialInstance
    private var swapChain: SwapChain? = null
    private var bodyEntity: Int = 0
    private var bodyVertexBuffer: VertexBuffer? = null
    private var bodyIndexBuffer: IndexBuffer? = null
    private var bodyVertexCount: Int = 0
    private var bodyIndexCount: Int = 0
    private var floorEntity: Int = 0
    private var floorVertexBuffer: VertexBuffer? = null
    private var floorIndexBuffer: IndexBuffer? = null
    private var colorUploadBuffer: FloatBuffer? = null
    private var indexUploadBuffer: ShortBuffer? = null
    private var viewportWidth: Int = 0
    private var viewportHeight: Int = 0
    private var lastSkeletonId: Int? = null
    private var lastFrameIndex: Int? = null
    private var lastFrameCursor: Double? = null
    private var lastPalette: SkeletonPalette? = null
    private var lastBounds: FilamentMeshBounds? = null
    private var lastFloorPlacement: FloorPlacement? = null
    private var lastFloorLineHalfWidth: Float? = null
    private var lastCameraTarget: WearSkeletonVec3? = null
    private var lastOrbitHorizontalRadius: Float? = null
    private var lastOrbitVerticalHalfExtent: Float? = null
    private var lastYawDegrees: Float = -28f
    private var lastPitchDegrees: Float = 18f
    private var initialFitPitchDegrees: Float = 18f
    private var lastVisibility: Float? = null
    private var lastBackgroundColor: Color? = null
    private var lastKeyLightDirection: WearSkeletonVec3? = null
    private var destroyed = false
    private val isWatch = context.packageManager.hasSystemFeature(PackageManager.FEATURE_WATCH)
    private var framesToRender = 0
    private val meshExecutor = Executors.newSingleThreadExecutor()
    private val mainHandler = Handler(Looper.getMainLooper())
    private var buildingPose = false
    private var queuedPose: PoseRequest? = null
    private var shownSkeleton: WearSkeleton? = null
    var clockDriven = false
    var preparedKey: String? = null
    private var loadingPrepared = false
    /** True until a saved movement has enough poses to play its whole loop. */
    var awaitingPoses = false
        private set
    private var bodyPoseBuffer: BufferObject? = null
    private var bodyColorBuffer: BufferObject? = null

    // A rigged loop repeats, and a pose takes tens of milliseconds to build on a watch. So each
    // pose is built once into its own GPU buffer, and playing it only swaps buffers.
    @Volatile private var poseCache: Array<BufferObject?> = emptyArray()
    private var poseStep = 1.0
    private var shownPose = -1

    fun showPlayback(frameIndex: Int, frameCursor: Double, visibility: Float) {
        val skeleton = shownSkeleton ?: return
        if (destroyed) return
        if (lastVisibility != visibility.coerceIn(0f, 1f)) {
            updateLookUniforms(visibility, lastKeyLightDirection ?: return)
            requestRender()
        }
        lastFrameIndex = frameIndex
        lastFrameCursor = frameCursor
        val vertexBuffer = bodyVertexBuffer ?: return
        if (poseCache.isEmpty()) {
            val count = cachedPoseCount(skeleton, bodyVertexCount)
            poseCache = arrayOfNulls(count)
            poseStep = skeleton.frames.size.toDouble() / count
        }
        val wanted = (frameCursor / poseStep).roundToInt() % poseCache.size
        val nearest = nearestCachedPose(wanted)
        if (nearest >= 0 && nearest != shownPose) {
            vertexBuffer.setBufferObjectAt(engine, 0, poseCache[nearest]!!)
            shownPose = nearest
            requestRender()
        }
        buildNextCachedPose(skeleton)
    }

    private fun nearestCachedPose(wanted: Int): Int {
        for (distance in 0..poseCache.size / 2) {
            val before = (wanted - distance).mod(poseCache.size)
            if (poseCache[before] != null) return before
            val after = (wanted + distance).mod(poseCache.size)
            if (poseCache[after] != null) return after
        }
        return -1
    }

    // An uneven rate shows some poses for longer than others, which reads as stutter.
    private fun cachedPoseCount(skeleton: WearSkeleton, vertexCount: Int): Int {
        val affordable = (MaxCachedPoseBytes / (vertexCount * BodyPoseStrideBytes).coerceAtLeast(1)).coerceAtLeast(1)
        val seconds = skeleton.frames.size / skeleton.fps.coerceAtLeast(1f).toDouble()
        val rate = EvenPoseRates.firstOrNull { seconds * it <= affordable } ?: return affordable
        return (seconds * rate).roundToInt().coerceAtLeast(1)
    }

    private fun playPrepared(skeleton: WearSkeleton, prepared: PreparedMovement) {
        queuedPose = null
        clearPoseCache()
        val first = runCatching { prepared.firstPose() }.getOrNull() ?: return
        replaceBodyRenderable(
            ShadedMeshData(first, prepared.colors, prepared.indices, prepared.vertexCount, prepared.framing.bounds),
            uploadColors = true,
        )
        val cache = arrayOfNulls<BufferObject>(cachedPoseCount(skeleton, prepared.vertexCount))
        poseCache = cache
        poseStep = skeleton.frames.size.toDouble() / cache.size
        loadingPrepared = true
        awaitingPoses = true
        meshExecutor.execute {
            // Only a few uploads wait at a time: each is a large buffer on the app's heap.
            val waiting = Semaphore(8)
            val (coarse, rest) = cache.indices.partition { it % CoarsePoseStride == 0 }
            runCatching {
                listOf(coarse, rest).forEach { indices ->
                    prepared.interpolatedPoses(cache.size, indices, { poseCache !== cache }) { index, vertices ->
                        val data = packPose(vertices)
                        waiting.acquire()
                        mainHandler.post {
                            if (!destroyed && poseCache === cache) cache[index] = poseBufferObject(data)
                            waiting.release()
                        }
                    }
                    // Posted after that pass's uploads, so playback starts with all of them in place.
                    mainHandler.post { if (poseCache === cache) awaitingPoses = false }
                }
            }.onFailure {
                Log.w("MovementPreparation", "Could not read a prepared movement", it)
                mainHandler.post { if (poseCache === cache) awaitingPoses = false }
            }
        }
    }

    // Every eighth pose first, so the whole loop plays roughly before it plays finely.
    private fun buildNextCachedPose(skeleton: WearSkeleton) {
        if (buildingPose || loadingPrepared || destroyed) return
        val palette = lastPalette ?: return
        val cache = poseCache
        val index = listOf(8, 4, 2, 1).firstNotNullOfOrNull { stride ->
            (cache.indices step stride).firstOrNull { cache[it] == null }
        } ?: return
        val request = PoseRequest(
            skeleton, (index * poseStep).toInt().coerceAtMost(skeleton.frames.lastIndex), index * poseStep,
            palette,
            modelBounds = lastBounds ?: skeleton.bounds.toStableFilamentBounds(),
            uploadColors = false,
        )
        buildInBackground(request) { mesh ->
            if (poseCache === cache && mesh.vertexCount == bodyVertexCount) {
                cache[index] = poseBufferObject(packPose(mesh.poseVertices))
            }
        }
    }

    private fun poseBufferObject(data: ByteBuffer): BufferObject =
        BufferObject.Builder().size(data.remaining()).build(engine).also { it.setBuffer(engine, data) }

    private fun clearPoseCache() {
        poseCache.forEach { buffer -> buffer?.let(engine::destroyBufferObject) }
        poseCache = emptyArray()
        shownPose = -1
        loadingPrepared = false
        awaitingPoses = false
    }

    init {
        WearSkeletonFilamentRuntime.ensureInitialized()
        engine = createSkeletonPreviewEngine(context)
        renderer = engine.createRenderer()
        scene = engine.createScene()
        view = engine.createView()
        cameraEntity = EntityManager.get().create()
        camera = engine.createCamera(cameraEntity)
        view.setScene(scene)
        view.setCamera(camera)
        view.setPostProcessingEnabled(true)
        // Filament's default ACES tone-mapping desaturates the flat skeleton
        // fill (orange renders as pale yellow). Linear keeps the authored
        // palette colors.
        view.setToneMapping(FilamentView.ToneMapping.LINEAR)
        view.setAntiAliasing(FilamentView.AntiAliasing.FXAA)
        view.setMultiSampleAntiAliasingOptions(
            FilamentView.MultiSampleAntiAliasingOptions().apply {
                enabled = false
            }
        )
        renderer.setClearOptions(
            Renderer.ClearOptions().apply {
                clear = true
                discard = true
                clearColor[0] = SkeletonFallbackBackground.red.toDouble()
                clearColor[1] = SkeletonFallbackBackground.green.toDouble()
                clearColor[2] = SkeletonFallbackBackground.blue.toDouble()
                clearColor[3] = 1.0
            }
        )
        material = createVertexColorMaterial(context, engine)
        materialInstance = material.createInstance("wear-skeleton").apply {
            setDoubleSided(false)
            setCullingMode(Material.CullingMode.BACK)
            setParameter("ambientLight", SkeletonAmbientLightLevel)
            setParameter("keyLightStrength", SkeletonKeyLightStrength)
            setParameter("fillLightStrength", SkeletonFillLightStrength)
            setParameter("hemisphereLightStrength", SkeletonHemisphereLightStrength)
            setParameter("visibility", 1f)
            setParameter("keyLightDirection", 0f, 1f, 0f)
            setParameter("backgroundColor", 0f, 0f, 0f)
        }
    }

    fun attachTo(renderView: View) {
        uiHelper.setRenderCallback(
            object : UiHelper.RendererCallback {
                override fun onNativeWindowChanged(surface: Surface) {
                    swapChain?.let { engine.destroySwapChain(it) }
                    swapChain = engine.createSwapChain(surface, uiHelper.getSwapChainFlags())
                    requestRender()
                }

                override fun onDetachedFromSurface() {
                    swapChain?.let { chain ->
                        engine.destroySwapChain(chain)
                        engine.flushAndWait()
                    }
                    swapChain = null
                }

                override fun onResized(width: Int, height: Int) {
                    viewportWidth = width
                    viewportHeight = height
                    view.setViewport(Viewport(0, 0, width, height))
                    updateCamera()
                    requestRender()
                }
            }
        )
        if (renderView is SurfaceView) uiHelper.attachTo(renderView)
        else uiHelper.attachTo(renderView as TextureView)
    }

    fun updateScene(
        skeleton: WearSkeleton,
        frameIndex: Int,
        frameCursor: Double = frameIndex.toDouble(),
        viewYawDegrees: Float,
        viewPitchDegrees: Float,
        palette: SkeletonPalette,
        visibility: Float,
        backgroundColor: Color,
        keyLightDirection: WearSkeletonVec3,
    ) {
        if (destroyed || skeleton.frames.isEmpty()) {
            return
        }

        if (lastBackgroundColor != backgroundColor) {
            updateClearColor(backgroundColor)
            lastFloorLineHalfWidth = null
            materialInstance.setParameter(
                "backgroundColor",
                backgroundColor.red.srgbToLinearChannel(),
                backgroundColor.green.srgbToLinearChannel(),
                backgroundColor.blue.srgbToLinearChannel(),
            )
            lastBackgroundColor = backgroundColor
        }
        lastYawDegrees = viewYawDegrees
        lastPitchDegrees = viewPitchDegrees
        val skeletonId = System.identityHashCode(skeleton)
        val skeletonChanged = lastSkeletonId != skeletonId
        val keepPose = clockDriven && !skeletonChanged
        shownSkeleton = skeleton
        @Suppress("NAME_SHADOWING")
        val frameCursor = if (keepPose) lastFrameCursor ?: frameCursor else frameCursor
        val resolvedFrameIndex = (if (keepPose) lastFrameIndex ?: frameIndex else frameIndex)
            .coerceIn(0, skeleton.frames.lastIndex)
        updateLookUniforms(if (keepPose) lastVisibility ?: visibility else visibility, keyLightDirection)

        val poseChanged = skeletonChanged || lastFrameIndex != resolvedFrameIndex ||
            (skeleton.fixedRig != null && lastFrameCursor != frameCursor)
        val paletteChanged = lastPalette != palette

        val prepared = if (skeletonChanged && clockDriven) {
            preparedKey?.let { PreparedMovement.open(context, it) }
        } else null
        if (skeletonChanged) {
            initialFitPitchDegrees = viewPitchDegrees
            val cameraFrame = prepared?.framing ?: skeleton.toStableRenderedSceneCameraFrame(
                palette = palette,
                pitchDegrees = viewPitchDegrees,
                floorDisc = isWatch,
            )
            lastBounds = cameraFrame.bounds
            lastCameraTarget = cameraFrame.target
            lastOrbitHorizontalRadius = cameraFrame.orbitHorizontalRadius
            lastOrbitVerticalHalfExtent = cameraFrame.orbitVerticalHalfExtent
            lastFloorPlacement = cameraFrame.floor
            lastFloorLineHalfWidth = null
            if (cameraFrame.floor == null) clearFloorRenderable()
        }

        if (prepared != null) {
            playPrepared(skeleton, prepared)
            lastSkeletonId = skeletonId
            lastFrameIndex = resolvedFrameIndex
            lastFrameCursor = frameCursor
            lastPalette = palette
        } else if (poseChanged || paletteChanged) {
            val request = PoseRequest(
                skeleton, resolvedFrameIndex, frameCursor, palette,
                modelBounds = if (skeleton.sharedObject != null) {
                    lastBounds ?: skeleton.bounds.toStableFilamentBounds()
                } else skeleton.bounds.toStableFilamentBounds(),
                uploadColors = paletteChanged || skeletonChanged || queuedPose?.uploadColors == true,
            )
            // A new movement is built at once so it never shows the previous one.
            if (skeletonChanged || bodyEntity == 0) {
                queuedPose = null
                showPose(request, buildPose(request))
            } else {
                queuedPose = request
                buildQueuedPose()
            }
            lastSkeletonId = skeletonId
            lastFrameIndex = resolvedFrameIndex
            lastFrameCursor = frameCursor
            lastPalette = palette
        }
        if (lastCameraTarget == null) {
            lastCameraTarget = lastBounds?.center
        }
        updateCamera()
        requestRender()
    }

    private class PoseRequest(
        val skeleton: WearSkeleton,
        val frameIndex: Int,
        val frameCursor: Double,
        val palette: SkeletonPalette,
        val modelBounds: FilamentMeshBounds,
        val uploadColors: Boolean,
    )

    // One build at a time; poses that arrive meanwhile replace each other.
    private fun buildQueuedPose() {
        if (buildingPose || destroyed) return
        val request = queuedPose ?: return
        queuedPose = null
        buildInBackground(request) { mesh ->
            showPose(request, mesh)
            requestRender()
            buildQueuedPose()
        }
    }

    private fun buildInBackground(request: PoseRequest, onBuilt: (ShadedMeshData) -> Unit) {
        buildingPose = true
        meshExecutor.execute {
            val mesh = runCatching { buildPose(request) }
            mainHandler.post {
                buildingPose = false
                if (destroyed) return@post
                val built = mesh.getOrThrow()
                if (lastSkeletonId == System.identityHashCode(request.skeleton)) onBuilt(built)
            }
        }
    }

    private fun showPose(request: PoseRequest, mesh: ShadedMeshData) =
        replaceBodyRenderable(mesh, uploadColors = request.uploadColors || bodyVertexCount != mesh.vertexCount)

    private fun buildPose(request: PoseRequest): ShadedMeshData =
        request.skeleton.buildPose(request.frameIndex, request.frameCursor, request.palette, request.modelBounds)

    private fun updateLookUniforms(
        visibility: Float,
        keyLightDirection: WearSkeletonVec3,
    ) {
        val resolvedVisibility = visibility.coerceIn(0f, 1f)
        if (lastVisibility != resolvedVisibility) {
            materialInstance.setParameter("visibility", resolvedVisibility)
            lastVisibility = resolvedVisibility
        }
        if (lastKeyLightDirection != keyLightDirection) {
            materialInstance.setParameter(
                "keyLightDirection",
                keyLightDirection.x,
                keyLightDirection.y,
                keyLightDirection.z,
            )
            lastKeyLightDirection = keyLightDirection
        }
    }

    private fun updateClearColor(backgroundColor: Color) {
        renderer.setClearOptions(
            Renderer.ClearOptions().apply {
                clear = true
                discard = true
                clearColor[0] = backgroundColor.red.toDouble()
                clearColor[1] = backgroundColor.green.toDouble()
                clearColor[2] = backgroundColor.blue.toDouble()
                clearColor[3] = backgroundColor.alpha.toDouble()
            }
        )
    }

    fun render(frameTimeNanos: Long) {
        val chain = swapChain ?: return
        if (destroyed || framesToRender == 0 || !uiHelper.isReadyToRender()) {
            return
        }
        if (renderer.beginFrame(chain, frameTimeNanos)) {
            renderer.render(view)
            renderer.endFrame()
            framesToRender--
        }
    }

    // The surface keeps its last image, so an unchanged scene needs no new frame. A few extra
    // frames let pending buffer uploads reach the screen.
    private fun requestRender() {
        framesToRender = 3
    }

    fun destroy() {
        if (destroyed) {
            return
        }
        destroyed = true
        meshExecutor.shutdownNow()
        uiHelper.detach()
        swapChain?.let { chain ->
            engine.destroySwapChain(chain)
            engine.flushAndWait()
        }
        swapChain = null
        clearBodyRenderable()
        clearFloorRenderable()
        engine.destroyMaterialInstance(materialInstance)
        engine.destroyMaterial(material)
        engine.destroyCameraComponent(cameraEntity)
        EntityManager.get().destroy(cameraEntity)
        engine.destroyView(view)
        engine.destroyScene(scene)
        engine.destroyRenderer(renderer)
        engine.destroy()
    }

    private fun replaceBodyRenderable(mesh: ShadedMeshData, uploadColors: Boolean) {
        if (mesh.poseVertices.isEmpty()) {
            clearBodyRenderable()
            return
        }

        val poseBuffer = packPose(mesh.poseVertices)
        val reusableVertexBuffer = bodyVertexBuffer
        val reusableIndexBuffer = bodyIndexBuffer
        val canReuseTopology = bodyEntity != 0 &&
            reusableVertexBuffer != null &&
            reusableIndexBuffer != null &&
            bodyVertexCount == mesh.vertexCount &&
            (mesh.indices.isEmpty() || bodyIndexCount == mesh.indices.size)
        if (canReuseTopology) {
            // A new pose or color outside the loop makes the cached ones stale.
            clearPoseCache()
            val livePose = bodyPoseBuffer!!
            livePose.setBuffer(engine, poseBuffer)
            reusableVertexBuffer.setBufferObjectAt(engine, 0, livePose)
            if (uploadColors && mesh.colors.isNotEmpty()) {
                val colorBuffer = writeDirectFloats(colorUploadBuffer, mesh.colors)
                colorUploadBuffer = colorBuffer
                bodyColorBuffer!!.setBuffer(engine, colorBuffer)
            }
            return
        }

        if (mesh.indices.isEmpty() || mesh.colors.isEmpty()) {
            return
        }

        clearBodyRenderable()
        val colorBuffer = writeDirectFloats(colorUploadBuffer, mesh.colors)
        colorUploadBuffer = colorBuffer
        val indexBufferData = writeDirectShorts(indexUploadBuffer, mesh.indices)
        indexUploadBuffer = indexBufferData

        val newVertexBuffer = VertexBuffer.Builder()
            .vertexCount(mesh.vertexCount)
            .bufferCount(2)
            .enableBufferObjects(true)
            .attribute(
                VertexBuffer.VertexAttribute.POSITION,
                0,
                VertexBuffer.AttributeType.FLOAT3,
                FilamentPositionOffsetBytes,
                BodyPoseStrideBytes,
            )
            .attribute(
                VertexBuffer.VertexAttribute.CUSTOM0,
                0,
                VertexBuffer.AttributeType.BYTE4,
                FilamentNormalOffsetBytes,
                BodyPoseStrideBytes,
            )
            .normalized(VertexBuffer.VertexAttribute.CUSTOM0)
            .attribute(
                VertexBuffer.VertexAttribute.COLOR,
                1,
                VertexBuffer.AttributeType.FLOAT4,
                0,
                FilamentColorStrideBytes,
            )
            .build(engine)
        val newIndexBuffer = IndexBuffer.Builder()
            .indexCount(mesh.indices.size)
            .bufferType(IndexBuffer.Builder.IndexType.USHORT)
            .build(engine)

        val newPoseBuffer = poseBufferObject(poseBuffer)
        val newColorBuffer = BufferObject.Builder().size(colorBuffer.remaining() * 4).build(engine)
        newColorBuffer.setBuffer(engine, colorBuffer)
        newVertexBuffer.setBufferObjectAt(engine, 0, newPoseBuffer)
        newVertexBuffer.setBufferObjectAt(engine, 1, newColorBuffer)
        bodyPoseBuffer = newPoseBuffer
        bodyColorBuffer = newColorBuffer
        newIndexBuffer.setBuffer(engine, indexBufferData)

        val entity = EntityManager.get().create()
        RenderableManager.Builder(1)
            .boundingBox(mesh.modelBounds.toFilamentBox())
            .geometry(
                0,
                RenderableManager.PrimitiveType.TRIANGLES,
                newVertexBuffer,
                newIndexBuffer,
                0,
                mesh.indices.size,
            )
            .material(0, materialInstance)
            .culling(true)
            .receiveShadows(false)
            .castShadows(false)
            .build(engine, entity)
        scene.addEntity(entity)

        bodyEntity = entity
        bodyVertexBuffer = newVertexBuffer
        bodyIndexBuffer = newIndexBuffer
        bodyVertexCount = mesh.vertexCount
        bodyIndexCount = mesh.indices.size
    }

    private fun replaceFloorRenderable(mesh: ShadedMeshData) {
        clearFloorRenderable()
        if (mesh.indices.isEmpty() || mesh.poseVertices.isEmpty()) {
            return
        }
        val poseBuffer = writeDirectFloats(null, mesh.poseVertices)
        val colorBuffer = writeDirectFloats(null, mesh.colors)
        val indexBufferData = writeDirectShorts(null, mesh.indices)
        val newVertexBuffer = VertexBuffer.Builder()
            .vertexCount(mesh.vertexCount)
            .bufferCount(2)
            .attribute(
                VertexBuffer.VertexAttribute.POSITION,
                0,
                VertexBuffer.AttributeType.FLOAT3,
                FilamentPositionOffsetBytes,
                FilamentPoseStrideBytes,
            )
            .attribute(
                VertexBuffer.VertexAttribute.CUSTOM0,
                0,
                VertexBuffer.AttributeType.FLOAT4,
                FilamentNormalOffsetBytes,
                FilamentPoseStrideBytes,
            )
            .attribute(
                VertexBuffer.VertexAttribute.COLOR,
                1,
                VertexBuffer.AttributeType.FLOAT4,
                0,
                FilamentColorStrideBytes,
            )
            .build(engine)
        val newIndexBuffer = IndexBuffer.Builder()
            .indexCount(mesh.indices.size)
            .bufferType(IndexBuffer.Builder.IndexType.USHORT)
            .build(engine)
        newVertexBuffer.setBufferAt(engine, 0, poseBuffer)
        newVertexBuffer.setBufferAt(engine, 1, colorBuffer)
        newIndexBuffer.setBuffer(engine, indexBufferData)

        val entity = EntityManager.get().create()
        RenderableManager.Builder(1)
            .boundingBox(mesh.modelBounds.toFilamentBox())
            .geometry(
                0,
                RenderableManager.PrimitiveType.TRIANGLES,
                newVertexBuffer,
                newIndexBuffer,
                0,
                mesh.indices.size,
            )
            .material(0, materialInstance)
            .culling(true)
            .receiveShadows(false)
            .castShadows(false)
            .build(engine, entity)
        scene.addEntity(entity)
        floorEntity = entity
        floorVertexBuffer = newVertexBuffer
        floorIndexBuffer = newIndexBuffer
    }

    private fun clearBodyRenderable() {
        clearPoseCache()
        if (bodyEntity != 0) {
            scene.remove(bodyEntity)
            engine.renderableManager.destroy(bodyEntity)
            EntityManager.get().destroy(bodyEntity)
            bodyEntity = 0
        }
        bodyIndexBuffer?.let(engine::destroyIndexBuffer)
        bodyVertexBuffer?.let(engine::destroyVertexBuffer)
        bodyIndexBuffer = null
        bodyVertexBuffer = null
        bodyVertexCount = 0
        bodyIndexCount = 0
        bodyPoseBuffer?.let(engine::destroyBufferObject)
        bodyColorBuffer?.let(engine::destroyBufferObject)
        bodyPoseBuffer = null
        bodyColorBuffer = null
    }

    private fun clearFloorRenderable() {
        if (floorEntity != 0) {
            scene.remove(floorEntity)
            engine.renderableManager.destroy(floorEntity)
            EntityManager.get().destroy(floorEntity)
            floorEntity = 0
        }
        floorIndexBuffer?.let(engine::destroyIndexBuffer)
        floorVertexBuffer?.let(engine::destroyVertexBuffer)
        floorIndexBuffer = null
        floorVertexBuffer = null
    }

    private fun updateCamera() {
        val bounds = lastBounds ?: return
        if (viewportWidth <= 0 || viewportHeight <= 0) {
            return
        }
        val cameraFrame = SkeletonCameraFrame(
            bounds = bounds,
            target = lastCameraTarget ?: bounds.center,
            orbitHorizontalRadius = lastOrbitHorizontalRadius,
            orbitVerticalHalfExtent = lastOrbitVerticalHalfExtent,
            yawDegrees = lastYawDegrees,
            pitchDegrees = lastPitchDegrees,
            fitPitchDegrees = initialFitPitchDegrees,
        )
        val eye = cameraFrame.eye
        val target = cameraFrame.target
        camera.lookAt(
            eye.x.toDouble(),
            eye.y.toDouble(),
            eye.z.toDouble(),
            target.x.toDouble(),
            target.y.toDouble(),
            target.z.toDouble(),
            0.0,
            1.0,
            0.0,
        )

        val aspect = viewportWidth.toDouble() / viewportHeight.toDouble()
        val round = isWatch && context.resources.configuration.isScreenRound
        val projection = cameraFrame.fixedProjection(aspect, if (round) RoundScreenWidthMargin else 1f)
        // A watch screen is too small for a grid: a solid disc shows where the floor is.
        lastFloorPlacement?.let { placement ->
            val halfWidth = gridLineHalfWidth(projection.top - projection.bottom, viewportHeight)
            if (isWatch) {
                // The disc looks right from every side, so it is built once.
                if (lastFloorLineHalfWidth == null) {
                    val radius = max(lastOrbitHorizontalRadius ?: bounds.halfExtent.x, MinFloorDiscRadius)
                    replaceFloorRenderable(buildFloorDiscMesh(placement, radius))
                    lastFloorLineHalfWidth = halfWidth
                }
            } else if (lastFloorLineHalfWidth != halfWidth) {
                val gridColor = if ((lastBackgroundColor ?: Color.Black).luminance() > 0.4f) {
                    Color(0xFFE0E0E0)
                } else {
                    Color(0xFF606060)
                }
                replaceFloorRenderable(buildMovementGridMesh(placement, gridColor, halfWidth))
                lastFloorLineHalfWidth = halfWidth
            }
        }
        camera.setProjection(
            Camera.Projection.ORTHO,
            projection.left,
            projection.right,
            projection.bottom,
            projection.top,
            0.01,
            cameraFrame.farPlane.toDouble(),
        )
    }
}

private object WearSkeletonFilamentRuntime {
    private var initialized = false

    fun ensureInitialized() {
        if (!initialized) {
            Filament.init()
            initialized = true
        }
    }
}


private data class ShadedMeshData(
    val poseVertices: FloatArray,
    val colors: FloatArray,
    val indices: IntArray,
    val vertexCount: Int,
    val modelBounds: FilamentMeshBounds,
)

private data class FilamentMeshBounds(
    val min: WearSkeletonVec3,
    val max: WearSkeletonVec3,
) {
    val center: WearSkeletonVec3 = WearSkeletonVec3(
        (min.x + max.x) * 0.5f,
        (min.y + max.y) * 0.5f,
        (min.z + max.z) * 0.5f,
    )

    val halfExtent: WearSkeletonVec3 = WearSkeletonVec3(
        max((max.x - min.x) * 0.5f, 0.001f),
        max((max.y - min.y) * 0.5f, 0.001f),
        max((max.z - min.z) * 0.5f, 0.001f),
    )

    val radius: Float = halfExtent.length().coerceAtLeast(0.001f)

    fun toFilamentBox(): FilamentBox = FilamentBox(
        center.x,
        center.y,
        center.z,
        halfExtent.x,
        halfExtent.y,
        halfExtent.z,
    )
}

private data class FloorPlacement(
    val centerX: Float,
    val centerZ: Float,
    val floorY: Float,
    val size: Float,
)

private data class StableRenderedSceneCameraFrame(
    val bounds: FilamentMeshBounds,
    val target: WearSkeletonVec3,
    val floor: FloorPlacement?,
    val orbitHorizontalRadius: Float,
    val orbitVerticalHalfExtent: Float,
)

private data class SkeletonCameraFrame(
    val bounds: FilamentMeshBounds,
    val target: WearSkeletonVec3,
    val orbitHorizontalRadius: Float?,
    val orbitVerticalHalfExtent: Float?,
    val yawDegrees: Float,
    val pitchDegrees: Float,
    val fitPitchDegrees: Float,
) {
    private val yaw = (yawDegrees * PI / 180.0).toFloat()
    private val pitch = (pitchDegrees * PI / 180.0).toFloat()
    private val eyeDirection = WearSkeletonVec3(
        x = sin(yaw) * cos(pitch),
        y = sin(pitch),
        z = cos(yaw) * cos(pitch),
    ).normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
    val eye: WearSkeletonVec3 = target + eyeDirection * CameraDistance
    val farPlane: Float = CameraFarPlane

    /** [widthMargin] leaves room at both sides of the scene, for a screen that does not show the corners. */
    fun fixedProjection(aspect: Double, widthMargin: Float = 1f): CameraProjectionBounds {
        val safeAspect = aspect.toFloat().coerceAtLeast(0.001f)
        val fallbackHorizontalRadius = sqrt(
            bounds.halfExtent.x * bounds.halfExtent.x +
                bounds.halfExtent.z * bounds.halfExtent.z
        )
        val horizontalRadius = orbitHorizontalRadius ?: fallbackHorizontalRadius
        // Keep fallback framing independent of subsequent camera rotation too.
        val fitPitch = (fitPitchDegrees * PI / 180.0).toFloat()
        val projectedHalfHeight = orbitVerticalHalfExtent ?: (
            abs(cos(fitPitch)) * bounds.halfExtent.y +
                abs(sin(fitPitch)) * horizontalRadius
            )
        var halfWidth = horizontalRadius * CameraFrameSafetyScale * widthMargin
        var halfHeight = projectedHalfHeight * CameraFrameSafetyScale
        if (halfWidth / halfHeight < safeAspect) {
            halfWidth = halfHeight * safeAspect
        } else {
            halfHeight = halfWidth / safeAspect
        }

        return CameraProjectionBounds(
            left = (-halfWidth).toDouble(),
            right = halfWidth.toDouble(),
            bottom = (-halfHeight).toDouble(),
            top = halfHeight.toDouble(),
        )
    }
}

private const val CameraFrameSafetyScale = 1.02f
private const val CameraDistance = 8f
// Poses sampled across a movement to frame it.
private const val FramingSamples = 16
private const val CameraFarPlane = 20f

private data class CameraProjectionBounds(
    val left: Double,
    val right: Double,
    val bottom: Double,
    val top: Double,
)

private fun createSkeletonPreviewEngine(context: Context): Engine {
    val packageManager = context.packageManager
    // The Wear emulator's OpenGL translator can stall on shader-link uniform queries
    // before submitting the first buffer. Vulkan bypasses that translator.
    if (Build.HARDWARE == "ranchu" &&
        packageManager.hasSystemFeature(PackageManager.FEATURE_WATCH) &&
        packageManager.hasSystemFeature(PackageManager.FEATURE_VULKAN_HARDWARE_VERSION, VulkanVersion1_1)
    ) {
        try {
            return Engine.create(Engine.Backend.VULKAN)
        } catch (_: IllegalStateException) {
            // Filament may reject the driver even when Android advertises Vulkan.
        }
    }
    return Engine.create(Engine.Backend.OPENGL)
}

private const val VulkanVersion1_1 = 0x00401000

private fun createVertexColorMaterial(context: Context, engine: Engine): Material {
    val materialBytes = context.resources
        .openRawResource(R.raw.wear_skeleton)
        .use { it.readBytes() }
    val buffer = ByteBuffer.allocateDirect(materialBytes.size)
        .order(ByteOrder.nativeOrder())
        .put(materialBytes)
        .apply { flip() }
    return Material.Builder()
        .payload(buffer, buffer.remaining())
        .build(engine)
}

// A fresh buffer each time: Filament reads it later, on its own thread.
private fun packPose(vertices: FloatArray): ByteBuffer {
    val count = vertices.size / FilamentPoseFloatCount
    val buffer = ByteBuffer.allocateDirect(count * BodyPoseStrideBytes).order(ByteOrder.nativeOrder())
    for (index in 0 until count) {
        val at = index * FilamentPoseFloatCount
        buffer.putFloat(vertices[at]).putFloat(vertices[at + 1]).putFloat(vertices[at + 2])
        for (component in 3..6) buffer.put((vertices[at + component] * 127f).roundToInt().toByte())
    }
    buffer.flip()
    return buffer
}

private fun writeDirectFloats(existing: FloatBuffer?, values: FloatArray): FloatBuffer {
    val buffer = if (existing != null && existing.capacity() >= values.size) {
        existing
    } else {
        ByteBuffer.allocateDirect(values.size * 4).order(ByteOrder.nativeOrder()).asFloatBuffer()
    }
    buffer.clear()
    buffer.put(values)
    buffer.flip()
    return buffer
}

private fun writeDirectShorts(existing: ShortBuffer?, values: IntArray): ShortBuffer {
    val buffer = if (existing != null && existing.capacity() >= values.size) {
        existing
    } else {
        ByteBuffer.allocateDirect(values.size * 2).order(ByteOrder.nativeOrder()).asShortBuffer()
    }
    buffer.clear()
    values.forEach { index -> buffer.put(index.toShort()) }
    buffer.flip()
    return buffer
}

private fun GeneratedLowPolyMesh.toShadedMesh(
    modelBounds: FilamentMeshBounds,
    includeColors: Boolean = true,
    includeIndices: Boolean = true,
): ShadedMeshData {
    // The browser bake lights every polygon with its own flat normal; emit a
    // triangle soup so each corner carries its face's normal and reproduces
    // the same faceted shading instead of smoothed per-vertex normals.
    // Sized up front, and written without temporary vectors or lists.
    val corners = faceIndices
    var triangleCount = faceCount
    for (face in 0 until faceCount) if (corners[face * 4 + 3] >= 0) triangleCount++
    val vertexCount = triangleCount * 3
    require(vertexCount <= UShort.MAX_VALUE.toInt() + 1) {
        "Wear skeleton mesh exceeded 16-bit index capacity."
    }
    val poseVertices = FloatArray(vertexCount * FilamentPoseFloatCount)
    val colors = FloatArray(if (includeColors) vertexCount * FilamentColorFloatCount else 0)
    var pose = 0
    var color = 0
    // Vertex colors reach the shader in linear space while the fills are authored in sRGB;
    // feeding them unconverted lifts the green channel and renders the orange fill pale yellow.
    val linearFills = HashMap<Long, FloatArray>()
    var lastFill = 0L
    var linearFill: FloatArray? = null
    for (face in 0 until faceCount) {
        val at = face * 4
        val first = vertices[corners[at]]
        val second = vertices[corners[at + 1]]
        var third = vertices[corners[at + 2]]
        val ax = second.x - first.x
        val ay = second.y - first.y
        val az = second.z - first.z
        val bx = third.x - second.x
        val by = third.y - second.y
        val bz = third.z - second.z
        var nx = ay * bz - az * by
        var ny = az * bx - ax * bz
        var nz = ax * by - ay * bx
        val length = sqrt(nx * nx + ny * ny + nz * nz)
        if (length <= 0.0001f) {
            nx = 0f
            ny = 1f
            nz = 0f
        } else {
            val scale = 1f / length
            nx *= scale
            ny *= scale
            nz *= scale
        }
        if (includeColors && (linearFill == null || faceFills[face] != lastFill)) {
            lastFill = faceFills[face]
            linearFill = linearFills.getOrPut(lastFill) {
                val source = Color(lastFill.toULong())
                floatArrayOf(
                    source.red.srgbToLinearChannel(),
                    source.green.srgbToLinearChannel(),
                    source.blue.srgbToLinearChannel(),
                    source.alpha,
                )
            }
        }
        // A quad is two triangles fanned from its first corner.
        val last = if (corners[at + 3] >= 0) 3 else 2
        var previous = second
        for (corner in 2..last) {
            third = vertices[corners[at + corner]]
            for (index in 0..2) {
                val point = if (index == 0) first else if (index == 1) previous else third
                poseVertices[pose] = point.x
                poseVertices[pose + 1] = point.y
                poseVertices[pose + 2] = point.z
                poseVertices[pose + 3] = nx
                poseVertices[pose + 4] = ny
                poseVertices[pose + 5] = nz
                // The seventh float stays zero.
                pose += FilamentPoseFloatCount
                linearFill?.let {
                    colors[color] = it[0]
                    colors[color + 1] = it[1]
                    colors[color + 2] = it[2]
                    colors[color + 3] = it[3]
                    color += FilamentColorFloatCount
                }
            }
            previous = third
        }
    }

    return ShadedMeshData(
        poseVertices = poseVertices,
        colors = colors,
        indices = if (includeIndices) IntArray(vertexCount) { it } else intArrayOf(),
        vertexCount = vertexCount,
        modelBounds = modelBounds,
    )
}

private const val FloorSizeScale = 1.24f
private const val FloorCellSize = 0.25f
private const val FloorLineHalfWidth = 0.0023f

private fun gridLineHalfWidth(projectionHeight: Double, viewportHeight: Int): Float =
    // Wider than one pixel: without multisampling a one-pixel line breaks into dots.
    max(FloorLineHalfWidth, (projectionHeight / viewportHeight.coerceAtLeast(1) * 0.85).toFloat())

/** A thin round slab whose top is the floor. */
private fun buildFloorDiscMesh(placement: FloorPlacement, radius: Float): ShadedMeshData {
    val vertices = ArrayList<Float>()
    val colors = ArrayList<Float>()
    val indices = ArrayList<Int>()
    fun add(point: WearSkeletonVec3, normal: WearSkeletonVec3, grey: Float): Int {
        listOf(point.x, point.y, point.z, normal.x, normal.y, normal.z, 0f).forEach { vertices += it }
        val linear = grey.srgbToLinearChannel()
        listOf(linear, linear, linear, 1f).forEach { colors += it }
        return vertices.size / FilamentPoseFloatCount - 1
    }
    val up = WearSkeletonVec3(0f, 1f, 0f)
    val down = WearSkeletonVec3(0f, -FloorDiscThickness, 0f)
    val center = WearSkeletonVec3(placement.centerX, placement.floorY, placement.centerZ)
    val middle = add(center, up, FloorDiscTopGrey)
    val outward = List(FloorDiscSegments) { index ->
        val angle = 2f * PI.toFloat() * index / FloorDiscSegments
        WearSkeletonVec3(sin(angle), 0f, cos(angle))
    }
    val top = outward.map { add(center + it * radius, up, FloorDiscTopGrey) }
    val rimTop = outward.map { add(center + it * radius, it, FloorDiscRimGrey) }
    val rimBottom = outward.map { add(center + it * radius + down, it, FloorDiscRimGrey) }
    repeat(FloorDiscSegments) { index ->
        val next = (index + 1) % FloorDiscSegments
        indices += listOf(middle, top[index], top[next])
        indices += listOf(rimTop[index], rimBottom[index], rimBottom[next])
        indices += listOf(rimTop[index], rimBottom[next], rimTop[next])
    }
    val reach = WearSkeletonVec3(radius, 0f, radius)
    return ShadedMeshData(
        poseVertices = vertices.toFloatArray(),
        colors = colors.toFloatArray(),
        indices = indices.toIntArray(),
        vertexCount = vertices.size / FilamentPoseFloatCount,
        modelBounds = FilamentMeshBounds(center - reach + down, center + reach),
    )
}

private fun buildMovementGridMesh(
    placement: FloorPlacement,
    color: Color,
    lineHalfWidth: Float,
): ShadedMeshData {
    val poseVertices = ArrayList<Float>()
    val colors = ArrayList<Float>()
    val indices = ArrayList<Int>()
    val up = WearSkeletonVec3(0f, 1f, 0f)
    fun addGridVertex(point: WearSkeletonVec3) {
        require(poseVertices.size / FilamentPoseFloatCount <= UShort.MAX_VALUE.toInt()) {
            "Wear skeleton mesh exceeded 16-bit index capacity."
        }
        poseVertices += point.x
        poseVertices += point.y
        poseVertices += point.z
        poseVertices += up.x
        poseVertices += up.y
        poseVertices += up.z
        poseVertices += 0f
        // Use the same lighting reference on every face so the backdrop stays neutral.
        colors += color.red.srgbToLinearChannel()
        colors += color.green.srgbToLinearChannel()
        colors += color.blue.srgbToLinearChannel()
        colors += color.alpha
    }

    val floorY = placement.floorY
    val divisions = ceil(placement.size / FloorCellSize).toInt().coerceAtLeast(1)
    val floorSize = divisions * FloorCellSize
    val halfFloorSize = floorSize * 0.5f
    val minX = placement.centerX - halfFloorSize
    val maxX = placement.centerX + halfFloorSize
    val minZ = placement.centerZ - halfFloorSize
    val maxZ = placement.centerZ + halfFloorSize

    fun addGridQuad(
        a: WearSkeletonVec3,
        b: WearSkeletonVec3,
        c: WearSkeletonVec3,
        d: WearSkeletonVec3,
    ) {
        val start = poseVertices.size / FilamentPoseFloatCount
        addGridVertex(a)
        addGridVertex(b)
        addGridVertex(c)
        addGridVertex(d)
        indices += start
        indices += start + 2
        indices += start + 1
        indices += start
        indices += start + 3
        indices += start + 2
    }

    fun addFace(origin: WearSkeletonVec3, across: WearSkeletonVec3, along: WearSkeletonVec3) {
        fun point(u: Float, v: Float) = origin + across * u + along * v
        for (index in 0..divisions) {
            val offset = index * FloorCellSize
            val start = (offset - lineHalfWidth).coerceAtLeast(0f)
            val end = (offset + lineHalfWidth).coerceAtMost(floorSize)
            addGridQuad(point(start, 0f), point(end, 0f), point(end, floorSize), point(start, floorSize))
            addGridQuad(point(0f, start), point(floorSize, start), point(floorSize, end), point(0f, end))
        }
    }
    val x = WearSkeletonVec3(1f, 0f, 0f)
    val z = WearSkeletonVec3(0f, 0f, 1f)
    // Wind each face inward so back-face culling removes the foreground grid.
    addFace(WearSkeletonVec3(minX, floorY, minZ), x, z)
    addFace(WearSkeletonVec3(maxX, floorY, minZ), x * -1f, up)
    addFace(WearSkeletonVec3(minX, floorY, maxZ), x, up)
    addFace(WearSkeletonVec3(minX, floorY, minZ), z, up)
    addFace(WearSkeletonVec3(maxX, floorY, maxZ), z * -1f, up)
    addFace(WearSkeletonVec3(maxX, floorY + floorSize, minZ), x * -1f, z)

    return ShadedMeshData(
        poseVertices = poseVertices.toFloatArray(),
        colors = colors.toFloatArray(),
        indices = indices.toIntArray(),
        vertexCount = poseVertices.size / FilamentPoseFloatCount,
        modelBounds = FilamentMeshBounds(
            min = WearSkeletonVec3(minX, floorY, minZ),
            max = WearSkeletonVec3(maxX, floorY + floorSize, maxZ),
        ),
    )
}

private fun WearSkeletonBounds.toStableFilamentBounds(): FilamentMeshBounds {
    val height = (maxY - minY).coerceAtLeast(0.001f)
    val width = (maxX - minX).coerceAtLeast(0.001f)
    val depth = (maxZ - minZ).coerceAtLeast(0.001f)
    val horizontalPadding = max(width, depth) * 0.28f
    // Bounds also define the camera target. Keep safety padding symmetric so
    // it does not shift the character below the center of the viewport.
    val verticalPadding = height * 0.14f
    return FilamentMeshBounds(
        min = WearSkeletonVec3(
            minX - horizontalPadding,
            minY - verticalPadding,
            minZ - horizontalPadding,
        ),
        max = WearSkeletonVec3(
            maxX + horizontalPadding,
            maxY + verticalPadding,
            maxZ + horizontalPadding,
        ),
    )
}

private fun WearSkeleton.computeBodyProportions(): StableBodyProportions {
    frames.forEach { frame ->
        val leftHip = frame.joints["left_hip"] ?: return@forEach
        val rightHip = frame.joints["right_hip"] ?: return@forEach
        val leftShoulder = frame.joints["left_shoulder"] ?: return@forEach
        val rightShoulder = frame.joints["right_shoulder"] ?: return@forEach
        val hipWidth = (rightHip - leftHip).length()
        val shoulderWidth = (rightShoulder - leftShoulder).length()
        if (hipWidth > 0.0001f && shoulderWidth > 0.0001f) {
            val segmentLengths = buildMap {
                SkeletonLimbs.forEach { limb ->
                    val start = frame.joints[limb.startName] ?: return@forEach
                    val end = frame.joints[limb.endName] ?: return@forEach
                    put(LimbKey(limb.startName, limb.endName), (end - start).length())
                }
                listOf(
                    LimbKey("neck", "head"),
                    LimbKey("left_wrist", "left_hand"),
                    LimbKey("right_wrist", "right_hand"),
                ).forEach { key ->
                    val start = frame.joints[key.startName] ?: return@forEach
                    val end = frame.joints[key.endName] ?: return@forEach
                    put(key, (end - start).length())
                }
            }
            return StableBodyProportions(hipWidth, shoulderWidth, segmentLengths)
        }
    }
    return StableBodyProportions(0f, 0f, emptyMap())
}

private fun WearSkeleton.toStableRenderedSceneCameraFrame(
    palette: SkeletonPalette,
    pitchDegrees: Float,
    /** The watch draws a floor disc under every movement, and the frame has to hold it. */
    floorDisc: Boolean,
): StableRenderedSceneCameraFrame {
    var minX = Float.POSITIVE_INFINITY
    var minY = Float.POSITIVE_INFINITY
    var minZ = Float.POSITIVE_INFINITY
    var maxX = Float.NEGATIVE_INFINITY
    var maxY = Float.NEGATIVE_INFINITY
    var maxZ = Float.NEGATIVE_INFINITY

    fun includeInBounds(point: WearSkeletonVec3) {
        minX = min(minX, point.x)
        minY = min(minY, point.y)
        minZ = min(minZ, point.z)
        maxX = max(maxX, point.x)
        maxY = max(maxY, point.y)
        maxZ = max(maxZ, point.z)
    }

    val frameVertices = ArrayList<List<WearSkeletonVec3>>(frames.size)
    val bodyProportions = this.bodyProportions
    val framingStride = (frames.size / FramingSamples).coerceAtLeast(1)
    ((0 until frames.size step framingStride) + frames.lastIndex).distinct().forEach { frameIndex ->
        val frame = frameAt(frameIndex.toDouble())
        val mesh = buildSingleLowPolyMesh(
            joints = frame.joints,
            palette = palette,
            stableLimbSides = sidesAt(frameIndex.toDouble(), frame),
            stableBodyAxes = if (fixedRig != null) frame.joints.toBodyAxes() else bodyAxesByFrame.getOrNull(frameIndex),
            boneSides = frame.boneSides,
            shoeOrientation = frame.shoeOrientation,
            bodyProportions = bodyProportions,
            footRestPitches = footRestPitchRadians,
            nativeFootGeometry = nativeFootGeometry,
            inferredHandOrientation = sharedObject?.inferredHandOrientation == true,
        ) ?: GeneratedLowPolyMesh()
        appendSharedObject(mesh, frameIndex.toDouble())
        val meshVertices = mesh.vertices
        meshVertices.forEach(::includeInBounds)
        frameVertices += meshVertices
    }

    val modelBounds = if (minX.isFinite() && minY.isFinite() && minZ.isFinite()) {
        FilamentMeshBounds(
            min = WearSkeletonVec3(minX, minY, minZ),
            max = WearSkeletonVec3(maxX, maxY, maxZ),
        )
    } else {
        bounds.toStableFilamentBounds()
    }
    // Keep the grid and orbit pivot fixed at the full animation's mesh midpoint.
    val orbitCenterX = modelBounds.center.x
    val orbitCenterZ = modelBounds.center.z
    val verticalOriginY = modelBounds.center.y
    val pitch = pitchDegrees * PI.toFloat() / 180f
    val verticalScale = abs(cos(pitch))
    val depthScale = abs(sin(pitch))
    var orbitHorizontalRadius = 0f
    var minOrbitProjectedY = Float.POSITIVE_INFINITY
    var maxOrbitProjectedY = Float.NEGATIVE_INFINITY

    fun includeInOrbitEnvelope(point: WearSkeletonVec3) {
        val deltaX = point.x - orbitCenterX
        val deltaZ = point.z - orbitCenterZ
        val radialDistance = sqrt(deltaX * deltaX + deltaZ * deltaZ)
        orbitHorizontalRadius = max(orbitHorizontalRadius, radialDistance)
        val verticalCenter = verticalScale * (point.y - verticalOriginY)
        val orbitVerticalRadius = depthScale * radialDistance
        minOrbitProjectedY = min(minOrbitProjectedY, verticalCenter - orbitVerticalRadius)
        maxOrbitProjectedY = max(maxOrbitProjectedY, verticalCenter + orbitVerticalRadius)
    }

    frameVertices.forEach { vertices ->
        vertices.forEach(::includeInOrbitEnvelope)
    }

    val floorY = renderFloorY ?: modelBounds.min.y
    val framingFloorSize = ceil(max(
        modelBounds.max.x - modelBounds.min.x,
        modelBounds.max.z - modelBounds.min.z,
    ) * FloorSizeScale / FloorCellSize).coerceAtLeast(1f) * FloorCellSize
    val floorPlacement = if (groundContactMode == "none" && !floorDisc) null else FloorPlacement(
        centerX = orbitCenterX,
        centerZ = orbitCenterZ,
        floorY = floorY,
        size = max(
            framingFloorSize,
            ceil((modelBounds.max.y - floorY + FloorCellSize * 0.5f) / FloorCellSize) * FloorCellSize,
        ),
    )
    floorPlacement?.let { placement ->
        // The tall backdrop must not zoom out the exercise, especially on the watch.
        val halfFloorSize = framingFloorSize * 0.5f
        val floorLineHalfWidth = FloorLineHalfWidth
        val floorCenterX = placement.centerX
        val floorCenterZ = placement.centerZ
        val floorMinimumCorner = WearSkeletonVec3(
            floorCenterX - halfFloorSize - floorLineHalfWidth,
            floorY,
            floorCenterZ - halfFloorSize - floorLineHalfWidth,
        )
        val floorMaximumCorner = WearSkeletonVec3(
            floorCenterX + halfFloorSize + floorLineHalfWidth,
            floorY,
            floorCenterZ + halfFloorSize + floorLineHalfWidth,
        )
        includeInBounds(floorMinimumCorner)
        includeInBounds(floorMaximumCorner)
        includeInOrbitEnvelope(WearSkeletonVec3(floorCenterX, floorY, floorCenterZ))
        if (floorDisc) {
            // The floor reaches clear past the figure, so nothing stands on its edge.
            val radius = max(orbitHorizontalRadius + FloorDiscMargin, MinFloorDiscRadius)
            includeInOrbitEnvelope(WearSkeletonVec3(floorCenterX + radius, floorY - FloorDiscThickness, floorCenterZ))
        }
    }

    val renderedBounds = FilamentMeshBounds(
        min = WearSkeletonVec3(minX, minY, minZ),
        max = WearSkeletonVec3(maxX, maxY, maxZ),
    )
    val projectedCenterOffset = if (
        minOrbitProjectedY.isFinite() &&
        maxOrbitProjectedY.isFinite()
    ) {
        (minOrbitProjectedY + maxOrbitProjectedY) * 0.5f
    } else {
        0f
    }
    val verticalTargetOffset = if (verticalScale > 0.001f) {
        projectedCenterOffset / verticalScale
    } else {
        0f
    }
    val orbitVerticalHalfExtent = if (
        minOrbitProjectedY.isFinite() &&
        maxOrbitProjectedY.isFinite()
    ) {
        (maxOrbitProjectedY - minOrbitProjectedY) * 0.5f
    } else {
        modelBounds.halfExtent.y
    }
    return StableRenderedSceneCameraFrame(
        bounds = renderedBounds,
        target = WearSkeletonVec3(
            x = orbitCenterX,
            y = verticalOriginY + verticalTargetOffset,
            z = orbitCenterZ,
        ),
        floor = floorPlacement,
        orbitHorizontalRadius = orbitHorizontalRadius.coerceAtLeast(0.001f),
        // Never closer than a standing person needs, so a low, lying body is not drawn larger than others.
        orbitVerticalHalfExtent = max(orbitVerticalHalfExtent, standingHeight() * 0.5f).coerceAtLeast(0.001f),
    )
}

/** Head to heel of this body standing straight, whatever pose the movement holds. */
private fun WearSkeleton.standingHeight(): Float {
    val joints = frames.firstOrNull()?.joints ?: return 0f
    fun length(start: String, end: String): Float {
        val from = joints[start] ?: return 0f
        val to = joints[end] ?: return 0f
        return (to - from).length()
    }
    val bones = length("head", "neck") + length("neck", "pelvis") +
        length("left_hip", "left_knee") + length("left_knee", "left_ankle")
    return bones * HeadAndHeelShare
}

private fun skeletonKeyLightDirection(initialViewYawDegrees: Float): WearSkeletonVec3 {
    val yawRadians = (initialViewYawDegrees + SkeletonKeyLightYawOffsetDegrees) * PI.toFloat() / 180f
    val elevationRadians = SkeletonKeyLightElevationDegrees * PI.toFloat() / 180f
    val horizontalScale = cos(elevationRadians)
    return WearSkeletonVec3(
        x = sin(yawRadians) * horizontalScale,
        y = sin(elevationRadians),
        z = cos(yawRadians) * horizontalScale,
    ).normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
}

private fun buildSingleLowPolyMesh(
    joints: Map<String, WearSkeletonVec3>,
    palette: SkeletonPalette,
    stableLimbSides: Map<LimbKey, WearSkeletonVec3>,
    stableBodyAxes: BodyAxes?,
    boneSides: Map<LimbKey, WearSkeletonVec3>,
    shoeOrientation: Map<String, WearSkeletonShoeOrientation>,
    bodyProportions: StableBodyProportions,
    footRestPitches: Map<String, Float> = emptyMap(),
    nativeFootGeometry: WearNativeFootGeometry? = null,
    inferredHandOrientation: Boolean = false,
    inspectRegion: ((String, List<WearSkeletonVec3>, List<List<Int>>) -> Unit)? = null,
): GeneratedLowPolyMesh? {
    val pelvis = joints["pelvis"] ?: return null
    val neck = joints["neck"] ?: return null
    val rawHead = joints["head"] ?: return null
    val leftHip = joints["left_hip"] ?: return null
    val rightHip = joints["right_hip"] ?: return null
    val sourceLeftShoulder = joints["left_shoulder"] ?: return null
    val sourceRightShoulder = joints["right_shoulder"] ?: return null
    val head = neutralHeadPitchJoint(neck, rawHead, joints["spine3"] ?: joints["spine2"],
        sourceLeftShoulder - sourceRightShoulder) ?: rawHead
    val bodyAxes = stableBodyAxes ?: joints.toBodyAxes()
    fun exportedBoneSide(startName: String, endName: String): WearSkeletonVec3? =
        boneSides[LimbKey(startName, endName)]
            ?.takeIf { allowsDynamicAxialTwist(startName, endName) }

    fun axesWithExportedSide(startName: String, endName: String, candidate: BodyAxes): BodyAxes {
        val side = exportedBoneSide(startName, endName)
            ?.projectOntoPlane(candidate.up)
            ?.takeIf { it.length() > 0.0001f }
            ?.normalizedOr(candidate.side)
            ?: candidate.side
        return BodyAxes(
            side = side,
            up = candidate.up,
            forward = side.cross(candidate.up).normalizedOr(candidate.forward),
        )
    }
    val mesh = GeneratedLowPolyMesh()
    val hipCenter = leftHip.lerp(rightHip, 0.5f)
    val measuredHipWidth = (rightHip - leftHip).length()
    val measuredShoulderWidth = (sourceRightShoulder - sourceLeftShoulder).length()
    val hipWidth = bodyProportions.hipWidth.takeIf { it > 0.0001f } ?: measuredHipWidth
    val shoulderWidth = bodyProportions.shoulderWidth.takeIf { it > 0.0001f } ?: measuredShoulderWidth
    // Widen the display rig without stretching the arm bones or changing saved joints.
    val shoulderOffset = (sourceLeftShoulder - sourceRightShoulder)
        .normalizedOr(bodyAxes.side * -1f) * (shoulderWidth * 0.075f)
    val leftShoulder = sourceLeftShoulder + shoulderOffset
    val rightShoulder = sourceRightShoulder - shoulderOffset
    val displayShoulderWidth = shoulderWidth * 1.15f
    val displayHipWidth = max(hipWidth * 1.25f, displayShoulderWidth * 0.56f)
    val pelvisDepth = max(hipWidth * 0.36f, shoulderWidth * 0.18f)
    val pelvisWidth = max(displayHipWidth * 1.08f, shoulderWidth * 0.64f)
    val footScale = max(hipWidth * 0.98f, shoulderWidth * 0.58f)
    val down = bodyAxes.up * -1f
    val resolvedJoints = joints.toMutableMap()
    for ((side, sign) in listOf("left" to 1f, "right" to -1f)) {
        for (jointName in listOf("shoulder", "elbow", "wrist", "hand")) {
            val name = "${side}_$jointName"
            resolvedJoints[name]?.let { resolvedJoints[name] = it + shoulderOffset * sign }
        }
    }
    if (head != rawHead) {
        resolvedJoints["head"] = head
    }
    fun ensureJoint(name: String, fallback: WearSkeletonVec3) {
        if (resolvedJoints[name] == null) {
            resolvedJoints[name] = fallback
        }
    }
    ensureJoint("left_knee", leftHip + down * (hipWidth * 0.45f))
    ensureJoint("right_knee", rightHip + down * (hipWidth * 0.45f))
    ensureJoint("left_ankle", resolvedJoints.getValue("left_knee") + down * (hipWidth * 0.45f))
    ensureJoint("right_ankle", resolvedJoints.getValue("right_knee") + down * (hipWidth * 0.45f))
    ensureJoint("left_foot", resolvedJoints.getValue("left_ankle") + bodyAxes.forward * (footScale * 0.35f))
    ensureJoint("right_foot", resolvedJoints.getValue("right_ankle") + bodyAxes.forward * (footScale * 0.35f))
    ensureJoint("left_elbow", leftShoulder + down * (shoulderWidth * 0.35f) + bodyAxes.side * -(shoulderWidth * 0.08f))
    ensureJoint("right_elbow", rightShoulder + down * (shoulderWidth * 0.35f) + bodyAxes.side * (shoulderWidth * 0.08f))
    ensureJoint("left_wrist", resolvedJoints.getValue("left_elbow") + down * (shoulderWidth * 0.28f))
    ensureJoint("right_wrist", resolvedJoints.getValue("right_elbow") + down * (shoulderWidth * 0.28f))
    ensureJoint("left_hand", resolvedJoints.getValue("left_wrist") + down * (shoulderWidth * 0.12f))
    ensureJoint("right_hand", resolvedJoints.getValue("right_wrist") + down * (shoulderWidth * 0.12f))
    fun stableSegmentLength(startName: String, endName: String): Float {
        val start = resolvedJoints[startName] ?: return 0f
        val end = resolvedJoints[endName] ?: return 0f
        return bodyProportions.segmentLengths[LimbKey(startName, endName)]
            ?: (end - start).length()
    }

    val torsoUp = (neck - hipCenter).normalizedOr(bodyAxes.up)
    val torsoLength = (neck - hipCenter).length()
    val sourceWaist = joints["spine1"] ?: (hipCenter + torsoUp * (torsoLength * 0.40f))
    val sourceChest = joints["spine2"] ?: sourceWaist.lerp(neck, 0.45f)
    val sourceUpperSpine = joints["spine3"] ?: sourceChest.lerp(neck, 0.35f)
    // Fair the surface centerline once; keep saved joints and its hip/neck endpoints intact.
    val waistCenter = sourceWaist.lerp(hipCenter.lerp(sourceChest, 0.5f), 0.5f)
    val chestCenter = sourceChest.lerp(sourceWaist.lerp(sourceUpperSpine, 0.5f), 0.5f)
    val upperSpineCenter = sourceUpperSpine.lerp(sourceChest.lerp(neck, 0.5f), 0.5f)
    val shoulderCenter = leftShoulder.lerp(rightShoulder, 0.5f)
    // Anatomical left minus right makes side x up point anterior on the SMPL rig.
    val shoulderSide = (leftShoulder - rightShoulder).normalizedOr(bodyAxes.side * -1f)
    val shoulderUp = (neck - sourceUpperSpine).projectOntoPlane(shoulderSide).normalizedOr(torsoUp)
    val shoulderAxes = BodyAxes(
        side = shoulderSide,
        up = shoulderUp,
        forward = shoulderSide.cross(shoulderUp).normalizedOr(bodyAxes.forward * -1f),
    )
    // The cap must fit inside the upper arm's smaller cross-section dimension.
    fun shoulderCapRadius(side: String): Float =
        stableSegmentLength("${side}_shoulder", "${side}_elbow") * 0.30f * 0.44f * 0.90f
    // Keep the torso socket height independent of the visible joint cap size.
    val shoulderRadius = (stableSegmentLength("left_shoulder", "left_elbow") +
        stableSegmentLength("right_shoulder", "right_elbow")) * 0.5f * 0.30f * 0.44f
    // Enclose the inner shoulder cap up to its upper hemisphere, as limb
    // segments enclose their joint caps. This is the start of the neck taper.
    val upperChestCenter = shoulderCenter + shoulderUp * (shoulderRadius * 0.35f)
    // Shoulder centers are offset from the spine; they must not set the neck's direction.
    val neckLength = min(shoulderWidth * 0.10f,
        max((neck - upperChestCenter).dot(shoulderUp) * 0.55f, shoulderWidth * 0.05f))
    val upperTransitionCenter = neck - shoulderUp * neckLength
    val pelvisUp = (waistCenter - hipCenter).normalizedOr(torsoUp)
    val measuredPelvisSide = (leftHip - rightHip)
        .projectOntoPlane(pelvisUp)
        .normalizedOr(bodyAxes.side * -1f)
    val pelvisSide = exportedBoneSide("pelvis", "spine1")
        ?.projectOntoPlane(pelvisUp)
        ?.takeIf { it.length() > 0.0001f }
        ?.normalizedOr(measuredPelvisSide)
        ?.let { if (it.dot(measuredPelvisSide) < 0f) it * -1f else it }
        ?: measuredPelvisSide
    val pelvisAxes = BodyAxes(
        side = pelvisSide,
        up = pelvisUp,
        forward = pelvisSide.cross(pelvisUp).normalizedOr(bodyAxes.forward * -1f),
    )
    var previousRingAxes = pelvisAxes
    val waistAxes = alignRingAxes(
        previousRingAxes,
        axesWithExportedSide(
            "pelvis", "spine1", spineRingAxes(hipCenter, waistCenter, chestCenter, previousRingAxes)
        ),
    )
    previousRingAxes = waistAxes
    val chestAxes = alignRingAxes(
        previousRingAxes,
        axesWithExportedSide(
            "spine1", "spine2", spineRingAxes(waistCenter, chestCenter, upperSpineCenter, previousRingAxes)
        ),
    )
    previousRingAxes = chestAxes
    val upperSpineAxes = alignRingAxes(
        previousRingAxes,
        axesWithExportedSide(
            "spine2", "spine3", spineRingAxes(chestCenter, upperSpineCenter, upperChestCenter, previousRingAxes)
        ),
    )
    val upperChestAxes = alignRingAxes(previousRingAxes, shoulderAxes)
    previousRingAxes = upperChestAxes
    val upperTransitionAxes = upperChestAxes
    // Ribcage fullness peaks at spine3 (upper back), not spine2 (lower ribs).
    val scapularBackDepth = shoulderWidth * 0.255f
    val chestBackDepth = scapularBackDepth * 0.88f
    val upperChestBackDepth = scapularBackDepth * 0.86f
    val waistBackDepth = shoulderWidth * 0.1752f
    val waistResolvedBackDepth = waistBackDepth
    // Lumbar lordosis: the waist center rides slightly forward of the spine
    // line while the chest carries the deep pec shelf in front.
    val waistRing = addMeshDirectionalRing(
        mesh = mesh,
        center = waistCenter + waistAxes.forward * (shoulderWidth * 0.012f),
        side = waistAxes.side,
        depth = waistAxes.forward,
        halfWidth = displayShoulderWidth * 0.295f,
        frontDepth = shoulderWidth * 0.165f,
        backDepth = waistResolvedBackDepth,
        cornerBevel = 0.38f,
        roundedProfile = true,
    )
    // Center the upper torso envelope beneath the neck, independent of shoulder joint depth.
    val upperChestSurfaceCenter = upperChestCenter + upperChestAxes.forward * (
        (neck - upperChestCenter).dot(upperChestAxes.forward) -
            (shoulderWidth * 0.24f - upperChestBackDepth) * 0.495f
        )
    val chestRings = mutableListOf(
        waistRing,
        addMeshDirectionalRing(
            mesh = mesh,
            center = chestCenter + chestAxes.forward * (shoulderWidth * 0.02f),
            side = chestAxes.side,
            depth = chestAxes.forward,
            halfWidth = displayShoulderWidth * 0.38f,
            frontDepth = shoulderWidth * 0.21f,
            backDepth = chestBackDepth,
            cornerBevel = 0.38f,
        roundedProfile = true,
            backWidthScale = 1.07f,
        ),
        addMeshDirectionalRing(
            mesh = mesh,
            center = upperChestSurfaceCenter,
            side = upperChestAxes.side,
            depth = upperChestAxes.forward,
            halfWidth = max((rightShoulder - leftShoulder).length() * 0.5f -
                (shoulderCapRadius("left") + shoulderCapRadius("right")) * 0.30f, 0.001f),
            frontDepth = shoulderWidth * 0.24f,
            backDepth = upperChestBackDepth,
            cornerBevel = 0.38f,
        roundedProfile = true,
        ),
    )
    // Follow the upper spine instead of bridging its curvature with surface interpolation.
    val upperBackRing = addMeshDirectionalRing(
        mesh = mesh,
        center = upperSpineCenter,
        side = upperSpineAxes.side,
        depth = upperSpineAxes.forward,
        halfWidth = displayShoulderWidth * 0.44f,
        frontDepth = shoulderWidth * 0.26f,
        backDepth = scapularBackDepth,
        cornerBevel = 0.38f,
        roundedProfile = true,
    )
    chestRings.add(2, upperBackRing)
    // Socket collar (see JS/Python mirrors): a rounded ring on the shoulder cap's
    // lower slope. It spreads the lateral step from the scapular contour into the
    // pinned socket over two strips. Socket corners stay pinned to the joints.
    val socketCollarRing = IntArray(8) { i ->
        val contour = mesh.vertices[chestRings.last()[i]]
        val mid = mesh.vertices[upperBackRing[i]].lerp(contour, 0.5f)
        if (i != 0 && i != 3 && i != 4 && i != 7) {
            addMeshVertex(mesh, mid)
        } else {
            val side = if (i == 0 || i == 7) "left" else "right"
            val shoulderCenter = resolvedJoints.getValue("${side}_shoulder")
            val direction = (mid - shoulderCenter).normalizedOr(WearSkeletonVec3(0f, 0f, 0f))
            addMeshVertex(mesh, shoulderCenter + direction * (shoulderCapRadius(side) * 0.60f))
        }
    }
    chestRings.add(chestRings.size - 1, socketCollarRing)
    val upperTransitionRing = addMeshDirectionalRing(
        mesh = mesh,
        center = upperTransitionCenter,
        side = upperTransitionAxes.side,
        depth = upperTransitionAxes.forward,
        halfWidth = shoulderWidth * 0.12f,
        frontDepth = shoulderWidth * 0.09f,
        backDepth = shoulderWidth * 0.09f,
        cornerBevel = 0.38f,
    )
    // Continue the upper chest directly into the neck. A second full-width
    // shoulder rim would create a flat shelf beneath the trapezius surface.
    val shoulderRing = chestRings.last()
    // Socket edges follow the actual shoulder centers, including asymmetric poses.
    for (corner in listOf(0, 3, 4, 7)) {
        val positiveSide = corner == 0 || corner == 7
        val side = if (positiveSide) "left" else "right"
        val radius = shoulderCapRadius(side)
        mesh.vertices[shoulderRing[corner]] = resolvedJoints.getValue("${side}_shoulder") +
            upperChestAxes.side * ((if (positiveSide) -1f else 1f) * radius * 0.45f) +
            upperChestAxes.forward * ((if (corner < 4) 1f else -1f) * radius * 0.40f) +
            upperChestAxes.up * (radius * 0.25f)
    }
    val trapeziusRing = shoulderRing.zip(upperTransitionRing).mapIndexed { index, (lowerIndex, upperIndex) ->
        val lower = mesh.vertices[lowerIndex]
        val upper = mesh.vertices[upperIndex]
        val rise = max((upper - lower).dot(shoulderUp), 0f)
        // Raise the medial traps and add posterior fullness in the local shoulder frame.
        val control = lower.lerp(upper, 0.5f) +
            shoulderUp * max(rise * 0.35f, shoulderWidth * 0.05f) +
            upperChestAxes.forward * (if (index >= 4) -shoulderWidth * 0.025f else 0f)
        addMeshVertex(mesh, lower.lerp(control, 0.5f).lerp(control.lerp(upper, 0.5f), 0.5f))
    }.toIntArray()
    val neckMidLerp = 0.55f
    val neckConnector = addNeckConnector(
        mesh = mesh,
        neck = neck,
        torsoTopCenter = upperTransitionCenter,
        bodyAxes = shoulderAxes,
        referenceAxes = previousRingAxes,
        shoulderWidth = shoulderWidth,
        midLerp = neckMidLerp,
    )

    val headAxes = alignRingAxes(
        neckConnector.axes,
        spineRingAxes(neck, neck.lerp(head, 0.5f), head, shoulderAxes),
    )

    val hipCapRadius = max(
        stableSegmentLength("left_hip", "left_knee"),
        stableSegmentLength("right_hip", "right_knee"),
    ) * 0.27f * 0.46f * 0.90f
    val socketHalfWidth = max(displayHipWidth * 0.50f, measuredHipWidth * 0.50f + hipCapRadius * 0.95f)
    val pelvisMidCenter = hipCenter.lerp(waistCenter, 0.38f)
    val pelvisBottomCenter = hipCenter - pelvisAxes.up * (hipCapRadius * 0.50f)
    // Bridge the pelvis to the faired waist midway between those rings so the
    // lower-back silhouette turns smoothly instead of forming a sharp lumbar corner.
    val pelvisJunctionCenter = pelvisMidCenter.lerp(waistCenter, 0.52f)
    val pelvisBackDepth = floatArrayOf(0f)
    val pelvisBottomRing = addMeshTorsoRing(
        mesh, pelvisBottomCenter - pelvisAxes.forward * (pelvisWidth * 0.015f),
        pelvisAxes.side, pelvisAxes.forward,
        socketHalfWidth * 0.40f, pelvisDepth * 0.65f,
        latWidthScale = 1.0f, latDepthScale = 0.42f,
        erectorWidthScale = 0.44f, erectorDepthScale = 1.08f,
        grooveWidthScale = 0.14f, grooveDepthScale = 0.56f,
        backDepthTracker = pelvisBackDepth,
        cornerBevel = 0.44f,
    )
    // Extend the triangular rim over the sockets instead of adding separate hip domes.
    for (corner in listOf(0, 3, 4, 7)) {
        val index = pelvisBottomRing[corner]
        val point = mesh.vertices[index]
        val offset = point - hipCenter
        val lateral = offset.dot(pelvisAxes.side)
        val socketExtent = measuredHipWidth * 0.5f + hipCapRadius * 0.65f
        mesh.vertices[index] = point +
            pelvisAxes.side * ((if (lateral >= 0f) socketExtent else -socketExtent) - lateral) +
            pelvisAxes.up * (hipCapRadius * 0.25f - offset.dot(pelvisAxes.up))
    }
    val pelvisMidRing = addMeshTorsoRing(
        mesh, pelvisMidCenter - pelvisAxes.forward * (pelvisWidth * 0.025f),
        pelvisAxes.side, pelvisAxes.forward,
        socketHalfWidth, max(pelvisDepth * 1.25f, hipCapRadius * 1.4f),
        latWidthScale = 1.0f, latDepthScale = 0.40f,
        erectorWidthScale = 0.48f, erectorDepthScale = 1.14f,
        grooveWidthScale = 0.12f, grooveDepthScale = 0.54f,
        backDepthTracker = pelvisBackDepth,
        cornerBevel = 0.38f,
    )
    val pelvisJunctionRing = addMeshDirectionalRing(
        mesh, pelvisJunctionCenter, pelvisAxes.side, pelvisAxes.forward,
        displayShoulderWidth * 0.297f, shoulderWidth * 0.155f, waistBackDepth * 0.95f,
        cornerBevel = 0.38f,
    )
    val pelvisRings = listOf(pelvisJunctionRing, pelvisMidRing, pelvisBottomRing)
    // A convex basin rounds the underside and leaves the hip caps exposed below the sockets.
    val underside = addMeshVertex(
        mesh,
        pelvisBottomCenter - pelvisAxes.up * (hipCapRadius * 0.30f) -
            pelvisAxes.forward * (pelvisWidth * 0.015f),
    )
    addMeshFan(mesh, underside, pelvisBottomRing, palette.coreFill)
    addMeshSmoothTorsoTube(
        mesh,
        listOf(pelvisRings[2], pelvisRings[1], pelvisRings[0]) +
            chestRings + listOf(trapeziusRing, upperTransitionRing, neckConnector.midRing, neckConnector.upperRing),
        palette.coreFill,
        jointStart = 9f,
        jointFill = palette.jointFill,
    )

    fun segmentScaledWidth(startName: String, endName: String, scale: Float): Float {
        return stableSegmentLength(startName, endName) * scale
    }

    addJointCap(mesh, leftHip, pelvisAxes, segmentScaledWidth("left_hip", "left_knee", 0.27f) * 0.46f * 0.90f, palette.jointFill)
    addJointCap(mesh, rightHip, pelvisAxes, segmentScaledWidth("right_hip", "right_knee", 0.27f) * 0.46f * 0.90f, palette.jointFill)
    for (side in listOf("left", "right")) {
        val shoulder = resolvedJoints.getValue("${side}_shoulder")
        addJointCap(mesh, shoulder, upperChestAxes, shoulderCapRadius(side), palette.jointFill)
    }
    addHeadVolume(
        mesh = mesh,
        neck = neck,
        headAxes = headAxes,
        shoulderWidth = shoulderWidth,
        headSegmentLength = stableSegmentLength("neck", "head"),
        neckUpperRing = neckConnector.upperRing,
        fill = palette.headFill,
    )

    val coordinatedLegSides = coordinateLegSides(resolvedJoints, emptyMap()) + stableLimbSides
    SkeletonLimbs.forEach { limb ->
        val start = resolvedJoints.getValue(limb.startName)
        val end = resolvedJoints.getValue(limb.endName)
        val segmentLength = max(
            bodyProportions.segmentLengths[LimbKey(limb.startName, limb.endName)]
                ?: (end - start).length(),
            hipWidth * 0.08f,
        )
        val startWidth = segmentLength * limb.profile.startWidth
        val endWidth = segmentLength * limb.profile.endWidth
        addMeshSegment(
            mesh = mesh,
            start = start,
            end = end,
            bodyAxes = bodyAxes,
            startWidth = startWidth,
            endWidth = endWidth,
            depthScale = limb.profile.depthScale,
            fill = palette.limbFill,
            startInset = jointCapClearance(limb.startName, startWidth),
            // Expose the upper ankle ball, retaining 0.30r shin overlap.
            endInset = if (limb.endName.endsWith("_ankle")) {
                ankleJointCapRadius(
                    segmentScaledWidth(limb.endName.replace("_ankle", "_knee"), limb.endName, 0.165f)
                ) * 0.70f
            } else {
                jointCapClearance(limb.endName, endWidth)
            },
            preferredSide = coordinatedLegSides[LimbKey(limb.startName, limb.endName)]
                ?: stableLimbSides[LimbKey(limb.startName, limb.endName)],
            muscleBulgeScale = limb.profile.muscleBulgeScale,
            muscleBulgePosition = limb.profile.muscleBulgePosition,
        )
    }
    fun addHand(
        wristName: String,
        handName: String,
        elbowName: String,
    ) {
        val wrist = resolvedJoints.getValue(wristName)
        val hand = resolvedJoints.getValue(handName)
        val handLength = max(
            stableSegmentLength(wristName, handName),
            shoulderWidth * 0.08f,
        )
        val wristWidth = max(
            segmentScaledWidth(elbowName, wristName, 0.17f) * 0.90f,
            handLength * 0.42f,
        )
        val palmWidth = max(wristWidth * 1.10f, handLength * 0.50f)
        addMeshSegment(
            mesh = mesh,
            start = wrist,
            end = hand,
            bodyAxes = bodyAxes,
            startWidth = wristWidth,
            endWidth = palmWidth * 0.65f,
            depthScale = 0.36f,
            fill = palette.limbFill,
            startInset = jointCapClearance(wristName, wristWidth),
            preferredSide = if (inferredHandOrientation) boneSides[LimbKey(wristName, handName)] else null,
            muscleBulgeScale = 1.12f,
            muscleBulgePosition = 0.58f,
            roundEnd = true,
        )
    }
    fun region(name: String, build: () -> Unit) {
        val firstVertex = mesh.vertices.size
        val firstFace = mesh.faceCount
        build()
        inspectRegion?.invoke(name, mesh.vertices.subList(firstVertex, mesh.vertices.size),
            (firstFace until mesh.faceCount).map { face ->
                (face * 4 until face * 4 + 4).map { mesh.faceIndices[it] }
                    .filter { it >= 0 }
                    .map { it - firstVertex }
            })
    }
    region("left_hand") { addHand("left_wrist", "left_hand", "left_elbow") }
    region("right_hand") { addHand("right_wrist", "right_hand", "right_elbow") }
    region("left_shoe") { addShoeBlockFromNames(
        mesh, resolvedJoints, "left_ankle", "left_foot", bodyAxes, footScale, palette,
        boneSides[LimbKey("left_ankle", "left_foot")]
            ?: coordinatedLegSides[LimbKey("left_ankle", "left_foot")],
        footRestPitches["left"],
        shoeOrientation["left"],
        nativeFootGeometry?.left,
        ankleJointCapRadius(stableSegmentLength("left_knee", "left_ankle") * 0.165f),
    ) }
    region("right_shoe") { addShoeBlockFromNames(
        mesh, resolvedJoints, "right_ankle", "right_foot", bodyAxes, footScale, palette,
        boneSides[LimbKey("right_ankle", "right_foot")]
            ?: coordinatedLegSides[LimbKey("right_ankle", "right_foot")],
        footRestPitches["right"],
        shoeOrientation["right"],
        nativeFootGeometry?.right,
        ankleJointCapRadius(stableSegmentLength("right_knee", "right_ankle") * 0.165f),
    ) }
    addJointCapAtNames(mesh, resolvedJoints, "left_elbow", bodyAxes, max(
        segmentScaledWidth("left_shoulder", "left_elbow", 0.225f),
        segmentScaledWidth("left_elbow", "left_wrist", 0.235f),
    ) * 0.40f, palette.jointFill)
    addJointCapAtNames(mesh, resolvedJoints, "right_elbow", bodyAxes, max(
        segmentScaledWidth("right_shoulder", "right_elbow", 0.225f),
        segmentScaledWidth("right_elbow", "right_wrist", 0.235f),
    ) * 0.40f, palette.jointFill)
    addJointCapAtNames(
        mesh,
        resolvedJoints,
        "left_wrist",
        bodyAxes,
        segmentScaledWidth("left_elbow", "left_wrist", 0.17f) * 0.30f,
        palette.jointFill,
    )
    addJointCapAtNames(
        mesh,
        resolvedJoints,
        "right_wrist",
        bodyAxes,
        segmentScaledWidth("right_elbow", "right_wrist", 0.17f) * 0.30f,
        palette.jointFill,
    )
    addJointCapAtNames(mesh, resolvedJoints, "left_knee", bodyAxes, max(
        segmentScaledWidth("left_hip", "left_knee", 0.215f),
        segmentScaledWidth("left_knee", "left_ankle", 0.225f),
    ) * 0.40f, palette.jointFill)
    addJointCapAtNames(mesh, resolvedJoints, "right_knee", bodyAxes, max(
        segmentScaledWidth("right_hip", "right_knee", 0.215f),
        segmentScaledWidth("right_knee", "right_ankle", 0.225f),
    ) * 0.40f, palette.jointFill)
    addFacetedAnkleBall(
        mesh = mesh,
        center = resolvedJoints.getValue("left_ankle"),
        bodyAxes = bodyAxes,
        radius = ankleJointCapRadius(segmentScaledWidth("left_knee", "left_ankle", 0.165f)),
        fill = palette.jointFill,
    )
    addFacetedAnkleBall(
        mesh = mesh,
        center = resolvedJoints.getValue("right_ankle"),
        bodyAxes = bodyAxes,
        radius = ankleJointCapRadius(segmentScaledWidth("right_knee", "right_ankle", 0.165f)),
        fill = palette.jointFill,
    )
    return mesh
}

private fun alignRingAxes(reference: BodyAxes, candidate: BodyAxes): BodyAxes {
    val up = candidate.up
    var side = candidate.side
    if (side.dot(reference.side) < 0f) {
        side = side * -1f
    }
    val forward = side.cross(up).normalizedOr(candidate.forward)
    return BodyAxes(side = side, up = up, forward = forward)
}

private fun spineRingAxes(
    previous: WearSkeletonVec3,
    center: WearSkeletonVec3,
    next: WearSkeletonVec3,
    bodyAxes: BodyAxes,
): BodyAxes {
    val tangent = (next - previous).normalizedOr(
        (next - center).normalizedOr(bodyAxes.up)
    )
    val side = bodyAxes.side
        .projectOntoPlane(tangent)
        .normalizedOr(bodyAxes.side)
    val forward = side.cross(tangent).normalizedOr(bodyAxes.forward)
    return BodyAxes(side = side, up = tangent, forward = forward)
}

private fun jointCapClearance(
    jointName: String,
    limbWidth: Float,
): Float {
    return if (jointName in VisibleJointCapNames) {
        when (jointName) {
            "left_hip", "right_hip" -> limbWidth * 0.12f
            "left_shoulder", "right_shoulder" -> limbWidth * 0.12f
            "left_ankle", "right_ankle" -> limbWidth * 0.40f
            else -> limbWidth * 0.08f
        }
    } else {
        0f
    }
}

// Same sphere-to-limb half-width ratio as the knee/elbow caps (~0.8); the old
// 0.90 made the ankle ball as wide as the shin, so their faceted surfaces
// interpenetrated instead of the shin cleanly enclosing it.
// Slightly smaller than the shin cross-section so the joint sphere nests inside
// the shin instead of bulging past it and stitching a zigzag seam. limbWidth is
// shinLength*.165; *.36 is ~88% of the shin half-width and flush with its depth.
private fun ankleJointCapRadius(limbWidth: Float): Float = limbWidth * 0.36f

private fun addShoeBlockFromNames(
    mesh: GeneratedLowPolyMesh,
    joints: Map<String, WearSkeletonVec3>,
    ankleName: String,
    footName: String,
    bodyAxes: BodyAxes,
    footScale: Float,
    palette: SkeletonPalette,
    preferredSide: WearSkeletonVec3? = null,
    restPitch: Float? = null,
    materialOrientation: WearSkeletonShoeOrientation? = null,
    nativeGeometry: WearNativeFootSideGeometry? = null,
    ankleRadius: Float = 0f,
) {
    val ankle = joints[ankleName] ?: return
    val foot = joints[footName] ?: return
    val worldUp = WearSkeletonVec3(0f, 1f, 0f)
    val footVector = foot - ankle
    val footLength = footVector.length()
    if (nativeGeometry != null && footLength > 0.0001f) {
        val sideAxis = materialOrientation?.side ?: preferredSide
        val nativeVertices = nativeFootShoeVertices(
            ankle = ankle,
            foot = foot,
            sideAxis = sideAxis ?: bodyAxes.side,
            fallbackSide = bodyAxes.side,
            geometry = nativeGeometry,
            footScale = footScale,
            ankleRadius = ankleRadius,
        )
        val fill = palette.limbFill
        val bluntCaps = displayFootProfileVersion(nativeGeometry.footProfile) >= DISPLAY_FOOT_PROFILE_VERSION
        val profile = nativeGeometry.footProfile
        val boneLength = footVector.length()
        val displayHalfWidth = if (profile != null) {
            (boneLength / nativeGeometry.ankleToFootJointLengthMeters) * 0.5f * profile.widthMeters
        } else {
            max(boneLength * 0.26f, footScale * 0.15f)
        }
        val shell = nativeFootShellVertices(
            nativeVertices, ankle, foot, sideAxis ?: bodyAxes.side, bodyAxes.side,
            displayHalfWidth, ankleRadius, bluntCaps,
        )
        val rings = shell.rings.map { ring -> IntArray(ring.size) { addMeshVertex(mesh, ring[it]) } }
        rings.zipWithNext().forEach { (rear, front) -> addMeshStrip(mesh, rear, front, fill) }
        if (bluntCaps) {
            addMeshCap(mesh, rings.first(), fill)
            addMeshCap(mesh, rings.last().reversedArray(), fill)
        } else {
            val rearTip = addMeshVertex(mesh, shell.rearTip)
            val toeTip = addMeshVertex(mesh, shell.toeTip)
            addMeshFan(mesh, rearTip, rings.first(), fill)
            addMeshFan(mesh, toeTip, rings.last().reversedArray(), fill)
        }
        return
    }
    val bodyForward = bodyAxes.forward - worldUp * bodyAxes.forward.dot(worldUp)
    val stableForward = bodyForward.normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
    var footForward = if (footLength > 0.0001f) {
        footVector * (1f / footLength)
    } else {
        stableForward
    }
    if (materialOrientation != null) {
        footForward = materialOrientation.forward.normalizedOr(footForward)
    }
    val shinUp = joints[ankleName.replace("_ankle", "_knee")]?.minus(ankle) ?: worldUp
    val defaultShoeUp = (shinUp - footForward * shinUp.dot(footForward)).normalizedOr(bodyAxes.up)
    val fallbackSide = bodyAxes.side.projectOntoPlane(footForward).normalizedOr(bodyAxes.side)
    // Box-ring winding expects side x up to point opposite the extrusion.
    val defaultFootSide = footForward.cross(defaultShoeUp).normalizedOr(fallbackSide)
    val materialSide = materialOrientation?.side ?: preferredSide
    val footSide = materialSide
        ?.projectOntoPlane(footForward)
        ?.takeIf { it.length() > 0.0001f }
        ?.normalizedOr(defaultFootSide)
        ?: defaultFootSide
    if (materialOrientation == null && restPitch != null) {
        footForward = footForward * cos(restPitch) - footSide.cross(footForward) * sin(restPitch)
    }
    val shoeUp = if (materialOrientation != null || preferredSide != null || restPitch != null) {
        footSide.cross(footForward).normalizedOr(defaultShoeUp)
    } else {
        defaultShoeUp
    }
    val shoeScale = if (footLength > 0.0001f) {
        footLength
    } else {
        footScale * 0.60f
    }
    // Put only a short heel behind the ankle; most of the shoe extends toward the toes.
    val length = shoeScale * 1.15f
    val halfWidth = max(shoeScale * 0.26f, footScale * 0.15f)
    val height = max(shoeScale * 0.28f, footScale * 0.15f)
    // Remove the observed bind pitch and pivot the material sole at the forefoot.
    val origin = if (materialOrientation != null || restPitch != null) foot - footForward * length
        else ankle - footForward * (shoeScale * 0.08f)
    val fill = palette.limbFill
    val profile = listOf(
        floatArrayOf(0f, -0.05f, 0.78f, 0.55f),
        floatArrayOf(0.36f, 0.12f, 1.00f, 0.72f),
        floatArrayOf(1.00f, -0.25f, 0.76f, 0.35f),
    )
    val rings = profile.map { point ->
        addMeshDirectionalRing(
            mesh = mesh,
            // Offset only the mesh; keep the animated foot joint unchanged.
            center = origin + footForward * (length * point[0]) + shoeUp * (height * (point[1] + 0.60f)),
            side = footSide,
            depth = shoeUp,
            halfWidth = halfWidth * point[2],
            frontDepth = height * point[3],
            backDepth = height * point[3],
            cornerBevel = 0.30f,
            frontWidthScale = 0.88f,
        )
    }
    rings.zipWithNext().forEach { (rear, front) ->
        addMeshStrip(mesh, rear, front, fill)
    }
    fun capCenter(ring: IntArray): WearSkeletonVec3 =
        (mesh.vertices[ring[0]] + mesh.vertices[ring[3]] +
            mesh.vertices[ring[4]] + mesh.vertices[ring[7]]) * 0.25f
    val rearTip = addMeshVertex(mesh, capCenter(rings.first()) - footForward * (height * 0.20f))
    val toeTip = addMeshVertex(mesh, capCenter(rings.last()) + footForward * (height * 0.20f))
    addMeshFan(mesh, rearTip, rings.first(), fill)
    addMeshFan(mesh, toeTip, rings.last().reversedArray(), fill)
}

private fun addJointCapAtNames(
    mesh: GeneratedLowPolyMesh,
    joints: Map<String, WearSkeletonVec3>,
    jointName: String,
    bodyAxes: BodyAxes,
    radius: Float,
    fill: Color,
) {
    val center = joints[jointName] ?: return
    addJointCap(mesh, center, bodyAxes, radius, fill)
}

private fun addFacetedAnkleBall(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    bodyAxes: BodyAxes,
    radius: Float,
    fill: Color,
) {
    // Broad facets match the body without subdividing buried polar regions.
    val sides = 10
    val latitudes = listOf(-.70710678f to .70710678f, 0f to 1f, .70710678f to .70710678f)
    val rings = latitudes.map { (height, scale) ->
        addMeshRing(
            mesh, center + bodyAxes.up * (radius * height), bodyAxes.side,
            bodyAxes.forward, radius * scale, radius * scale, sides)
    }
    val bottom = addMeshVertex(mesh, center - bodyAxes.up * radius)
    val top = addMeshVertex(mesh, center + bodyAxes.up * radius)
    addMeshFan(mesh, bottom, rings.first(), fill)
    for (index in 0 until rings.size - 1) {
        addMeshStrip(mesh, rings[index], rings[index + 1], fill)
    }
    addMeshFan(mesh, top, rings.last().reversedArray(), fill)
}


private fun addJointCap(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    bodyAxes: BodyAxes,
    radius: Float,
    fill: Color,
) {
    addLowPolySphere(
        mesh = mesh,
        center = center,
        up = bodyAxes.up,
        side = bodyAxes.side,
        depth = bodyAxes.forward,
        radius = radius,
        fill = fill,
    )
}

private data class NeckConnectorResult(
    val axes: BodyAxes,
    val midRing: IntArray,
    val upperRing: IntArray,
)

private fun addNeckConnector(
    mesh: GeneratedLowPolyMesh,
    neck: WearSkeletonVec3,
    torsoTopCenter: WearSkeletonVec3,
    bodyAxes: BodyAxes,
    referenceAxes: BodyAxes,
    shoulderWidth: Float,
    midLerp: Float,
): NeckConnectorResult {
    val midCenter = torsoTopCenter.lerp(neck, midLerp)
    val neckAxes = alignRingAxes(
        referenceAxes,
        spineRingAxes(torsoTopCenter, midCenter, neck, bodyAxes),
    )
    val upperCenter = neck
    val midHalfWidth = shoulderWidth * 0.115f
    val upperHalfWidth = shoulderWidth * 0.10f
    val midRing = addMeshDirectionalRing(
        mesh = mesh,
        center = midCenter,
        side = neckAxes.side,
        depth = neckAxes.forward,
        halfWidth = midHalfWidth,
        frontDepth = shoulderWidth * 0.085f,
        backDepth = shoulderWidth * 0.085f,
        cornerBevel = 0.38f,
    )
    val upperRing = addMeshDirectionalRing(
        mesh = mesh,
        center = upperCenter,
        side = neckAxes.side,
        depth = neckAxes.forward,
        halfWidth = upperHalfWidth,
        frontDepth = shoulderWidth * 0.075f,
        backDepth = shoulderWidth * 0.075f,
        cornerBevel = 0.38f,
    )
    return NeckConnectorResult(neckAxes, midRing, upperRing)
}

private fun addHeadVolume(
    mesh: GeneratedLowPolyMesh,
    neck: WearSkeletonVec3,
    headAxes: BodyAxes,
    shoulderWidth: Float,
    headSegmentLength: Float,
    neckUpperRing: IntArray,
    fill: Color,
) {
    val height = max(headSegmentLength, shoulderWidth * 0.12f)
    val up = headAxes.up
    val side = headAxes.side
    val depth = headAxes.forward
    val headHeight = max(height * 1.65f, shoulderWidth * 0.45f)
    val headWidth = max(height * 1.08f, shoulderWidth * 0.37f)
    val headDepth = headWidth * 0.82f
    val base = neck + up * (headHeight * 0.02f)
    val rings = mutableListOf(neckUpperRing)
    for ((heightRatio, widthRatio, depthRatio) in listOf(
        Triple(0.20f, 0.40f, 0.42f), Triple(0.52f, 0.52f, 0.52f),
        Triple(0.82f, 0.44f, 0.44f), Triple(1f, 0.22f, 0.22f),
    )) {
        rings.add(addMeshDirectionalRing(
            mesh = mesh,
            center = base + up * (headHeight * heightRatio),
            side = side,
            depth = depth,
            halfWidth = headWidth * widthRatio,
            frontDepth = headDepth * depthRatio,
            backDepth = headDepth * depthRatio,
            cornerBevel = 0.30f,
        ))
    }
    rings.zipWithNext().forEach { (lower, upper) -> addMeshStrip(mesh, lower, upper, fill) }
    addMeshCap(mesh, rings.last().reversedArray(), fill)
}

private fun addMeshSegment(
    mesh: GeneratedLowPolyMesh,
    start: WearSkeletonVec3,
    end: WearSkeletonVec3,
    bodyAxes: BodyAxes,
    startWidth: Float,
    endWidth: Float,
    depthScale: Float,
    fill: Color,
    startInset: Float = 0f,
    endInset: Float = 0f,
    preferredSide: WearSkeletonVec3? = null,
    muscleBulgeScale: Float = 1f,
    muscleBulgePosition: Float = 0.5f,
    roundEnd: Boolean = false,
) {
    val segment = end - start
    val rawLength = segment.length()
    val direction = if (rawLength > 0.0001f) {
        segment * (1f / rawLength)
    } else {
        bodyAxes.up
    }
    val length = max(rawLength, 0.001f)
    val resolvedEnd = if (rawLength > 0.0001f) end else start + direction * length
    val maxInset = length * 0.15f
    val safeStart = start + direction * min(startInset, maxInset)
    val safeEnd = resolvedEnd - direction * min(endInset, maxInset)
    val safeSpan = safeEnd - safeStart
    val safeLength = max(safeSpan.length(), 0.001f)
    val safeDirection = if (safeSpan.length() > 0.0001f) {
        safeSpan * (1f / safeSpan.length())
    } else {
        direction
    }
    val emitEnd = if (safeSpan.length() > 0.0001f) safeEnd else safeStart + safeDirection * safeLength
    val side = preferredSide
        ?.projectOntoPlane(safeDirection)
        ?.normalizedOr(stableLimbSide(safeDirection, bodyAxes))
        ?: stableLimbSide(safeDirection, bodyAxes)
    val depth = side.cross(safeDirection).normalizedOr(bodyAxes.forward)
    val startRing = addMeshSegmentRing(mesh, safeStart, side, depth, max(startWidth, 0.001f), depthScale)
    val endRing = addMeshSegmentRing(mesh, emitEnd, side, depth, max(endWidth, 0.001f), depthScale)
    if (muscleBulgeScale > 1f) {
        val safeBulgePosition = muscleBulgePosition.coerceIn(0.2f, 0.8f)
        val bulgeCenter = safeStart.lerp(emitEnd, safeBulgePosition)
        val interpolatedWidth = startWidth + (endWidth - startWidth) * safeBulgePosition
        val bulgeWidth = max(startWidth, max(endWidth, interpolatedWidth)) * muscleBulgeScale
        val bulgeRing = addMeshSegmentRing(
            mesh,
            bulgeCenter,
            side,
            depth,
            bulgeWidth,
            depthScale,
        )
        addMeshStrip(mesh, startRing, bulgeRing, fill)
        addMeshStrip(mesh, bulgeRing, endRing, fill)
    } else {
        addMeshStrip(mesh, startRing, endRing, fill)
    }
    addMeshCap(mesh, startRing, fill)
    if (roundEnd) {
        val tip = addMeshVertex(mesh, safeEnd + direction * (endWidth * 0.25f))
        addMeshFan(mesh, tip, endRing.reversedArray(), fill)
    } else {
        addMeshCap(mesh, endRing.reversedArray(), fill)
    }
}

private fun addLowPolySphere(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    up: WearSkeletonVec3,
    side: WearSkeletonVec3,
    depth: WearSkeletonVec3,
    radius: Float,
    fill: Color,
) {
    val bottom = addMeshVertex(mesh, center - up * radius)
    val top = addMeshVertex(mesh, center + up * radius)
    val lowerRing = addMeshRing(
        mesh = mesh,
        center = center - up * (radius * 0.50f),
        side = side,
        depth = depth,
        halfWidth = radius * 0.866f,
        halfDepth = radius * 0.866f,
        sides = 8,
    )
    val upperRing = addMeshRing(
        mesh = mesh,
        center = center + up * (radius * 0.50f),
        side = side,
        depth = depth,
        halfWidth = radius * 0.866f,
        halfDepth = radius * 0.866f,
        sides = 8,
    )
    addMeshFan(mesh, bottom, lowerRing, fill)
    addMeshStrip(mesh, lowerRing, upperRing, fill)
    addMeshFan(mesh, top, upperRing.reversedArray(), fill)

}

private fun addMeshSegmentRing(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    side: WearSkeletonVec3,
    depth: WearSkeletonVec3,
    width: Float,
    depthScale: Float,
): IntArray {
    return addMeshDirectionalRing(
        mesh = mesh,
        center = center,
        side = side,
        depth = depth,
        halfWidth = width * 0.5f,
        frontDepth = width * depthScale,
        backDepth = width * depthScale,
        cornerBevel = 0.30f,
    )
}

private fun addMeshVertex(
    mesh: GeneratedLowPolyMesh,
    point: WearSkeletonVec3,
): Int {
    mesh.vertices += point
    return mesh.vertices.lastIndex
}

private fun addMeshRing(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    side: WearSkeletonVec3,
    depth: WearSkeletonVec3,
    halfWidth: Float,
    halfDepth: Float,
    sides: Int,
): IntArray {
    return IntArray(sides.coerceAtLeast(4)) { index ->
        val angle = (2.0 * PI * index / sides).toFloat()
        val across = cos(angle) * halfWidth
        val outward = sin(angle) * halfDepth
        addMeshVertex(mesh, WearSkeletonVec3(
            center.x + side.x * across + depth.x * outward,
            center.y + side.y * across + depth.y * outward,
            center.z + side.z * across + depth.z * outward,
        ))
    }
}

private fun addMeshTorsoRing(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    side: WearSkeletonVec3,
    depth: WearSkeletonVec3,
    halfWidth: Float,
    halfDepth: Float,
    latWidthScale: Float,
    latDepthScale: Float,
    erectorWidthScale: Float,
    erectorDepthScale: Float,
    grooveWidthScale: Float,
    grooveDepthScale: Float,
    backDepthTracker: FloatArray? = null,
    backDepthBoost: Float = 1.0f,
    backCenterBias: WearSkeletonVec3 = ZeroVec3,
    minBackDepth: Float? = null,
    cornerBevel: Float = 0f,
): IntArray {
    val latScale = latWidthScale.coerceIn(1.0f, 1.18f)
    val frontDepth = (halfDepth * (0.90f + latDepthScale * 0.08f))
        .coerceIn(halfDepth * 0.85f, halfDepth * 1.08f)
    var backDepth = (halfDepth * (0.92f + erectorDepthScale * 0.04f))
        .coerceIn(halfDepth * 0.86f, halfDepth * 1.12f)
    backDepth *= backDepthBoost
    if (backDepthTracker != null && backDepthTracker[0] > 0f) {
        backDepth = max(backDepth, backDepthTracker[0])
    }
    if (minBackDepth != null) {
        backDepth = max(backDepth, minBackDepth)
    }
    if (backDepthTracker != null) {
        backDepthTracker[0] = max(backDepthTracker[0], backDepth)
    }
    val width = halfWidth * latScale
    return addMeshDirectionalRing(
        mesh = mesh,
        center = center,
        side = side,
        depth = depth,
        halfWidth = width,
        frontDepth = frontDepth,
        backDepth = backDepth,
        backCenterBias = backCenterBias,
        cornerBevel = cornerBevel,
    )
}

private fun addMeshDirectionalRing(
    mesh: GeneratedLowPolyMesh,
    center: WearSkeletonVec3,
    side: WearSkeletonVec3,
    depth: WearSkeletonVec3,
    halfWidth: Float,
    frontDepth: Float,
    backDepth: Float,
    backCenterBias: WearSkeletonVec3 = ZeroVec3,
    cornerBevel: Float = 0f,
    backWidthScale: Float = 1f,
    roundedProfile: Boolean = false,
    frontWidthScale: Float = 1f,
): IntArray {
    val backCenter = center + backCenterBias
    val backHalfWidth = halfWidth * max(1f, backWidthScale)
    if (roundedProfile) {
        return IntArray(RoundedRingProfile.size / 2) { index ->
            val x = RoundedRingProfile[index * 2]
            val z = RoundedRingProfile[index * 2 + 1]
            val origin = if (z < 0f) backCenter else center
            val across = x * (if (z < 0f) backHalfWidth else halfWidth)
            val outward = z * (if (z < 0f) backDepth else frontDepth)
            addMeshVertex(mesh, WearSkeletonVec3(
                origin.x + side.x * across + depth.x * outward,
                origin.y + side.y * across + depth.y * outward,
                origin.z + side.z * across + depth.z * outward,
            ))
        }
    }
    // x, y, z of the four box corners, without a vector object for each term.
    val corners = FloatArray(12)
    fun setCorner(at: Int, origin: WearSkeletonVec3, across: Float, outward: Float) {
        corners[at] = origin.x + side.x * across + depth.x * outward
        corners[at + 1] = origin.y + side.y * across + depth.y * outward
        corners[at + 2] = origin.z + side.z * across + depth.z * outward
    }
    val frontHalfWidth = halfWidth * frontWidthScale
    setCorner(0, center, frontHalfWidth, frontDepth)
    setCorner(3, center, -frontHalfWidth, frontDepth)
    setCorner(6, backCenter, -backHalfWidth, -backDepth)
    setCorner(9, backCenter, backHalfWidth, -backDepth)
    val bevel = cornerBevel.coerceIn(0f, 0.45f)
    if (bevel <= 0f) {
        return IntArray(4) { index ->
            val at = index * 3
            addMeshVertex(mesh, WearSkeletonVec3(corners[at], corners[at + 1], corners[at + 2]))
        }
    }
    val keep = 1f - bevel
    return IntArray(8) { index ->
        val at = index / 2 * 3
        val toward = (index / 2 + if (index % 2 == 0) 3 else 1) % 4 * 3
        addMeshVertex(mesh, WearSkeletonVec3(
            corners[at] * keep + corners[toward] * bevel,
            corners[at + 1] * keep + corners[toward + 1] * bevel,
            corners[at + 2] * keep + corners[toward + 2] * bevel,
        ))
    }
}

private fun addMeshFan(
    mesh: GeneratedLowPolyMesh,
    centerIndex: Int,
    ring: IntArray,
    fill: Color,
) {
    for (index in ring.indices) {
        val next = (index + 1) % ring.size
        mesh.addTriangle(centerIndex, ring[index], ring[next], fill)
    }
}

private fun addMeshSmoothTorsoTube(
    mesh: GeneratedLowPolyMesh,
    rings: List<IntArray>,
    fill: Color,
    jointStart: Float,
    jointFill: Color,
) {
    // Corner cutting rounds the longitudinal surface without overshooting the observed tube.
    val rounded = mutableListOf(rings.first())
    val progress = mutableListOf(0f)
    rings.zipWithNext().forEachIndexed { index, (lower, upper) ->
        for (t in listOf(0.5f)) {
            rounded.add(IntArray(min(lower.size, upper.size)) { corner ->
                addMeshVertex(mesh, mesh.vertices[lower[corner]].lerp(mesh.vertices[upper[corner]], t))
            })
            progress.add(index + t)
        }
        // Keep the shoulder socket ring from shrinking away from its joint caps.
        if (index + 1 == jointStart.toInt() - 2) {
            rounded.add(upper)
            progress.add((index + 1).toFloat())
        }
    }
    rounded.add(rings.last())
    progress.add(rings.lastIndex.toFloat())
    rounded.zipWithNext().forEachIndexed { index, (lower, upper) ->
        val segmentFill = if ((progress[index] + progress[index + 1]) * 0.5f >= jointStart) jointFill else fill
        addMeshStrip(mesh, lower, upper, segmentFill)
    }
}

private fun addMeshStrip(
    mesh: GeneratedLowPolyMesh,
    lower: IntArray,
    upper: IntArray,
    fill: Color,
) {
    if (upper.size == lower.size * 2) {
        for (index in lower.indices) {
            val next = (index + 1) % lower.size
            mesh.addTriangle(lower[index], upper[index * 2], upper[index * 2 + 1], fill)
            mesh.addQuad(lower[index], upper[index * 2 + 1], upper[next * 2], lower[next], fill)
        }
        return
    }
    if (lower.size == upper.size * 2) {
        for (index in upper.indices) {
            val next = (index + 1) % upper.size
            mesh.addTriangle(lower[index * 2], upper[index], lower[index * 2 + 1], fill)
            mesh.addQuad(lower[index * 2 + 1], upper[index], upper[next], lower[next * 2], fill)
        }
        return
    }
    val count = min(lower.size, upper.size)
    for (index in 0 until count) {
        val next = (index + 1) % count
        mesh.addQuad(lower[index], upper[index], upper[next], lower[next], fill)
    }
}

private fun addMeshCap(
    mesh: GeneratedLowPolyMesh,
    ring: IntArray,
    fill: Color,
) {
    if (ring.size == 4) {
        mesh.addQuad(ring[0], ring[1], ring[2], ring[3], fill)
        return
    }
    for (index in 1 until ring.size - 1) {
        mesh.addTriangle(ring[0], ring[index], ring[index + 1], fill)
    }
}

private fun stableLimbSide(
    direction: WearSkeletonVec3,
    bodyAxes: BodyAxes,
): WearSkeletonVec3 {
    val sideProjection = bodyAxes.side - direction * bodyAxes.side.dot(direction)
    if (sideProjection.length() > 0.18f) {
        return sideProjection.normalizedOr(bodyAxes.side)
    }
    val forwardProjection = bodyAxes.forward - direction * bodyAxes.forward.dot(direction)
    if (forwardProjection.length() > 0.18f) {
        return forwardProjection.normalizedOr(bodyAxes.forward)
    }
    val upProjection = bodyAxes.up - direction * bodyAxes.up.dot(direction)
    return upProjection.normalizedOr(bodyAxes.forward)
}

private fun WearSkeletonVec3.projectOntoPlane(normal: WearSkeletonVec3): WearSkeletonVec3 =
    this - normal * dot(normal)

private fun allowsDynamicAxialTwist(startName: String, endName: String): Boolean =
    (startName == "left_elbow" && endName == "left_wrist") ||
        (startName == "right_elbow" && endName == "right_wrist")

private fun coordinateLegSides(
    joints: Map<String, WearSkeletonVec3>,
    referenceSides: Map<LimbKey, WearSkeletonVec3>,
): Map<LimbKey, WearSkeletonVec3> = buildMap {
    for (leg in listOf("left", "right")) {
        val hip = joints["${leg}_hip"] ?: continue
        val knee = joints["${leg}_knee"] ?: continue
        val ankle = joints["${leg}_ankle"] ?: continue
        val toe = joints["${leg}_foot"] ?: continue
        val thighVector = knee - hip
        val shinVector = ankle - knee
        val footVector = toe - ankle
        if (minOf(thighVector.length(), shinVector.length(), footVector.length()) < 0.0001f) continue
        val thigh = thighVector * (1f / thighVector.length())
        val shin = shinVector * (1f / shinVector.length())
        val foot = footVector * (1f / footVector.length())
        val thighKey = LimbKey("${leg}_hip", "${leg}_knee")
        val shinKey = LimbKey("${leg}_knee", "${leg}_ankle")
        val footKey = LimbKey("${leg}_ankle", "${leg}_foot")
        val ankleSide = foot.cross(shin * -1f)
        val kneeSide = thigh.cross(shin)
        // Resolve the transverse axis once for the entire knee hinge. The
        // ankle plane supplies its direction when the knee is straight.
        val ankleReference = ankleSide.takeIf { it.length() > 0.0001f }
            ?.let { it * (1f / it.length()) }
        val previous = referenceSides[shinKey]
        val reference = previous?.projectOntoPlane(shin)
            ?.takeIf { it.length() > 0.0001f }
            ?.let { it * (1f / it.length()) }
            ?: ankleReference
        // sin(20 degrees): a near-extended knee is not a reliable roll sensor.
        val bend = kneeSide.length()
        var side = kneeSide.takeIf { bend > 0.342f }
            ?.let { it * (1f / it.length()) }
            ?: reference
            ?: continue
        if (reference != null && side.dot(reference) < 0f) side = side * -1f
        // Match wearCoordinateLegSides: retain the transported frame near
        // extension instead of normalizing an ill-conditioned knee plane.
        if (reference != null && previous != null) {
            val weight = 0.2f * ((bend - 0.342f) / 0.3f).coerceIn(0f, 1f)
            side = (reference * (1f - weight) + side * weight).normalizedOr(reference)
        }
        put(thighKey, side)
        put(shinKey, side)
        // A knee bend plane cannot observe shoe roll. Preserve the foot's own
        // transported axis; exported sole axes override this fallback at draw.
        val footSide = referenceSides[footKey]?.projectOntoPlane(foot) ?: ankleReference
        put(footKey, (footSide ?: side).normalizedOr(ankleReference ?: side))
    }
}

private fun buildStableLimbSides(
    frames: List<WearSkeletonFrame>,
    loopable: Boolean,
): List<Map<LimbKey, WearSkeletonVec3>> {
    var previousSides = emptyMap<LimbKey, WearSkeletonVec3>()
    val result = frames.map { frame ->
        val bodyAxes = frame.joints.toBodyAxes()
        val currentSides = buildMap {
            SkeletonLimbs.forEach { limb ->
                val start = frame.joints[limb.startName] ?: return@forEach
                val end = frame.joints[limb.endName] ?: return@forEach
                val segment = end - start
                val length = segment.length()
                if (length <= 0.0001f) return@forEach

                val direction = segment * (1f / length)
                val key = LimbKey(limb.startName, limb.endName)
                val previousSide = previousSides[key]
                val exportedSide = frame.boneSides[key]
                    ?.takeIf { allowsDynamicAxialTwist(limb.startName, limb.endName) }
                    ?.projectOntoPlane(direction)
                    ?.takeIf { it.length() > 0.0001f }
                    ?.normalizedOr(bodyAxes.side)
                val transportedSide = previousSide
                    ?.projectOntoPlane(direction)
                    ?.takeIf { it.length() > 0.0001f }
                    ?.normalizedOr(bodyAxes.side)
                var resolvedSide = exportedSide
                    ?: transportedSide
                    ?: stableLimbSide(direction, bodyAxes)
                if (previousSide != null && resolvedSide.dot(previousSide) < 0f) {
                    resolvedSide = resolvedSide * -1f
                }
                put(key, resolvedSide)
            }
        }
        val soleSides = listOf("left", "right").mapNotNull { leg ->
            val key = LimbKey("${leg}_ankle", "${leg}_foot")
            frame.boneSides[key]?.let { key to it }
        }.toMap()
        val coordinatedSides = currentSides + coordinateLegSides(frame.joints, previousSides) + soleSides
        previousSides = coordinatedSides
        coordinatedSides
    }
    if (!loopable || frames.size < 2) return result
    val corrected = result.map { it.toMutableMap() }
    for ((key, firstSide) in result.first()) {
        // Explicit pronation is observed motion; close inferred axes only.
        if (allowsDynamicAxialTwist(key.startName, key.endName) &&
            frames.any { key in it.boneSides }) continue
        val axes = frames.map { frame ->
            val start = frame.joints[key.startName] ?: return@map null
            val end = frame.joints[key.endName] ?: return@map null
            (end - start).normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
        }
        val firstAxis = axes.first() ?: continue
        val lastAxis = axes.last() ?: continue
        val lastSide = result.last()[key] ?: continue
        val cross = lastAxis.cross(firstAxis)
        val cosine = lastAxis.dot(firstAxis).coerceIn(-1f, 1f)
        if (cosine < -0.9999f) continue
        val transported = lastSide + cross.cross(lastSide) +
            cross.cross(cross.cross(lastSide)) * (1f / (1f + cosine))
        val residual = atan2(firstAxis.dot(transported.cross(firstSide)), transported.dot(firstSide))
        corrected.forEachIndexed { index, sides ->
            val axis = axes[index] ?: return@forEachIndexed
            val side = sides[key] ?: return@forEachIndexed
            val angle = residual * index / frames.size
            sides[key] = side * cos(angle) + axis.cross(side) * sin(angle) +
                axis * (axis.dot(side) * (1f - cos(angle)))
        }
    }
    return corrected
}

/** Damp residual per-keyframe shimmer: a wrapped [0.25, 0.5, 0.25] temporal
 *  filter over each joint track. Neighbour steps above [PLAYBACK_SMOOTHING_MAX_STEP]
 *  are cuts or missing-track fallbacks and are left untouched. Display-only:
 *  the payload itself is never modified. */
private const val PLAYBACK_SMOOTHING_MAX_STEP = 0.10f

private fun smoothJointTracks(frames: List<WearSkeletonFrame>, wrap: Boolean): List<WearSkeletonFrame> {
    if (frames.size < 3) return frames
    val count = frames.size
    fun neighbour(index: Int, step: Int): WearSkeletonFrame {
        val raw = index + step
        val bounded = if (wrap) (raw + count) % count else raw.coerceIn(0, count - 1)
        return frames[bounded]
    }
    return frames.mapIndexed { index, frame ->
        val previous = neighbour(index, -1)
        val next = neighbour(index, +1)
        val joints = frame.joints.mapValues { (name, point) ->
            val before = previous.joints[name] ?: return@mapValues point
            val after = next.joints[name] ?: return@mapValues point
            if ((before - point).length() > PLAYBACK_SMOOTHING_MAX_STEP ||
                (after - point).length() > PLAYBACK_SMOOTHING_MAX_STEP) {
                point
            } else {
                before * 0.25f + point * 0.5f + after * 0.25f
            }
        }
        WearSkeletonFrame(
            joints = joints,
            boneSides = frame.boneSides,
            shoeOrientation = frame.shoeOrientation,
        )
    }
}

/** Remove the SMPL rest-angle bias from the displayed head; retain measured nods and lateral motion. */
private val SmplNeutralHeadPitchRadians = PI.toFloat() / 6f

private fun neutralHeadPitchJoint(
    neck: WearSkeletonVec3,
    head: WearSkeletonVec3,
    upperSpine: WearSkeletonVec3?,
    side: WearSkeletonVec3,
): WearSkeletonVec3? {
    if (upperSpine == null) return null
    val torso = neck - upperSpine
    val torsoLength = torso.length()
    val headDelta = head - neck
    if (torsoLength < 1e-4f || headDelta.length() < 1e-4f) return null
    val pitchAxis = side.projectOntoPlane(torso * (1f / torsoLength))
    val axisLength = pitchAxis.length()
    if (axisLength < 1e-6f) return null
    val axis = pitchAxis * (1f / axisLength)
    val angle = -SmplNeutralHeadPitchRadians
    val rotated = headDelta * cos(angle) + axis.cross(headDelta) * sin(angle) +
        axis * (axis.dot(headDelta) * (1f - cos(angle)))
    return neck + rotated
}


private fun buildStableBodyAxes(
    frames: List<WearSkeletonFrame>,
): List<BodyAxes> {
    val rawAxes = frames.map { it.joints.toBodyAxes() }
    val radius = 3
    return rawAxes.mapIndexed { frameIndex, centerAxes ->
        var side = WearSkeletonVec3(0f, 0f, 0f)
        var up = WearSkeletonVec3(0f, 0f, 0f)
        for (sampleIndex in max(0, frameIndex - radius)..min(rawAxes.lastIndex, frameIndex + radius)) {
            val weight = (radius + 1 - abs(sampleIndex - frameIndex)).toFloat()
            val sample = rawAxes[sampleIndex]
            side += sample.side * if (sample.side.dot(centerAxes.side) < 0f) -weight else weight
            up += sample.up * if (sample.up.dot(centerAxes.up) < 0f) -weight else weight
        }
        val stableUp = up.normalizedOr(centerAxes.up)
        val stableSide = side.projectOntoPlane(stableUp).normalizedOr(centerAxes.side)
        BodyAxes(
            side = stableSide,
            up = stableUp,
            forward = stableSide.cross(stableUp).normalizedOr(centerAxes.forward),
        )
    }
}

private fun Map<String, WearSkeletonVec3>.toBodyAxes(): BodyAxes {
    val leftHip = this["left_hip"]
    val rightHip = this["right_hip"]
    val leftShoulder = this["left_shoulder"]
    val rightShoulder = this["right_shoulder"]
    val pelvis = this["pelvis"]
    val neck = this["neck"]

    val hipSide = if (leftHip != null && rightHip != null) {
        rightHip - leftHip
    } else {
        null
    }
    val shoulderSide = if (leftShoulder != null && rightShoulder != null) {
        rightShoulder - leftShoulder
    } else {
        null
    }
    val side = (hipSide ?: shoulderSide ?: WearSkeletonVec3(1f, 0f, 0f))
        .normalizedOr(WearSkeletonVec3(1f, 0f, 0f))
    val up = if (pelvis != null && neck != null) {
        neck - pelvis
    } else {
        WearSkeletonVec3(0f, 1f, 0f)
    }.normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
    val forward = side.cross(up).normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
    return BodyAxes(side = side, up = up, forward = forward)
}

/**
 * Resolves the renderer's original per-sample shoe material side axes in
 * canonical rig space so the mirrored contact blend starts from the same
 * authority the shoe mesh renders.
 */
private fun originalMaterialSideAxes(
    boneSides: Map<LimbKey, WearSkeletonVec3>,
    shoeSides: Map<String, WearSkeletonVec3>,
    displayTransform: WearSkeletonDisplayCoordinateTransform,
): Map<String, DoubleArray> = buildMap {
    for (side in listOf("left", "right")) {
        val resolved = shoeSides[side]
            ?: boneSides[LimbKey("${side}_ankle", "${side}_foot")]
            ?: continue
        val canonical = displayTransform.inverseApply(resolved)
        put("${side}_ankle->${side}_foot", doubleArrayOf(canonical.x.toDouble(), canonical.y.toDouble(), canonical.z.toDouble()))
    }
}

private data class LimbProfile(
    val startWidth: Float,
    val endWidth: Float,
    val depthScale: Float,
    val muscleBulgeScale: Float,
    val muscleBulgePosition: Float,
)

private fun WearSkeleton.frameAt(cursor: Double): WearSkeletonFrame {
    val first = cursor.toInt().coerceIn(0, frames.lastIndex)
    val next = if (loopable) (first + 1) % frames.size else min(first + 1, frames.lastIndex)
    val alpha = (cursor - kotlin.math.floor(cursor)).toFloat()
    val currentFrame = frames[first]
    val nextFrame = frames[next]
    val shoeOrientation = currentFrame.shoeOrientation.mapNotNull { (side, orientation) ->
        val nextOrientation = nextFrame.shoeOrientation[side] ?: return@mapNotNull null
        val forward = orientation.forward.lerp(nextOrientation.forward, alpha)
            .normalizedOr(orientation.forward)
        val interpolatedSide = orientation.side.lerp(nextOrientation.side, alpha)
        val shoeSide = (interpolatedSide - forward * interpolatedSide.dot(forward))
            .normalizedOr(orientation.side)
        side to WearSkeletonShoeOrientation(forward, shoeSide)
    }.toMap().toMutableMap()
    val rig = fixedRig ?: return currentFrame.copy(shoeOrientation = shoeOrientation)
    val sides = currentFrame.boneSides.toMutableMap().mapValues { (key, value) ->
        value.lerp(nextFrame.boneSides[key] ?: value, alpha).normalizedOr(value)
    }.toMutableMap()
    val pose = rig.samplePose(
        cursor,
        wrap = loopable,
        originalMaterialSideAxes = originalMaterialSideAxes(
            sides,
            shoeOrientation.mapValues { (_, orientation) -> orientation.side },
            displayTransform,
        ),
    )
    val joints = pose.joints.mapValues { (_, value) ->
        displayTransform.apply(WearSkeletonVec3(value[0].toFloat(), value[1].toFloat(), value[2].toFloat()))
    }
    val contactSides = mutableMapOf<LimbKey, WearSkeletonVec3>()
    pose.contactSideAxes.forEach { (key, value) ->
        val names = key.split("->", limit = 2)
        if (names.size == 2) {
            val resolvedSide = displayTransform.apply(
                WearSkeletonVec3(value[0].toFloat(), value[1].toFloat(), value[2].toFloat())
            ).normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
            sides[LimbKey(names[0], names[1])] = resolvedSide
            contactSides[LimbKey(names[0], names[1])] = resolvedSide
            shoeOrientation[names[0].removeSuffix("_ankle")]?.let { orientation ->
                shoeOrientation[names[0].removeSuffix("_ankle")] = WearSkeletonShoeOrientation(orientation.forward, resolvedSide)
            }
        }
    }
    if (sharedObject?.inferredHandOrientation == true) {
        for (side in listOf("left", "right")) {
            val shoulder = joints.getValue("${side}_shoulder")
            val elbow = joints.getValue("${side}_elbow")
            val wristName = "${side}_wrist"
            val handName = "${side}_hand"
            val wrist = joints.getValue(wristName)
            val hand = joints.getValue(handName)
            val handDirection = hand - wrist
            require(handDirection.length() > 0.0001f) { "Degenerate inferred hand direction" }
            val axis = handDirection * (1f / handDirection.length())
            val normal = (elbow - shoulder).cross(wrist - elbow)
            val lateral = normal - axis * normal.dot(axis)
            require(lateral.length() > 0.0001f) { "Unresolved inferred hand bend plane" }
            sides[LimbKey(wristName, handName)] = lateral * (1f / lateral.length())
        }
    }
    return WearSkeletonFrame(joints, sides, shoeOrientation, contactSides)
}

private fun WearSkeleton.appendSharedObject(mesh: GeneratedLowPolyMesh, cursor: Double) {
    val objectPlayback = sharedObject ?: return
    if (objectPlayback.equipmentScene.isNotEmpty()) {
        val xAxis = WearSkeletonVec3(1f, 0f, 0f)
        val yAxis = WearSkeletonVec3(0f, 1f, 0f)
        val zAxis = WearSkeletonVec3(0f, 0f, 1f)
        fun cylinder(
            start: WearSkeletonVec3,
            end: WearSkeletonVec3,
            radius: Float,
            fill: Color,
            profile: List<DoubleArray>? = null,
        ) {
            val up = (end - start).normalizedOr(yAxis)
            val side = up.cross(if (abs(up.y) < 0.9f) yAxis else zAxis).normalizedOr(xAxis)
            val depth = side.cross(up)
            val count = profile?.size ?: 2
            var previous: IntArray? = null
            for (index in 0 until count) {
                val row = profile?.get(index)
                val center = start.lerp(end, row?.get(0)?.toFloat() ?: index.toFloat())
                val r = radius * (row?.get(1)?.toFloat() ?: 1f)
                val ring = addMeshRing(mesh, center, side, depth, r, r, if (profile == null) 12 else 24)
                if (previous == null) {
                    addMeshCap(mesh, ring, fill)
                } else {
                    addMeshStrip(mesh, previous, ring, fill)
                }
                previous = ring
            }
            addMeshCap(mesh, checkNotNull(previous).reversedArray(), fill)
        }
        for (equipment in objectPlayback.equipmentScene) {
            val pose = equipment.sample(cursor, loopable)
            fun point(local: DoubleArray): WearSkeletonVec3 {
                val (x, y, z) = pose.transformPoint(local)
                return displayTransform.apply(WearSkeletonVec3(x.toFloat(), y.toFloat(), z.toFloat()))
            }
            for (part in equipment.parts) {
                val start = point(part.start)
                val end = point(part.end)
                val fill = when (part.role) {
                    "weight", "pad" -> MediumLightGray
                    "hand" -> Orange
                    else -> MediumLighterGray
                }
                if (part.shape == "sphere") {
                    addLowPolySphere(mesh, start, yAxis, xAxis, zAxis, part.radius, fill)
                    continue
                }
                if (part.shape == "box") {
                    fun face(y: Double): IntArray = listOf(
                        part.start[0] to part.start[2], part.end[0] to part.start[2],
                        part.end[0] to part.end[2], part.start[0] to part.end[2],
                    ).map { (x, z) -> addMeshVertex(mesh, point(doubleArrayOf(x, y, z))) }.toIntArray()
                    val lower = face(part.start[1])
                    val upper = face(part.end[1])
                    addMeshCap(mesh, lower, fill)
                    addMeshStrip(mesh, lower, upper, fill)
                    addMeshCap(mesh, upper.reversedArray(), fill)
                    continue
                }
                cylinder(start, end, part.radius, fill, part.profile)
            }
            equipment.tetherAnchor?.let { anchor ->
                val end = displayTransform.apply(WearSkeletonVec3(
                    anchor[0].toFloat(), anchor[1].toFloat(), anchor[2].toFloat(),
                ))
                cylinder(point(DoubleArray(3)), end, 0.006f, MediumLighterGray)
                val radius = if (equipment.isBand) 0.018f else 0.05f
                addLowPolySphere(mesh, end, yAxis, xAxis, zAxis, radius, MediumLighterGray)
            }
        }
        return
    }
    val pose = objectPlayback.sample(cursor, loopable)
    val fill = MediumLightGray
    fun point(local: DoubleArray): WearSkeletonVec3 {
        val (x, y, z) = pose.transformPoint(local)
        return displayTransform.apply(WearSkeletonVec3(x.toFloat(), y.toFloat(), z.toFloat()))
    }
    val xAxis = WearSkeletonVec3(1f, 0f, 0f)
    val yAxis = WearSkeletonVec3(0f, 1f, 0f)
    val zAxis = WearSkeletonVec3(0f, 0f, 1f)
    if (objectPlayback.capsules.isEmpty()) {
        for (local in objectPlayback.localContacts.values) {
            addLowPolySphere(mesh, point(local), yAxis, xAxis, zAxis, 0.008f, fill)
        }
    }
    for (capsule in objectPlayback.capsules) {
        val start = point(capsule.start)
        val end = point(capsule.end)
        val radius = capsule.radius
        addLowPolySphere(mesh, start, yAxis, xAxis, zAxis, radius, fill)
        if (capsule.start.contentEquals(capsule.end)) continue
        addLowPolySphere(mesh, end, yAxis, xAxis, zAxis, radius, fill)
        val up = (end - start).normalizedOr(yAxis)
        val side = up.cross(if (abs(up.y) < 0.9f) yAxis else zAxis).normalizedOr(xAxis)
        val depth = side.cross(up)
        val lower = addMeshRing(mesh, start, side, depth, radius, radius, 8)
        val upper = addMeshRing(mesh, end, side, depth, radius, radius, 8)
        addMeshStrip(mesh, lower, upper, fill)
    }
}

// [posed] is frameAt(cursor), which has already solved the rig's contacts.
private fun WearSkeleton.sidesAt(cursor: Double, posed: WearSkeletonFrame): Map<LimbKey, WearSkeletonVec3> {
    val first = cursor.toInt().coerceIn(0, frames.lastIndex)
    val sides = limbSidesByFrame.getOrNull(first).orEmpty()
    if (fixedRig == null) return sides
    val next = if (loopable) (first + 1) % frames.size else min(first + 1, frames.lastIndex)
    val alpha = (cursor - kotlin.math.floor(cursor)).toFloat()
    return sides.mapValues { (key, value) ->
        value.lerp(limbSidesByFrame.getOrNull(next)?.get(key) ?: value, alpha).normalizedOr(value)
    } + posed.contactSides
}

private fun WearSkeleton.buildPose(
    frameIndex: Int,
    cursor: Double,
    palette: SkeletonPalette,
    modelBounds: FilamentMeshBounds,
): ShadedMeshData {
    val posedFrame = frameAt(cursor)
    val generatedMesh = buildSingleLowPolyMesh(
        joints = posedFrame.joints,
        palette = palette,
        stableLimbSides = sidesAt(cursor, posedFrame),
        stableBodyAxes = if (fixedRig != null) posedFrame.joints.toBodyAxes() else bodyAxesByFrame.getOrNull(frameIndex),
        boneSides = posedFrame.boneSides,
        shoeOrientation = posedFrame.shoeOrientation,
        bodyProportions = bodyProportions,
        footRestPitches = footRestPitchRadians,
        nativeFootGeometry = nativeFootGeometry,
        inferredHandOrientation = sharedObject?.inferredHandOrientation == true,
    ) ?: GeneratedLowPolyMesh()
    appendSharedObject(generatedMesh, cursor)
    return generatedMesh.toShadedMesh(modelBounds = modelBounds)
}

private const val PreparedMovementVersion = 4
private const val PreparedDirectory = "movement-poses"
private const val PreparedPosesPerSecond = 30.0
private const val PreparedBytesLimit = 400L * 1024 * 1024
// Position as three shorts within the pose's box, then the four packed normal bytes.
private const val PreparedVertexBytes = 10

private fun preparedMovementKey(skeletonJson: String, primaryFill: Color, pitchDegrees: Float): String =
    "$PreparedMovementVersion-${skeletonJson.hashCode()}-${skeletonJson.length}-" +
        "${primaryFill.value.toString(16)}-${pitchDegrees.toBits()}"

/**
 * Builds a movement's poses once and stores them, so that showing it later needs no mesh building.
 * Slow: call it from a background thread.
 */
fun prepareMovement(context: Context, movementJson: String, isBundle: Boolean, primaryFill: Color) {
    val skeletonJsons = if (isBundle) {
        loadWearMovementBundle(movementJson).segments.map { it.skeletonJson }
    } else listOf(movementJson)
    skeletonJsons.forEach { prepareSkeleton(context, it, primaryFill) }
}

private fun prepareSkeleton(context: Context, skeletonJson: String, primaryFill: Color) {
    val skeleton = parseWearSkeleton(skeletonJson)
    if (skeleton.fixedRig == null) return
    val pitch = skeleton.display.viewPitchDegrees ?: 15f
    val directory = File(context.cacheDir, PreparedDirectory).apply { mkdirs() }
    val file = File(directory, preparedMovementKey(skeletonJson, primaryFill, pitch))
    if (file.exists()) return
    val palette = createSkeletonPalette(primaryFill)
    val framing = skeleton.toStableRenderedSceneCameraFrame(palette = palette, pitchDegrees = pitch, floorDisc = true)
    val seconds = skeleton.frames.size / skeleton.fps.toDouble()
    val count = min(skeleton.frames.size, ceil(seconds * PreparedPosesPerSecond).toInt()).coerceAtLeast(1)
    val step = skeleton.frames.size.toDouble() / count
    val started = System.currentTimeMillis()
    val partial = File(directory, "${file.name}.partial")
    try {
        DataOutputStream(BufferedOutputStream(partial.outputStream(), 1 shl 16)).use { out ->
            var vertexCount = 0
            repeat(count) { index ->
                val cursor = index * step
                val mesh = skeleton.buildPose(
                    cursor.toInt().coerceAtMost(skeleton.frames.lastIndex), cursor, palette, framing.bounds,
                )
                if (index == 0) {
                    vertexCount = mesh.vertexCount
                    PreparedMovement.writeHeader(out, framing, mesh, count)
                }
                check(mesh.vertexCount == vertexCount) { "Poses differ in size" }
                PreparedMovement.writePose(out, mesh.poseVertices)
            }
        }
        check(partial.renameTo(file)) { "Could not keep ${file.name}" }
        Log.i(
            "MovementPreparation",
            "Prepared $count poses, ${file.length() / 1024} KB, in ${System.currentTimeMillis() - started} ms",
        )
    } finally {
        partial.delete()
    }
    // Old movements stay until space is needed, the least recently used going first.
    var total = 0L
    directory.listFiles().orEmpty().sortedByDescending { it.lastModified() }.forEach {
        total += it.length()
        if (total > PreparedBytesLimit) it.delete()
    }
}

private class PreparedMovement(
    private val file: File,
    val framing: StableRenderedSceneCameraFrame,
    val vertexCount: Int,
    val colors: FloatArray,
    val indices: IntArray,
    private val poseCount: Int,
    private val posesOffset: Long,
) {
    /** The first stored pose, in the float layout the renderer packs. */
    fun firstPose(): FloatArray = readingPoses { read -> read(0) }

    /** The stored poses spread over [count] evenly spaced ones, blending neighbours, in the order of [indices]. */
    fun interpolatedPoses(count: Int, indices: List<Int>, cancelled: () -> Boolean, emit: (Int, FloatArray) -> Unit) =
        readingPoses { read ->
            var blended = FloatArray(0)
            for (index in indices) {
                if (cancelled()) break
                val at = index.toDouble() * poseCount / count
                val before = read(at.toInt() % poseCount)
                val after = read((at.toInt() + 1) % poseCount)
                val blend = (at - at.toInt()).toFloat()
                if (blended.size != before.size) blended = FloatArray(before.size)
                for (part in blended.indices) blended[part] = before[part] + (after[part] - before[part]) * blend
                emit(index, blended)
            }
        }

    private fun <T> readingPoses(block: ((Int) -> FloatArray) -> T): T = RandomAccessFile(file, "r").use { input ->
        val record = ByteArray(24 + vertexCount * PreparedVertexBytes)
        // Neighbouring requests share a stored pose, so the last two are kept.
        val recent = LinkedHashMap<Int, FloatArray>()
        block { index ->
            recent[index] ?: run {
                input.seek(posesOffset + index.toLong() * record.size)
                input.readFully(record)
                decode(record).also {
                    if (recent.size == 2) recent.remove(recent.keys.first())
                    recent[index] = it
                }
            }
        }
    }

    private fun decode(bytes: ByteArray): FloatArray {
        val buffer = ByteBuffer.wrap(bytes)
        val low = FloatArray(3) { buffer.float }
        val scale = FloatArray(3) { buffer.float }
        val vertices = FloatArray(vertexCount * FilamentPoseFloatCount)
        var at = 0
        repeat(vertexCount) {
            for (axis in 0..2) vertices[at++] = low[axis] + (buffer.short.toInt() and 0xffff) * scale[axis]
            for (part in 0..3) vertices[at++] = buffer.get() / 127f
        }
        return vertices
    }

    companion object {
        fun writeHeader(
            out: DataOutputStream,
            framing: StableRenderedSceneCameraFrame,
            mesh: ShadedMeshData,
            poseCount: Int,
        ) {
            out.writeInt(mesh.vertexCount)
            out.writeInt(mesh.indices.size)
            out.writeInt(mesh.colors.size)
            out.writeInt(poseCount)
            listOf(framing.bounds.min, framing.bounds.max, framing.target).forEach {
                out.writeFloat(it.x); out.writeFloat(it.y); out.writeFloat(it.z)
            }
            out.writeFloat(framing.orbitHorizontalRadius)
            out.writeFloat(framing.orbitVerticalHalfExtent)
            out.writeBoolean(framing.floor != null)
            framing.floor?.let {
                out.writeFloat(it.centerX); out.writeFloat(it.centerZ)
                out.writeFloat(it.floorY); out.writeFloat(it.size)
            }
            mesh.colors.forEach(out::writeFloat)
            mesh.indices.forEach(out::writeInt)
        }

        fun writePose(out: DataOutputStream, vertices: FloatArray) {
            val low = FloatArray(3) { Float.POSITIVE_INFINITY }
            val high = FloatArray(3) { Float.NEGATIVE_INFINITY }
            for (at in vertices.indices step FilamentPoseFloatCount) {
                for (axis in 0..2) {
                    low[axis] = min(low[axis], vertices[at + axis])
                    high[axis] = max(high[axis], vertices[at + axis])
                }
            }
            val scale = FloatArray(3) { ((high[it] - low[it]) / 65535f).coerceAtLeast(1e-9f) }
            val buffer = ByteBuffer.allocate(24 + vertices.size / FilamentPoseFloatCount * PreparedVertexBytes)
            low.forEach { buffer.putFloat(it) }
            scale.forEach { buffer.putFloat(it) }
            for (at in vertices.indices step FilamentPoseFloatCount) {
                for (axis in 0..2) {
                    buffer.putShort(((vertices[at + axis] - low[axis]) / scale[axis]).roundToInt().toShort())
                }
                for (part in 3..6) buffer.put((vertices[at + part] * 127f).roundToInt().toByte())
            }
            out.write(buffer.array())
        }

        /** Null when the movement has not been prepared, or its file cannot be read. */
        fun open(context: Context, key: String): PreparedMovement? {
            val file = File(File(context.cacheDir, PreparedDirectory), key)
            if (!file.exists()) return null
            return runCatching {
                DataInputStream(file.inputStream().buffered(1 shl 16)).use { input ->
                    val vertexCount = input.readInt()
                    val indexCount = input.readInt()
                    val colorCount = input.readInt()
                    val poseCount = input.readInt()
                    val points = List(3) {
                        WearSkeletonVec3(input.readFloat(), input.readFloat(), input.readFloat())
                    }
                    val radius = input.readFloat()
                    val halfExtent = input.readFloat()
                    val floor = if (input.readBoolean()) {
                        FloorPlacement(input.readFloat(), input.readFloat(), input.readFloat(), input.readFloat())
                    } else null
                    val colors = FloatArray(colorCount) { input.readFloat() }
                    val indices = IntArray(indexCount) { input.readInt() }
                    val header = 16 + 36 + 8 + 1 + (if (floor != null) 16 else 0) + 4L * (colorCount + indexCount)
                    val record = 24L + vertexCount * PreparedVertexBytes
                    check(file.length() == header + record * poseCount) { "Incomplete file" }
                    file.setLastModified(System.currentTimeMillis())
                    PreparedMovement(
                        file,
                        StableRenderedSceneCameraFrame(
                            FilamentMeshBounds(points[0], points[1]), points[2], floor, radius, halfExtent,
                        ),
                        vertexCount, colors, indices, poseCount, header,
                    )
                }
            }.getOrNull()
        }
    }
}

private fun parseWearSkeleton(json: String): WearSkeleton {
    val root = JsonParser.parseString(json).asJsonObject
    val sharedObject = SharedObjectPlayback.parse(root)
    val boundsObject = root.getAsJsonObject("bounds")
    // Browser exports keep coordinates canonical; restore removed preview-only transforms when drawing.
    val displayCoordinateTransform = root.toWearSkeletonDisplayCoordinateTransform()
    val frames = root.getAsJsonArray("frames").map { frameElement ->
        val frameObject = frameElement.asJsonObject
        val jointsObject = frameObject.getAsJsonObject("joints")
        val boneSidesObject = frameObject.optionalJsonObject("boneSides")
        val shoeOrientationObject = frameObject.optionalJsonObject("shoeOrientation")
        WearSkeletonFrame(
            joints = jointsObject.entrySet().associate { (name, element) ->
                val values = element.asJsonArray
                name to displayCoordinateTransform.apply(
                    WearSkeletonVec3(
                        x = values[0].asFloat,
                        y = values[1].asFloat,
                        z = values[2].asFloat,
                    )
                )
            },
            boneSides = boneSidesObject?.entrySet()?.mapNotNull { (key, element) ->
                val separatorIndex = key.indexOf("->")
                if (separatorIndex <= 0 || separatorIndex >= key.lastIndex || !element.isJsonArray) {
                    return@mapNotNull null
                }
                val values = element.asJsonArray
                if (values.size() < 3) return@mapNotNull null
                LimbKey(
                    startName = key.substring(0, separatorIndex),
                    endName = key.substring(separatorIndex + 2),
                ) to displayCoordinateTransform.apply(
                    WearSkeletonVec3(values[0].asFloat, values[1].asFloat, values[2].asFloat)
                )
            }?.toMap().orEmpty(),
            shoeOrientation = shoeOrientationObject?.entrySet()?.mapNotNull { (side, element) ->
                if (side !in setOf("left", "right") || !element.isJsonObject) return@mapNotNull null
                val orientation = element.asJsonObject
                fun readAxis(name: String): WearSkeletonVec3? {
                    val values = orientation.getAsJsonArray(name) ?: return null
                    if (values.size() < 3) return null
                    val vector = displayCoordinateTransform.apply(
                        WearSkeletonVec3(values[0].asFloat, values[1].asFloat, values[2].asFloat)
                    )
                    return vector.takeIf { it.x.isFinite() && it.y.isFinite() && it.z.isFinite() && it.length() > 0.0001f }
                        ?.normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
                }
                val forward = readAxis("forward") ?: return@mapNotNull null
                val materialSide = readAxis("side") ?: return@mapNotNull null
                val orthogonalSide = (materialSide - forward * materialSide.dot(forward))
                    .normalizedOr(materialSide)
                side to WearSkeletonShoeOrientation(forward, orthogonalSide)
            }?.toMap().orEmpty(),
        )
    }
    val loopable = resolveSkeletonLoopable(root)
    val nativeFootGeometry = parseNativeFootGeometry(root)
    val fixedRig = root.optionalJsonObject("fixedRig")?.let {
        FixedRigPlayback.parse(it, frames.size, nativeFootGeometry, root.optionalJsonObject("canonicalExecution"), root)
    }
    require(sharedObject == null || fixedRig != null) { "Object phase requires fixed-rig playback" }
    val playbackFrames = if (fixedRig == null) smoothJointTracks(frames, loopable) else frames.mapIndexed { index, frame ->
        val pose = fixedRig.samplePose(index.toDouble(), wrap = loopable)
        val joints = pose.joints.mapValues { (_, point) ->
            displayCoordinateTransform.apply(WearSkeletonVec3(point[0].toFloat(), point[1].toFloat(), point[2].toFloat()))
        }
        val boneSides = frame.boneSides.toMutableMap()
        val shoeOrientation = frame.shoeOrientation.toMutableMap()
        pose.contactSideAxes.forEach { (key, axis) ->
            val names = key.split("->", limit = 2)
            if (names.size == 2) {
                val resolvedSide = displayCoordinateTransform.apply(
                    WearSkeletonVec3(axis[0].toFloat(), axis[1].toFloat(), axis[2].toFloat())
                ).normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
                boneSides[LimbKey(names[0], names[1])] = resolvedSide
                shoeOrientation[names[0].removeSuffix("_ankle")]?.let { orientation ->
                    shoeOrientation[names[0].removeSuffix("_ankle")] = WearSkeletonShoeOrientation(orientation.forward, resolvedSide)
                }
            }
        }
        frame.copy(joints = joints, boneSides = boneSides, shoeOrientation = shoeOrientation)
    }
    return WearSkeleton(
        fps = root.get("fps")?.asFloat ?: 30f,
        loopable = loopable,
        bounds = displayCoordinateTransform.apply(boundsObject.toWearSkeletonBounds()),
        frames = playbackFrames,
        display = root.toWearSkeletonDisplay(),
        limbSidesByFrame = buildStableLimbSides(playbackFrames, loopable),
        bodyAxesByFrame = buildStableBodyAxes(playbackFrames),
        fixedRig = fixedRig,
        renderFloorY = root.optionalFloat("renderFloorY")?.takeIf { it.isFinite() }?.let {
            displayCoordinateTransform.apply(WearSkeletonVec3(0f, it, 0f)).y
        },
        groundContactMode = root.optionalString("groundContactMode")?.trim()?.lowercase(),
        displayTransform = displayCoordinateTransform,
        footRestPitchRadians = listOf("left", "right").mapNotNull { side ->
            root.optionalJsonObject("footRestPitchRadians")?.optionalFloat(side)
                ?.takeIf { it.isFinite() && abs(it) < PI.toFloat() / 2f }
                ?.let { side to it }
        }.toMap(),
        nativeFootGeometry = nativeFootGeometry,
        sharedObject = sharedObject,
    )
}

internal fun resolveSkeletonLoopable(root: JsonObject): Boolean = when (root.optionalString("playbackMode")) {
    "once" -> false
    "loop" -> true
    else -> root.optionalJsonObject("loop")?.optionalBoolean("enabled") ?: true
}

internal fun parseNativeFootGeometry(root: JsonObject): WearNativeFootGeometry? {
    val encoded = root.get("nativeFootGeometry")
    if (encoded == null || encoded.isJsonNull) return null
    require(encoded.isJsonObject) { "nativeFootGeometry must be an object when present." }
    val geometry = encoded.asJsonObject
    val version = geometry.get("version")
    require(version != null && version.isJsonPrimitive && version.asJsonPrimitive.isNumber &&
        version.asInt == 1 && version.asDouble == 1.0) {
        "Unsupported nativeFootGeometry version."
    }
    require(geometry.optionalString("source") == "named_smpl_rest_heel_and_toe_vertices") {
        "Unsupported nativeFootGeometry source."
    }
    val modelSha256 = geometry.optionalString("modelSha256")
    require(modelSha256 != null && modelSha256.matches(Regex("[0-9a-f]{64}"))) {
        "nativeFootGeometry.modelSha256 must be a 64-character SHA-256 digest."
    }
    val sides = geometry.get("sides")
    require(sides != null && sides.isJsonObject) { "nativeFootGeometry.sides must be an object." }
    val sidesObject = sides.asJsonObject
    require(sidesObject.keySet() == setOf("left", "right")) {
        "nativeFootGeometry.sides must contain exactly left and right."
    }
    fun parseSide(name: String): WearNativeFootSideGeometry {
        val sideElement = sidesObject.get(name)
        require(sideElement != null && sideElement.isJsonObject) {
            "nativeFootGeometry.sides.$name must be an object."
        }
        val side = sideElement.asJsonObject
        val referenceLength = side.optionalFloat("ankleToFootJointLengthMeters")
        require(referenceLength != null && referenceLength.isFinite() && referenceLength > 0f) {
            "nativeFootGeometry.sides.$name.ankleToFootJointLengthMeters must be positive and finite."
        }
        fun vector(key: String): WearSkeletonVec3 {
            val value = side.get(key)
            require(value != null && value.isJsonArray && value.asJsonArray.size() == 3) {
                "nativeFootGeometry.sides.$name.$key must contain exactly three numbers."
            }
            val values = value.asJsonArray.map { element ->
                require(element.isJsonPrimitive && element.asJsonPrimitive.isNumber) {
                    "nativeFootGeometry.sides.$name.$key must contain finite numbers."
                }
                element.asFloat.also { number ->
                    require(number.isFinite()) {
                        "nativeFootGeometry.sides.$name.$key must contain finite numbers."
                    }
                }
            }
            return WearSkeletonVec3(values[0], values[1], values[2])
        }
        val heel = vector("heelFromAnkleLocalMeters")
        val toe = vector("toeFromAnkleLocalMeters")
        require(toe.x > 0f && toe.length() > 1e-9f && (toe - heel).length() > 1e-9f) {
            "nativeFootGeometry.sides.$name markers are not a valid ankle-to-toe span."
        }
        val profileElement = side.get("footProfile")
        val footProfile = if (profileElement == null || profileElement.isJsonNull) null else {
            require(profileElement.isJsonObject) {
                "nativeFootGeometry.sides.$name.footProfile must be an object when present."
            }
            val profile = profileElement.asJsonObject
            val versionElement = profile.get("version")
            require(versionElement != null && versionElement.isJsonPrimitive &&
                versionElement.asJsonPrimitive.isNumber && versionElement.asInt in 1..4 &&
                versionElement.asDouble == versionElement.asInt.toDouble()) {
                "nativeFootGeometry.sides.$name.footProfile.version must be 1, 2, 3 or 4."
            }
            val widthElement = profile.get("widthMeters")
            require(widthElement != null && widthElement.isJsonPrimitive &&
                widthElement.asJsonPrimitive.isNumber) {
                "nativeFootGeometry.sides.$name.footProfile.widthMeters must be a number."
            }
            val width = widthElement.asDouble
            require(width.isFinite() && width > 0.0) {
                "nativeFootGeometry.sides.$name.footProfile.widthMeters must be positive and finite."
            }
            val expectedConfidence = when (profile.optionalString("widthMethod")) {
                "model_region_lateral_extent_v1" -> "model-derived"
                "estimated_sole_span_v1" -> "estimated"
                else -> error("nativeFootGeometry.sides.$name.footProfile.widthMethod is unsupported.")
            }
            require(profile.optionalString("confidence") == expectedConfidence) {
                "nativeFootGeometry.sides.$name.footProfile.confidence does not match its widthMethod."
            }
            WearNativeFootProfile(version = versionElement.asInt, widthMeters = width.toFloat())
        }
        return WearNativeFootSideGeometry(
            ankleToFootJointLengthMeters = referenceLength,
            heelFromAnkleLocalMeters = heel,
            toeFromAnkleLocalMeters = toe,
            footProfile = footProfile,
        )
    }
    return WearNativeFootGeometry(
        modelSha256 = modelSha256,
        left = parseSide("left"),
        right = parseSide("right"),
    )
}

private fun JsonObject.toWearSkeletonDisplay(): WearSkeletonDisplay {
    val wearDisplay = optionalJsonObject("wearDisplay")
    val selectedPreviewSettings = optionalJsonObject("selectedPreviewSettings")
    val bakedPreviewConfiguration = optionalJsonObject("bakedPreviewConfiguration")
    return WearSkeletonDisplay(
        viewYawDegrees = wearDisplay?.optionalFloat("viewYawDegrees")
            ?: selectedPreviewSettings?.optionalFloat("cameraYawDegrees")
            ?: bakedPreviewConfiguration?.optionalFloat("cameraYawDegrees"),
        viewPitchDegrees = wearDisplay?.optionalFloat("viewPitchDegrees")
            ?: selectedPreviewSettings?.optionalFloat("cameraPitchDegrees")
            ?: bakedPreviewConfiguration?.optionalFloat("cameraPitchDegrees"),
    )
}

private fun JsonObject.toWearSkeletonDisplayCoordinateTransform(): WearSkeletonDisplayCoordinateTransform {
    val normalization = optionalJsonObject("bakedPreviewConfiguration")
        ?.optionalJsonObject("wearCoordinateNormalization")
        ?: return WearSkeletonDisplayCoordinateTransform.None
    val sceneInversionRemoved = normalization.optionalBoolean("sceneInversionRemoved") == true
    val transform = normalization.optionalString("transform")
    return if (sceneInversionRemoved && transform.equals("rotate_x_pi", ignoreCase = true)) {
        WearSkeletonDisplayCoordinateTransform.RotateXPi
    } else {
        WearSkeletonDisplayCoordinateTransform.None
    }
}

private fun JsonObject.toWearSkeletonBounds(): WearSkeletonBounds = WearSkeletonBounds(
    minX = get("minX").asFloat,
    maxX = get("maxX").asFloat,
    minY = get("minY").asFloat,
    maxY = get("maxY").asFloat,
    minZ = get("minZ").asFloat,
    maxZ = get("maxZ").asFloat,
)

private fun JsonObject.optionalJsonObject(name: String): JsonObject? {
    val element = get(name) ?: return null
    return if (element.isJsonObject) element.asJsonObject else null
}

private fun JsonObject.optionalFloat(name: String): Float? {
    val element = get(name) ?: return null
    if (!element.isJsonPrimitive) {
        return null
    }
    return runCatching { element.asFloat }.getOrNull()
}

private fun JsonObject.optionalBoolean(name: String): Boolean? {
    val element = get(name) ?: return null
    if (!element.isJsonPrimitive) {
        return null
    }
    return runCatching { element.asBoolean }.getOrNull()
}

private fun JsonObject.optionalString(name: String): String? {
    val element = get(name) ?: return null
    if (!element.isJsonPrimitive) {
        return null
    }
    return runCatching { element.asString }.getOrNull()
}

private fun Int.floorMod(modulus: Int): Int = ((this % modulus) + modulus) % modulus

@Preview(showBackground = true, widthDp = 240, heightDp = 240)
@Composable
private fun SkeletonMotionPreviewPreview() {
    Box(modifier = Modifier.fillMaxSize()) {
        SkeletonMotionPreview(
            skeletonJson = SampleSkeletonJson,
            modifier = Modifier.fillMaxSize(),
            backgroundColor = Color(0xFF000000),
            primaryFill = Color(0xFFFFD500),
            animated = true,
            orbitView = true,
        )
    }
}

private const val SampleSkeletonJson = """
{
  "fps": 30,
  "bounds": { "minX": -0.5, "maxX": 0.5, "minY": 0.0, "maxY": 1.8, "minZ": -0.3, "maxZ": 0.3 },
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
    }
  ]
}
"""
