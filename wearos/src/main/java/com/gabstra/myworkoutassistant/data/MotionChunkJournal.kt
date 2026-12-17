package com.gabstra.myworkoutassistant.data

import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureChunkFormat
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream

/**
 * One segment, at most eight checkpoints. Each append is an independent length-prefixed
 * gzip member (including its checksum) containing an ordinary MCF3 chunk. The retained
 * sample references avoid decoding this journal except after process death.
 */
internal class MotionChunkJournal private constructor(
    private val file: File,
    val segmentId: UUID,
    val chunkName: String
) {
    private val samples = ArrayList<MotionSensorSample>()
    private var checkpoints = 0
    private var committedLength = 0L
    val full: Boolean get() = checkpoints >= MAX_CHECKPOINTS
    val empty: Boolean get() = checkpoints == 0

    fun canAppend(count: Int) = !full && samples.size + count <= MAX_SAMPLES

    fun append(batch: List<MotionSensorSample>) {
        check(canAppend(batch.size))
        val frame = compress(batch)
        RandomAccessFile(file, "rw").use { output ->
            // Retry an interrupted write from the last successful boundary only.
            check(output.length() >= committedLength)
            if (output.length() != committedLength) output.setLength(committedLength)
            output.seek(committedLength)
            output.write(frame)
        }
        committedLength += frame.size
        samples.addAll(batch)
        checkpoints++
    }

    /** Publish only complete standard chunks. Keep the journal until Room acknowledges it. */
    fun publish() {
        check(!empty)
        val target = File(file.parentFile, chunkName)
        val temp = File(file.parentFile, "$chunkName.tmp")
        try {
            temp.outputStream().buffered().use { output ->
                GZIPOutputStream(output).use { MotionCaptureChunkFormat.encodeTo(samples, it) }
            }
            Files.move(
                temp.toPath(), target.toPath(),
                StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING
            )
        } finally {
            if (temp.exists()) temp.delete()
        }
    }

    fun retire() {
        if (!file.delete() && file.exists()) throw IOException("Cannot remove ${file.name}")
    }

    companion object {
        private const val MAX_CHECKPOINTS = 8
        // MCF3 has a 16-bit count. The current writer uses 500 samples per checkpoint.
        private const val MAX_SAMPLES = 0xffff
        private const val MAX_FRAME_BYTES = MAX_SAMPLES * 40 + 1024
        private val namePattern = Regex("""(chunk_[0-9]+)\.([0-9a-f-]{36})\.mcj""")

        fun create(directory: File, segmentId: UUID, index: Int): MotionChunkJournal {
            val stem = "chunk_${index.toString().padStart(5, '0')}"
            val file = File(directory, "$stem.$segmentId.mcj")
            check(!file.exists()) { "Existing journal: $file" }
            return MotionChunkJournal(file, segmentId, "$stem.bin.gz")
        }

        fun pending(directory: File): List<File> =
            directory.listFiles { file -> namePattern.matches(file.name) }.orEmpty().sortedBy { it.name }

        fun recover(file: File): MotionChunkJournal {
            val (_, stem, owner) = requireNotNull(namePattern.matchEntire(file.name)).groupValues
            val journal = MotionChunkJournal(file, UUID.fromString(owner), "$stem.bin.gz")
            RandomAccessFile(file, "r").use { input ->
                while (input.length() - input.filePointer >= Int.SIZE_BYTES) {
                    val length = input.readInt()
                    require(length in 1..MAX_FRAME_BYTES) { "Invalid frame in $file" }
                    // A crash may leave an incomplete final append. Never skip a corrupt
                    // complete frame: preserve the journal instead of publishing data loss.
                    if (input.length() - input.filePointer < length) break
                    val frame = ByteArray(length).also(input::readFully)
                    val bytes = GZIPInputStream(frame.inputStream()).use { it.readBytes() }
                    val batch = MotionCaptureChunkFormat.decode(bytes)
                    check(!journal.full && journal.samples.size + batch.size <= MAX_SAMPLES)
                    journal.samples.addAll(batch)
                    journal.checkpoints++
                    journal.committedLength = input.filePointer
                }
            }
            return journal
        }

        private fun compress(samples: List<MotionSensorSample>): ByteArray {
            val output = ByteArrayOutputStream(samples.size * 16)
            // Reserve a big-endian length prefix and submit the entire frame in one write.
            output.write(ByteArray(Int.SIZE_BYTES))
            GZIPOutputStream(output).use { MotionCaptureChunkFormat.encodeTo(samples, it) }
            val frame = output.toByteArray()
            ByteBuffer.wrap(frame).putInt(frame.size - Int.SIZE_BYTES)
            return frame
        }
    }
}
