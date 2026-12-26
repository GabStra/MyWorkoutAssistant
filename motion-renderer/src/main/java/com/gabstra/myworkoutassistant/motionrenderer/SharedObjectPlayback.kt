package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonElement
import com.google.gson.JsonObject
import com.google.gson.JsonPrimitive
import kotlin.math.abs
import kotlin.math.pow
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
    val equipmentScene: List<EquipmentObject>,
) {
    data class Capsule(val start: DoubleArray, val end: DoubleArray, val radius: Float)
    data class EquipmentPart(
        val shape: String,
        val start: DoubleArray,
        val end: DoubleArray,
        val radius: Float,
        val role: String,
        val profile: List<DoubleArray>?,
    )
    class EquipmentObject(
        val contacts: Map<String, DoubleArray>,
        val parts: List<EquipmentPart>,
        val tetherAnchor: DoubleArray?,
        val isBand: Boolean,
        private val poses: List<DoubleArray>,
        private val cyclic: Boolean,
    ) {
        fun sample(cursor: Double, wrap: Boolean): Pose {
            require(cursor.isFinite() && wrap == cyclic)
            return if (poses.size == 1) Pose(poses.single()) else sampleKeys(poses, cursor, wrap)
        }
    }

    fun sample(cursor: Double, wrap: Boolean): Pose {
        require(cursor.isFinite() && wrap == cyclic)
        track?.let { return Pose(it.sample(cursor, wrap)) }
        return sampleKeys(keys, cursor, wrap)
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
        private fun sampleKeys(keys: List<DoubleArray>, cursor: Double, wrap: Boolean): Pose {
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

        private const val FistHalfMeters = 0.038
        private const val FingerMeters = 0.015f
        private const val FistReachMeters = 0.04

        fun parse(payload: JsonObject): SharedObjectPlayback? {
            val equipment = payload.get("equipmentConstraints")?.takeUnless { it.isJsonNull } ?: return null
            val equipmentConstraints = equipment.asJsonObject
            val sceneElement = equipmentConstraints.get("scene")?.takeUnless { it.isJsonNull }
            val shared = equipmentConstraints.get("sharedObject")?.takeUnless { it.isJsonNull }
            require(sceneElement == null || shared == null) { "Legacy sharedObject and equipment scene are mutually exclusive" }
            if (sceneElement != null) return parseScene(payload, sceneElement.asJsonObject)
            if (shared == null) return null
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
            return SharedObjectPlayback(track, keys, cyclic, contacts, capsules, grasp != null, emptyList())
        }

        private fun parseScene(payload: JsonObject, scene: JsonObject): SharedObjectPlayback {
            require(scene.get("version") == JsonPrimitive(1) &&
                scene.get("provenance") == JsonPrimitive("inferred"))
            val frameCount = payload.getAsJsonArray("frames").size()
            require(frameCount > 0)
            val loop = payload.getAsJsonObject("loop").getAsJsonPrimitive("enabled")
            require(loop.isBoolean)
            val objects = scene.getAsJsonArray("objects").map { element ->
                val objectData = element.asJsonObject
                val contactsObject = objectData.getAsJsonObject("contacts")
                val contacts = contactsObject.entrySet().associate { (name, value) ->
                    require(name.isNotBlank())
                    name to vector(value, 3)
                }
                val parts = objectData.getAsJsonArray("parts").map { partElement ->
                    val part = partElement.asJsonObject
                    val shape = part.getAsJsonPrimitive("shape").asString
                    require(shape == "cylinder" || shape == "sphere" || shape == "box")
                    val start = vector(part.get("start"), 3)
                    val end = vector(part.get("end"), 3)
                    if (shape == "box") require(start.indices.all { start[it] < end[it] })
                    if (shape == "sphere") require(start.contentEquals(end)) { "Sphere endpoints must match" }
                    val radius = number(part.get("radius")).toFloat()
                    // Boxes use opposite corners for all dimensions. The generator emits zero for their unused radius.
                    require(radius.isFinite() && (radius > 0f || (shape == "box" && radius == 0f)))
                    val role = part.getAsJsonPrimitive("role").asString
                    require(role in setOf("grip", "weight", "frame", "pad", "cable"))
                    val profile = part.get("profile")?.asJsonArray?.let { rings ->
                        require(shape == "cylinder" && rings.size() in 2..32)
                        rings.map { vector(it, 2) }.also { rows ->
                            require(rows.first()[0] == 0.0 && rows.last()[0] == 1.0)
                            require(rows.zipWithNext().all { (a, b) -> a[0] < b[0] })
                            require(rows.all { it[1] > 0.0 && it[1] <= 1.0 })
                        }
                    }
                    EquipmentPart(shape, start, end, radius, role, profile)
                }.also { require(it.isNotEmpty()) }
                val fists = contacts.filterKeys { it.endsWith("_hand") }.values.mapNotNull { fist(it, parts) }
                val poses = objectData.getAsJsonArray("poses").map { pose ->
                    val value = pose.asJsonObject
                    val rotation = vector(value.get("quaternionXYZW"), 4)
                    val norm = sqrt(rotation.sumOf { it * it })
                    require(abs(norm - 1) <= 1e-6)
                    vector(value.get("translation"), 3) + rotation
                }
                require(poses.size == 1 || poses.size == frameCount)
                val anchor = objectData.get("tetherAnchor")?.let { vector(it, 3) }
                EquipmentObject(
                    contacts, parts + fists, anchor, objectData.get("kind")?.asString == "RESISTANCE_BAND",
                    poses, loop.asBoolean,
                )
            }.also { require(it.isNotEmpty()) }
            return SharedObjectPlayback(null, emptyList(), loop.asBoolean, emptyMap(), emptyList(), false, objects)
        }

        /** A hand closed round the handle it grips: the body mesh alone draws each hand as a flat stub. */
        private fun fist(contact: DoubleArray, parts: List<EquipmentPart>): EquipmentPart? {
            val (distance, axis, grip) = parts.filter { it.role == "grip" }.mapNotNull { part ->
                val span = DoubleArray(3) { part.end[it] - part.start[it] }
                val length = sqrt(span.sumOf { it * it })
                if (length < 1e-6) return@mapNotNull null
                val axis = DoubleArray(3) { span[it] / length }
                val along = (0..2).sumOf { (contact[it] - part.start[it]) * axis[it] }.coerceIn(0.0, length)
                val distance = sqrt((0..2).sumOf { (part.start[it] + along * axis[it] - contact[it]).pow(2) })
                Triple(distance, axis, part)
            }.minByOrNull { it.first } ?: return null
            // A support held under a weight head is not a handle.
            if (distance > FistReachMeters) return null
            return EquipmentPart(
                shape = "cylinder",
                start = DoubleArray(3) { contact[it] - axis[it] * FistHalfMeters },
                end = DoubleArray(3) { contact[it] + axis[it] * FistHalfMeters },
                radius = grip.radius + FingerMeters,
                role = "hand",
                profile = null,
            )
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
