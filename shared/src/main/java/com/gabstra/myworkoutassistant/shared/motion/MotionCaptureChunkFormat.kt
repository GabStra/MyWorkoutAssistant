package com.gabstra.myworkoutassistant.shared.motion

import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Columnar binary sensor chunk encoding, gzip-compressed at session end. Lossless — float32 sample
 * values survive bit-for-bit; timestamps are zigzag-varint deltas from the previous sample. Value
 * columns are byte-plane shuffled so smooth sensor signals compress well.
 *
 * Version 3 layout: 4-byte magic "MCF3", 1-byte version, u16-le sample count, i64-le base epoch ms,
 * i64-le base elapsed-realtime ns, then per-sample columns: u8 sensor type, i8 accuracy, u8 sample
 * source, varint epoch delta, varint elapsed delta, then four float32 value columns (x, y, z, w;
 * NaN where absent) stored as byte planes (plane i holds byte i of every float).
 *
 * Version 2 files remain readable: they have no source column, so every sample decodes with
 * [MotionSampleSource.UNSPECIFIED]. Version 1 CSV chunks are handled by the loader, not this class.
 * The Python loader mirrors this layout, so sensor/source ordinal order is load-bearing and pinned
 * by unit tests.
 */
object MotionCaptureChunkFormat {
    const val FILE_EXTENSION = ".bin"
    const val VERSION: Byte = 3
    private val MAGIC_V3 =
        byteArrayOf('M'.code.toByte(), 'C'.code.toByte(), 'F'.code.toByte(), '3'.code.toByte())
    private val MAGIC_V2 =
        byteArrayOf('M'.code.toByte(), 'C'.code.toByte(), 'F'.code.toByte(), '2'.code.toByte())
    private const val HEADER_BYTES = 23

    fun encode(samples: List<MotionSensorSample>): ByteArray {
        val buffer = encodeBuffer(samples)
        return buffer.array().copyOf(buffer.position())
    }

    /** Stream just the populated prefix without copying the entire chunk for compression. */
    fun encodeTo(samples: List<MotionSensorSample>, output: OutputStream) {
        val buffer = encodeBuffer(samples)
        output.write(buffer.array(), 0, buffer.position())
    }

    private fun encodeBuffer(samples: List<MotionSensorSample>): ByteBuffer {
        val count = samples.size
        require(count in 1..0xffff) { "Invalid motion sample count: $count" }
        // Three tags, two varints of at most ten bytes and four float32 values.
        val out = ByteBuffer.allocate(HEADER_BYTES + count * 39).order(ByteOrder.LITTLE_ENDIAN)
        val first = samples.first()
        out.put(MAGIC_V3).put(VERSION).putShort(count.toShort())
            .putLong(first.epochTimeMs).putLong(first.elapsedRealtimeNanos)
        val bytes = out.array()
        var previous = first.epochTimeMs
        out.position(HEADER_BYTES + 3 * count)
        samples.forEachIndexed { index, sample ->
            bytes[HEADER_BYTES + index] = sample.sensorType.ordinal.toByte()
            bytes[HEADER_BYTES + count + index] = sample.accuracy.toByte()
            bytes[HEADER_BYTES + 2 * count + index] = sample.source.ordinal.toByte()
            writeVarint(out, sample.epochTimeMs - previous)
            previous = sample.epochTimeMs
        }
        previous = first.elapsedRealtimeNanos
        samples.forEach { sample ->
            writeVarint(out, sample.elapsedRealtimeNanos - previous)
            previous = sample.elapsedRealtimeNanos
        }
        val start = out.position()
        samples.forEachIndexed { index, sample ->
            val offset = start + index
            writePlanes(bytes, offset, count, sample.x)
            writePlanes(bytes, offset + 4 * count, count, sample.y)
            writePlanes(bytes, offset + 8 * count, count, sample.z)
            writePlanes(bytes, offset + 12 * count, count, sample.w ?: Float.NaN)
        }
        out.position(start + 16 * count)
        return out
    }

    private fun writePlanes(bytes: ByteArray, offset: Int, stride: Int, value: Float) {
        val bits = value.toRawBits()
        bytes[offset] = bits.toByte()
        bytes[offset + stride] = (bits ushr 8).toByte()
        bytes[offset + 2 * stride] = (bits ushr 16).toByte()
        bytes[offset + 3 * stride] = (bits ushr 24).toByte()
    }

    fun decode(bytes: ByteArray): List<MotionSensorSample> {
        val buffer = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        val magic = ByteArray(MAGIC_V3.size)
        buffer.get(magic)
        val isV3 = magic.contentEquals(MAGIC_V3)
        val isV2 = magic.contentEquals(MAGIC_V2)
        require(isV3 || isV2) { "Not a motion chunk file" }
        val version = buffer.get()
        require((isV3 && version.toInt() == 3) || (isV2 && version.toInt() == 2)) {
            "Unsupported motion chunk version $version"
        }
        val count = buffer.short.toInt() and 0xFFFF
        val baseEpoch = buffer.long
        val baseElapsed = buffer.long
        val types = ByteArray(count).also { buffer.get(it) }
        val accuracies = ByteArray(count).also { buffer.get(it) }
        val sampleSources = if (isV3) {
            ByteArray(count).also { buffer.get(it) }
        } else {
            null
        }
        val epochs = LongArray(count)
        var prevEpoch = baseEpoch
        for (index in 0 until count) {
            prevEpoch += readVarint(buffer)
            epochs[index] = prevEpoch
        }
        val elapseds = LongArray(count)
        var prevElapsed = baseElapsed
        for (index in 0 until count) {
            prevElapsed += readVarint(buffer)
            elapseds[index] = prevElapsed
        }
        val values = Array(4) { FloatArray(count) }
        for (axis in 0..3) {
            val shuffled = ByteArray(count * 4).also { buffer.get(it) }
            for (index in 0 until count) {
                val bits = (shuffled[index].toInt() and 0xFF) or
                    ((shuffled[count + index].toInt() and 0xFF) shl 8) or
                    ((shuffled[2 * count + index].toInt() and 0xFF) shl 16) or
                    ((shuffled[3 * count + index].toInt() and 0xFF) shl 24)
                values[axis][index] = Float.fromBits(bits)
            }
        }
        return (0 until count).map { index ->
            MotionSensorSample(
                sensorType = MotionSensorType.entries[types[index].toInt() and 0xFF],
                epochTimeMs = epochs[index],
                elapsedRealtimeNanos = elapseds[index],
                accuracy = accuracies[index].toInt(),
                x = values[0][index],
                y = values[1][index],
                z = values[2][index],
                w = values[3][index].takeUnless { it.isNaN() },
                source = sampleSources?.get(index)?.let { ordinal ->
                    MotionSampleSource.entries.getOrNull(ordinal.toInt() and 0xFF)
                        ?: MotionSampleSource.UNSPECIFIED
                } ?: MotionSampleSource.UNSPECIFIED
            )
        }
    }

    private fun writeVarint(out: ByteBuffer, value: Long) {
        var remaining = (value shl 1) xor (value shr 63) // zigzag: handles negative deltas
        while (remaining and 0x7FL.inv() != 0L) {
            out.put(((remaining and 0x7F) or 0x80).toByte())
            remaining = remaining ushr 7
        }
        out.put(remaining.toByte())
    }

    private fun readVarint(buffer: ByteBuffer): Long {
        var result = 0L
        var shift = 0
        while (true) {
            val byte = buffer.get().toInt() and 0xFF
            result = result or ((byte and 0x7F).toLong() shl shift)
            if (byte and 0x80 == 0) break
            shift += 7
        }
        return (result ushr 1) xor -(result and 1L) // un-zigzag
    }
}
