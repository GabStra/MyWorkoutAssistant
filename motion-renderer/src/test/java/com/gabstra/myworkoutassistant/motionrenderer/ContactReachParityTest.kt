package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import kotlin.math.sqrt

class ContactReachParityTest {
    private fun fixture(name: String = "fixed-rig-reach-repair-parity.json"): JsonObject = JsonParser.parseString(
        checkNotNull(javaClass.classLoader?.getResource(
            name,
        )).readText(),
    ).asJsonObject

    private fun vector(row: JsonArray) = row.map { it.asDouble }.toDoubleArray()

    @Test
    fun retainedSubToleranceRepairPreservesPythonPoseAndRejectsLargeOverReach() {
        val data = fixture().getAsJsonObject("repair")
        fun input(name: String) = vector(data.getAsJsonArray(name)[0].asJsonArray)
        val hip = input("hip")
        val ankle = input("ankle")
        fun solve(target: DoubleArray) = solveInterpolatedContactLeg(
            hip, input("knee"), input("sourceAnkle"), target, input("foot"), input("pivot"),
            data.get("thigh").asDouble, data.get("shin").asDouble, "right", input("sideAxis"),
        )
        val solved = solve(ankle)
        val expected = data.getAsJsonArray("repaired")
        listOf(solved.knee, solved.ankle, solved.foot, checkNotNull(solved.sideAxis))
            .forEachIndexed { index, actual ->
                assertArrayEquals(vector(expected[index].asJsonArray[0].asJsonArray), actual, 1e-9)
            }
        val delta = DoubleArray(3) { ankle[it] - hip[it] }
        val distance = sqrt(delta.sumOf { it * it })
        val tooFar = DoubleArray(3) { ankle[it] + delta[it] * .004 / distance }
        assertThrows(IllegalArgumentException::class.java) { solve(tooFar) }
        val tooClose = hip.copyOf()
        assertThrows(IllegalArgumentException::class.java) { solve(tooClose) }
    }

    @Test
    fun retainedProductionKeysContactTransitionAndSeamMatchPython() {
        assertProductionSamples(fixture())
    }

    @Test
    fun conditionedProductionDenseReachTransitionAndSeamMatchPython() {
        assertProductionSamples(fixture("fixed-rig-conditioned-reach-parity.json"))
    }

    @Test
    fun continuousContactExactRetainedCandidateMatchesPython() {
        val path = System.getenv("MOTION_CONTINUOUS_CONTACT_FIXTURE")
        org.junit.Assume.assumeNotNull(path)
        val data = JsonParser.parseString(java.io.File(checkNotNull(path)).readText()).asJsonObject
        assertEquals("continuous",
            data.getAsJsonObject("rig").getAsJsonObject("contactFootTracks")
                .get("projectionMode").asString)
        assertProductionSamples(data)
    }

    private fun assertProductionSamples(data: JsonObject) {
        val rig = FixedRigPlayback.parse(
            data.getAsJsonObject("rig"), data.get("frameCount").asInt,
            checkNotNull(parseNativeFootGeometry(data)),
        )
        data.getAsJsonArray("cursors").forEachIndexed { sample, cursor ->
            val pose = rig.samplePose(cursor.asDouble, wrap = true)
            val expected = data.getAsJsonArray("expected")[sample].asJsonArray
            rig.jointNames.forEachIndexed { joint, name ->
                vector(expected[joint].asJsonArray).forEachIndexed { axis, value ->
                    assertEquals("$name axis $axis at ${cursor.asDouble}",
                        value, checkNotNull(pose.joints[name])[axis], 5e-7)
                }
            }
            for (side in listOf("left", "right")) {
                assertArrayEquals(
                    vector(data.getAsJsonObject("expectedAxes").getAsJsonArray(side)[sample].asJsonArray),
                    checkNotNull(pose.contactSideAxes["${side}_ankle->${side}_foot"]), 5e-7,
                )
            }
        }
    }
}
