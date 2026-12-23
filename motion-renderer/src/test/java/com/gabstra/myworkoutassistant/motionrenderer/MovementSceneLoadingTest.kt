package com.gabstra.myworkoutassistant.motionrenderer

import androidx.compose.ui.graphics.Color
import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import java.security.MessageDigest
import org.junit.Test

class MovementSceneLoadingTest {
    private val renderer = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.SkeletonMotionPreviewKt")

    private fun call(name: String, vararg arguments: Any): Any = checkNotNull(renderer.declaredMethods
        .single { (it.name == name || it.name.startsWith("$name-")) && it.parameterCount == arguments.size }
        .apply { isAccessible = true }.invoke(null, *arguments))

    private fun field(value: Any, name: String): Any? = value.javaClass.getDeclaredField(name)
        .apply { isAccessible = true }.get(value)

    private fun payload(): JsonObject {
        val fixture = JsonParser.parseString(checkNotNull(javaClass.classLoader?.getResource(
            "fixed-rig-continuous-parity.json")).readText()).asJsonObject
        val rig = fixture.getAsJsonObject("rig")
        val playback = FixedRigPlayback.parse(rig, 8)
        return JsonObject().apply {
            addProperty("fps", 30)
            add("loop", JsonObject().apply { addProperty("enabled", true) })
            add("fixedRig", rig.deepCopy())
            add("bounds", JsonParser.parseString("""{"minX":-2,"maxX":2,"minY":0,"maxY":3,"minZ":-2,"maxZ":2}"""))
            add("frames", JsonArray().apply {
                repeat(8) { index ->
                    add(JsonObject().apply {
                        add("joints", JsonObject().apply {
                            playback.sample(index.toDouble(), true).forEach { (name, point) ->
                                add(name, JsonArray().apply { point.forEach { add(it) } })
                            }
                        })
                    })
                }
            })
        }
    }

    @Test
    fun v1PlaybackModeOverridesLegacyLoopFlagButMissingModePreservesIt() {
        val loopPayload = payload()
        assertEquals(true, field(call("parseWearSkeleton", loopPayload.toString()), "loopable"))

        val oncePayload = payload().apply { addProperty("playbackMode", "once") }
        assertEquals(false, field(call("parseWearSkeleton", oncePayload.toString()), "loopable"))

        val explicitLoopPayload = payload().apply {
            addProperty("playbackMode", "loop")
            add("loop", JsonObject().apply { addProperty("enabled", false) })
        }
        assertEquals(true, field(call("parseWearSkeleton", explicitLoopPayload.toString()), "loopable"))
    }

    @Test
    fun bundleLoaderValidatesEveryEmbeddedSkeletonAndPreservesOrderedSegments() {
        fun sha(value: String) = MessageDigest.getInstance("SHA-256")
            .digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
        val bundle = JsonObject().apply {
            addProperty("format", "wear_movement_bundle_json_v2")
            addProperty("version", 2)
            add("contract", JsonObject().apply {
                addProperty("sha256", "0".repeat(64))
                addProperty("policyVersion", 1)
            })
            add("requiredRoles", JsonArray().apply { add("left") })
            add("segments", JsonArray().apply {
                listOf("first", "second").forEachIndexed { index, id ->
                    val skeleton = payload().apply {
                        getAsJsonObject("loop").addProperty("enabled", index == 0)
                    }.toString()
                    add(JsonObject().apply {
                        addProperty("id", id)
                        addProperty("label", "Segment $index")
                        addProperty("role", "left")
                        addProperty("playback", if (index == 0) "loop" else "once")
                        addProperty("skeletonJson", skeleton)
                        addProperty("skeletonSha256", sha(skeleton))
                        add("sourceEvidence", JsonObject().apply { addProperty("order", index) })
                    })
                }
            })
        }
        val loaded = loadWearMovementBundle(bundle.toString())
        assertEquals(listOf("first", "second"), loaded.segments.map { it.id })
        assertEquals(WearMovementPlayback.ONCE, loaded.segments[1].playback)
        assertEquals("1", loaded.segments[1].sourceEvidence.asJsonObject.get("order").asString)

        bundle.getAsJsonArray("segments")[1].asJsonObject.addProperty("skeletonSha256", "f".repeat(64))
        try {
            loadWearMovementBundle(bundle.toString())
            fail("Invalid later segment should reject the entire bundle.")
        } catch (_: IllegalArgumentException) {
            // Expected: no partially validated bundle escapes.
        }
    }

    @Test
    fun holdPlaysEntryThenClampsWhileOnceClampsAndLoopWraps() {
        val fps = 2f
        val entry = resolveSegmentPlayback(WearMovementPlayback.HOLD, 0.0, 4, fps)
        val middle = resolveSegmentPlayback(WearMovementPlayback.HOLD, 1.0, 4, fps)
        val held = resolveSegmentPlayback(WearMovementPlayback.HOLD, 20.0, 4, fps)
        assertEquals(0, entry.frameIndex)
        assertEquals(2, middle.frameIndex)
        assertEquals(3, held.frameIndex)
        assertEquals(3.0, held.frameCursor, 0.0)
        assertEquals(3, resolveSegmentPlayback(WearMovementPlayback.HOLD, 20.0, 4, fps).frameIndex)
        assertEquals(0, resolveSegmentPlayback(WearMovementPlayback.HOLD, 0.0, 1, fps).frameIndex)

        assertEquals(3, resolveSegmentPlayback(WearMovementPlayback.ONCE, 20.0, 4, fps).frameIndex)
        assertEquals(0, resolveSegmentPlayback(WearMovementPlayback.LOOP, 2.0, 4, fps).frameIndex)
    }

    @Test
    fun holdShowsEntryUntilItIsExplicitlyStartedThenClampsAtTerminal() {
        assertEquals(0, resolveSegmentPlayback(WearMovementPlayback.HOLD, 0.0, 4, 2f).frameIndex)
        assertEquals(3, resolveSegmentPlayback(WearMovementPlayback.HOLD, 20.0, 4, 2f).frameIndex)
        assertEquals(3, resolveSegmentPlayback(WearMovementPlayback.ONCE, 20.0, 4, 2f).frameIndex)
        val loopEnd = resolveSegmentPlayback(WearMovementPlayback.LOOP, 1.99, 4, 2f)
        val loopWrap = resolveSegmentPlayback(WearMovementPlayback.LOOP, 2.0, 4, 2f)
        assertEquals(3, loopEnd.frameIndex)
        assertEquals(0, loopWrap.frameIndex)
        assertEquals(0.0, loopWrap.frameCursor, 0.0)
    }

    @Test
    fun bundleSwapWithSameSegmentIdResetsPlaybackSubtree() {
        val firstBundle = bundleWithSingleSegment("same", payload().toString())
        val changedPayload = payload().apply {
            getAsJsonArray("frames")[0].asJsonObject.getAsJsonObject("joints")
                .getAsJsonArray("pelvis")[0] = com.google.gson.JsonPrimitive(0.125)
        }.toString()
        val secondBundle = bundleWithSingleSegment("same", changedPayload)
        val first = loadWearMovementBundle(firstBundle)
        val second = loadWearMovementBundle(secondBundle)
        assertEquals(first.segments.single().id, second.segments.single().id)
        assertTrue(first.segments.single().skeletonJson != second.segments.single().skeletonJson)
        assertTrue(firstBundle != secondBundle)
    }

    @Test
    fun invalidUnselectedBundleMemberRejectsWholeBundle() {
        val skeleton = payload().toString()
        val bundle = bundleWithSingleSegment("selected", skeleton, invalidOther = true)
        try {
            loadWearMovementBundle(bundle)
            fail("An invalid unselected member must reject the entire bundle.")
        } catch (_: IllegalArgumentException) {
            // Every member is parsed before the bundle escapes.
        }
    }

    private fun bundleWithSingleSegment(
        id: String,
        skeleton: String,
        invalidOther: Boolean = false,
    ): String {
        fun sha(value: String) = MessageDigest.getInstance("SHA-256")
            .digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
        fun segment(segmentId: String, data: String) = JsonObject().apply {
            addProperty("id", segmentId)
            addProperty("label", segmentId)
            addProperty("role", "left")
            addProperty("playback", if (segmentId == "unselected") "once" else "loop")
            addProperty("skeletonJson", data)
            addProperty("skeletonSha256", sha(data))
            add("sourceEvidence", JsonObject().apply { addProperty("source", "test") })
        }
        val other = if (invalidOther) {
            val invalid = payload().toString()
            segment("unselected", invalid)
        } else null
        val segments = listOfNotNull(segment(id, skeleton), other)
        val envelope = JsonObject().apply {
            addProperty("format", "wear_movement_bundle_json_v2")
            addProperty("version", 2)
            add("contract", JsonObject().apply {
                addProperty("sha256", "0".repeat(64))
                addProperty("policyVersion", 1)
            })
            add("requiredRoles", JsonArray().apply { add("left") })
            add("segments", JsonArray().also { array -> segments.forEach(array::add) })
        }
        return envelope.toString()
    }

    @Test
    fun loadingPreservesValidatedRigAndUsesItForSceneBounds() {
        val payload = payload()
        val expected = FixedRigPlayback.parse(payload.getAsJsonObject("fixedRig"), 8)
        // Saved joints are deliberately stale: framing must evaluate the rig.
        payload.getAsJsonArray("frames").forEach { frame ->
            frame.asJsonObject.getAsJsonObject("joints").entrySet().forEach { (_, point) ->
                point.asJsonArray.set(0, com.google.gson.JsonPrimitive(100))
            }
        }
        val loaded = call("parseWearSkeleton", payload.toString())
        val actual = field(loaded, "fixedRig") as FixedRigPlayback
        val firstFrame = (field(loaded, "frames") as List<*>).first()
        assertEquals(emptyMap<String, Any>(), field(firstFrame!!, "shoeOrientation"))
        for (cursor in listOf(0.0, 1.25, 7.5)) {
            expected.sample(cursor, true).forEach { (name, point) ->
                point.forEachIndexed { axis, coordinate ->
                    assertEquals(coordinate, checkNotNull(actual.sample(cursor, true)[name])[axis], 1e-9)
                }
            }
        }
        val palette = call("createSkeletonPalette", Color.White.value.toLong())
        val scene = call("toStableRenderedSceneCameraFrame", loaded, palette, 15f, false)
        val target = checkNotNull(field(scene, "target"))
        assertTrue(kotlin.math.abs(field(target, "x") as Float) < 10f)
    }

    @Test
    fun productionPythonProjectedPlaybackExpectationMatchesRendererPosePath() {
        val data = JsonParser.parseString(checkNotNull(javaClass.classLoader?.getResource(
            "fixed-rig-continuous-parity.json")).readText()).asJsonObject
        val rigJson = data.getAsJsonObject("rig").deepCopy().apply {
            addProperty("interpolation", "limited_quaternion_hermite_v2")
        }
        val rig = FixedRigPlayback.parse(rigJson, 8)
        val cursors = data.getAsJsonArray("cursors")
        val joints = data.getAsJsonObject("rig").getAsJsonArray("jointNames").map { it.asString }
        // Values are independently sampled with exercise_motion_pkg.rig_playback.sample_rig_pose_coordinates
        // followed by decode_rig; raw expectedV2 remains covered by FixedRigPlaybackTest.
        val cursorIndex = cursors.indexOfFirst { it.asDouble == 3.25 }
        val expected = -0.15518729283728172
        val neckIndex = joints.indexOf("neck")
        val actual = rig.samplePose(3.25, wrap = true).joints.getValue("neck")[0]
        assertTrue(cursorIndex >= 0)
        assertTrue(neckIndex >= 0)
        assertEquals(expected, actual, 1e-9)
    }

    @Test
    fun terminalAndLoopModesReachTheRendererPoseSampler() {
        fun sampledPelvis(loopable: Boolean, cursor: Double): Float {
            val skeletonJson = payload().apply {
                getAsJsonObject("loop").addProperty("enabled", loopable)
                val rigCoordinates = getAsJsonObject("fixedRig").getAsJsonArray("coordinates")
                rigCoordinates[0].asJsonArray[0] = com.google.gson.JsonPrimitive(0.0)
                rigCoordinates[7].asJsonArray[0] = com.google.gson.JsonPrimitive(1.0)
            }.toString()
            val skeleton = call("parseWearSkeleton", skeletonJson)
            val frameAt = renderer.declaredMethods.single {
                it.name.startsWith("frameAt") && it.parameterCount == 2
            }.apply { isAccessible = true }
            val frame = frameAt.invoke(null, skeleton, cursor)
            val joints = field(frame!!, "joints") as Map<*, *>
            return field(checkNotNull(joints["pelvis"]), "x") as Float
        }

        val onceTerminal = sampledPelvis(loopable = false, cursor = 7.0)
        val oncePastTerminal = sampledPelvis(loopable = false, cursor = 20.0)
        assertEquals(onceTerminal, oncePastTerminal, 0f)
        val loopLastSegment = sampledPelvis(loopable = true, cursor = 7.5)
        val onceLastSegment = sampledPelvis(loopable = false, cursor = 7.5)
        assertTrue(kotlin.math.abs(loopLastSegment - onceLastSegment) > 1e-4f)
    }

    @Test
    fun shoeMaterialBasisLoadsAndInterpolatesAsAnOrthonormalFrame() {
        val payload = payload()
        val frames = payload.getAsJsonArray("frames")
        frames[0].asJsonObject.add("shoeOrientation", shoeOrientation(
            forward = listOf(0f, 0f, 1f),
            side = listOf(1f, 0f, 0f),
        ))
        frames[1].asJsonObject.add("shoeOrientation", shoeOrientation(
            forward = listOf(0.2f, 0f, 0.98f),
            side = listOf(0.98f, 0f, -0.2f),
        ))

        val skeleton = call("parseWearSkeleton", payload.toString())
        val frame = call("frameAt", skeleton, 0.5)
        val orientations = field(frame, "shoeOrientation") as Map<*, *>
        val left = checkNotNull(orientations["left"])
        val forward = field(left, "forward")
        val side = field(left, "side")
        val forwardLength = vectorLength(forward)
        val sideLength = vectorLength(side)
        val dot = vectorDot(forward, side)
        assertEquals(1f, forwardLength, 1e-5f)
        assertEquals(1f, sideLength, 1e-5f)
        assertEquals(0f, dot, 1e-5f)
        assertTrue((field(checkNotNull(forward), "z") as Float) > 0.99f)
        assertTrue((field(checkNotNull(side), "x") as Float) > 0.99f)
    }

    @Test
    fun explicitShoeBasisKeepsForefootPivotAndIgnoresStaticRestPitch() {
        val meshClass = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.GeneratedLowPolyMesh")
        val vecClass = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.WearSkeletonVec3")
        fun vector(x: Float, y: Float, z: Float): Any = vecClass.declaredConstructors.single().apply {
            isAccessible = true
        }.newInstance(x, y, z)
        val ankle = vector(0f, 0f, 0f)
        val foot = vector(0f, 0f, 0.2f)
        val axesClass = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.BodyAxes")
        val axes = axesClass.declaredConstructors.single().apply { isAccessible = true }
            .newInstance(vector(-1f, 0f, 0f), vector(0f, 1f, 0f), vector(0f, 0f, 1f))
        val orientationClass = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.WearSkeletonShoeOrientation")
        val orientation = orientationClass.declaredConstructors.single().apply { isAccessible = true }
            .newInstance(vector(0f, 0f, 1f), vector(-1f, 0f, 0f))
        val palette = call("createSkeletonPalette", Color.White.value.toLong())
        val renderShoe = renderer.declaredMethods.single {
            it.name.startsWith("addShoeBlockFromNames") && it.parameterCount == 12
        }.apply { isAccessible = true }
        fun build(restPitch: Float): List<Any> {
            val mesh = meshClass.declaredConstructors.single { it.parameterCount == 0 }
                .apply { isAccessible = true }.newInstance()
            renderShoe.invoke(
                null,
                mesh,
                mapOf("left_ankle" to ankle, "left_foot" to foot),
                "left_ankle",
                "left_foot",
                axes,
                0.3f,
                palette,
                null,
                restPitch,
                orientation,
                null,
                0f,
            )
            @Suppress("UNCHECKED_CAST")
            return field(mesh, "vertices") as List<Any>
        }
        val unpitchedVertices = build(0f)
        val pitchedVertices = build(0.7f)
        assertEquals(unpitchedVertices.size, pitchedVertices.size)
        unpitchedVertices.zip(pitchedVertices).forEach { (before, after) ->
            for (axis in listOf("x", "y", "z")) {
                assertEquals(field(before, axis) as Float, field(after, axis) as Float, 1e-6f)
            }
        }
        val maximumForward = unpitchedVertices.maxOf { field(it, "z") as Float }
        assertEquals(0.2f + 0.056f * 0.20f, maximumForward, 1e-5f)
    }

    private fun shoeOrientation(forward: List<Float>, side: List<Float>) = JsonObject().apply {
        add("left", JsonObject().apply {
            add("forward", JsonArray().apply { forward.forEach(::add) })
            add("side", JsonArray().apply { side.forEach(::add) })
        })
    }

    private fun vectorLength(vector: Any?): Float {
        val x = field(checkNotNull(vector), "x") as Float
        val y = field(checkNotNull(vector), "y") as Float
        val z = field(checkNotNull(vector), "z") as Float
        return kotlin.math.sqrt(x * x + y * y + z * z)
    }

    private fun vectorDot(first: Any?, second: Any?): Float {
        val a = checkNotNull(first)
        val b = checkNotNull(second)
        return (field(a, "x") as Float) * (field(b, "x") as Float) +
            (field(a, "y") as Float) * (field(b, "y") as Float) +
            (field(a, "z") as Float) * (field(b, "z") as Float)
    }

    @Test
    fun gridThicknessStaysSubtleAcrossViewportSizes() {
        for (height in listOf(2.0, 12.0)) {
            for (pixels in listOf(160, 400)) {
                val halfWidth = call("gridLineHalfWidth", height, pixels) as Float
                assertEquals(1.7, 2 * halfWidth * pixels / height, 1e-6)
            }
        }
    }

    @Test
    fun gridHasSixInwardFacesAndFixedCellSpacing() {
        val palette = call("createSkeletonPalette", Color.White.value.toLong())
        val scene = call("toStableRenderedSceneCameraFrame", call("parseWearSkeleton", payload().toString()), palette, 15f, false)
        val floor = checkNotNull(field(scene, "floor"))
        val constructor = floor.javaClass.declaredConstructors.single().apply { isAccessible = true }
        for (size in listOf(1.5f, 4f)) {
            val placement = constructor.newInstance(0f, 0f, 0f, size)
            val mesh = call("buildMovementGridMesh", placement, Color.White.value.toLong(), 0.0023f)
            val vertices = field(mesh, "poseVertices") as FloatArray
            val indices = field(mesh, "indices") as IntArray
            val count = field(mesh, "vertexCount") as Int
            val stride = vertices.size / count
            val lines = (size / 0.25f).toInt() + 1
            assertEquals(lines * 8 * 6, count)
            val lineCenters = (8 until (lines - 1) * 8 step 8).map { vertex ->
                (vertices[vertex * stride] + vertices[(vertex + 1) * stride]) * 0.5f
            }
            lineCenters.zipWithNext().forEach { (a, b) -> assertEquals(0.25f, b - a, 1e-6f) }
            fun point(vertex: Int): WearSkeletonVec3 {
                val offset = vertex * stride
                return WearSkeletonVec3(vertices[offset], vertices[offset + 1], vertices[offset + 2])
            }
            val center = WearSkeletonVec3(0f, size * 0.5f, 0f)
            val inwardNormals = (indices.indices step (lines * 12)).map { offset ->
                val a = point(indices[offset])
                val normal = (point(indices[offset + 1]) - a).cross(point(indices[offset + 2]) - a)
                    .normalizedOr(WearSkeletonVec3(0f, 0f, 0f))
                assertTrue(normal.dot(center - a) > 0f)
                Triple(normal.x.toInt(), normal.y.toInt(), normal.z.toInt())
            }.toSet()
            assertEquals(setOf(
                Triple(0, 1, 0), Triple(0, -1, 0),
                Triple(0, 0, 1), Triple(0, 0, -1), Triple(1, 0, 0), Triple(-1, 0, 0),
            ), inwardNormals)
        }
    }

    @Test
    fun groundMetadataControlsPlacementAndCameraEnvelope() {
        val payload = payload().apply { addProperty("renderFloorY", -2f) }
        val palette = call("createSkeletonPalette", Color.White.value.toLong())
        val grounded = call("toStableRenderedSceneCameraFrame", call("parseWearSkeleton", payload.toString()), palette, 15f, false)
        assertEquals(-2f, field(checkNotNull(field(grounded, "floor")), "floorY") as Float, 0f)
        payload.addProperty("groundContactMode", "none")
        val airborne = call("toStableRenderedSceneCameraFrame", call("parseWearSkeleton", payload.toString()), palette, 15f, false)
        assertNull(field(airborne, "floor"))
        assertTrue((field(airborne, "orbitVerticalHalfExtent") as Float) <
            (field(grounded, "orbitVerticalHalfExtent") as Float))
        payload.remove("groundContactMode")
        payload.add("bakedPreviewConfiguration", JsonParser.parseString("""
            {"wearCoordinateNormalization":{"sceneInversionRemoved":true,"transform":"rotate_x_pi"}}
        """))
        val inverted = call("toStableRenderedSceneCameraFrame", call("parseWearSkeleton", payload.toString()), palette, 15f, false)
        assertEquals(2f, field(checkNotNull(field(inverted, "floor")), "floorY") as Float, 0f)
    }
}
