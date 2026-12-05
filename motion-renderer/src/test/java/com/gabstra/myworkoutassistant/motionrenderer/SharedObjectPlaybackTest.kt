package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

class SharedObjectPlaybackTest {
    private val digest = "a".repeat(64)

    private fun fixture() = JsonParser.parseString(
        """{
          "frames":[{"sourceFrameIndex":10,"sourceTimeSec":0.4},{"sourceFrameIndex":11,"sourceTimeSec":0.6}],
          "loop":{"enabled":false},
          "sourcePoseCameraReference":{"sourcePose":{"sourceVideoSha256":"$digest"}},
          "equipmentConstraints":{"sharedObject":{
            "geometryProvenance":"inferred","inferenceBasis":"test object",
            "poses":[{"translation":[0,0,0],"quaternionXYZW":[0,0,0,1]},
                     {"translation":[1,0,0],"quaternionXYZW":[0,0,1,0]}],
            "localContacts":{"a":[1,0,0],"b":[0,0,0]},
            "materialPhaseTrack":{"version":1,"cyclic":false,
              "sourceBinding":{"sourceVideoSha256":"$digest","keys":[[10,0.4],[11,0.6]]},
              "coefficients":[[[0,0,0,0,0,0,0],[1,0,0,0,0,1,0],[0,0,0,0,0,0,-1],[0,0,0,0,0,0,1]]]
            }
          }}
        }""",
    ).asJsonObject

    private fun phase(payload: JsonObject) = payload.getAsJsonObject("equipmentConstraints")
        .getAsJsonObject("sharedObject").getAsJsonObject("materialPhaseTrack")

    @Test
    fun samplesIndependentCubicAndNormalizedRotationOnTheExposureClock() {
        val playback = checkNotNull(SharedObjectPlayback.parse(fixture()))
        val local = playback.localContacts.getValue("a")
        assertArrayEquals(doubleArrayOf(1.0, 0.0, 0.0), playback.sample(0.0, false).transformPoint(local), 1e-12)
        assertArrayEquals(
            doubleArrayOf(0.85, 0.8, 0.0),
            playback.sample(0.5, false).transformPoint(local), 1e-12,
        )
        assertArrayEquals(doubleArrayOf(0.0, 0.0, 0.0), playback.sample(1.0, false).transformPoint(local), 1e-12)
        assertThrows(IllegalArgumentException::class.java) { playback.sample(1.01, false) }
        assertThrows(IllegalArgumentException::class.java) { playback.sample(0.5, true) }
    }

    @Test
    fun rendersPoseKeysWithoutPhaseUsingShortestArcAcrossTheLoopSeam() {
        val value = fixture()
        value.getAsJsonObject("loop").addProperty("enabled", true)
        val objectData = value.getAsJsonObject("equipmentConstraints").getAsJsonObject("sharedObject")
        objectData.remove("materialPhaseTrack")
        objectData.getAsJsonArray("poses")[1].asJsonObject.add(
            "quaternionXYZW", JsonParser.parseString("[0,0,-0.8660254037844386,-0.5]"),
        )
        val playback = checkNotNull(SharedObjectPlayback.parse(value))
        val local = playback.localContacts.getValue("a")
        for (cursor in listOf(0.5, 1.5, 2.5)) {
            assertArrayEquals(
                doubleArrayOf(1.0, sqrt(3.0) / 2.0, 0.0),
                playback.sample(cursor, true).transformPoint(local), 1e-12,
            )
        }
    }

    @Test
    fun rejectsUnknownRepresentationMismatchedExposureAndDegenerateInterior() {
        val unknown = fixture().also { phase(it).addProperty("version", 3) }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(unknown) }
        val mistimed = fixture().also {
            it.getAsJsonArray("frames")[1].asJsonObject.addProperty("sourceTimeSec", 0.61)
        }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(mistimed) }
        val degenerate = fixture().also {
            phase(it).add("coefficients", JsonParser.parseString(
                "[[[0,0,0,0,0,0,0],[1,0,0,0,0,2,2],[0,0,0,0,0,-1,-3],[0,0,0,0,0,0,1]]]",
            ))
        }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(degenerate) }
    }

    @Test
    fun samplesCompactWorldRotationIncrementWithoutChangingPoseKeys() {
        val value = fixture()
        phase(value).apply {
            addProperty("version", 2)
            add("rotationTopology", JsonParser.parseString("[[0,-1]]"))
            add("rotationDelta", JsonParser.parseString("[[[[0,0,0]],[[0,0,-1.6]],[[0,0,1.6]],[[0,0,0]]]]"))
        }
        val playback = checkNotNull(SharedObjectPlayback.parse(value))
        assertArrayEquals(
            doubleArrayOf(0.25 + 0.6 * cos(0.4) - 0.8 * sin(0.4), 0.6 * sin(0.4) + 0.8 * cos(0.4), 0.0),
            playback.sample(0.5, false).transformPoint(playback.localContacts.getValue("a")), 1e-12,
        )
    }
}
