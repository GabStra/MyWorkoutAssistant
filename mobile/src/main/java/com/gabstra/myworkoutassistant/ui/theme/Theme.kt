package com.gabstra.myworkoutassistant.ui.theme


import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import com.gabstra.myworkoutassistant.shared.DarkGray
import com.gabstra.myworkoutassistant.shared.DisabledContentGray
import com.gabstra.myworkoutassistant.shared.Green
import com.gabstra.myworkoutassistant.shared.LighterGray
import com.gabstra.myworkoutassistant.shared.MediumDarkGray
import com.gabstra.myworkoutassistant.shared.MediumDarkerGray
import com.gabstra.myworkoutassistant.shared.MediumLightGray
import com.gabstra.myworkoutassistant.shared.Orange
import com.gabstra.myworkoutassistant.shared.Red
import com.gabstra.myworkoutassistant.shared.TertiaryTextGray
import com.gabstra.myworkoutassistant.shared.Yellow

private val DarkColorScheme = darkColorScheme(
    primary = Orange,
    onPrimary = Color.Black,
    primaryContainer = MediumDarkerGray,
    onPrimaryContainer = LighterGray,
    inversePrimary = Orange,

    secondary = Green,
    onSecondary = Color.White,
    secondaryContainer = MediumDarkerGray,
    onSecondaryContainer = LighterGray,

    tertiary = Yellow,
    onTertiary = DarkGray,
    tertiaryContainer = MediumDarkerGray,
    onTertiaryContainer = LighterGray,

    background = Color.Black,
    onBackground = LighterGray,
    surface = MediumDarkerGray,
    surfaceContainerHigh = MediumDarkGray,
    onSurface = LighterGray,
    surfaceVariant = MediumDarkGray,
    // Use a lighter variant for texts/icons on surface variants so labels and
    // outlined text field details have stronger contrast on the dark background.
    onSurfaceVariant = LighterGray,
    surfaceTint = Orange,
    inverseSurface = LighterGray,
    inverseOnSurface = DarkGray,

    error = Red,
    onError = Color.White,
    errorContainer = MediumDarkerGray,
    onErrorContainer = Color.White,

    // Strengthen outline colors so outlined components (e.g., text fields)
    // stand out clearly against the dark surfaces.
    outline = LighterGray,
    outlineVariant = MediumLightGray,
    scrim = DarkGray
)

@Composable
fun MyWorkoutAssistantTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as Activity).window
            WindowCompat.setDecorFitsSystemWindows(window, true)
            // The app is always dark, so system bar icons must be light whatever the system theme is.
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = false
                isAppearanceLightNavigationBars = false
            }
        }
    }

    MaterialTheme(
        colorScheme = DarkColorScheme,
        typography = Typography,
        content = content
    )
}

/**
 * Extension property to access the disabled content color.
 * This provides a darker, more subtle color for disabled UI elements.
 */
val ColorScheme.disabledContent: Color
    get() = DisabledContentGray

/** Readable text for inactive data that users can still inspect. */
val ColorScheme.inactiveItemContent: Color
    get() = Color(0xFFAAAAAA)

/** Error text that remains legible on the app's dark surfaces. */
val ColorScheme.errorContent: Color
    get() = Color(0xFFFF8F8C)

/**
 * Quiet color for captions, hints and empty states.
 * One visible step below the primary text colors so auxiliary text reads as
 * secondary without dropping below accessible contrast on any surface.
 */
val ColorScheme.tertiaryContent: Color
    get() = TertiaryTextGray
