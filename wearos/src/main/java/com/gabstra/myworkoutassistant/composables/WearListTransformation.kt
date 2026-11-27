package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.wear.compose.foundation.lazy.TransformingLazyColumnItemScope
import androidx.wear.compose.material3.lazy.ResponsiveTransformationSpec
import androidx.wear.compose.material3.lazy.TransformationSpec
import androidx.wear.compose.material3.lazy.TransformationVariableSpec
import androidx.wear.compose.material3.lazy.rememberTransformationSpec
import androidx.wear.compose.material3.lazy.transformedHeight

/**
 * Shared scaling-on-scroll spec for Wear vertical lists built on
 * [androidx.wear.compose.foundation.lazy.TransformingLazyColumn].
 *
 * Keeps every list at the same scale: 0.75 on compact watches and 0.6 on large watches, with no
 * extra alpha fade so list rows stay readable while they scroll. New list surfaces should use this
 * instead of copying the responsive spec by hand.
 */
@Composable
fun rememberWearListTransformationSpec(): TransformationSpec =
    rememberTransformationSpec(
        ResponsiveTransformationSpec.smallScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.75f),
        ),
        ResponsiveTransformationSpec.largeScreen(
            containerAlpha = TransformationVariableSpec(1f),
            contentAlpha = TransformationVariableSpec(1f),
            scale = TransformationVariableSpec(0.6f),
        ),
    )

/**
 * Reserves the scaled height for a list item and applies the container transformation to its
 * content, matching the existing list screens (e.g. workout detail/selection) and the private
 * settings-list helper. Use [androidx.wear.compose.material3.SurfaceTransformation] instead for
 * Material surfaces such as buttons.
 */
fun Modifier.transformedListItem(
    lazyItemScope: TransformingLazyColumnItemScope,
    spec: TransformationSpec,
): Modifier = this
    .transformedHeight(lazyItemScope, spec)
    .graphicsLayer {
        with(lazyItemScope) {
            with(spec) { applyContainerTransformation(scrollProgress) }
        }
    }
