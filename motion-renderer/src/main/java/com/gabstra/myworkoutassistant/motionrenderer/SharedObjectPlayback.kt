package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonPrimitive
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.sin
import kotlin.math.sqrt

/** Rigid object playback on the same exposure cursor as the body; never follows the hands. */
internal class SharedObjectPlayback private constructor(
    private val track: MaterialPhaseTrack?,
    private val keys: List<DoubleArray>,
    private val cyclic: Boolean,
    val localContacts: Map<String, DoubleArray>,
    val capsules: List<Capsule>,
    val inferredHandOrientation: Boolean,
) {
    data class Capsule(val start: DoubleArray, val end: DoubleArray, val radius: Float)

    fun sample(cursor: Double, wrap: Boolean): Pose {
        require(cursor.isFinite() && wrap == cyclic)
        track?.let { return Pose(it.sample(cursor, wrap)) }
        val count = keys.size
        val bounded = if (wrap) ((cursor % count) + count) % count else cursor
        require(wrap || bounded in 0.0..(count - 1.0))
        val first = bounded.toInt()
        val last = if (wrap) (first + 1) % count else minOf(first + 1, count - 1)
        val alpha = bounded - first
        val a = keys[first]
        val b = keys[last]
        val dot = (3..6).sumOf { a[it] * b[it] }
        val sign = if (dot < 0.0) -1.0 else 1.0
        val angle = acos(abs(dot).coerceAtMost(1.0))
        val sine = sin(angle)
        val (leftWeight, rightWeight) = if (sine > sqrt(Math.ulp(1.0))) {
            sin((1.0 - alpha) * angle) / sine to sign * sin(alpha * angle) / sine
        } else {
            (1.0 - alpha) to sign * alpha
        }
        val transform = DoubleArray(7) { i ->
            if (i < 3) a[i] * (1.0 - alpha) + b[i] * alpha
            else a[i] * leftWeight + b[i] * rightWeight
        }
        val norm = sqrt((3..6).sumOf { transform[it] * transform[it] })
        for (i in 3..6) transform[i] /= norm
        return Pose(transform)
    }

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
            val phase = objectData.get("materialPhaseTrack")?.asJsonObject
            require(objectData.get("geometryProvenance") == JsonPrimitive("inferred") &&
                objectData.getAsJsonPrimitive("inferenceBasis")?.let { it.isString && it.asString.isNotBlank() } == true)
            val frameCount = payload.getAsJsonArray("frames").size()
            val enabled = payload.getAsJsonObject("loop").getAsJsonPrimitive("enabled")
            require(enabled.isBoolean)
            val cyclic = enabled.asBoolean
            val track = phase?.let { MaterialPhaseTrack.parse(it, frameCount, intArrayOf(-1)) }
            if (track != null) {
                require(track.cyclic == cyclic) { "Object phase loop mode mismatch" }
                track.validateRigidObjectIntervals()
            }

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
            if (phase?.has("sourceBinding") == true) {
                MaterialPhaseTrack.validateSourceBinding(payload, phase)
            } else if (phase != null && grasp == null) {
                // Compact coupled exports share the source clock bound by the body track.
                val bodyPhase = payload.getAsJsonObject("fixedRig")?.getAsJsonObject("materialPhaseTrack")
                MaterialPhaseTrack.validateSourceBinding(payload,
                    requireNotNull(bodyPhase) { "Object phase requires an exposure binding" })
            }

            val poses = objectData.getAsJsonArray("poses")
            require(poses.size() == frameCount && frameCount >= 2)
            val keys = poses.map { pose ->
                val value = pose.asJsonObject
                val rotation = vector(value.get("quaternionXYZW"), 4)
                require(abs(sqrt(rotation.sumOf { it * it }) - 1) <= 1e-6)
                vector(value.get("translation"), 3) + rotation
            }
            if (track != null) {
                val intervals = frameCount - if (cyclic) 0 else 1
                for (i in 0 until intervals) {
                    validateKey(track.sampleInterval(i, 0.0), keys[i])
                    validateKey(track.sampleInterval(i, 1.0), keys[(i + 1) % frameCount])
                }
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
            return SharedObjectPlayback(track, keys, cyclic, contacts, capsules, grasp != null)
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
