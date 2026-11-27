package com.gabstra.myworkoutassistant.screens

/**
 * What the single primary action on the workout-completion screen currently does.
 *
 * Kept as a pure value so the loading/retry/verified states can be unit-tested without
 * a Compose host or a watch emulator. The screen must never imply the session was saved
 * before the completion row is confirmed in durable storage and the completion push has
 * settled, and it must never leave the screen while either condition is still in doubt.
 */
internal enum class WorkoutCompletionPrimaryAction {
    /** Completion is not durably confirmed yet; the action is a non-interactive status. */
    Saving,

    /**
     * The latest completion push conclusively failed for this session. Tapping retries the
     * single session-keyed push; a running or succeeded attempt never offers this action.
     */
    RetrySave,

    /** Persistence is confirmed; the local progression comparison is still calculating. */
    LoadingComparison,

    /** The comparison fallback expired; leave without waiting for it. */
    SkipComparison,

    /** The recap is visible and a comparison is available to open. */
    Next,

    /** Leave the completion screen; persistence is verified and the push has settled. */
    Done,
}

internal data class WorkoutCompletionActionState(
    val action: WorkoutCompletionPrimaryAction,
    val enabled: Boolean,
)

/**
 * Leaving the completion screen is only safe when both conditions hold:
 * - the session row was read back from durable storage (`persistenceVerified`), and
 * - the completion push coroutine returned (`pushSettled`), so it cannot later capture
 *   mutable workout state that belongs to a new session.
 */
internal fun workoutCompletionExitIsSafe(
    persistenceVerified: Boolean,
    pushSettled: Boolean,
): Boolean = persistenceVerified && pushSettled

internal fun resolveWorkoutCompletionPrimaryAction(
    persistenceSettledAndVerified: Boolean,
    retrySaveAvailable: Boolean,
    recapAvailable: Boolean,
    progressionDataCalculated: Boolean,
    progressionIsEmpty: Boolean,
    showingRecap: Boolean,
    progressionFallbackAvailable: Boolean,
): WorkoutCompletionActionState {
    if (!persistenceSettledAndVerified) {
        // No exit is offered here. The caller may already have a durable row while its
        // push is still settling; until that is resolved only a retry is actionable.
        return if (retrySaveAvailable) {
            WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.RetrySave, enabled = true)
        } else {
            WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.Saving, enabled = false)
        }
    }

    // Verified durable row but no recap payload: leaving is still safe.
    if (!recapAvailable) {
        return WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.Done, enabled = true)
    }

    if (!progressionDataCalculated) {
        return if (progressionFallbackAvailable) {
            WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.SkipComparison, enabled = true)
        } else {
            WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.LoadingComparison, enabled = false)
        }
    }

    if (progressionIsEmpty) {
        return WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.Done, enabled = true)
    }

    return if (showingRecap) {
        WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.Next, enabled = true)
    } else {
        WorkoutCompletionActionState(WorkoutCompletionPrimaryAction.Done, enabled = true)
    }
}