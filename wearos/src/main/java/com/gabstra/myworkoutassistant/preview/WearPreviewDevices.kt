package com.gabstra.myworkoutassistant.preview

import androidx.compose.ui.tooling.preview.Preview

/**
 * Shared preview viewports for the round Samsung watches the Wear app targets.
 *
 * The values below encode the documented physical panel resolutions:
 * - Galaxy Watch4 40mm: 396 x 396 px
 * - Galaxy Watch7 44mm: 480 x 480 px
 *
 * Both previews declare 320 dpi so the rendered viewport is 198 dp and 240 dp
 * respectively. The Watch4 value is anchored in this repository by
 * `WearCompletionRoundDisplayE2ETest`, which models the Watch4 surface as
 * exactly 198 dp (396 px at the 320 dpi Wear emulator density). The Watch7
 * value uses the same project-wide 320 dpi convention and lands on the
 * standard 240 dp round Wear viewport.
 *
 * These are viewport approximations, not physical-device emulation. A real
 * watch may report a different `displayMetrics.densityDpi`, different system
 * bar insets or a different content safe area. Do not treat a preview render
 * as proof of on-device density or device fidelity without measured Android
 * display metrics from the actual hardware.
 */
internal object WearPreviewDevices {

    /** Galaxy Watch4 40mm: 396 px at 320 dpi = 198 dp round viewport. */
    const val GALAXY_WATCH4_40MM: String =
        "spec:width=396px,height=396px,dpi=320,isRound=true"

    /** Galaxy Watch4 44mm: 450 px at an assumed 320 dpi = 225 dp round viewport. */
    const val GALAXY_WATCH4_44MM: String =
        "spec:width=450px,height=450px,dpi=320,isRound=true"

    /** Galaxy Watch7 44mm: 480 px at an assumed 320 dpi = 240 dp round viewport. */
    const val GALAXY_WATCH7_44MM: String =
        "spec:width=480px,height=480px,dpi=320,isRound=true"

    const val GALAXY_WATCH4_40MM_LABEL: String = "Watch4 40mm (396x396)"
    const val GALAXY_WATCH7_44MM_LABEL: String = "Watch7 44mm (480x480)"
}

/**
 * Reusable multipreview annotation for Wear composables that do not need a
 * bespoke preview name or group.
 *
 * Compose's annotation-class multipreview mechanism cannot forward a per-use
 * `name`/`group` because Kotlin meta-annotations only accept compile-time
 * constants. Previews that already declare curated names or groups therefore
 * repeat the two `@Preview` lines (device metadata only, never the preview
 * body) while pointing at the same [WearPreviewDevices] constants. This keeps
 * every semantic state and font-scale declaration intact on both viewports
 * without copying preview content.
 */
@Preview(
    name = WearPreviewDevices.GALAXY_WATCH4_40MM_LABEL,
    device = WearPreviewDevices.GALAXY_WATCH4_40MM,
    showBackground = true,
)
@Preview(
    name = WearPreviewDevices.GALAXY_WATCH7_44MM_LABEL,
    device = WearPreviewDevices.GALAXY_WATCH7_44MM,
    showBackground = true,
)
internal annotation class WearDevicePreviews

/** Both Watch4 sizes, each at the default and the largest Wear system font scale. */
@Preview(name = "W4 40mm", device = WearPreviewDevices.GALAXY_WATCH4_40MM, showBackground = true)
@Preview(name = "W4 44mm", device = WearPreviewDevices.GALAXY_WATCH4_44MM, showBackground = true)
@Preview(name = "W4 40mm big font", device = WearPreviewDevices.GALAXY_WATCH4_40MM, fontScale = 1.24f, showBackground = true)
@Preview(name = "W4 44mm big font", device = WearPreviewDevices.GALAXY_WATCH4_44MM, fontScale = 1.24f, showBackground = true)
internal annotation class Watch4Previews
