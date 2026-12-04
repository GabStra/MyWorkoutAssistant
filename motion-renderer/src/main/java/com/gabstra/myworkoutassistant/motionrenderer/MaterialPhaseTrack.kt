package com.gabstra.myworkoutassistant.motionrenderer

import com.google.gson.JsonElement
import com.google.gson.JsonObject
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/** Per-exposure polynomial playback for fixed-rig and rigid-object transforms. */
internal class MaterialPhaseTrack private constructor(
    val cyclic: Boolean,
    private val count: Int,
    private val coefficients: List<Array<DoubleArray>>,
    private val topology: List<Pair<Int, Int>>,
    private val increments: List<Array<DoubleArray>>,
) {
    fun sample(cursor: Double, wrap: Boolean): DoubleArray {
        require(wrap == cyclic && cursor.isFinite()) { "Invalid material phase clock" }
        val remainder = cursor % count
        val clock = if (wrap) {
            if (remainder < 0) remainder + count else remainder
        } else {
            require(cursor in 0.0..coefficients.size.toDouble()) { "Outside nonloop phase clock" }
            cursor
        }
        val interval = minOf(clock.toInt(), coefficients.lastIndex)
        return sampleInterval(interval, clock - interval)
    }

    fun sampleInterval(interval: Int, u: Double): DoubleArray {
        fun horner(rows: Array<DoubleArray>) = DoubleArray(rows[0].size) { i ->
            ((rows[0][i] * u + rows[1][i]) * u + rows[2][i]) * u + rows[3][i]
        }.also { require(it.all(Double::isFinite)) }
        val values = horner(coefficients[interval])
        for (start in 3 until values.size step 4) {
            val norm = hypot(hypot(values[start], values[start + 1]), hypot(values[start + 2], values[start + 3]))
            require(norm.isFinite() && norm >= 1e-8) { "Degenerate material phase rotation" }
            for (i in start until start + 4) values[i] /= norm
        }
        if (topology.isNotEmpty()) {
            val delta = horner(increments[interval])
            val base = arrayOfNulls<Quaternion>(topology.size)
            val world = arrayOfNulls<Quaternion>(topology.size)
            for ((slot, parent) in topology) {
                val q = 3 + slot * 4
                val residual = Quaternion(values[q], values[q + 1], values[q + 2], values[q + 3])
                val residualWorld = if (parent == -1) residual else checkNotNull(base[parent]) * residual
                base[slot] = residualWorld
                val (x, y, z) = delta.copyOfRange(slot * 3, slot * 3 + 3)
                val angle = hypot(hypot(x, y), z)
                require(angle.isFinite())
                val scale = if (angle == 0.0) 0.5 else sin(angle / 2) / angle
                val corrected = Quaternion(x * scale, y * scale, z * scale, cos(angle / 2)) * residualWorld
                world[slot] = corrected
                val local = if (parent == -1) corrected else checkNotNull(world[parent]).conjugate() * corrected
                local.components().copyInto(values, q)
            }
        }
        return values
    }

    fun validateRigidObjectIntervals() {
        require(topology.isEmpty() || topology == listOf(0 to -1))
        require(increments.all { rows -> rows.all { row -> row.all { abs(it) <= Float.MAX_VALUE / 16.0 } } })
        for (rows in coefficients) {
            require(rows.all { row -> row.all { abs(it) <= Float.MAX_VALUE / 16.0 } })
            // Bound the raw quaternion's change by the sum of absolute derivative
            // coefficients. Prove nondegeneracy over each interval, not just at keys.
            val derivativeBound = (3..6).sumOf { j ->
                3 * abs(rows[0][j]) + 2 * abs(rows[1][j]) + abs(rows[2][j])
            }
            fun verify(left: Double, right: Double, depth: Int) {
                val u = (left + right) / 2
                val q = DoubleArray(4) { i ->
                    val j = i + 3
                    ((rows[0][j] * u + rows[1][j]) * u + rows[2][j]) * u + rows[3][j]
                }
                val norm = hypot(hypot(q[0], q[1]), hypot(q[2], q[3]))
                require(norm >= 1e-8) { "Degenerate object phase rotation" }
                if (norm - (right - left) * derivativeBound / 2 >= 1e-8) return
                require(depth < 16) { "Cannot bound object phase rotation away from zero" }
                verify(left, u, depth + 1)
                verify(u, right, depth + 1)
            }
            verify(0.0, 1.0, 0)
        }
    }

    private data class Quaternion(val x: Double, val y: Double, val z: Double, val w: Double) {
        fun conjugate() = Quaternion(-x, -y, -z, w)
        fun components() = doubleArrayOf(x, y, z, w)
        operator fun times(b: Quaternion) = Quaternion(
            w * b.x + x * b.w + y * b.z - z * b.y,
            w * b.y - x * b.z + y * b.w + z * b.x,
            w * b.z + x * b.y - y * b.x + z * b.w,
            w * b.w - x * b.x - y * b.y - z * b.z,
        )
    }

    companion object {
        fun parse(track: JsonObject, count: Int, rotationParents: IntArray): MaterialPhaseTrack {
            val slots = rotationParents.size
            val version = integer(track.get("version"))
            require(version in 1..2 && count >= 2 && slots > 0) { "Unsupported material phase track" }
            val flag = track.getAsJsonPrimitive("cyclic")
            require(flag.isBoolean)
            val cyclic = flag.asBoolean
            val intervals = count - if (cyclic) 0 else 1
            val coefficients = array(track.get("coefficients"), intervals).map { interval ->
                array(interval, 4).map { vector(it, 3 + 4 * slots) }.toTypedArray()
            }
            if (version == 1) {
                require(!track.has("rotationDelta") && !track.has("rotationTopology"))
                return MaterialPhaseTrack(cyclic, count, coefficients, emptyList(), emptyList())
            }
            val visited = mutableSetOf<Int>()
            val topology = array(track.get("rotationTopology"), slots).map { entry ->
                val (slot, parent) = array(entry, 2).map(::integer)
                require(slot in 0 until slots && parent == rotationParents[slot] &&
                    (parent == -1 || parent in visited) && visited.add(slot)) {
                    "Invalid compact phase rotation topology"
                }
                slot to parent
            }
            val increments = array(track.get("rotationDelta"), intervals).map { interval ->
                array(interval, 4).map { row ->
                    array(row, slots).flatMap { vector(it, 3).asList() }.toDoubleArray()
                }.toTypedArray()
            }
            return MaterialPhaseTrack(cyclic, count, coefficients, topology, increments)
        }

        fun validateSourceBinding(payload: JsonObject, track: JsonObject) {
            val source = payload.getAsJsonObject("sourcePoseCameraReference").getAsJsonObject("sourcePose")
            val hash = source.getAsJsonPrimitive("sourceVideoSha256")
            val binding = track.getAsJsonObject("sourceBinding")
            require(hash.isString && hash.asString.matches(Regex("[a-f0-9]{64}")) &&
                hash == binding.get("sourceVideoSha256")) { "Material phase source hash mismatch" }
            validateExposureKeys(payload, binding.get("keys"))
        }

        fun validateExposureKeys(payload: JsonObject, exposureKeys: JsonElement?) {
            val frames = payload.getAsJsonArray("frames")
            val keys = array(exposureKeys, frames.size())
            var previousIndex = -1
            var previousTime = Double.NEGATIVE_INFINITY
            frames.forEachIndexed { i, frame ->
                val key = array(keys[i], 2)
                val index = integer(frame.asJsonObject.get("sourceFrameIndex"))
                val time = number(frame.asJsonObject.get("sourceTimeSec"))
                require(index > previousIndex && time > previousTime &&
                    index == integer(key[0]) && time == number(key[1])) {
                    "Material phase exposure keys mismatch"
                }
                previousIndex = index
                previousTime = time
            }
        }

        private fun array(value: JsonElement?, size: Int) =
            requireNotNull(value?.takeIf { it.isJsonArray && it.asJsonArray.size() == size }).asJsonArray

        private fun number(value: JsonElement?): Double {
            require(value != null && value.isJsonPrimitive && value.asJsonPrimitive.isNumber)
            return value.asDouble.also { require(it.isFinite()) }
        }

        private fun integer(value: JsonElement?): Int {
            val number = number(value)
            return number.toInt().also { require(it.toDouble() == number) }
        }

        private fun vector(value: JsonElement, size: Int) =
            array(value, size).map(::number).toDoubleArray()
    }
}
