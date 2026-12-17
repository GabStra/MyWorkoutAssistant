package com.gabstra.myworkoutassistant.data

import android.os.Handler
import android.os.Looper
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelKind
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorSample
import com.gabstra.myworkoutassistant.shared.motion.MotionSensorType
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.withContext

/** One ordered writer for hardware bursts, external readings and set transitions. */
internal class MotionSampleInbox(private val write: suspend (List<MotionSensorSample>) -> Unit) {
    // The sensor looper cannot suspend when a FIFO bursts during a chunk write.
    private val entries = Channel<suspend () -> Unit>(Channel.UNLIMITED)

    private val handler = Handler(Looper.getMainLooper())
    private var batchActive = false
    private var detector: MotionSensorType? = null
    private var pending = ArrayList<MotionSensorSample>()
    // Only the last queued batch can grow. The writer claims it under the same lock
    // as offer(), before touching its contents outside the lock.
    private var queuedTail: ArrayList<MotionSensorSample>? = null
    private val timeout = Runnable { synchronized(this) { publish() } }

    @Synchronized
    fun setWorkoutPhase(phase: MotionCaptureLabelKind?, detectorType: MotionSensorType?) {
        publish()
        queuedTail = null
        // Only exercise permits hardware delay. At rest the live stillness sample
        // dispatches the accumulated readings as soon as it arrives.
        batchActive = phase == MotionCaptureLabelKind.EXERCISE || phase == MotionCaptureLabelKind.REST
        detector = detectorType
    }

    // Serialize the partial batch with barriers and close, including calls from outside
    // the sensor looper. Rest stillness and external freeform readings never wait.
    @Synchronized
    fun offer(sample: MotionSensorSample): Boolean {
        if (!batchActive) return entries.trySend { write(listOf(sample)) }.isSuccess
        pending.add(sample)
        // A detector callback is the batch boundary, never the start of another
        // wait on top of the hardware FIFO. Bound auxiliary streams independently
        // in case the detector is missing, stalls or runs at a lower frequency.
        if (sample.sensorType == detector || pending.size >= MAX_BATCH_SIZE) return publish()
        if (pending.size == 1 && !handler.postDelayed(timeout, AUXILIARY_TIMEOUT_MS)) return publish()
        return true
    }

    private fun publish(): Boolean {
        if (pending.isEmpty()) return true
        if (pending.size > 1 || pending[0].sensorType != detector) handler.removeCallbacks(timeout)
        val tail = queuedTail
        if (tail != null && tail.size + pending.size <= MAX_BATCH_SIZE) {
            for (i in pending.indices) tail.add(pending[i])
            pending.clear()
            return true
        }
        val batch = pending
        pending = ArrayList()
        queuedTail = batch
        // Once dequeued, the tail cannot be recovered by the terminal drain if the
        // owner is cancelled at a checkpoint in the middle of this batch.
        return entries.trySend {
            synchronized(this) {
                if (queuedTail === batch) queuedTail = null
            }
            withContext(NonCancellable) { write(batch) }
        }.isSuccess
    }

    suspend fun consume() {
        for (entry in entries) entry()
    }

    suspend fun afterSamples(writer: Job, action: suspend () -> Unit) {
        val done = CompletableDeferred<Unit>()
        val completion = writer.invokeOnCompletion { error ->
            done.completeExceptionally(error ?: IllegalStateException("Capture writer stopped"))
        }
        try {
            val barrier: suspend () -> Unit = {
                try {
                    action()
                    done.complete(Unit)
                } catch (error: Throwable) {
                    done.completeExceptionally(error)
                    throw error
                }
            }
            synchronized(this) {
                publish()
                queuedTail = null
                entries.trySend(barrier).getOrThrow()
            }
            done.await()
        } finally {
            completion.dispose()
        }
    }

    @Synchronized
    fun close() {
        batchActive = false
        publish()
        queuedTail = null
        entries.close()
    }

    private companion object {
        const val AUXILIARY_TIMEOUT_MS = 100L
        const val MAX_BATCH_SIZE = 64
    }
}
