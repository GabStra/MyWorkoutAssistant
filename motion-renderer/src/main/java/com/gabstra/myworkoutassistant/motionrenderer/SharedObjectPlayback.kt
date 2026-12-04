package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonPrimitive
import kotlin.math.abs
import kotlin.math.sqrt

/** Rigid object playback on the same exposure cursor as the body; never follows the hands. */
internal class SharedObjectPlayback private constructor(
    private val track: MaterialPhaseTrack,
    val localContacts: Map<String, DoubleArray>,
    val capsules: List<Capsule>,
    val inferredHandOrientation: Boolean,
) {
    data class Capsule(val start: DoubleArray, val end: DoubleArray, val radius: Float)

    fun sample(cursor: Double, wrap: Boolean) = Pose(track.sample(cursor, wrap))

    class Pose(private val transform: DoubleArray) {
        fun transformPoint(point: DoubleArray): DoubleArray {
            val (px, py, pz) = point
            val x = transform[3]
            val y = transform[4]
            val z = transform[5]
            val w = transform[6]
            val tx = 2 * (y * pz - z * py)
            val ty = 2 * (z * px - x * pz)
            val tz = 2 * (x * py - y * px)
            return doubleArrayOf(
                transform[0] + px + w * tx + y * tz - z * ty,
                transform[1] + py + w * ty + z * tx - x * tz,
                transform[2] + pz + w * tz + x * ty - y * tx,
            )
        }
    }

    companion object {
        fun parse(payload: JsonObject): SharedObjectPlayback? {
            val equipment = payload.get("equipmentConstraints")?.takeUnless { it.isJsonNull } ?: return null
            val shared = equipment.asJsonObject.get("sharedObject")?.takeUnless { it.isJsonNull } ?: return null
            val objectData = shared.asJsonObject
            val phase = objectData.get("materialPhaseTrack")?.asJsonObject ?: return null
            require(objectData.get("geometryProvenance") == JsonPrimitive("inferred") &&
                objectData.getAsJsonPrimitive("inferenceBasis")?.let { it.isString && it.asString.isNotBlank() } == true)
            val frameCount = payload.getAsJsonArray("frames").size()
            val enabled = payload.getAsJsonObject("loop").getAsJsonPrimitive("enabled")
            require(enabled.isBoolean)
            val track = MaterialPhaseTrack.parse(phase, frameCount, intArrayOf(-1))
            require(track.cyclic == enabled.asBoolean) { "Object phase loop mode mismatch" }
            track.validateRigidObjectIntervals()

            val grasp = objectData.get("inferredGrasp")?.asJsonObject
            if (grasp != null) {
                require(grasp.get("version") == JsonPrimitive(1) &&
                    grasp.get("provenance") == JsonPrimitive("inferred") &&
                    grasp.get("measuredFingerContacts") == JsonPrimitive(false) &&
                    grasp.get("orientationModel") == JsonPrimitive("arm_bend_plane_v1"))
                val binding = grasp.getAsJsonObject("sourceBinding")
                val rootBinding = payload.getAsJsonObject("sourceObjectBinding")
                for (key in listOf("sourceVideoSha256", "candidateSha256", "clockSha256")) {
                    val digest = binding.getAsJsonPrimitive(key)
                    require(digest.isString && digest.asString.matches(Regex("[a-f0-9]{64}")) &&
                        digest == rootBinding.get(key)) { "Inferred grasp source identity mismatch" }
                }
                require(binding == objectData.get("sourceBinding"))
                MaterialPhaseTrack.validateExposureKeys(payload, grasp.get("sourceClock"))
            }
            // Older object interpolants are bound by the object's inferred grasp clock.
            if (phase.has("sourceBinding")) {
                MaterialPhaseTrack.validateSourceBinding(payload, phase)
            } else if (grasp == null) {
                // Compact coupled exports share the source clock bound by the body track.
                val bodyPhase = payload.getAsJsonObject("fixedRig")?.getAsJsonObject("materialPhaseTrack")
                MaterialPhaseTrack.validateSourceBinding(payload,
                    requireNotNull(bodyPhase) { "Object phase requires an exposure binding" })
            }

            val poses = objectData.getAsJsonArray("poses")
            require(poses.size() == frameCount)
            val keys = poses.map { pose ->
                val value = pose.asJsonObject
                val rotation = vector(value.get("quaternionXYZW"), 4)
                require(abs(sqrt(rotation.sumOf { it * it }) - 1) <= 1e-6)
                vector(value.get("translation"), 3) + rotation
            }
            val intervals = frameCount - if (track.cyclic) 0 else 1
            for (i in 0 until intervals) {
                validateKey(track.sampleInterval(i, 0.0), keys[i])
                validateKey(track.sampleInterval(i, 1.0), keys[(i + 1) % frameCount])
            }
            val contacts = objectData.getAsJsonObject("localContacts").entrySet().associate { (name, value) ->
                require(name.isNotBlank())
                name to vector(value, 3)
            }
            require(contacts.size == 2) { "Unsupported object contact geometry" }
            val capsules = objectData.get("solidGeometry")?.asJsonObject?.let { solid ->
                require(solid.get("version") == JsonPrimitive(1) &&
                    solid.get("provenance") == JsonPrimitive("inferred") &&
                    solid.getAsJsonPrimitive("inferenceBasis")?.let { it.isString && it.asString.isNotBlank() } == true)
                solid.getAsJsonArray("capsules").map { entry ->
                    val capsule = entry.asJsonObject
                    val radius = number(capsule.get("radiusMeters")).toFloat()
                    require(radius.isFinite() && radius > 0f)
                    Capsule(vector(capsule.get("start"), 3), vector(capsule.get("end"), 3), radius)
                }.also { require(it.isNotEmpty()) }
            }.orEmpty()
            return SharedObjectPlayback(track, contacts, capsules, grasp != null)
        }

        private fun validateKey(sample: DoubleArray, key: DoubleArray) {
            val sign = if ((3..6).sumOf { sample[it] * key[it] } < 0) -1 else 1
            require((0..6).all { abs(sample[it] - key[it] * (if (it < 3) 1 else sign)) <= 1e-6 }) {
                "Object phase does not reproduce its pose keys"
            }
        }

        private fun number(value: JsonElement?): Double {
            require(value != null && value.isJsonPrimitive && value.asJsonPrimitive.isNumber)
            return value.asDouble.also { require(it.isFinite() && it.toFloat().isFinite()) }
        }

        private fun vector(value: JsonElement?, width: Int): DoubleArray {
            require(value != null && value.isJsonArray && value.asJsonArray.size() == width)
            return value.asJsonArray.map(::number).toDoubleArray()
        }
    }
}
