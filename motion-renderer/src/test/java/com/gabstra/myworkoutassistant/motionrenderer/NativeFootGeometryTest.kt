package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class NativeFootGeometryTest {
    private fun fixture() = JsonParser.parseString(
        checkNotNull(javaClass.classLoader?.getResource("native_foot_geometry_v1.json")).readText()
    ).asJsonObject

    private fun payloadRoot(geometryKey: String = "reference") = fixture().let { fixture ->
        JsonParser.parseString("{}").asJsonObject.apply {
            add("nativeFootGeometry", fixture.getAsJsonObject(geometryKey))
        }
    }

    @Test
    fun parsesNativeGeometryWithoutChangingLocalMarkers() {
        val source = fixture()
        val root = payloadRoot()
        val expected = source.getAsJsonObject("reference").getAsJsonObject("sides")
            .getAsJsonObject("left")
        val parsed = checkNotNull(parseNativeFootGeometry(root))
        assertEquals(0.134302f, parsed.left.ankleToFootJointLengthMeters, 1e-7f)
        assertEquals(expected.getAsJsonArray("heelFromAnkleLocalMeters")[0].asFloat,
            parsed.left.heelFromAnkleLocalMeters.x, 1e-7f)
        assertEquals(expected.getAsJsonArray("toeFromAnkleLocalMeters")[0].asFloat,
            parsed.left.toeFromAnkleLocalMeters.x, 1e-7f)
        assertEquals(parsed.left, parsed.right)
    }

    @Test
    fun absentGeometryKeepsLegacyPayloadPath() {
        assertNull(parseNativeFootGeometry(JsonParser.parseString("{}").asJsonObject))
    }

    @Test
    fun malformedRecognizedGeometryIsRejected() {
        val root = payloadRoot()
        root.getAsJsonObject("nativeFootGeometry").getAsJsonObject("sides")
            .getAsJsonObject("left").add("toeFromAnkleLocalMeters", JsonParser.parseString("[0.1, 0.2]"))
        assertThrows(IllegalArgumentException::class.java) { parseNativeFootGeometry(root) }
    }

    @Test
    fun nativeShoeVerticesStayRigidUnderRotationMirrorAndRetargetScale() {
        val fixture = fixture()
        val parsed = checkNotNull(parseNativeFootGeometry(payloadRoot()))
        val reference = fixture.getAsJsonObject("neutralCase")
        fun vec(array: com.google.gson.JsonArray) = WearSkeletonVec3(
            array[0].asFloat, array[1].asFloat, array[2].asFloat)
        val baseAnkle = vec(reference.getAsJsonArray("ankle"))
        val baseFoot = vec(reference.getAsJsonArray("footJoint"))
        val baseSide = vec(reference.getAsJsonArray("sideAxis"))
        val base = nativeFootShoeVertices(baseAnkle, baseFoot, baseSide, baseSide, parsed.left, .2f)
        val basePoints = base.rings.flatten() + base.rearTip + base.toeTip
        assertEquals(26, basePoints.size)

        val cases = fixture.getAsJsonArray("rigidCases")
        for (caseElement in cases) {
            val case = caseElement.asJsonObject
            val rotation = case.getAsJsonArray("rotationMatrix").map { row ->
                row.asJsonArray.map { it.asDouble }
            }
            val translation = vec(case.getAsJsonArray("translation"))
            val scale = case.get("scale").asFloat
            fun transform(point: WearSkeletonVec3): WearSkeletonVec3 = WearSkeletonVec3(
                (rotation[0][0] * point.x + rotation[0][1] * point.y + rotation[0][2] * point.z).toFloat() * scale + translation.x,
                (rotation[1][0] * point.x + rotation[1][1] * point.y + rotation[1][2] * point.z).toFloat() * scale + translation.y,
                (rotation[2][0] * point.x + rotation[2][1] * point.y + rotation[2][2] * point.z).toFloat() * scale + translation.z,
            )
            val determinant = (
                rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1]) -
                    rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0]) +
                    rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0]))
            var side = transform(baseSide) - translation
            if (determinant < 0.0) side = side * -1f
            val posed = nativeFootShoeVertices(
                transform(baseAnkle), transform(baseFoot), side, side,
                parsed.left, .2f * scale)
            val posedPoints = posed.rings.flatten() + posed.rearTip + posed.toeTip
            val pointCount = if (determinant < 0.0) basePoints.size - 2 else basePoints.size
            basePoints.take(pointCount).map(::transform).forEachIndexed { index, expected ->
                assertTrue("${case.get("name").asString} vertex $index", posedPoints.any { actual ->
                    (expected - actual).length() <= 2e-6f
                })
            }
            assertEquals((posed.rings.first()[5] + posed.rings.first()[6]) * 0.5f,
                posed.rearTip)
            assertEquals((posed.rings.last()[5] + posed.rings.last()[6]) * 0.5f,
                posed.toeTip)
        }
    }

    @Test
    fun profileV2WidthMatchesSharedPhysicalMeshAndContactBinding() {
        val root = JsonParser.parseString(
            checkNotNull(javaClass.classLoader?.getResource("native_foot_profile_v2_binding.json")).readText()
        ).asJsonObject
        val geometry = checkNotNull(parseNativeFootGeometry(root))
        val sample = root.getAsJsonObject("sample")
        fun vec(array: com.google.gson.JsonArray) = WearSkeletonVec3(
            array[0].asFloat, array[1].asFloat, array[2].asFloat)
        val ankle = vec(sample.getAsJsonArray("ankle"))
        val direction = vec(sample.getAsJsonArray("direction"))
        val side = vec(sample.getAsJsonArray("sideAxis"))
        val boneLength = sample.get("boneLengthMeters").asFloat
        val mesh = nativeFootShoeVertices(
            ankle, ankle + direction * boneLength, side, side, geometry.right,
            sample.get("footScaleMeters").asFloat,
        )
        val points = mesh.rings.flatten() + listOf(mesh.rearTip, mesh.toeTip)
        val expected = sample.getAsJsonArray("expectedVertices").map { vec(it.asJsonArray) }
        assertEquals(expected.size, points.size)
        expected.forEachIndexed { index, wanted ->
            assertEquals("profile v2 vertex $index x", wanted.x, points[index].x, 2e-6f)
            assertEquals("profile v2 vertex $index y", wanted.y, points[index].y, 2e-6f)
            assertEquals("profile v2 vertex $index z", wanted.z, points[index].z, 2e-6f)
        }

        val triangle = nativeShoeTriangles[sample.get("triangleIndex").asInt]
        val barycentric = sample.getAsJsonArray("barycentric").map { it.asDouble }
        val material = WearSkeletonVec3(
            triangle.indices.sumOf { barycentric[it] * points[triangle[it]].x }.toFloat(),
            triangle.indices.sumOf { barycentric[it] * points[triangle[it]].y }.toFloat(),
            triangle.indices.sumOf { barycentric[it] * points[triangle[it]].z }.toFloat(),
        )
        val forward = (ankle + direction * boneLength - ankle).normalizedOr(side)
        val lateral = (side - forward * side.dot(forward)).normalizedOr(side)
        val up = lateral.cross(forward)
        val local = doubleArrayOf(
            material.dot(forward).toDouble(),
            material.dot(lateral).toDouble(),
            material.dot(up).toDouble(),
        )
        val expectedLocal = sample.getAsJsonArray("materialOffsetLocalMeters").map { it.asDouble }
        for (axis in 0..2) {
            assertEquals("profile v2 material offset axis $axis", expectedLocal[axis], local[axis], 2e-5)
        }
    }

    @Test
    fun profileV3ShapeMatchesSharedPhysicalMesh() {
        val root = JsonParser.parseString(
            checkNotNull(javaClass.classLoader?.getResource("native_foot_profile_v3_binding.json")).readText()
        ).asJsonObject
        val geometry = checkNotNull(parseNativeFootGeometry(root))
        val sample = root.getAsJsonObject("sample")
        fun vec(array: com.google.gson.JsonArray) = WearSkeletonVec3(
            array[0].asFloat, array[1].asFloat, array[2].asFloat)
        val ankle = vec(sample.getAsJsonArray("ankle"))
        val direction = vec(sample.getAsJsonArray("direction"))
        val side = vec(sample.getAsJsonArray("sideAxis"))
        val boneLength = sample.get("boneLengthMeters").asFloat
        val mesh = nativeFootShoeVertices(
            ankle, ankle + direction * boneLength, side, side, geometry.right,
            sample.get("footScaleMeters").asFloat,
        )
        val points = mesh.rings.flatten() + listOf(mesh.rearTip, mesh.toeTip)
        val expected = sample.getAsJsonArray("expectedVertices").map { vec(it.asJsonArray) }
        assertEquals(expected.size, points.size)
        expected.forEachIndexed { index, wanted ->
            assertEquals("profile v3 vertex $index x", wanted.x, points[index].x, 2e-6f)
            assertEquals("profile v3 vertex $index y", wanted.y, points[index].y, 2e-6f)
            assertEquals("profile v3 vertex $index z", wanted.z, points[index].z, 2e-6f)
        }
        // Contact vertices 5/6 of each section keep their v2 sole positions.
        val v2 = JsonParser.parseString(
            checkNotNull(javaClass.classLoader?.getResource("native_foot_profile_v2_binding.json")).readText()
        ).asJsonObject
        val v2Geometry = checkNotNull(parseNativeFootGeometry(v2))
        val v2Mesh = nativeFootShoeVertices(
            ankle, ankle + direction * boneLength, side, side, v2Geometry.right,
            sample.get("footScaleMeters").asFloat,
        )
        for (index in listOf(5, 6, 13, 14, 21, 22)) {
            val v3Point = if (index < 24) mesh.rings[index / 8][index % 8] else mesh.rearTip
            val v2Point = if (index < 24) v2Mesh.rings[index / 8][index % 8] else v2Mesh.rearTip
            assertEquals("contact vertex $index x", v2Point.x, v3Point.x, 1e-7f)
            assertEquals("contact vertex $index y", v2Point.y, v3Point.y, 1e-7f)
            assertEquals("contact vertex $index z", v2Point.z, v3Point.z, 1e-7f)
        }
    }

    @Test
    fun profileV2DisplayShellMatchesApprovedShapeWithoutMigratingPhysicalMesh() {
        val root = JsonParser.parseString(
            checkNotNull(javaClass.classLoader?.getResource("native_foot_profile_v2_binding.json")).readText()
        ).asJsonObject
        val v2Geometry = checkNotNull(parseNativeFootGeometry(root))
        val sample = root.getAsJsonObject("sample")
        fun vec(array: com.google.gson.JsonArray) = WearSkeletonVec3(
            array[0].asFloat, array[1].asFloat, array[2].asFloat)
        val ankle = vec(sample.getAsJsonArray("ankle"))
        val direction = vec(sample.getAsJsonArray("direction"))
        val side = vec(sample.getAsJsonArray("sideAxis"))
        val boneLength = sample.get("boneLengthMeters").asFloat
        val foot = ankle + direction * boneLength
        val footScale = sample.get("footScaleMeters").asFloat
        val profile = checkNotNull(v2Geometry.right.footProfile)
        assertEquals(2, profile.version)
        val v4Geometry = v2Geometry.copy(
            right = v2Geometry.right.copy(footProfile = profile.copy(version = 4)),
        )
        val v2Mesh = nativeFootShoeVertices(ankle, foot, side, side, v2Geometry.right, footScale)
        val v4Mesh = nativeFootShoeVertices(ankle, foot, side, side, v4Geometry.right, footScale)
        // The stored v2 profile keeps its physical dorsal cage; only the sole
        // contact (indices 5/6 of every ring) is shared with the v4 cage.
        var physicalDiff = 0f
        for (ringIndex in v2Mesh.rings.indices) {
            for (corner in 0 until 8) {
                val old = v2Mesh.rings[ringIndex][corner]
                val upgraded = v4Mesh.rings[ringIndex][corner]
                physicalDiff = maxOf(physicalDiff, maxOf(
                    kotlin.math.abs(old.x - upgraded.x),
                    kotlin.math.abs(old.y - upgraded.y),
                    kotlin.math.abs(old.z - upgraded.z)))
                if (corner == 5 || corner == 6) {
                    assertEquals(old.x, upgraded.x, 1e-7f)
                    assertEquals(old.y, upgraded.y, 1e-7f)
                    assertEquals(old.z, upgraded.z, 1e-7f)
                }
            }
        }
        assertTrue(physicalDiff > 1e-3f)
        val halfWidth = (boneLength / v2Geometry.right.ankleToFootJointLengthMeters) *
            0.5f * profile.widthMeters
        val ankleRadius = 0.023812467595699154f
        val v2Shell = nativeFootShellVertices(
            v2Mesh, ankle, foot, side, side, halfWidth, ankleRadius,
            displayFootProfileVersion(profile) >= DISPLAY_FOOT_PROFILE_VERSION)
        val v4Shell = nativeFootShellVertices(
            v4Mesh, ankle, foot, side, side, halfWidth, ankleRadius,
            displayFootProfileVersion(v4Geometry.right.footProfile) >= DISPLAY_FOOT_PROFILE_VERSION)
        assertEquals(v2Shell.rings.size, v4Shell.rings.size)
        v2Shell.rings.forEachIndexed { ringIndex, ring ->
            ring.forEachIndexed { corner, point ->
                val upgraded = v4Shell.rings[ringIndex][corner]
                assertEquals("display shell $ringIndex/$corner x", point.x, upgraded.x, 1e-6f)
                assertEquals("display shell $ringIndex/$corner y", point.y, upgraded.y, 1e-6f)
                assertEquals("display shell $ringIndex/$corner z", point.z, upgraded.z, 1e-6f)
            }
        }
    }

    @Test
    fun profilelessGeometryUsesApprovedDisplayShellWithoutChangingPhysicalCage() {
        val geometry = checkNotNull(parseNativeFootGeometry(payloadRoot()))
        assertNull(geometry.left.footProfile)
        assertEquals(DISPLAY_FOOT_PROFILE_VERSION, displayFootProfileVersion(geometry.left.footProfile))
        assertEquals(0, displayFootProfileVersion(WearNativeFootProfile(version = 0, widthMeters = .1f)))
        val case = fixture().getAsJsonObject("neutralCase")
        fun vec(name: String) = case.getAsJsonArray(name).let { array ->
            WearSkeletonVec3(array[0].asFloat, array[1].asFloat, array[2].asFloat)
        }
        val ankle = vec("ankle")
        val foot = vec("footJoint")
        val side = vec("sideAxis")
        val footScale = case.get("scale").asFloat
        // The physical legacy cage is unchanged: no profile is invented and
        // the authoritative 26 vertices stay the contact/material authority.
        val physical = nativeFootShoeVertices(ankle, foot, side, side, geometry.left, footScale)
        assertEquals(3, physical.rings.size)
        val boneLength = (foot - ankle).length()
        val halfWidth = maxOf(boneLength * .26f, footScale * .15f)
        val shell = nativeFootShellVertices(
            physical, ankle, foot, side, side, halfWidth, 0f,
            displayFootProfileVersion(geometry.left.footProfile) >= DISPLAY_FOOT_PROFILE_VERSION,
        )
        // Approved display stations, not the legacy Catmull shell.
        assertTrue(shell.rings.size in 8..11)
        assertEquals(12, shell.rings.first().size)
        // Every measured physical sole contact point lies on the displayed
        // sole polyline, so the visible contact matches the physical contact.
        val displayContact = shell.rings.flatMap { listOf(it[5], it[6]) }
        for (ringIndex in physical.rings.indices) {
            for (corner in listOf(5, 6)) {
                val nearest = displayContact.minOf { (it - physical.rings[ringIndex][corner]).length() }
                assertEquals(0f, nearest, 1e-6f)
            }
        }
    }

    @Test
    fun displayShellStaysBoundedAcrossHorizontalShoeUp() {
        val geometry = checkNotNull(parseNativeFootGeometry(payloadRoot())).left
        val sample = fixture().getAsJsonObject("neutralCase")
        fun vec(name: String) = sample.getAsJsonArray(name).let {
            WearSkeletonVec3(it[0].asFloat, it[1].asFloat, it[2].asFloat)
        }
        val ankle = vec("ankle")
        val foot = vec("footJoint")
        val side = vec("sideAxis")
        val scale = sample.get("scale").asFloat
        val cage = nativeFootShoeVertices(ankle, foot, side, side, geometry, scale)
        val heel = (cage.rings[0][5] + cage.rings[0][6]) * .5f
        val toe = (cage.rings[2][5] + cage.rings[2][6]) * .5f
        val forward = (toe - heel).normalizedOr(WearSkeletonVec3(0f, 0f, 1f))
        val lateral = (side - forward * side.dot(forward)).normalizedOr(side)
        val up = lateral.cross(forward).normalizedOr(WearSkeletonVec3(0f, 1f, 0f))
        val halfWidth = maxOf((foot - ankle).length() * .26f, scale * .15f)
        for (height in listOf(1f, .0001f, -.0001f, -1f)) {
            val target = WearSkeletonVec3(kotlin.math.sqrt(1f - height * height), height, 0f)
            val cross = up.cross(target)
            val cosine = up.dot(target)
            // The inverted case is exactly antipodal for the neutral fixture.
            // Use a half-turn about its orthogonal forward axis there rather
            // than dividing Rodrigues' vector form by zero.
            fun rotate(value: WearSkeletonVec3): WearSkeletonVec3 =
                if (cosine < -1f + 1e-6f) {
                    forward * (2f * forward.dot(value)) - value
                } else {
                    value + cross.cross(value) +
                        cross.cross(cross.cross(value)) * (1f / (1f + cosine))
                }
            val rotatedAnkle = rotate(ankle)
            val rotatedFoot = rotate(foot)
            val rotatedSide = rotate(side)
            val physical = nativeFootShoeVertices(
                rotatedAnkle, rotatedFoot, rotatedSide, rotatedSide, geometry, scale)
            val shell = nativeFootShellVertices(
                physical, rotatedAnkle, rotatedFoot, rotatedSide, rotatedSide, halfWidth, 0f, true)
            val contacts = physical.rings.flatMap { listOf(it[5], it[6]) }
            val extent = physical.rings.flatten().maxOf { (it - rotatedAnkle).length() }
            for (point in shell.rings.flatten()) {
                assertTrue("display spike at up.y=$height", (point - rotatedAnkle).length() < extent * 2f)
                if (height > 0f) {
                    assertTrue(point.y >= contacts.minOf { it.y } - 1e-6f)
                }
            }
            val displayedContacts = shell.rings.flatMap { listOf(it[5], it[6]) }
            for (point in contacts) {
                assertEquals(0f, displayedContacts.minOf { (it - point).length() }, 1e-6f)
            }
        }
    }

    @Test
    fun nonzeroMarkerOffsetsRetargetWithAxialTwistAndMatchFullMeshFloor() {
        val fixture = fixture()
        val geometry = checkNotNull(parseNativeFootGeometry(payloadRoot("twistedRetargetGeometry")))
        val case = fixture.getAsJsonObject("twistedRetargetCase")
        val expected = case.getAsJsonObject("expected")
        fun vec(name: String) = case.getAsJsonArray(name).let { array ->
            WearSkeletonVec3(array[0].asFloat, array[1].asFloat, array[2].asFloat)
        }
        val ankle = vec("ankle")
        val foot = vec("footJoint")
        val side = vec("sideAxis")
        val result = nativeFootShoeVertices(ankle, foot, side, side, geometry.left, .25f)
        val points = result.rings.flatten() + result.rearTip + result.toeTip
        assertEquals(26, points.size)
        assertEquals(expected.get("meshMinY").asFloat, points.minOf { it.y }, 1e-7f)

        val forward = (foot - ankle).normalizedOr(WearSkeletonVec3(1f, 0f, 0f))
        val lateral = (side - forward * side.dot(forward)).normalizedOr(side)
        val up = lateral.cross(forward)
        val factor = (foot - ankle).length() / geometry.left.ankleToFootJointLengthMeters
        fun expectedMarker(key: String): WearSkeletonVec3 {
            val marker = expected.getAsJsonArray(key)
            return WearSkeletonVec3(marker[0].asFloat, marker[1].asFloat, marker[2].asFloat)
        }
        listOf(
            expectedMarker("heel") to geometry.left.heelFromAnkleLocalMeters,
            expectedMarker("toe") to geometry.left.toeFromAnkleLocalMeters,
        ).forEach { (wanted, local) ->
            val actual = ankle + forward * (local.x * factor) + lateral * (local.y * factor) + up * (local.z * factor)
            assertEquals(wanted.x, actual.x, 1e-7f)
            assertEquals(wanted.y, actual.y, 1e-7f)
            assertEquals(wanted.z, actual.z, 1e-7f)
        }
        assertEquals(foot, ankle + forward * (geometry.left.ankleToFootJointLengthMeters * factor))
    }
}
