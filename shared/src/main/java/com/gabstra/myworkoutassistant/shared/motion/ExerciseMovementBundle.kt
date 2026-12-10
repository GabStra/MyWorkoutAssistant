package com.gabstra.myworkoutassistant.shared.motion

import com.google.gson.JsonParser

enum class ExerciseMovementRole { primary, left, right, alternating, other }

enum class ExerciseMovementPlayback { loop, once, hold }

data class ExerciseMovementBundleContract(
    val sha256: String,
    val policyVersion: Int,
)

data class ExerciseMovementSegment(
    val id: String,
    val label: String,
    val role: ExerciseMovementRole,
    val playback: ExerciseMovementPlayback,
    /** Exact serialized skeleton JSON, hashed as its UTF-8 bytes. */
    val skeletonJson: String,
    val skeletonSha256: String,
    /** Producer-owned evidence; consumers preserve but do not interpret it. */
    val sourceEvidence: com.google.gson.JsonElement? = null,
)

data class ExerciseMovementBundle(
    val contract: ExerciseMovementBundleContract,
    val requiredRoles: List<ExerciseMovementRole>,
    val segments: List<ExerciseMovementSegment>,
)

/**
 * Wire JSON uses format/version, contract{sha256,policyVersion}, requiredRoles and ordered
 * segments[{id,label,role,playback,skeletonJson,skeletonSha256,sourceEvidence}]. The nested
 * skeleton is a JSON string (not an object) so cross-language hashing is unambiguous.
 */
object ExerciseMovementBundleCodec {
    const val FORMAT = ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON
    const val VERSION = 2
    const val MAX_BUNDLE_BYTES = 16 * 1024 * 1024
    const val MAX_SEGMENTS = 32
    private val hashPattern = Regex("[0-9a-f]{64}")
    private val gson = com.google.gson.Gson()

    fun encode(bundle: ExerciseMovementBundle): String {
        validate(bundle)
        val json = gson.toJson(WireBundle(FORMAT, VERSION, bundle.contract, bundle.requiredRoles, bundle.segments))
        require(json.toByteArray(Charsets.UTF_8).size <= MAX_BUNDLE_BYTES) { "Movement bundle exceeds size limit." }
        return json
    }

    fun decode(json: String): ExerciseMovementBundle {
        require(json.toByteArray(Charsets.UTF_8).size <= MAX_BUNDLE_BYTES) { "Movement bundle exceeds size limit." }
        val root = JsonParser.parseString(json).asJsonObject
        require(root.get("format")?.asString == FORMAT && root.get("version")?.asInt == VERSION) {
            "Unsupported movement bundle format/version."
        }
        require(root.has("contract") && root.has("requiredRoles") && root.has("segments")) {
            "Movement bundle is missing required fields."
        }
        require(!root.has("frames")) { "Movement bundle must not contain top-level frames." }
        val wire = gson.fromJson(root, WireBundle::class.java)
        val bundle = ExerciseMovementBundle(
            contract = wire.contract ?: throw IllegalArgumentException("Missing bundle contract."),
            requiredRoles = wire.requiredRoles ?: throw IllegalArgumentException("Missing requiredRoles."),
            segments = wire.segments ?: throw IllegalArgumentException("Missing segments."),
        )
        validate(bundle)
        return bundle
    }

    fun validate(bundle: ExerciseMovementBundle) {
        require(hashPattern.matches(bundle.contract.sha256)) { "Invalid contract sha256." }
        require(bundle.contract.policyVersion > 0) { "Invalid policyVersion." }
        require(bundle.segments.isNotEmpty() && bundle.segments.size <= MAX_SEGMENTS) { "Invalid segment count." }
        require(bundle.requiredRoles.isNotEmpty() && bundle.requiredRoles.distinct().size == bundle.requiredRoles.size) {
            "Invalid requiredRoles."
        }
        val ids = HashSet<String>()
        bundle.segments.forEach { segment ->
            require(segment.id.isNotBlank() && ids.add(segment.id)) { "Segment IDs must be nonblank and unique." }
            require(segment.label.isNotBlank()) { "Segment label must not be blank." }
            require(segment.sourceEvidence != null && !segment.sourceEvidence.isJsonNull) {
                "Missing sourceEvidence for ${segment.id}."
            }
            require(hashPattern.matches(segment.skeletonSha256)) { "Invalid skeletonSha256 for ${segment.id}." }
            require(ExerciseMovementRef.contentHashFor(segment.skeletonJson) == segment.skeletonSha256) {
                "Skeleton hash mismatch for ${segment.id}."
            }
            val skeleton = JsonParser.parseString(segment.skeletonJson).asJsonObject
            require(skeleton.has("frames") && skeleton.get("frames").isJsonArray &&
                skeleton.getAsJsonArray("frames").size() > 0) { "Invalid skeleton payload for ${segment.id}." }
            skeleton.getAsJsonArray("frames").forEach { frame ->
                require(frame.isJsonObject && frame.asJsonObject.has("joints") &&
                    frame.asJsonObject.get("joints").isJsonObject &&
                    frame.asJsonObject.getAsJsonObject("joints").entrySet().isNotEmpty()) {
                    "Invalid frame joints for ${segment.id}."
                }
                frame.asJsonObject.getAsJsonObject("joints").entrySet().forEach { (_, point) ->
                    require(point.isJsonArray && point.asJsonArray.size() >= 3 &&
                        (0..2).all { point.asJsonArray[it].isJsonPrimitive &&
                            point.asJsonArray[it].asJsonPrimitive.isNumber &&
                            point.asJsonArray[it].asDouble.isFinite() }) {
                        "Invalid joint coordinates for ${segment.id}."
                    }
                }
            }
        }
        require(bundle.requiredRoles.all { role -> bundle.segments.any { it.role == role } }) {
            "Movement bundle is missing required segment roles."
        }
    }

    private data class WireBundle(
        val format: String,
        val version: Int,
        val contract: ExerciseMovementBundleContract?,
        val requiredRoles: List<ExerciseMovementRole>?,
        val segments: List<ExerciseMovementSegment>?,
    )
}
