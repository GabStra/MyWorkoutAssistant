package com.gabstra.myworkoutassistant.reps

import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import com.gabstra.myworkoutassistant.shared.motion.SHADOW_REPS_FILE
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID
import kotlin.math.abs

internal data class ShadowConfirmation(
    val workout: UUID,
    val exercise: UUID,
    val definition: UUID,
    val set: UUID,
    val index: UInt,
    val side: UInt,
    val start: Long,
    val end: Long,
    val perSide: Boolean,
    val historical: Int?,
    val confirmed: Int
)

/** Bounded, downsampled mirror; never removes samples from the capture writer. */
internal class ShadowWindow {
    private val samples = ArrayDeque<MotionSensorSample>()
    private val latest = LongArray(MotionSensorType.entries.size)

    @Synchronized
    fun add(sample: MotionSensorSample) {
        val key = sample.sensorType.ordinal
        if (sample.epochTimeMs - latest[key] < 50) return
        latest[key] = sample.epochTimeMs
        samples.addLast(sample)
        while (samples.size > 90000 || samples.first().epochTimeMs < sample.epochTimeMs - 600000) {
            samples.removeFirst()
        }
    }

    @Synchronized
    fun snapshot(start: Long, end: Long): List<MotionSensorSample> =
        samples.filter { it.epochTimeMs in start..end }
}

/** Serialized by the coordinator. Only immutable IDs, numeric values and fixed tokens enter the CSV. */
internal class ShadowJournal(private val profile: File, private val directory: File) {
    // V2 keeps the CSV schema but uses a gyro-free movement grid and vote.
    private val version = "2"
    private val header = "version,session,workout,exercise,definition,setId,setIndex,side,startMs,endMs," +
        "prior,cycles,estimated,confirmed,error,reason,sensors,views,tiltAxis,tiltLow,tiltHigh,workMs,slowdownPercent"

    fun record(input: ShadowConfirmation, samples: List<MotionSensorSample>) {
        val ledger = File(profile, "rep-shadow-v1/${input.definition}.csv")
        val report = File(directory, SHADOW_REPS_FILE)
        val rows = read(ledger)
        val session = directory.name
        val past = rows.filter { it[1] != session && it[2] != input.workout.toString() &&
            it[9].toLong() < input.start && it[7] == input.side.toString() }
        val prior = input.historical?.takeIf { it > 0 } ?: past.lastOrNull {
            it[6] == input.index.toString()
        }?.get(13)?.toInt() ?: past.lastOrNull()?.get(13)?.toInt()
        val errors = mutableMapOf<String, MutableList<Int>>()
        // Retain earlier confirmations as priors, not gyro-dependent view scores.
        for (row in past.filter { it[0] == version }.takeLast(24)) {
            val label = row[13].toInt()
            for (entry in row[17].split('|').filter { it.isNotBlank() }) {
                val count = entry.substringAfter(':').toInt()
                errors.getOrPut(entry.substringBefore(':')) { mutableListOf() }.add(abs(count - label))
            }
        }
        val reliability = errors.mapValues { (_, values) ->
            (2 + values.sumOf { 1.0 / (1 + it) }) / (2 + values.size)
        }
        val result = ShadowRepEstimator.predict(
            samples, input.start, input.end, prior, input.perSide, reliability
        )
        val row = listOf(
            version, session, input.workout, input.exercise, input.definition, input.set, input.index,
            input.side, input.start, input.end, prior, result.cycles, result.estimate,
            input.confirmed, result.estimate?.minus(input.confirmed), result.reason, result.sensors,
            result.views.entries.joinToString("|") { "${it.key}:${it.value}" },
            result.tilt?.axis, result.tilt?.low, result.tilt?.high,
            result.timing?.workMs, result.timing?.slowdownPercent
        ).map { it?.toString().orEmpty() }
        fun replace(existing: List<List<String>>) = existing.filterNot {
            it[1] == session && it.subList(3, 8) == row.subList(3, 8)
        } + listOf(row)
        write(report, replace(read(report)))
        write(ledger, replace(rows).takeLast(96))
    }

    private fun read(file: File): List<List<String>> =
        // Rows written before rep timing have 21 columns; keep them as priors.
        if (!file.isFile) emptyList() else file.readLines().drop(1).map { it.split(',') }
            .filter { it.size == 21 || it.size == 23 }
            .map { it + List(23 - it.size) { "" } }

    private fun write(file: File, rows: List<List<String>>) {
        file.parentFile?.mkdirs()
        val temp = File(file.parentFile, file.name + ".tmp")
        temp.bufferedWriter().use { writer ->
            writer.appendLine(header)
            rows.forEach { writer.appendLine(it.joinToString(",")) }
        }
        Files.move(temp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    }
}
