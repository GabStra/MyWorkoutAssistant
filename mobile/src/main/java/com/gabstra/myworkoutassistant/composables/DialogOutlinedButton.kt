package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** Neutral dialog action; retains the old name for existing picker callers. */
@Composable
fun DialogOutlinedButton(
    modifier: Modifier = Modifier,
    text: String,
    onClick: () -> Unit,
    enabled: Boolean = true,
    minHeight: Dp = 48.dp
) {
    AppSecondaryButton(
        modifier = modifier,
        text = text,
        onClick = onClick,
        enabled = enabled,
        minHeight = maxOf(minHeight, 48.dp),
        containerColor = DialogSecondaryContainer,
    )
}

/** Neutral dismiss action matching the height and shape of dialog confirmation buttons. */
@Composable
fun DialogDismissButton(
    modifier: Modifier = Modifier,
    text: String,
    onClick: () -> Unit,
    enabled: Boolean = true,
    minHeight: Dp = 48.dp
) {
    AppSecondaryButton(
        modifier = modifier,
        text = text,
        onClick = onClick,
        enabled = enabled,
        minHeight = maxOf(minHeight, 48.dp),
        containerColor = DialogSecondaryContainer,
    )
}
