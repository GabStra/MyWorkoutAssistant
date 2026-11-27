package com.gabstra.myworkoutassistant.e2e.driver

import android.content.Intent
import android.os.SystemClock
import android.view.KeyEvent
import androidx.test.platform.app.InstrumentationRegistry
import android.content.Context
import androidx.test.uiautomator.By
import androidx.test.uiautomator.Direction
import androidx.test.uiautomator.StaleObjectException
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.gabstra.myworkoutassistant.composables.SetValueSemantics
import com.gabstra.myworkoutassistant.e2e.E2ETestTimings
import com.gabstra.myworkoutassistant.e2e.WearRestScreenSelector
import com.gabstra.myworkoutassistant.e2e.helpers.WearWorkoutStateMutationHelper
import com.gabstra.myworkoutassistant.shared.R as SharedR
import java.util.regex.Pattern

/**
 * Reusable UI driver for common workout E2E interactions.
 * Keeps interaction patterns in one place so tests remain scenario-focused.
 */
class WearWorkoutDriver(
    private val device: UiDevice,
    private val longPressByDesc: (String, Long) -> Unit
) {
    private companion object {
        const val MaxScrollSteps = 12
        const val SwipeSteps = 20
        const val ScrollSwipeSteps = 60
        const val PagerSwipeSteps = 120
    }

    data class RecoveryResumeResult(
        val enteredWorkout: Boolean,
        val resumeActionAtMs: Long?,
        val enteredWorkoutAtMs: Long?
    )

    data class TimedDurationReadResult(
        val seconds: Int,
        val readAtMs: Long
    )

    data class ProcessKillResult(
        val homePressedAtMs: Long,
        val killIssuedAtMs: Long
    )

    fun clickObjectOrAncestor(obj: UiObject2) {
        clickObjectOrAncestorInternal(obj)
    }

    /**
     * Taps the node's own current centre instead of walking to a clickable ancestor. Use for
     * Compose list actions where the ancestor may be a scrolled container whose centre is a
     * different control.
     */
    fun clickObjectCenter(obj: UiObject2): Boolean {
        return try {
            val bounds = obj.visibleBounds
            if (bounds.width() <= 0 || bounds.height() <= 0) return false
            device.click(bounds.centerX(), bounds.centerY())
        } catch (_: StaleObjectException) {
            false
        }
    }

    fun waitForText(text: String, timeoutMs: Long): Boolean {
        return device.wait(Until.hasObject(By.text(text)), timeoutMs)
    }

    fun clickText(text: String, timeoutMs: Long) {
        val obj = device.wait(Until.findObject(By.text(text)), timeoutMs)
        require(obj != null) {
            "Timed out waiting for UI object with text '$text' to appear"
        }
        clickObjectOrAncestorInternal(obj)
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
    }

    fun clickLabel(label: String, timeoutMs: Long) {
        val obj = device.wait(Until.findObject(By.desc(label)), timeoutMs)
            ?: device.wait(Until.findObject(By.text(label)), timeoutMs)
        require(obj != null) {
            "Timed out waiting for UI object with label '$label' to appear"
        }
        clickObjectOrAncestorInternal(obj)
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
    }

    fun openRunningControls(timeoutMs: Long = 5_000) {
        device.pressKeyCode(KeyEvent.KEYCODE_STEM_1)
        require(device.wait(Until.hasObject(By.text("RUN CONTROLS")), timeoutMs)) {
            "Hardware button did not open running controls"
        }
    }

    fun scrollUntilFound(
        selector: BySelector,
        direction: Direction,
        initialWaitMs: Long = 1_000
    ): UiObject2? {
        findVisibleObject(selector, initialWaitMs)?.let { return it }

        // Use real gestures instead of UiObject2.scroll(): Compose list semantics can reject
        // scroll() even though the same list scrolls normally with a fling/swipe. The pager
        // also exposes itself as a scrollable ancestor, so driving raw gestures over the
        // content area avoids picking the wrong container on nested pager/list screens.
        val width = device.displayWidth
        val height = device.displayHeight
        val centerX = width / 2
        repeat(MaxScrollSteps) {
            findVisibleObject(selector, 0)?.let { return it }
            when (direction) {
                Direction.DOWN -> device.swipe(
                    centerX, (height * 0.78f).toInt(), centerX, (height * 0.30f).toInt(), ScrollSwipeSteps
                )
                Direction.UP -> device.swipe(
                    centerX, (height * 0.35f).toInt(), centerX, (height * 0.80f).toInt(), ScrollSwipeSteps
                )
                Direction.LEFT -> device.swipe(
                    (width * 0.80f).toInt(), height / 2, (width * 0.20f).toInt(), height / 2, ScrollSwipeSteps
                )
                Direction.RIGHT -> device.swipe(
                    (width * 0.20f).toInt(), height / 2, (width * 0.80f).toInt(), height / 2, ScrollSwipeSteps
                )
            }
            // Wear's transforming list keeps animating after the touch ends; wait it out so
            // callers do not tap coordinates captured mid-settle.
            SystemClock.sleep(250)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }

        SystemClock.sleep(250)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        return findVisibleObject(selector, 0)
    }

    private fun findVisibleObject(selector: BySelector, timeoutMs: Long): UiObject2? {
        if (timeoutMs > 0) {
            device.wait(Until.findObject(selector), timeoutMs)
        }
        val obj = device.findObject(selector) ?: return null
        val bounds = obj.visibleBounds
        if (bounds.width() <= 0 || bounds.height() <= 0) {
            return null
        }
        val centerX = bounds.centerX()
        val centerY = bounds.centerY()
        val displayWidth = device.displayWidth
        val displayHeight = device.displayHeight
        if (centerX < 0 || centerY < 0 || centerX >= displayWidth || centerY >= displayHeight) {
            return null
        }
        // A partially visible item at the bottom edge is easy to miss while a list is still
        // settling, so require the primary tap area to sit comfortably inside the viewport.
        if (centerY < displayHeight * 0.12f || centerY > displayHeight * 0.86f ||
            centerX < displayWidth * 0.12f || centerX > displayWidth * 0.88f
        ) {
            return null
        }
        // Reject centers that fall outside the round display's usable area.
        val halfWidth = displayWidth / 2f
        val halfHeight = displayHeight / 2f
        val normalizedX = (centerX - halfWidth) / halfWidth
        val normalizedY = (centerY - halfHeight) / halfHeight
        if (normalizedX * normalizedX + normalizedY * normalizedY > 0.90f * 0.90f) {
            return null
        }
        return obj
    }

    /**
     * Scrolls within a specific container until the selector is found.
     * Use when the default scrollable (e.g. horizontal pager) would scroll the wrong element.
     */
    fun scrollUntilFoundWithin(
        containerSelector: BySelector,
        selector: BySelector,
        direction: Direction,
        initialWaitMs: Long = 1_000
    ): UiObject2? {
        device.wait(Until.findObject(selector), initialWaitMs)?.let { return it }

        val container = device.findObject(containerSelector) ?: return null
        val scrollable = if (container.isScrollable) {
            container
        } else {
            container.findObject(By.scrollable(true)) ?: return null
        }
        return runCatching {
            scrollable.scrollUntil(direction, Until.findObject(selector))
        }.getOrNull()
    }

    /**
     * Swipes the horizontal pager to change pages.
     * On Wear, Direction.LEFT advances to the next page (swipe left = content moves left = next).
     */
    fun navigateToPagerPage(direction: Direction) {
        val width = device.displayWidth
        val height = device.displayHeight
        val swipeY = (height * 0.50).toInt().coerceAtLeast(1)

        // A 20 ms flick can exceed the snap pager's velocity threshold and skip a whole page,
        // which made fixed-count traversals land on the wrong page. A deliberate drag keeps the
        // released velocity inside one page and still settles on the nearest page.
        if (direction == Direction.LEFT) {
            val startX = (width * 0.8).toInt().coerceAtMost(width - 1)
            val endX = (width * 0.2).toInt().coerceAtLeast(0)
            device.swipe(startX, swipeY, endX, swipeY, PagerSwipeSteps)
        } else {
            val startX = (width * 0.2).toInt().coerceAtLeast(0)
            val endX = (width * 0.8).toInt().coerceAtMost(width - 1)
            device.swipe(startX, swipeY, endX, swipeY, PagerSwipeSteps)
        }
        SystemClock.sleep(750)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
    }

    /**
     * Moves through the horizontal workout pager until [target] is present, checking after every
     * single page so a skipped page is corrected instead of failing a fixed-count loop. Scans
     * forward first, then backward twice as far to recover when the start page was already past
     * the target.
     */
    fun navigateToPagerPageUntilVisible(
        target: BySelector,
        maxSwipesPerDirection: Int = 6,
        perStepTimeoutMs: Long = 1_000,
    ): Boolean {
        if (device.wait(Until.hasObject(target), perStepTimeoutMs)) return true

        repeat(maxSwipesPerDirection) {
            navigateToPagerPage(Direction.RIGHT)
            if (device.wait(Until.hasObject(target), perStepTimeoutMs)) return true
        }

        repeat(maxSwipesPerDirection * 2) {
            navigateToPagerPage(Direction.LEFT)
            if (device.wait(Until.hasObject(target), perStepTimeoutMs)) return true
        }

        return device.wait(Until.hasObject(target), perStepTimeoutMs)
    }

    /**
     * Navigates to the Exercises page (ExercisesPage) by swiping left until it is visible.
     * Works from RestScreen or ExerciseScreen where the pager includes an exercises tab.
     *
     * @param maxSwipes Maximum number of swipes to attempt
     * @return true if the exercises page became visible, false otherwise
     */
    fun navigateToExercisesPage(maxSwipes: Int = 4): Boolean {
        val exercisesPageSelector = By.desc("Exercise sets viewer")
        var swipeCount = 0
        while (swipeCount < maxSwipes) {
            if (waitForAnyObject(timeoutMs = 1_000, selectors = arrayOf(exercisesPageSelector))) {
                return true
            }
            navigateToPagerPage(Direction.LEFT)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
            swipeCount++
        }
        return waitForAnyObject(timeoutMs = 2_000, selectors = arrayOf(exercisesPageSelector))
    }

    fun clickWorkoutActionOnPager(actionText: String, maxSwipes: Int = 4, timeoutMs: Long = 8_000) {
        fun tryFindAction(): UiObject2? {
            return device.wait(
                Until.findObject(By.text(actionText)),
                timeoutMs.coerceAtMost(1_500)
            )
        }

        tryFindAction()?.let { action ->
            clickObjectOrAncestorInternal(action)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
            return
        }

        repeat(maxSwipes) {
            navigateToPagerPage(Direction.RIGHT)
            tryFindAction()?.let { action ->
                clickObjectOrAncestorInternal(action)
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                return
            }
        }

        repeat(maxSwipes * 2) {
            navigateToPagerPage(Direction.LEFT)
            tryFindAction()?.let { action ->
                clickObjectOrAncestorInternal(action)
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                return
            }
        }

        error("Could not find workout action '$actionText' within bidirectional pager scan.")
    }

    private fun navigateToButtonsPage(
        isOnButtonsPage: () -> Boolean,
        canProceed: (() -> Boolean)? = null,
        maxSwipesPerDirection: Int = 4
    ): Boolean {
        fun probe(): Boolean = isOnButtonsPage() || (canProceed?.invoke() == true)

        if (probe()) {
            return true
        }

        repeat(maxSwipesPerDirection) {
            navigateToPagerPage(Direction.RIGHT)
            if (probe()) {
                return true
            }
        }

        repeat(maxSwipesPerDirection * 2) {
            navigateToPagerPage(Direction.LEFT)
            if (probe()) {
                return true
            }
        }

        return probe()
    }

    /**
     * Finds an element, scrolling in the given directions if not immediately visible.
     * Use when content may be off-screen (e.g. in a scrollable list).
     *
     * @param selector Selector for the element
     * @param initialWaitMs Time to wait before attempting scroll
     * @param directions Directions to try scrolling (e.g. UP then DOWN)
     * @return The found UiObject2, or null if not found
     */
    fun findWithScrollFallback(
        selector: BySelector,
        initialWaitMs: Long = 2_000,
        directions: List<Direction> = listOf(Direction.UP, Direction.DOWN)
    ): UiObject2? {
        device.wait(Until.findObject(selector), initialWaitMs)?.let { return it }
        for (direction in directions) {
            scrollUntilFound(selector, direction, 500)?.let { return it }
        }
        return null
    }

    fun dismissResumeDialogIfPresent(timeoutMs: Long = 2_000) {
        val resumeVisible = device.wait(Until.hasObject(By.textContains("Resume")), timeoutMs)
        if (resumeVisible) {
            device.pressBack()
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }
    }

    /**
     * Waits until the recovery (incomplete workout) dialog is visible.
     * Returns true if any of the recovery dialog indicators appear within [timeoutMs].
     */
    fun waitForRecoveryDialog(timeoutMs: Long): Boolean {
        return pollUntil(timeoutMs = timeoutMs, intervalMs = E2ETestTimings.SHORT_IDLE_MS) {
            isRecoveryDialogVisible()
        }
    }

    /**
     * Returns true if the recovery dialog is currently visible (no wait).
     */
    fun isRecoveryDialogVisible(): Boolean {
        return device.hasObject(By.desc("Recovery resume action")) ||
            device.hasObject(By.desc("Recovery discard action")) ||
            device.hasObject(
                By.text(
                    InstrumentationRegistry.getInstrumentation().targetContext
                        .getString(SharedR.string.recovery_resume_or_discard_body)
                )
            )
    }

    /**
     * Clicks the Discard action in the recovery dialog.
     * Returns true when the dialog is no longer visible after retries.
     */
    fun clickRecoveryDiscard(timeoutMs: Long = 5_000): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            if (!isRecoveryDialogVisible()) return true

            val discard = scrollUntilFound(
                selector = By.desc("Recovery discard action"),
                direction = Direction.DOWN,
                initialWaitMs = 400
            )
                ?: scrollUntilFound(
                    selector = By.desc("Recovery discard action"),
                    direction = Direction.UP,
                    initialWaitMs = 200
                )
                ?: device.wait(Until.findObject(By.desc("Recovery discard action")), 500)
                ?: device.wait(Until.findObject(By.text("Discard")), 500)
                ?: device.findObject(By.textContains("Discard"))

            if (discard != null) {
                clickObjectOrAncestorInternal(discard)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery discard action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return true
                }

                // Compose/Wear semantics can resolve to non-clickable wrapper nodes.
                // Retry with coordinate click against a clickable ancestor.
                clickBestEffortOnObjectOrAncestor(discard)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery discard action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return true
                }

                runCatching { longPressByDesc("Recovery discard action", 1_200) }
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery discard action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return true
                }
            }

            scrollRecoveryDialogDown()
        }

        return !isRecoveryDialogVisible()
    }

    /**
     * Clicks the Dismiss action in the recovery dialog. Fails if not found within [timeoutMs].
     */
    fun clickRecoveryDismiss(timeoutMs: Long = 5_000) {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            if (!isRecoveryDialogVisible()) return

            val dismiss = device.wait(Until.findObject(By.text("Dismiss")), 400)
                ?: scrollUntilFound(
                selector = By.desc("Recovery dismiss action"),
                direction = Direction.DOWN,
                initialWaitMs = 400
            )
                ?: scrollUntilFound(
                    selector = By.desc("Recovery dismiss action"),
                    direction = Direction.UP,
                    initialWaitMs = 200
                )
                ?: device.wait(Until.findObject(By.desc("Recovery dismiss action")), 500)
                ?: device.wait(Until.findObject(By.text("Dismiss")), 500)
                ?: device.findObject(By.textContains("Dismiss"))

            if (dismiss != null) {
                val textTarget = if (dismiss.text.equals("Dismiss", ignoreCase = true)) {
                    dismiss
                } else {
                    device.findObject(By.text("Dismiss")) ?: dismiss
                }
                val bounds = textTarget.visibleBounds
                val centerX = bounds.centerX()
                val centerY = minOf(bounds.centerY(), (device.displayHeight * 0.8f).toInt())
                if (centerX in 0 until device.displayWidth && centerY in 0 until device.displayHeight) {
                    // A partially clipped Wear button can report a clickable ancestor whose raw
                    // center lies below the display. Tap the visible semantic node instead.
                    device.click(centerX, centerY)
                } else {
                    scrollRecoveryDialogDown()
                    continue
                }
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery dismiss action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return
                }

                clickBestEffortOnObjectOrAncestor(dismiss)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery dismiss action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return
                }
            }

            scrollRecoveryDialogDown()
        }

        error("Timed out waiting for recovery dismiss action (desc or text 'Dismiss') to appear")
    }

    fun openWorkoutDetailAndStartOrResume(
        workoutName: String,
        timeoutMs: Long
    ): String {
        val openWorkoutDesc = "Open workout: $workoutName"
        val detailDesc = "Workout detail: $workoutName"
        val deadline = System.currentTimeMillis() + timeoutMs
        var lastDetailVisible = false

        while (System.currentTimeMillis() < deadline) {
            if (device.hasObject(By.desc(detailDesc))) {
                lastDetailVisible = true
                val action = findWorkoutDetailPrimaryAction(
                    timeoutMs = (deadline - System.currentTimeMillis()).coerceAtMost(2_000L)
                )
                if (action != null) {
                    clickDetailPrimaryAction(action)
                    return action.first
                }
                continue
            }

            val openWorkout = device.wait(Until.findObject(By.desc(openWorkoutDesc)), 1_000)
                ?: device.wait(Until.findObject(By.text(workoutName)), 1_000)
            require(openWorkout != null) { "Workout '$workoutName' not visible to tap" }

            clickObjectOrAncestorInternal(openWorkout)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

            val remainingForDetail = (deadline - System.currentTimeMillis()).coerceAtLeast(1_000L)
            lastDetailVisible =
                device.wait(Until.hasObject(By.desc(detailDesc)), remainingForDetail.coerceAtMost(4_000L)) ||
                    device.wait(Until.hasObject(By.text(workoutName)), remainingForDetail.coerceAtMost(2_000L))

            if (!lastDetailVisible) {
                continue
            }

            val action = findWorkoutDetailPrimaryAction(
                timeoutMs = (deadline - System.currentTimeMillis()).coerceAtMost(8_000L)
            )
            if (action != null) {
                clickDetailPrimaryAction(action)
                return action.first
            }

            // Keep the detail page open while its record check and recomposition settle. Backing
            // out here restarts the same loading work and can hide the action until the deadline.
            continue
        }

        if (!lastDetailVisible) {
            error("Workout detail with '$workoutName' not visible")
        }
        error("Neither 'Start' nor 'Resume' is visible for workout '$workoutName'")
    }

    fun discardIncompleteWorkoutFromDetail(
        workoutName: String,
        timeoutMs: Long
    ): Boolean {
        val openWorkoutDesc = "Open workout: $workoutName"
        val detailDesc = "Workout detail: $workoutName"
        val deadline = System.currentTimeMillis() + timeoutMs

        while (System.currentTimeMillis() < deadline) {
            val openWorkout = device.wait(Until.findObject(By.desc(openWorkoutDesc)), 1_000)
                ?: device.wait(Until.findObject(By.text(workoutName)), 1_000)
            if (openWorkout == null) {
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                continue
            }

            clickObjectOrAncestorInternal(openWorkout)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

            val detailVisible =
                device.wait(Until.hasObject(By.desc(detailDesc)), 3_000) ||
                    device.wait(Until.hasObject(By.text(workoutName)), 2_000)
            if (!detailVisible) {
                continue
            }

            val primaryAction = findWorkoutDetailPrimaryAction(timeoutMs = 5_000)
            if (primaryAction?.first != "resume") {
                device.pressBack()
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                continue
            }

            val discardButton = scrollUntilFound(
                selector = By.desc("Discard incomplete workout"),
                direction = Direction.DOWN,
                initialWaitMs = 400
            )
                ?: scrollUntilFound(
                    selector = By.desc("Discard incomplete workout"),
                    direction = Direction.UP,
                    initialWaitMs = 200
                )
                ?: device.wait(Until.findObject(By.desc("Discard incomplete workout")), 1_000)
                ?: device.wait(Until.findObject(By.text("Discard")), 1_000)

            if (discardButton != null) {
                clickObjectOrAncestorInternal(discardButton)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

                val doneVisible = device.wait(Until.hasObject(By.desc("Done")), 3_000) ||
                    device.wait(Until.hasObject(By.text("Done")), 1_000)
                if (doneVisible) {
                    longPressByDesc("Done", 5_000)
                    device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                    return true
                }
            }

            device.pressBack()
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }

        return false
    }

    fun killAppProcess(packageName: String, settleMs: Long = 1_000) {
        killAppProcessTimed(packageName = packageName, settleMs = settleMs)
    }

    fun killAppProcessTimed(packageName: String, settleMs: Long = 1_000): ProcessKillResult {
        // Move app to background first so pause/stop persistence hooks run.
        val homePressedAtMs = System.currentTimeMillis()
        device.pressHome()
        if (settleMs > 0) {
            device.waitForIdle(settleMs)
        }
        val killIssuedAtMs = System.currentTimeMillis()
        device.executeShellCommand("am kill $packageName")
        if (settleMs > 0) {
            device.waitForIdle(settleMs)
        }
        return ProcessKillResult(
            homePressedAtMs = homePressedAtMs,
            killIssuedAtMs = killIssuedAtMs
        )
    }

    fun readTimedDurationSeconds(
        perAttemptTimeoutMs: Long = 2_000,
        attempts: Int = 5
    ): Int {
        return readTimedDurationSecondsTimed(
            perAttemptTimeoutMs = perAttemptTimeoutMs,
            attempts = attempts,
            idleBetweenAttempts = true,
            requireTimerSemantics = false
        ).seconds
    }

    fun readTimedDurationSecondsTimed(
        perAttemptTimeoutMs: Long = 2_000,
        attempts: Int = 5,
        idleBetweenAttempts: Boolean = false,
        requireTimerSemantics: Boolean = false
    ): TimedDurationReadResult {
        repeat(attempts) {
            val timerRoot = device.wait(
                Until.findObject(By.descContains(SetValueSemantics.TimedDurationValueDescription)),
                perAttemptTimeoutMs
            )
            val timerText = timerRoot?.let { findTimerText(it) }
                ?: if (!requireTimerSemantics) {
                    device.findObjects(By.textContains(":"))
                        .mapNotNull { node -> runCatching { node.text }.getOrNull() }
                        .firstOrNull { it.matches(Regex("\\d{2}:\\d{2}(?::\\d{2})?")) }
                } else {
                    null
                }

            if (!timerText.isNullOrBlank()) {
                return TimedDurationReadResult(
                    seconds = parseTimerTextToSeconds(timerText),
                    readAtMs = System.currentTimeMillis()
                )
            }
            if (idleBetweenAttempts) {
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            }
        }

        error("Could not read timed duration value from UI")
    }

    fun completeCurrentSet(timeoutMs: Long = 5_000) {
        repeat(4) { attempt ->
            device.pressBack()
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

            if (tryConfirmLongPressDialog(timeoutMs)) {
                return
            }

            // Tutorial overlays occasionally consume back/gesture input before dialog appears.
            dismissGotItIfPresent()
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

            // Retry once more quickly in the same attempt after dismissing overlays.
            if (tryConfirmLongPressDialog(1_500)) {
                return
            }

            // Let the UI settle before next back attempt.
            if (attempt < 3) {
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
            }
        }

        val doneVisible = device.hasObject(By.desc("Done"))
        val skipRestVisible = device.hasObject(By.text("Skip Rest"))
        val setTypeVisible =
            device.hasObject(By.descContains(SetValueSemantics.WeightSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.BodyWeightSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.TimedDurationSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.EnduranceSetTypeDescription))
        val restTypeVisible = device.hasObject(WearRestScreenSelector.byDescription())
        val debugState = listOf(
            "doneVisible=$doneVisible",
            "skipRestVisible=$skipRestVisible",
            "setTypeVisible=$setTypeVisible",
            "restTypeVisible=$restTypeVisible"
        ).joinToString(", ")
        error("Timed out waiting for set confirmation dialog ('Done'). State: $debugState")
    }

    fun confirmLongPressDialog(timeoutMs: Long = 5_000) {
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        longPressByDesc("Done", timeoutMs)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
    }

    private fun tryConfirmLongPressDialog(timeoutMs: Long): Boolean {
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        val hasDone = waitForAnyObject(
            timeoutMs = timeoutMs,
            selectors = arrayOf(By.desc("Done"))
        )
        if (!hasDone) {
            return false
        }
        longPressByDesc("Done", timeoutMs)
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)

        // Validate the dialog actually closed; otherwise treat as failed confirmation.
        val dismissed = device.wait(Until.gone(By.desc("Done")), 1_500)
        if (!dismissed && device.hasObject(By.desc("Done"))) {
            return false
        }
        return true
    }

    /**
     * Reads the weight displayed on the current set screen (e.g. Weight Set screen).
     * Uses [SetValueSemantics.WeightValueDescription]; parses text or content description to Double.
     * Waits for the weight (or Weight Set screen) to appear and retries a few times to allow pager/UI to settle.
     * @return The weight in kg, or null if not found / parse failed.
     */
    fun readWeightOnSetScreen(timeoutMs: Long = 5_000): Double? {
        if (!waitForWeightSetScreen(timeoutMs)) {
            return readWeightFromScreenFallback(timeoutMs)
        }
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val target = device.findObject(By.descContains(SetValueSemantics.WeightValueDescription))
                ?: device.findObject(By.descContains(SetValueSemantics.WeightSetTypeDescription))
            if (target != null) {
                val raw = readValueTextFromNode(target)
                raw?.let(::parseLeadingNumber)?.let { return it }
            }
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }
        return readWeightFromScreenFallback(E2ETestTimings.SHORT_IDLE_MS)
    }

    private fun parseLeadingNumber(value: String): Double? {
        return Regex("""[-+]?\d+(?:[.,]\d+)?""")
            .find(value)
            ?.value
            ?.replace(",", ".")
            ?.toDoubleOrNull()
    }

    /**
     * Fallback: find visible text that looks like a weight value.
     * Used when semantics are not exposed (e.g. on a pager page).
     */
    private fun readWeightFromScreenFallback(timeoutMs: Long): Double? {
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        val deadline = System.currentTimeMillis() + timeoutMs
        val weightPattern = Pattern.compile("^[0-9]+([.,][0-9]+)?$")
        while (System.currentTimeMillis() < deadline) {
            val nodes = device.findObjects(By.text(weightPattern))
            for (node in nodes) {
                val text = node.text?.trim()?.replace(",", ".") ?: continue
                val value = text.toDoubleOrNull() ?: continue
                if (value in 0.0..500.0) return value
            }
            device.waitForIdle(300)
        }
        return null
    }

    /**
     * Waits until the Weight Set screen or weight value is visible (e.g. after pager settles).
     */
    fun waitForWeightSetScreen(timeoutMs: Long): Boolean {
        return waitForAnyObject(
            timeoutMs = timeoutMs,
            selectors = arrayOf(
                By.descContains(SetValueSemantics.WeightValueDescription),
                By.descContains(SetValueSemantics.WeightSetTypeDescription)
            )
        )
    }

    private fun readValueTextFromNode(target: UiObject2): String? {
        return try {
            val directText = target.text?.trim()
            if (!directText.isNullOrBlank()) return directText
            val queue = ArrayDeque<UiObject2>()
            queue.add(target)
            while (queue.isNotEmpty()) {
                val node = queue.removeFirst()
                val nodeText = node.text?.trim()
                if (!nodeText.isNullOrBlank()) return nodeText
                runCatching { node.children }.getOrDefault(emptyList()).forEach { queue.addLast(it) }
            }
            val desc = target.contentDescription?.trim()
            if (!desc.isNullOrBlank()) {
                val parts = desc.split(":", limit = 2)
                if (parts.size == 2) {
                    val candidate = parts[1].trim()
                    if (candidate.isNotBlank()) return candidate
                }
            }
            null
        } catch (_: StaleObjectException) {
            null
        }
    }

    /**
     * On the auto-regulation (or calibration) RIR screen: select the given RIR value via the picker,
     * then confirm. Assumes RIR screen is already visible (e.g. "0 = Form Breaks" text present).
     * Default RIR is 2; use Add/Subtract to reach [targetRir], then Back to close picker, Back to open
     * confirm dialog, long-press Done to confirm.
     */
    fun selectRIRAndConfirm(targetRir: Int, timeoutMs: Long = 8_000) {
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        val rirNode = device.wait(Until.findObject(By.desc("RIR value")), timeoutMs)
            ?: error("RIR value control not found within ${timeoutMs}ms")
        rirNode.longClick()
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        val steps = targetRir - 2
        when {
            steps < 0 -> repeat(-steps) {
                clickLabel("Subtract", 2_000)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            }
            steps > 0 -> repeat(steps) {
                clickLabel("Add", 2_000)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            }
        }
        device.pressBack()
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        device.pressBack()
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        val hasDone = device.wait(Until.hasObject(By.desc("Done")), timeoutMs)
        require(hasDone) { "Confirm RIR dialog (Done) did not appear" }
        longPressByDesc("Done", timeoutMs)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
    }

    fun skipRest(timeoutMs: Long = 3_000) {
        if (WearWorkoutStateMutationHelper.skipCurrentRest(device, timeoutMs = timeoutMs)) {
            return
        }

        if (!device.hasObject(By.text("Skip rest?"))) {
            device.pressBack()
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        }
        if (!device.hasObject(By.text("Skip rest?"))) {
            device.pressBack()
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        }

        val dialogAppeared = waitForAnyObject(timeoutMs = timeoutMs, selectors = arrayOf(By.text("Skip rest?")))
        require(dialogAppeared) { "Skip rest dialog did not appear" }
        longPressByDesc("Done", timeoutMs)
    }

    fun skipExercise(timeoutMs: Long = 5_000) {
        val skipActionSelectors = arrayOf(
            By.desc("Skip exercise action"),
            By.text("Skip exercise"),
            By.desc("Skip exercise")
        )
        fun findSkipExerciseAction(waitMs: Long = 400): UiObject2? {
            return device.wait(Until.findObject(By.desc("Skip exercise action")), waitMs)
                ?: device.wait(Until.findObject(By.text("Skip exercise")), waitMs)
                ?: device.wait(Until.findObject(By.desc("Skip exercise")), waitMs)
        }

        fun scrollButtonsPageDownUntilSkipVisible(): UiObject2? {
            findSkipExerciseAction()?.let { return it }

            val scrollable = device.findObject(By.desc("Workout controls page"))
                ?: device.findObjects(By.scrollable(true)).firstOrNull { candidate ->
                    candidate.contentDescription != "Horizontal workout pager"
                }
            if (scrollable != null) {
                skipActionSelectors.forEach { selector ->
                    runCatching {
                        scrollable.scrollUntil(Direction.DOWN, Until.findObject(selector))
                    }.getOrNull()?.let { return it }
                }
            }

            repeat(20) {
                verticalSwipe(Direction.DOWN)
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                findSkipExerciseAction()?.let { return it }
            }

            return null
        }

        fun openSkipExerciseDialog(action: UiObject2) {
            clickObjectOrAncestorInternal(action)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)

            val dialogAppeared = waitForAnyObject(
                timeoutMs = timeoutMs,
                selectors = arrayOf(
                    By.text("Skip exercise"),
                    By.text("Skip all remaining sets for this exercise?")
                )
            )
            require(dialogAppeared) { "Skip exercise dialog did not appear" }
        }

        navigateToPagerPage(Direction.RIGHT)
        navigateToPagerPage(Direction.RIGHT)
        navigateToPagerPage(Direction.RIGHT)
        val skipAction = scrollButtonsPageDownUntilSkipVisible()
        require(skipAction != null) {
            val visibleTexts = device.findObjects(By.text(Pattern.compile(".+")))
                .mapNotNull { it.text }
                .distinct()
            val visibleDescriptions = device.findObjects(By.desc(Pattern.compile(".+")))
                .mapNotNull { it.contentDescription }
                .distinct()
            "Could not find 'Skip exercise' after navigating to and scrolling the controls page. " +
                "visibleTexts=$visibleTexts visibleDescriptions=$visibleDescriptions"
        }
        openSkipExerciseDialog(skipAction)
        longPressByDesc("Done", timeoutMs)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
    }

    fun finishEarly(timeoutMs: Long = 5_000) {
        val finishActionSelectors = arrayOf(
            By.text("Finish early"),
            By.desc("Finish early")
        )
        val buttonsPageAnchors = arrayOf(
            By.text("Keep screen on"),
            By.textContains("Screen can dim"),
            By.textContains("This exercise keeps the screen on"),
            By.text("Back"),
            By.text("Go Home"),
            By.desc("Go Home")
        )

        fun findFinishEarlyAction(waitMs: Long = 400): UiObject2? {
            return device.wait(Until.findObject(By.text("Finish early")), waitMs)
                ?: device.wait(Until.findObject(By.desc("Finish early")), waitMs)
        }

        fun isOnButtonsPage(): Boolean {
            return buttonsPageAnchors.any(device::hasObject) || finishActionSelectors.any(device::hasObject)
        }

        fun scrollButtonsPageDownUntilFinishVisible(): UiObject2? {
            findFinishEarlyAction()?.let { return it }

            val scrollable = device.findObject(By.scrollable(true))
            if (scrollable != null) {
                finishActionSelectors.forEach { selector ->
                    runCatching {
                        scrollable.scrollUntil(Direction.DOWN, Until.findObject(selector))
                    }.getOrNull()?.let { return it }
                }
            }

            repeat(6) {
                verticalSwipe(Direction.DOWN)
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                findFinishEarlyAction()?.let { return it }
            }

            return null
        }

        fun openFinishEarlyDialog() {
            val action = scrollButtonsPageDownUntilFinishVisible()
            require(action != null) { "Could not find 'Finish early' after scrolling the buttons page." }
            clickObjectOrAncestorInternal(action)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)

            val dialogAppeared = waitForAnyObject(
                timeoutMs = timeoutMs,
                selectors = arrayOf(
                    By.text("Finish early"),
                    By.text("End the workout now? All remaining exercises and sets will be skipped.")
                )
            )
            require(dialogAppeared) { "Finish early dialog did not appear" }
        }

        require(navigateToButtonsPage(::isOnButtonsPage, canProceed = { findFinishEarlyAction(1_000) != null })) {
            "Could not navigate to the buttons page before attempting to finish early."
        }
        openFinishEarlyDialog()
        longPressByDesc("Done", timeoutMs)
        device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
    }

    fun waitForWorkoutCompletion(timeoutMs: Long = 10_000) {
        val deadline = System.currentTimeMillis() + timeoutMs
        var completedVisible = false
        while (System.currentTimeMillis() < deadline && !completedVisible) {
            completedVisible =
                device.hasObject(By.text("Completed")) ||
                    device.hasObject(By.text("COMPLETED")) ||
                    device.hasObject(By.text("Workout completed")) ||
                    device.hasObject(By.text("Go Home")) ||
                    device.hasObject(By.desc("Go Home")) ||
                    device.hasObject(By.text("My Workout Assistant"))
            if (!completedVisible) {
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            }
        }
        require(completedVisible) { "Workout completion screen did not appear" }
    }

    fun resumeOrEnterRecoveredWorkout(
        workoutName: String,
        inWorkoutSelector: BySelector,
        timeoutMs: Long = 10_000
    ): Boolean {
        return resumeOrEnterRecoveredWorkoutTimed(
            workoutName = workoutName,
            inWorkoutSelector = inWorkoutSelector,
            timeoutMs = timeoutMs
        ).enteredWorkout
    }

    fun clickRecoveryResume(
        timeoutMs: Long = 10_000,
        useRestartTimer: Boolean = false,
        useRestartCalibration: Boolean = false
    ): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        var timerChoiceSelected = false
        var calibrationChoiceSelected = false
        var optionalChoiceSearchPasses = 0
        val maxOptionalChoiceSearchPasses = 4

        while (System.currentTimeMillis() < deadline) {
            val timerChoiceClicked = if (useRestartTimer) {
                clickRestartTimerIfVisible()
            } else {
                clickContinueTimerIfVisible()
            }
            timerChoiceSelected = timerChoiceClicked || timerChoiceSelected

            val calibrationChoiceClicked = if (useRestartCalibration) {
                clickRestartCalibrationIfVisible()
            } else {
                clickContinueCalibrationIfVisible()
            }
            calibrationChoiceSelected = calibrationChoiceClicked || calibrationChoiceSelected

            if (useRestartTimer && hasRestartTimerSelectedVisible()) {
                timerChoiceSelected = true
            }
            if (useRestartCalibration && hasRestartCalibrationSelectedVisible()) {
                calibrationChoiceSelected = true
            }

            val shouldSearchForOptionalChoices = isRecoveryDialogVisible() &&
                optionalChoiceSearchPasses < maxOptionalChoiceSearchPasses &&
                ((!useRestartTimer && !timerChoiceSelected && hasTimerChoiceVisible()) ||
                    (!useRestartCalibration && !calibrationChoiceSelected && hasCalibrationChoiceVisible()))

            if ((useRestartTimer && !timerChoiceSelected) ||
                (useRestartCalibration && !calibrationChoiceSelected) ||
                shouldSearchForOptionalChoices
            ) {
                scrollRecoveryDialogDown()
                optionalChoiceSearchPasses += 1
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                continue
            }

            val resumeButton = findResumeButton()
            if (resumeButton != null) {
                clickObjectOrAncestorInternal(resumeButton)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery resume action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return true
                }

                clickBestEffortOnObjectOrAncestor(resumeButton)
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (device.wait(Until.gone(By.desc("Recovery resume action")), 1_500) ||
                    !isRecoveryDialogVisible()
                ) {
                    return true
                }
            }

            scrollRecoveryDialogDown()
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        }

        return false
    }

    fun resumeOrEnterRecoveredWorkoutTimed(
        workoutName: String,
        inWorkoutSelector: BySelector,
        timeoutMs: Long = 10_000,
        useRestartTimer: Boolean = false,
        useRestartCalibration: Boolean = false
    ): RecoveryResumeResult {
        if (isLikelyInActiveWorkout(inWorkoutSelector)) {
            return RecoveryResumeResult(true, null, System.currentTimeMillis())
        }

        var resumeActionAtMs: Long? = null
        var enteredWorkoutAtMs: Long? = null
        val deadline = System.currentTimeMillis() + timeoutMs
        var workoutEntryOpened = false
        var timerChoiceSelected = false
        var calibrationChoiceSelected = false
        var optionalChoiceSearchPasses = 0
        val maxOptionalChoiceSearchPasses = 3

        while (System.currentTimeMillis() < deadline) {
            if (isLikelyInActiveWorkout(inWorkoutSelector)) {
                enteredWorkoutAtMs = System.currentTimeMillis()
                break
            }

            val timerChoiceClicked = if (useRestartTimer) {
                clickRestartTimerIfVisible()
            } else {
                clickContinueTimerIfVisible()
            }
            timerChoiceSelected = timerChoiceClicked || timerChoiceSelected

            val calibrationChoiceClicked = if (useRestartCalibration) {
                clickRestartCalibrationIfVisible()
            } else {
                clickContinueCalibrationIfVisible()
            }
            calibrationChoiceSelected = calibrationChoiceClicked || calibrationChoiceSelected

            if (timerChoiceClicked || calibrationChoiceClicked) {
                resumeActionAtMs = resumeActionAtMs ?: System.currentTimeMillis()
                if (waitForActiveWorkoutEntry(inWorkoutSelector, 4_000)) {
                    enteredWorkoutAtMs = System.currentTimeMillis()
                    break
                }
            }

            if (useRestartTimer && hasRestartTimerSelectedVisible()) {
                timerChoiceSelected = true
            }
            if (useRestartCalibration && hasRestartCalibrationSelectedVisible()) {
                calibrationChoiceSelected = true
            }

            val shouldSearchForOptionalChoices = isRecoveryDialogVisible() &&
                optionalChoiceSearchPasses < maxOptionalChoiceSearchPasses &&
                ((!useRestartTimer && !timerChoiceSelected) ||
                    (!useRestartCalibration && !calibrationChoiceSelected))

            // When restart options are requested, never fall through to generic Resume
            // until the explicit restart selection has been made.
            if ((useRestartTimer && !timerChoiceSelected) ||
                (useRestartCalibration && !calibrationChoiceSelected) ||
                shouldSearchForOptionalChoices
            ) {
                scrollRecoveryDialogDown()
                optionalChoiceSearchPasses += 1
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                continue
            }

            val resumeButton = findResumeButton()
            if (resumeButton != null) {
                clickObjectOrAncestorInternal(resumeButton)
                resumeActionAtMs = System.currentTimeMillis()
                device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                if (waitForActiveWorkoutEntry(inWorkoutSelector, 2_500)) {
                    enteredWorkoutAtMs = System.currentTimeMillis()
                    break
                }
            } else if (!workoutEntryOpened) {
                val workoutEntry = device.findObject(By.desc("Open workout: $workoutName"))
                    ?: device.findObject(By.text(workoutName))
                if (workoutEntry != null) {
                    clickObjectOrAncestorInternal(workoutEntry)
                    workoutEntryOpened = true
                    device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
                }
            } else {
                scrollRecoveryDialogDown()
            }

            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        }

        val entered = enteredWorkoutAtMs != null
        return RecoveryResumeResult(
            enteredWorkout = entered,
            resumeActionAtMs = resumeActionAtMs,
            enteredWorkoutAtMs = enteredWorkoutAtMs
        )
    }

    private fun hasTimerChoiceVisible(): Boolean {
        return device.hasObject(By.desc("Recovery timer restart option")) ||
            device.hasObject(By.desc("Recovery timer continue option")) ||
            device.hasObject(By.textContains("Restart timer")) ||
            device.hasObject(By.textContains("Continue timer"))
    }

    private fun hasCalibrationChoiceVisible(): Boolean {
        return device.hasObject(By.desc("Recovery calibration restart option")) ||
            device.hasObject(By.desc("Recovery calibration continue option")) ||
            device.hasObject(By.textContains("Restart calibration")) ||
            device.hasObject(By.textContains("Continue calibration"))
    }

    private fun hasRestartTimerSelectedVisible(): Boolean {
        return device.hasObject(By.textContains("Restart timer (selected)")) ||
            device.hasObject(By.descContains("Restart timer (selected)"))
    }

    private fun hasRestartCalibrationSelectedVisible(): Boolean {
        return device.hasObject(By.textContains("Restart calibration (selected)")) ||
            device.hasObject(By.descContains("Restart calibration (selected)"))
    }

    private fun findResumeButton(): UiObject2? {
        val directMatch = findRecoveryActionButton(
            contentDescription = "Recovery resume action",
            text = "Resume"
        ) ?: findRecoveryActionButton(
            contentDescription = "Resume workout",
            text = "Resume"
        )
        if (directMatch != null) return directMatch

        return device.findObjects(By.clickable(true)).firstOrNull { obj ->
            val text = runCatching { obj.text }.getOrNull().orEmpty()
            val desc = runCatching { obj.contentDescription }.getOrNull().orEmpty()
            text.equals("Resume", ignoreCase = true) ||
                desc.equals("Recovery resume action", ignoreCase = true) ||
                desc.equals("Resume workout", ignoreCase = true)
        }
    }

    private fun clickContinueTimerIfVisible(): Boolean {
        val continueTimerButton = findRecoveryActionButton(
            contentDescription = "Recovery timer continue option",
            text = "Continue timer"
        )

        if (continueTimerButton != null) {
            clickObjectOrAncestorInternal(continueTimerButton)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            return true
        }
        return false
    }

    private fun clickContinueCalibrationIfVisible(): Boolean {
        val continueCalibrationButton = findRecoveryActionButton(
            contentDescription = "Recovery calibration continue option",
            text = "Continue calibration"
        )

        if (continueCalibrationButton != null) {
            clickObjectOrAncestorInternal(continueCalibrationButton)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            return true
        }
        return false
    }

    private fun clickRestartTimerIfVisible(): Boolean {
        val restartTimerButton = findRecoveryActionButton(
            contentDescription = "Recovery timer restart option",
            text = "Restart timer"
        )

        if (restartTimerButton != null) {
            clickObjectOrAncestorInternal(restartTimerButton)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            return true
        }
        return false
    }

    private fun clickRestartCalibrationIfVisible(): Boolean {
        val restartCalibrationButton = findRecoveryActionButton(
            contentDescription = "Recovery calibration restart option",
            text = "Restart calibration"
        )

        if (restartCalibrationButton != null) {
            clickObjectOrAncestorInternal(restartCalibrationButton)
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
            return true
        }
        return false
    }

    private fun findRecoveryActionButton(
        contentDescription: String,
        text: String
    ): UiObject2? {
        val directMatch = device.findObject(By.desc(contentDescription))
            ?: device.findObject(By.text(text))
        if (directMatch != null && isClickableRecoveryAction(directMatch, contentDescription, text)) {
            return directMatch
        }

        return device.findObjects(By.clickable(true)).firstOrNull { obj ->
            isClickableRecoveryAction(obj, contentDescription, text)
        }
    }

    private fun isClickableRecoveryAction(
        obj: UiObject2,
        contentDescription: String,
        text: String
    ): Boolean {
        val objText = runCatching { obj.text }.getOrNull().orEmpty()
        val objDesc = runCatching { obj.contentDescription }.getOrNull().orEmpty()
        return objText.equals(text, ignoreCase = true) ||
            objDesc.equals(contentDescription, ignoreCase = true)
    }

    private fun scrollRecoveryDialogDown() {
        // Recovery dialogs on the Wear emulator frequently miss UiAutomator scroll-finished
        // events under load, which turns a simple search pass into a 1s timeout. A raw swipe is
        // cheaper and has been more reliable for revealing the optional restart/continue choices.
        verticalSwipe(Direction.DOWN)
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
    }

    private fun waitForActiveWorkoutEntry(inWorkoutSelector: BySelector, timeoutMs: Long): Boolean {
        return pollUntil(timeoutMs = timeoutMs, intervalMs = E2ETestTimings.SHORT_IDLE_MS) {
            isLikelyInActiveWorkout(inWorkoutSelector)
        }
    }

    /**
     * Returns true if the device appears to be on an active workout screen (rest, set, etc.).
     * Must return false when the recovery dialog is still visible, since the dialog shows
     * text that matches inWorkoutSelector (e.g. time "HH:mm" contains ":") and would otherwise
     * cause the driver to skip clicking Continue timer / Resume.
     */
    private fun isLikelyInActiveWorkout(inWorkoutSelector: BySelector): Boolean {
        if (isRecoveryDialogVisible()) return false
        val anySetScreenVisible =
            device.hasObject(By.descContains(SetValueSemantics.WeightSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.BodyWeightSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.TimedDurationSetTypeDescription)) ||
                device.hasObject(By.descContains(SetValueSemantics.EnduranceSetTypeDescription))
        val anyCalibrationScreenVisible =
            device.hasObject(By.textContains("Set load")) ||
                device.hasObject(By.text("0 = Form Breaks"))
        val anyRestScreenVisible =
            device.hasObject(WearRestScreenSelector.byDescription())
        return device.hasObject(inWorkoutSelector) ||
            anySetScreenVisible ||
            anyCalibrationScreenVisible ||
            anyRestScreenVisible ||
            device.hasObject(By.descContains(SetValueSemantics.TimedDurationValueDescription)) ||
            device.hasObject(By.text("Stop")) ||
            device.hasObject(By.desc("Stop"))
    }

    /**
     * Completes a timed/endurance set:
     * - manual sets: Start -> short wait -> Stop
     * - auto-start sets: short passive wait
     * Then completes the set confirmation dialog.
     */
    fun completeTimedSet(timeoutMs: Long = 5_000) {
        val started = clickButtonWithRetry("Start", timeoutMs = 3_000, attempts = 4)
        if (started) {
            waitForControl("Stop", timeoutMs = 4_000)
            clickButtonWithRetry("Stop", timeoutMs = 2_000, attempts = 3)
        } else {
            // Auto-start sets begin after countdown; continue as soon as Stop or Done is visible.
            waitForAnyControl(timeoutMs = 4_000, labels = arrayOf("Stop", "Done"))
        }

        completeCurrentSet(timeoutMs)
    }

    fun goHomeAndVerifySelection(timeoutMs: Long = 5_000) {
        val goHomeSelector = By.text("Go Home")
        val backSelector = By.text("Back")

        fun findGoHomeWithVerticalScroll(): UiObject2? {
            device.wait(Until.findObject(goHomeSelector), 500)?.let { return it }
            val scrollable = device.findObject(By.scrollable(true)) ?: return null
            return runCatching {
                scrollable.scrollUntil(Direction.DOWN, Until.findObject(goHomeSelector))
            }.getOrNull()
        }

        fun swipeUpOnce() {
            val width = device.displayWidth
            val height = device.displayHeight
            val centerX = width / 2
            val startY = (height * 0.75).toInt()
            val endY = (height * 0.30).toInt()
            device.swipe(centerX, startY, centerX, endY, 10)
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }

        var goHome: UiObject2? = findGoHomeWithVerticalScroll()

        if (goHome == null) {
            // Deterministic first move: Buttons page is typically one swipe RIGHT from default page.
            repeat(2) {
                val width = device.displayWidth
                val swipeY = (device.displayHeight * 0.20).toInt().coerceAtLeast(1)
                device.swipe(
                    (width * 0.2).toInt().coerceAtLeast(0),
                    swipeY,
                    (width * 0.8).toInt().coerceAtMost(width - 1),
                    swipeY,
                    6
                )
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                goHome = findGoHomeWithVerticalScroll()
                if (goHome != null) return@repeat
            }
        }

        if (goHome == null) {
            // On Rest/Exercise screens the Buttons page is often one swipe RIGHT from default page.
            repeat(4) {
                if (device.wait(Until.hasObject(backSelector), 400)) {
                    goHome = findGoHomeWithVerticalScroll()
                    if (goHome != null) return@repeat
                }
                val width = device.displayWidth
                val swipeY = (device.displayHeight * 0.20).toInt().coerceAtLeast(1)
                device.swipe(
                    (width * 0.2).toInt().coerceAtLeast(0),
                    swipeY,
                    (width * 0.8).toInt().coerceAtMost(width - 1),
                    swipeY,
                    6
                )
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                goHome = findGoHomeWithVerticalScroll()
                if (goHome != null) return@repeat
            }
        }

        if (goHome == null) {
            // Fallback scan in opposite direction in case pager position differs.
            repeat(4) {
                val width = device.displayWidth
                val swipeY = (device.displayHeight * 0.20).toInt().coerceAtLeast(1)
                device.swipe(
                    (width * 0.8).toInt().coerceAtMost(width - 1),
                    swipeY,
                    (width * 0.2).toInt().coerceAtLeast(0),
                    swipeY,
                    6
                )
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                goHome = findGoHomeWithVerticalScroll()
                if (goHome != null) return@repeat
            }
        }

        if (goHome == null) {
            // Final attempt: force vertical swipes in case TransformingLazyColumn is not exposed as scrollable.
            repeat(6) {
                goHome = device.wait(Until.findObject(goHomeSelector), 500)
                if (goHome != null) return@repeat
                swipeUpOnce()
            }
        }

        if (goHome != null) {
            goHome.click()
            device.waitForIdle(E2ETestTimings.LONG_IDLE_MS)
        } else {
            // Fallback for flows where Buttons page is unavailable: relaunch app to selection screen.
            val targetContext = InstrumentationRegistry.getInstrumentation().targetContext
            val launchIntent = targetContext.packageManager
                .getLaunchIntentForPackage(targetContext.packageName)
                ?.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TASK or Intent.FLAG_ACTIVITY_NEW_TASK)
            require(launchIntent != null) { "Go Home button not found after scrolling" }
            device.pressHome()
            targetContext.startActivity(launchIntent)
            device.wait(Until.hasObject(By.pkg(targetContext.packageName).depth(0)), timeoutMs)
        }

        val headerVisible = device.wait(Until.hasObject(By.text("My Workout Assistant")), timeoutMs)
        require(headerVisible) { "Did not return to WorkoutSelectionScreen after Go Home/relaunch" }
    }

    fun waitForSyncedIds(
        context: Context,
        timeoutMs: Long,
        prefsName: String = "pending_outbound_workout_history_ids",
        key: String = "ids"
    ): Boolean {
        val prefs = context.getSharedPreferences(prefsName, Context.MODE_PRIVATE)
        val deadline = System.currentTimeMillis() + timeoutMs

        while (System.currentTimeMillis() < deadline) {
            if (prefs.getStringSet(key, emptySet()).orEmpty().isNotEmpty()) {
                return true
            }
            device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
        }

        return false
    }

    private fun waitForButtonByLabel(label: String, timeoutMs: Long = 2_000): UiObject2? {
        return device.wait(Until.findObject(By.desc(label)), timeoutMs)
            ?: device.wait(Until.findObject(By.text(label)), timeoutMs)
    }

    private fun clickButtonWithRetry(
        label: String,
        timeoutMs: Long = 2_000,
        attempts: Int = 3
    ): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        repeat(attempts) {
            val remaining = deadline - System.currentTimeMillis()
            if (remaining <= 0L) {
                return false
            }

            val stepTimeout = if (remaining > 1_000L) 1_000L else remaining
            val button = waitForButtonByLabel(label, stepTimeout)
            if (button != null && clickBestEffort(button)) {
                return true
            }
            sleepForPoll(E2ETestTimings.SHORT_IDLE_MS)
        }
        return false
    }

    private fun waitForControl(label: String, timeoutMs: Long): Boolean {
        return waitForAnyControl(timeoutMs = timeoutMs, labels = arrayOf(label))
    }

    private fun waitForAnyControl(timeoutMs: Long, labels: Array<String>): Boolean {
        return pollUntil(timeoutMs = timeoutMs, intervalMs = E2ETestTimings.SHORT_IDLE_MS) {
            if (labels.any { label ->
                    device.findObject(By.desc(label)) != null || device.findObject(By.text(label)) != null
                }) {
                true
            } else {
                false
            }
        }
    }

    private fun findWorkoutDetailPrimaryAction(timeoutMs: Long = 3_000): Pair<String, UiObject2>? {
        fun findVisibleAction(): Pair<String, UiObject2>? {
            // Resume must win when both actions exist: Start new would discard the incomplete
            // record the caller is trying to resume.
            val resumeButton = device.findObject(By.desc("Resume workout"))
                ?: device.findObject(By.textContains("Resume"))
                ?: device.findObject(By.descContains("Resume"))
            if (resumeButton != null) return "resume" to resumeButton

            val startButton = device.findObject(By.desc("Start workout"))
                ?: device.findObject(By.text("Start"))
                ?: device.findObject(By.desc("Start"))
            if (startButton != null) return "start" to startButton

            return null
        }

        val deadline = System.currentTimeMillis() + timeoutMs
        var attempts = 0
        while (System.currentTimeMillis() < deadline) {
            findVisibleAction()?.let { return it }

            // Let the detail screen finish its asynchronous record check before sending gestures.
            // Gestures are particularly expensive on Wear emulators and can interrupt recomposition.
            if (attempts == 0) {
                device.waitForIdle(E2ETestTimings.MEDIUM_IDLE_MS)
                findVisibleAction()?.let { return it }
                attempts++
                continue
            }

            // The primary action is below the workout description on the detail screen. Scan down
            // first; alternating directions on every poll repeatedly traverses the same content.
            val direction = if (attempts <= 4) Direction.DOWN else Direction.UP
            val scrollable = device.findObject(By.scrollable(true))
            if (scrollable != null) {
                runCatching { scrollable.scroll(direction, 0.4f) }
            } else {
                verticalSwipe(direction)
            }
            attempts++
            device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        }

        return findVisibleAction()
    }

    private fun clickDetailPrimaryAction(action: Pair<String, UiObject2>) {
        // The detail list animates in and its async record check may move the buttons; settle,
        // re-find by label and tap the node's own centre instead of a stale clickable ancestor.
        SystemClock.sleep(250)
        device.waitForIdle(E2ETestTimings.SHORT_IDLE_MS)
        val fresh = if (action.first == "resume") {
            device.findObject(By.desc("Resume workout"))
                ?: device.findObject(By.textContains("Resume"))
                ?: device.findObject(By.descContains("Resume"))
        } else {
            device.findObject(By.desc("Start workout"))
                ?: device.findObject(By.text("Start"))
                ?: device.findObject(By.desc("Start"))
        }
        clickObjectCenter(fresh ?: action.second)
    }

    private fun verticalSwipe(direction: Direction) {
        val width = device.displayWidth
        val height = device.displayHeight
        val centerX = width / 2
        val topY = (height * 0.25).toInt().coerceAtLeast(1)
        val bottomY = (height * 0.75).toInt().coerceAtMost(height - 1)
        if (direction == Direction.DOWN) {
            device.swipe(centerX, bottomY, centerX, topY, 8)
        } else {
            device.swipe(centerX, topY, centerX, bottomY, 8)
        }
    }

    private fun clickObjectOrAncestorInternal(obj: UiObject2) {
        var current: UiObject2? = obj
        while (current != null && !current.isClickable) {
            current = current.parent
        }
        (current ?: obj).click()
    }

    private fun clickBestEffort(target: UiObject2): Boolean {
        return try {
            val bounds = target.visibleBounds
            if (bounds.width() > 0 && bounds.height() > 0) {
                return device.click(bounds.centerX(), bounds.centerY())
            }

            if (target.isClickable) {
                target.click()
                return true
            }

            false
        } catch (_: StaleObjectException) {
            false
        }
    }

    private fun clickBestEffortOnObjectOrAncestor(target: UiObject2): Boolean {
        var current: UiObject2? = target
        while (current != null && !current.isClickable) {
            current = current.parent
        }
        return clickBestEffort(current ?: target)
    }

    private fun dismissGotItIfPresent() {
        val gotIt = device.findObject(By.text("Got it")) ?: return
        clickBestEffort(gotIt)
    }

    private fun waitForAnyObject(timeoutMs: Long, selectors: Array<BySelector>): Boolean {
        if (selectors.any(device::hasObject)) {
            return true
        }
        return pollUntil(timeoutMs = timeoutMs, intervalMs = E2ETestTimings.SHORT_IDLE_MS) {
            selectors.any(device::hasObject)
        }
    }

    private fun pollUntil(
        timeoutMs: Long,
        intervalMs: Long = E2ETestTimings.SHORT_IDLE_MS,
        predicate: () -> Boolean
    ): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            if (predicate()) {
                return true
            }
            sleepForPoll(intervalMs)
        }
        return predicate()
    }

    private fun sleepForPoll(durationMs: Long) {
        if (durationMs > 0) {
            SystemClock.sleep(durationMs)
        }
    }

    private fun findTimerText(root: UiObject2): String? {
        val queue = ArrayDeque<UiObject2>()
        queue.add(root)

        while (queue.isNotEmpty()) {
            val current = queue.removeFirst()
            val text = runCatching { current.text }.getOrNull()
            if (!text.isNullOrBlank() && text.matches(Regex("\\d{2}:\\d{2}(?::\\d{2})?"))) {
                return text
            }
            runCatching { current.children }.getOrDefault(emptyList()).forEach(queue::addLast)
        }

        return null
    }

    private fun parseTimerTextToSeconds(timerText: String): Int {
        val parts = timerText.split(":").map { it.toIntOrNull() }
        require(parts.all { it != null }) { "Timer text '$timerText' is not numeric" }

        return when (parts.size) {
            2 -> (parts[0]!! * 60) + parts[1]!!
            3 -> (parts[0]!! * 3600) + (parts[1]!! * 60) + parts[2]!!
            else -> error("Unexpected timer format: '$timerText'")
        }
    }
}
