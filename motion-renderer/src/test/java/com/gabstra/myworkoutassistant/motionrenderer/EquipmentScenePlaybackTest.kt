package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonParser
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class EquipmentScenePlaybackTest {
    private fun fixture(loop: Boolean = true) = JsonParser.parseString(
        """{
          "frames":[{},{}],"loop":{"enabled":$loop},
          "equipmentConstraints":{"scene":{"version":1,"provenance":"inferred","objects":[{
            "contacts":{"left_hand":[0,0,0]},
            "parts":[
              {"shape":"cylinder","start":[0,0,0],"end":[0,1,0],"radius":0.1,"role":"grip"},
              {"shape":"sphere","start":[1,0,0],"end":[1,0,0],"radius":0.2,"role":"weight"}],
            "poses":[
              {"translation":[0,0,0],"quaternionXYZW":[0,0,0,1]},
              {"translation":[2,0,0],"quaternionXYZW":[0,0,1,0]}]
          }]}}
        }""",
    ).asJsonObject

    @Test
    fun acceptsZeroRadiusOnlyForBoxesWithPositiveExtents() {
        val value = fixture()
        val part = value.getAsJsonObject("equipmentConstraints").getAsJsonObject("scene")
            .getAsJsonArray("objects")[0].asJsonObject.getAsJsonArray("parts")[0].asJsonObject
        part.addProperty("radius", 0)
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(value) }
        part.addProperty("shape", "box")
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(value) }
        part.add("end", JsonParser.parseString("[1,1,1]"))
        checkNotNull(SharedObjectPlayback.parse(value))
        part.addProperty("radius", -1)
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(value) }
    }

    @Test
    fun samplesGeometryInLocalSpaceAndInterpolatesTranslationAndShortestArcAtLoopSeam() {
        val playback = checkNotNull(SharedObjectPlayback.parse(fixture()))
        assertEquals(1, playback.equipmentScene.size)
        val objectScene = playback.equipmentScene.single()
        // The held handle gets a drawn fist after the exported parts.
        assertEquals(3, objectScene.parts.size)
        val fist = objectScene.parts[2]
        assertEquals("hand", fist.role)
        assertEquals(0.115f, fist.radius, 1e-6f)
        assertArrayEquals(doubleArrayOf(0.0, -0.038, 0.0), fist.start, 1e-12)
        assertArrayEquals(doubleArrayOf(0.0, 0.038, 0.0), fist.end, 1e-12)
        assertEquals("grip", objectScene.parts[0].role)
        assertEquals("weight", objectScene.parts[1].role)
        assertEquals(1, objectScene.contacts.size)

        assertArrayEquals(doubleArrayOf(1.0, 0.0, 0.0),
            objectScene.sample(0.0, true).transformPoint(objectScene.parts[1].start), 1e-12)
        assertArrayEquals(doubleArrayOf(1.0, 1.0, 0.0),
            objectScene.sample(0.5, true).transformPoint(objectScene.parts[1].start), 1e-12)
        assertArrayEquals(doubleArrayOf(1.0, 1.0, 0.0),
            objectScene.sample(1.5, true).transformPoint(objectScene.parts[1].start), 1e-12)
        assertArrayEquals(doubleArrayOf(1.0, 0.0, 0.0),
            objectScene.sample(0.5, true).transformPoint(doubleArrayOf(0.0, 0.0, 0.0)), 1e-12)
        assertThrows(IllegalArgumentException::class.java) { objectScene.sample(0.5, false) }
        assertArrayEquals(doubleArrayOf(0.0, 0.0, 0.0),
            objectScene.sample(2.0, true).transformPoint(DoubleArray(3)), 1e-12)
    }

    @Test
    fun acceptsStationaryOnePoseAndEmptyContacts() {
        val value = fixture(false)
        val objectData = value.getAsJsonObject("equipmentConstraints").getAsJsonObject("scene")
            .getAsJsonArray("objects")[0].asJsonObject
        objectData.add("contacts", JsonParser.parseString("{}"))
        objectData.add("poses", JsonParser.parseString(
            """[{"translation":[1,2,3],"quaternionXYZW":[0,0,0,1]}]""",
        ))
        val playback = checkNotNull(SharedObjectPlayback.parse(value))
        assertArrayEquals(doubleArrayOf(1.0, 2.0, 3.0),
            playback.equipmentScene.single().sample(1.0, false).transformPoint(doubleArrayOf(0.0, 0.0, 0.0)),
            1e-12,
        )
    }

    @Test
    fun rejectsInvalidSceneDataAndSimultaneousLegacyObject() {
        val invalidShape = fixture().also {
            it.getAsJsonObject("equipmentConstraints").getAsJsonObject("scene")
                .getAsJsonArray("objects")[0].asJsonObject.getAsJsonArray("parts")[0].asJsonObject
                .addProperty("shape", "unknown")
        }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(invalidShape) }
        val invalidSphere = fixture().also {
            it.getAsJsonObject("equipmentConstraints").getAsJsonObject("scene")
                .getAsJsonArray("objects")[0].asJsonObject.getAsJsonArray("parts")[1].asJsonObject
                .add("end", JsonParser.parseString("[1,0.1,0]"))
        }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(invalidSphere) }
        val both = fixture().also {
            it.getAsJsonObject("equipmentConstraints").add("sharedObject", JsonParser.parseString("{}"))
        }
        assertThrows(IllegalArgumentException::class.java) { SharedObjectPlayback.parse(both) }
    }
}
