package com.gabstra.myworkoutassistant.composables

import android.content.Context
import android.os.Process
import android.util.Log
import com.gabstra.myworkoutassistant.motionrenderer.prepareMovement
import com.gabstra.myworkoutassistant.shared.Orange
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementRef
import com.gabstra.myworkoutassistant.shared.motion.ExerciseMovementStorage
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/** Prepares synced movements for display, one at a time and behind everything else. */
object MovementPreparationQueue {
    private val executor = Executors.newSingleThreadExecutor { task ->
        Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_BACKGROUND)
            task.run()
        }, "movement-preparation")
    }
    private val queued = ConcurrentHashMap.newKeySet<String>()

    fun prepare(context: Context, movementRef: ExerciseMovementRef) {
        if (!queued.add(movementRef.contentHash)) return
        val appContext = context.applicationContext
        executor.execute {
            try {
                val json = ExerciseMovementStorage.readMovementJson(appContext, movementRef)
                if (json == null) {
                    queued.remove(movementRef.contentHash)
                } else {
                    prepareMovement(
                        appContext, json,
                        isBundle = movementRef.format == ExerciseMovementRef.FORMAT_WEAR_MOVEMENT_BUNDLE_JSON,
                        primaryFill = Orange,
                    )
                }
            } catch (failure: Throwable) {
                // Running short of memory or space only means the movement is built while shown.
                queued.remove(movementRef.contentHash)
                Log.w("MovementPreparation", "Could not prepare ${movementRef.movementId}", failure)
            }
        }
    }
}
