package com.gabstra.myworkoutassistant.composables

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalViewConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.preview.WearDevicePreviews
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.material3.Icon
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.ScreenScaffold
import androidx.wear.compose.material3.ScrollIndicator
import androidx.wear.compose.material3.ScrollIndicatorDefaults
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.presentation.theme.baseline
import com.gabstra.myworkoutassistant.presentation.theme.darkScheme
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val ConfirmationCancelButtonSize = WearStandardIconButtonSize
private val ConfirmationCancelIconSize = WearStandardIconButtonIconSize
private val ConfirmationButtonSize = ConfirmationCancelButtonSize
private val ConfirmationButtonIconSize = ConfirmationCancelIconSize
private val ConfirmationIndicatorSize = ConfirmationButtonSize + WearConfirmationRingGap * 2

// 40mm round watches (e.g. Watch 4) are 198dp wide. At that size a 24dp side inset costs
// a quarter of the screen width while the buttons still fit well inside the lower arc.
private const val CompactRoundScreenMaxWidthDp = 200
private val CompactHorizontalPadding = 12.dp
private val RegularHorizontalPadding = 24.dp
// The top of a round display is much narrower than its middle: at the title's first line
// (26dp from the top of a 198dp screen) the usable chord is about 134dp. The compact title
// uses the smaller title role so "Discard recording" stays on one line and leaves room for
// the full two-line message; keep its padding within that chord.
private val CompactTitleHorizontalPadding = 12.dp
private val RegularTitleHorizontalPadding = 12.dp
private val CompactTitleMessageSpacing = 4.dp
private val RegularTitleMessageSpacing = 7.dp
private val CompactMessageActionsSpacing = 2.dp
private val RegularMessageActionsSpacing = 6.dp
private val CompactActionsBottomPadding = 8.dp
private val RegularActionsBottomPadding = 12.dp
// Keep the two 60dp/68dp targets on the same lower-arc chord they had before: widening the
// text area must not push the progress ring toward the round edge.
private val CompactActionsHorizontalPadding = 12.dp
private val RegularActionsHorizontalPadding = 0.dp

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun CustomDialogYesOnLongPress(
    show: Boolean = false,
    title: String? = null,
    message: String? = null,
    handleNoClick: () -> Unit,
    handleYesClick: () -> Unit,
    closeTimerInMillis: Long = 0,
    handleOnAutomaticClose: () -> Unit = {},
    holdTimeInMillis: Long = 0,
    onVisibilityChange: (Boolean) -> Unit = {}
) {
    val systemLongPressTimeout = LocalViewConfiguration.current.longPressTimeoutMillis
    val effectiveHoldTime = if (holdTimeInMillis > 0) holdTimeInMillis else systemLongPressTimeout
    val resolvedTitle = title ?: stringResource(R.string.wear_exit_workout_title)
    val resolvedMessage = message ?: stringResource(R.string.wear_exit_workout_message)
    val holdDurationMillis = effectiveHoldTime.coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
    val isCompactRoundScreen =
        LocalConfiguration.current.screenWidthDp <= CompactRoundScreenMaxWidthDp
    val horizontalPadding =
        if (isCompactRoundScreen) CompactHorizontalPadding else RegularHorizontalPadding
    val titleHorizontalPadding =
        if (isCompactRoundScreen) CompactTitleHorizontalPadding else RegularTitleHorizontalPadding
    val titleMessageSpacing =
        if (isCompactRoundScreen) CompactTitleMessageSpacing else RegularTitleMessageSpacing
    val messageActionsSpacing =
        if (isCompactRoundScreen) CompactMessageActionsSpacing else RegularMessageActionsSpacing
    val actionsBottomPadding =
        if (isCompactRoundScreen) CompactActionsBottomPadding else RegularActionsBottomPadding
    val actionsHorizontalPadding =
        if (isCompactRoundScreen) CompactActionsHorizontalPadding else RegularActionsHorizontalPadding

    // Large system fonts leave only one message line above the actions; step the roles down.
    val isLargeText = LocalDensity.current.fontScale > 1.1f

    var hasBeenShownOnce by remember { mutableStateOf(false) }
    var closeDialogJob by remember { mutableStateOf<Job?>(null) }
    var confirmHoldJob by remember { mutableStateOf<Job?>(null) }
    val coroutineScope = rememberWearCoroutineScope()
    val holdProgress = remember { Animatable(0f) }
    val primaryColor = MaterialTheme.colorScheme.primary
    val heldContainerColor = remember(primaryColor) { heldConfirmationContainerColor(primaryColor) }
    val confirmContainerColor by animateColorAsState(
        if (holdProgress.value > 0f) heldContainerColor else primaryColor,
        label = "confirm button press",
    )
    val latestHandleNoClick by rememberUpdatedState(handleNoClick)
    val latestHandleYesClick by rememberUpdatedState(handleYesClick)
    val latestHandleOnAutomaticClose by rememberUpdatedState(handleOnAutomaticClose)

    var hasBeenPressedLongEnough by remember { mutableStateOf(false) }
    var hasHandledDialogAction by remember { mutableStateOf(false) }

    fun cancelAutomaticCloseTimer() {
        closeDialogJob?.cancel()
        closeDialogJob = null
    }

    fun cancelConfirmHold() {
        confirmHoldJob?.cancel()
        confirmHoldJob = null
    }

    fun runNoClick() {
        if (hasHandledDialogAction) return
        hasHandledDialogAction = true
        cancelAutomaticCloseTimer()
        cancelConfirmHold()
        latestHandleNoClick()
    }

    fun runAutomaticClose() {
        if (hasHandledDialogAction) return
        hasHandledDialogAction = true
        cancelConfirmHold()
        latestHandleOnAutomaticClose()
    }

    fun runYesClick() {
        if (hasHandledDialogAction) return
        hasHandledDialogAction = true
        cancelAutomaticCloseTimer()
        latestHandleYesClick()
    }

    fun startAutomaticCloseTimer() {
        cancelAutomaticCloseTimer()
        closeDialogJob = coroutineScope.launch {
            delay(closeTimerInMillis)
            runAutomaticClose()
        }
    }

    LaunchedEffect(show) {
        if (show) {
            hasBeenShownOnce = true
            hasHandledDialogAction = false
        } else {
            cancelAutomaticCloseTimer()
            cancelConfirmHold()
        }

        if (hasBeenShownOnce) {
            onVisibilityChange(show)
        }

        if (show && closeTimerInMillis > 0) {
            startAutomaticCloseTimer()
        }

        confirmHoldJob?.cancel()
        hasBeenPressedLongEnough = false
        holdProgress.snapTo(0f)
    }

    fun startConfirmHold() {
        cancelAutomaticCloseTimer()
        cancelConfirmHold()
        hasBeenPressedLongEnough = false
        confirmHoldJob = coroutineScope.launch {
            holdProgress.snapTo(0f)
            holdProgress.animateTo(
                targetValue = 1f,
                animationSpec = tween(
                    durationMillis = holdDurationMillis,
                    easing = LinearEasing
                )
            )

            if (show && !hasBeenPressedLongEnough) {
                hasBeenPressedLongEnough = true
                runYesClick()
                holdProgress.snapTo(0f)
            }
        }
    }

    fun stopConfirmHold() {
        confirmHoldJob?.cancel()
        confirmHoldJob = null
        coroutineScope.launch {
            holdProgress.snapTo(0f)
        }

        if (show && closeTimerInMillis > 0 && !hasBeenPressedLongEnough) {
            startAutomaticCloseTimer()
        }

        hasBeenPressedLongEnough = false
    }

    if (show) {
        Dialog(
            onDismissRequest = { },
            properties = DialogProperties(
                dismissOnBackPress = false,
                dismissOnClickOutside = false,
                usePlatformDefaultWidth = false,
            )
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(MaterialTheme.colorScheme.background)
            ) {
                val scrollState = rememberScrollState()
                ScreenScaffold(
                    modifier = Modifier
                        .fillMaxSize(),
                    scrollState = scrollState,
                    overscrollEffect = null,
                    scrollIndicator = {
                        ScrollIndicator(
                            state = scrollState,
                            colors = ScrollIndicatorDefaults.colors(
                                indicatorColor = MaterialTheme.colorScheme.onBackground,
                                trackColor = MediumDarkGray
                            )
                        )
                    }
                ) { contentPadding ->
                    Column(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(top = contentPadding.calculateTopPadding())
                            .padding(bottom = contentPadding.calculateBottomPadding())
                            .padding(horizontal = horizontalPadding)
                            .padding(top = 6.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(
                            text = resolvedTitle,
                            textAlign = TextAlign.Center,
                            style = if (isLargeText) {
                                MaterialTheme.typography.titleSmall.copy(
                                    fontWeight = FontWeight.SemiBold,
                                )
                            } else if (isCompactRoundScreen) {
                                MaterialTheme.typography.titleMedium.copy(
                                    fontWeight = FontWeight.SemiBold,
                                )
                            } else {
                                MaterialTheme.typography.titleLarge.copy(
                                    fontWeight = FontWeight.SemiBold,
                                )
                            },
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = titleHorizontalPadding)
                        )
                        Spacer(modifier = Modifier.height(titleMessageSpacing))

                        Column(
                            modifier = Modifier
                            .fillMaxWidth()
                            .weight(1f)
                            .verticalScroll(scrollState)
                        ){
                            Text(
                                text = resolvedMessage,
                                textAlign = TextAlign.Center,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = if (isLargeText) {
                                    MaterialTheme.typography.bodySmall
                                } else {
                                    MaterialTheme.typography.bodyLarge
                                },
                                modifier = Modifier.fillMaxWidth()
                            )
                        }
                        Spacer(modifier = Modifier.height(messageActionsSpacing))
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(bottom = actionsBottomPadding),
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = actionsHorizontalPadding),
                            ) {
                                Box(
                                    modifier = Modifier.weight(1f),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    EnhancedIconButton(
                                        buttonSize = ConfirmationCancelButtonSize,
                                        hitBoxScale = 1.2f,
                                        // Same neutral colors as the edit-screen back button;
                                        // grey containers always carry white icons.
                                        colors = wearColoredIconButtonColors(MaterialTheme.colorScheme.surfaceContainerHigh),
                                        onClick = { runNoClick() },
                                        buttonModifier = Modifier.clip(CircleShape)
                                    ) {
                                        Icon(
                                            modifier = Modifier.size(ConfirmationCancelIconSize),
                                            imageVector = Icons.Default.Close,
                                            contentDescription = stringResource(R.string.dialog_cd_close),
                                            tint = androidx.wear.compose.material3.LocalContentColor.current
                                        )
                                    }
                                }
                                Box(
                                    modifier = Modifier.weight(1f),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Box(
                                        modifier = Modifier
                                            .size(ConfirmationIndicatorSize)
                                            .pointerInput(show, holdDurationMillis) {
                                                detectTapGestures(
                                                    onPress = {
                                                        startConfirmHold()
                                                        try {
                                                            tryAwaitRelease()
                                                        } finally {
                                                            stopConfirmHold()
                                                        }
                                                    }
                                                )
                                            },
                                        contentAlignment = Alignment.Center
                                    ) {
                                        if (holdProgress.value > 0f) {
                                            androidx.wear.compose.material.CircularProgressIndicator(
                                                progress = holdProgress.value,
                                                modifier = Modifier.size(ConfirmationIndicatorSize),
                                                strokeWidth = WearConfirmationRingStroke,
                                                indicatorColor = MaterialTheme.colorScheme.primary,
                                                trackColor = MediumDarkGray
                                            )
                                        }
                                        Box(
                                            modifier = Modifier
                                                .size(ConfirmationButtonSize)
                                                .clip(CircleShape)
                                                .background(confirmContainerColor),
                                            contentAlignment = Alignment.Center
                                        ) {
                                            Icon(
                                                modifier = Modifier.size(ConfirmationButtonIconSize),
                                                imageVector = Icons.Default.Check,
                                                contentDescription = stringResource(R.string.dialog_cd_done),
                                                tint = Color.White
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@WearDevicePreviews
@Composable
private fun CustomDialogYesOnLongPressHugeTextPreview() {
    MaterialTheme(
        colorScheme = darkScheme,
        typography = baseline,
    ) {
        CustomDialogYesOnLongPress(
            show = true,
            title = "Complete calibration set",
            message = "Rate your RIR after you finish this set.",
            handleNoClick = {},
            handleYesClick = {},
            closeTimerInMillis = 0L,
            holdTimeInMillis = 1200L
        )
    }
}
