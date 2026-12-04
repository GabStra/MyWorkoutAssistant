package com.gabstra.myworkoutassistant.shared.motion

import java.io.ByteArrayOutputStream
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MotionCaptureChunkFormatTest {

    private fun sampleSet(): List<MotionSensorSample> = listOf(
        MotionSensorSample(MotionSensorType.ACCELEROMETER, 1731846000000L, 452811234567890L, 3, 0.1234567f, -9.8765432f, 3.5f),
        MotionSensorSample(MotionSensorType.GYROSCOPE, 1731846000020L, 452811254567890L, 3, 0.01f, -0.02f, 0.03f),
        // Timestamp jitter can produce negative deltas; w present only for rotation vector.
        MotionSensorSample(MotionSensorType.ROTATION_VECTOR, 1731846000015L, 452811274567890L, 3, 0.5f, 0.6f, 0.7f, 0.9f),
        MotionSensorSample(
            MotionSensorType.HEART_RATE,
            1731846000030L,
            452811294567890L,
            3,
            72f,
            Float.NaN,
            Float.NaN,
            source = MotionSampleSource.SAMSUNG_HEALTH,
        )
    )

    private fun assertSamplesEqual(expected: MotionSensorSample, actual: MotionSensorSample) {
        assertEquals(expected.sensorType, actual.sensorType)
        assertEquals(expected.epochTimeMs, actual.epochTimeMs)
        assertEquals(expected.elapsedRealtimeNanos, actual.elapsedRealtimeNanos)
        assertEquals(expected.accuracy, actual.accuracy)
        assertEquals(expected.x.toRawBits(), actual.x.toRawBits())
        assertEquals(expected.y.toRawBits(), actual.y.toRawBits())
        assertEquals(expected.z.toRawBits(), actual.z.toRawBits())
        assertEquals(expected.w?.toRawBits(), actual.w?.toRawBits())
        assertEquals(expected.source, actual.source)
    }

    @Test
    fun `encode and decode round-trip bit-exact including missing w and negative deltas`() {
        val samples = sampleSet()

        val decoded = MotionCaptureChunkFormat.decode(MotionCaptureChunkFormat.encode(samples))

        assertEquals(samples.size, decoded.size)
        samples.zip(decoded).forEach { (expected, actual) -> assertSamplesEqual(expected, actual) }
    }

    @Test
    fun `sensor type ordinals are pinned for the v2 chunk format`() {
        assertEquals(
            listOf(
                "ACCELEROMETER",
                "GYROSCOPE",
                "ROTATION_VECTOR",
                "HEART_RATE",
                "STEP_COUNTER",
                "GRAVITY",
                "LINEAR_ACCELERATION",
                "PRESSURE",
                "CYCLING_POWER"
            ),
            MotionSensorType.entries.map { it.name }
        )
    }

    /**
     * Writes a fixed encoded fixture for the Python loader's parity check
     * (motion_annotation_pkg decodes it and compares against the same sample set).
     */
    @Test
    fun `encode fixture for python loader parity check`() {
        val file = File("build/motion_chunk_format_sample.bin")
        file.parentFile.mkdirs()
        file.writeBytes(MotionCaptureChunkFormat.encode(sampleSet()))
        assertTrue(file.length() > 0)
    }

    @Test
    fun `null w decodes as null while real w values survive`() {
        val withW = MotionSensorSample(MotionSensorType.ROTATION_VECTOR, 1L, 1L, 3, 1f, 2f, 3f, 4f)
        val withoutW = MotionSensorSample(MotionSensorType.ACCELEROMETER, 2L, 2L, 3, 1f, 2f, 3f)
        val decoded = MotionCaptureChunkFormat.decode(MotionCaptureChunkFormat.encode(listOf(withW, withoutW)))
        assertEquals(4f, decoded[0].w!!)
        assertNull(decoded[1].w)
    }

    @Test
    fun `source ordinals are pinned for the v3 chunk format`() {
        assertEquals(
            listOf("UNSPECIFIED", "WATCH_SENSOR", "SAMSUNG_HEALTH", "POLAR_BLE", "WHOOP_BLE", "BLE_CYCLING_POWER"),
            MotionSampleSource.entries.map { it.name }
        )
        assertEquals(0, MotionSampleSource.UNSPECIFIED.ordinal)
        assertEquals(1, MotionSampleSource.WATCH_SENSOR.ordinal)
        assertEquals(2, MotionSampleSource.SAMSUNG_HEALTH.ordinal)
        assertEquals(3, MotionSampleSource.POLAR_BLE.ordinal)
        assertEquals(4, MotionSampleSource.WHOOP_BLE.ordinal)
        assertEquals(5, MotionSampleSource.BLE_CYCLING_POWER.ordinal)
    }

    @Test
    fun `v3 keeps simultaneous heart-rate sources distinct`() {
        val samples = listOf(
            MotionSensorSample(
                MotionSensorType.HEART_RATE, 1_000L, 1_000_000L, 3, 150f, Float.NaN, Float.NaN,
                source = MotionSampleSource.WATCH_SENSOR,
            ),
            MotionSensorSample(
                MotionSensorType.HEART_RATE, 1_000L, 1_000_000L, 3, 100f, Float.NaN, Float.NaN,
                source = MotionSampleSource.SAMSUNG_HEALTH,
            ),
            MotionSensorSample(
                MotionSensorType.HEART_RATE, 1_000L, 1_000_000L, 3, 80f, Float.NaN, Float.NaN,
                source = MotionSampleSource.POLAR_BLE,
            ),
            MotionSensorSample(
                MotionSensorType.HEART_RATE, 1_000L, 1_000_000L, 3, 70f, Float.NaN, Float.NaN,
                source = MotionSampleSource.WHOOP_BLE,
            ),
        )

        val decoded = MotionCaptureChunkFormat.decode(MotionCaptureChunkFormat.encode(samples))

        assertEquals(
            listOf(
                MotionSampleSource.WATCH_SENSOR,
                MotionSampleSource.SAMSUNG_HEALTH,
                MotionSampleSource.POLAR_BLE,
                MotionSampleSource.WHOOP_BLE,
            ),
            decoded.map { it.source },
        )
        assertEquals(listOf(150f, 100f, 80f, 70f), decoded.map { it.x })
    }

    @Test
    fun `legacy v2 chunk without a source column decodes every sample as unspecified`() {
        val samples = listOf(
            MotionSensorSample(MotionSensorType.ACCELEROMETER, 1_000L, 5_000L, 3, 1f, 2f, 3f),
            MotionSensorSample(MotionSensorType.HEART_RATE, 1_100L, 6_000L, 3, 72f, Float.NaN, Float.NaN),
        )

        val decoded = MotionCaptureChunkFormat.decode(toLegacyV2(MotionCaptureChunkFormat.encode(samples)))

        assertEquals(samples.size, decoded.size)
        assertTrue(decoded.all { it.source == MotionSampleSource.UNSPECIFIED })
        assertEquals(MotionSensorType.HEART_RATE, decoded[1].sensorType)
        assertEquals(72f, decoded[1].x)
    }

    @Test
    fun `unknown source ordinal degrades to unspecified without failing the chunk`() {
        val encoded = MotionCaptureChunkFormat.encode(
            listOf(
                MotionSensorSample(
                    MotionSensorType.HEART_RATE, 1L, 1L, 3, 72f, Float.NaN, Float.NaN,
                    source = MotionSampleSource.WATCH_SENSOR,
                )
            )
        )
        // Single sample: source byte sits after the 23-byte header, one type and one accuracy.
        encoded[25] = 0xFF.toByte()

        val decoded = MotionCaptureChunkFormat.decode(encoded)

        assertEquals(MotionSampleSource.UNSPECIFIED, decoded.single().source)
    }

    /** Rewrites a v3 chunk as its pre-provenance v2 layout by removing the source column. */
    private fun toLegacyV2(v3: ByteArray): ByteArray {
        val count = (v3[5].toInt() and 0xFF) or ((v3[6].toInt() and 0xFF) shl 8)
        val headerBytes = 23
        val typesStart = headerBytes
        val accuraciesStart = typesStart + count
        val sourcesStart = accuraciesStart + count
        val bodyStart = sourcesStart + count
        val out = ByteArrayOutputStream(v3.size - count)
        out.write(byteArrayOf('M'.code.toByte(), 'C'.code.toByte(), 'F'.code.toByte(), '2'.code.toByte()))
        out.write(2)
        out.write(v3, 5, headerBytes - 5)
        out.write(v3, typesStart, count)
        out.write(v3, accuraciesStart, count)
        out.write(v3, bodyStart, v3.size - bodyStart)
        return out.toByteArray()
    }
}
