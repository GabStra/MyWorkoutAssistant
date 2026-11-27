package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.colorspace.ColorSpaces
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material3.IconButtonColors
import androidx.wear.compose.material3.IconButtonDefaults

internal const val WearDisabledControlAlpha = 0.45f
private const val WearHoldPressedColorFactor = 0.65f

internal val WearConfirmationRingGap = 9.dp
internal val WearConfirmationRingStroke = 4.dp

internal fun heldConfirmationContainerColor(color: Color): Color {
    val lab = color.convert(ColorSpaces.Oklab)
    fun candidate(chromaScale: Float) = Color(
        red = lab.red * WearHoldPressedColorFactor,
        green = lab.green * chromaScale,
        blue = lab.blue * chromaScale,
        alpha = lab.alpha,
        colorSpace = ColorSpaces.Oklab,
    ).convert(ColorSpaces.ExtendedSrgb)
    fun Color.isInSrgb() = red in 0f..1f && green in 0f..1f && blue in 0f..1f

    val fullChroma = candidate(1f)
    if (fullChroma.isInSrgb()) return fullChroma.convert(ColorSpaces.Srgb)
    // Reduce chroma at constant Oklab hue when the darker color falls outside sRGB.
    var low = 0f
    var high = 1f
    repeat(12) {
        val middle = (low + high) / 2f
        if (candidate(middle).isInSrgb()) low = middle else high = middle
    }
    return candidate(low).convert(ColorSpaces.Srgb)
}

internal val WearStandardIconButtonSize: Dp = 50.dp
internal val WearStandardIconButtonHitBoxSize: Dp =
    WearStandardIconButtonSize * 1.25f
internal val WearStandardIconButtonIconSize: Dp =
    wearIconSizeForButton(WearStandardIconButtonSize)

// Secondary role (back/reset/confirm): smaller visual, standard minimum touch target.
internal val WearSecondaryIconButtonSize: Dp = 40.dp
internal val WearSecondaryIconButtonHitBoxSize: Dp = 48.dp
internal val WearSecondaryIconButtonIconSize: Dp =
    wearIconSizeForButton(WearSecondaryIconButtonSize)

internal fun wearIconSizeForButton(buttonSize: Dp): Dp =
    IconButtonDefaults.iconSizeFor(buttonSize)

@Composable
internal fun wearColoredIconButtonColors(containerColor: Color): IconButtonColors =
    IconButtonDefaults.iconButtonColors(
        containerColor = containerColor,
        contentColor = Color.White,
    )
