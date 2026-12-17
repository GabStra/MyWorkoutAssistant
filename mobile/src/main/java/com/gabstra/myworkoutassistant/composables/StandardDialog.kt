package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun StandardDialog(
    onDismissRequest: () -> Unit,
    title: String? = null,
    titleContent: (@Composable () -> Unit)? = null,
    body: @Composable () -> Unit,
    confirmText: String? = null,
    onConfirm: (() -> Unit)? = null,
    dismissText: String? = null,
    onDismissButton: (() -> Unit)? = null,
    dismissButtonModifier: Modifier = Modifier,
    showConfirm: Boolean = true,
    showDismiss: Boolean = true,
    confirmEnabled: Boolean = true,
    isConfirmDestructive: Boolean = false,
    maxWidth: Dp = 560.dp,
    usePlatformDefaultWidth: Boolean = true,
    contentHorizontalPadding: Dp = 20.dp,
    contentVerticalPadding: Dp = 14.dp,
    modifier: Modifier = Modifier,
) {
    val hasConfirmButton = showConfirm && confirmText != null && onConfirm != null
    val hasDismissButton = showDismiss && dismissText != null

    Dialog(
        onDismissRequest = onDismissRequest,
        properties = DialogProperties(usePlatformDefaultWidth = usePlatformDefaultWidth)
    ) {
        CompositionLocalProvider(LocalDialogButtonStyle provides true) {
        Surface(
            modifier = modifier
                .fillMaxWidth()
                .widthIn(max = maxWidth),
            shape = MaterialTheme.shapes.small,
            color = MaterialTheme.colorScheme.surface,
            // A 1dp edge lighter than the surface so the dialog stays visible
            // against the near-black app background.
            border = BorderStroke(1.dp, Color(0xFF383838)),
            tonalElevation = 0.dp
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(
                        horizontal = contentHorizontalPadding,
                        vertical = contentVerticalPadding
                    ),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                when {
                    titleContent != null -> titleContent()
                    title != null -> SeparatedText(
                        text = title,
                        style = MaterialTheme.typography.titleLarge,
                        color = MaterialTheme.colorScheme.onSurface
                    )
                }

                ProvideTextStyle(
                    value = MaterialTheme.typography.bodyMedium.copy(
                        color = MaterialTheme.colorScheme.onSurface
                    )
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 480.dp)
                            .verticalScroll(rememberScrollState())
                    ) {
                        body()
                    }
                }

                if (hasConfirmButton || hasDismissButton) {
                    FlowRow(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (hasDismissButton) {
                            DialogDismissButton(
                                text = dismissText.orEmpty(),
                                onClick = onDismissButton ?: onDismissRequest,
                                modifier = dismissButtonModifier.heightIn(min = 48.dp),
                                minHeight = 48.dp
                            )
                        }
                        if (hasConfirmButton) {
                            val confirmLabel = requireNotNull(confirmText)
                            val confirmAction = requireNotNull(onConfirm)
                            if (isConfirmDestructive) {
                                AppDestructiveButton(
                                    text = confirmLabel,
                                    onClick = confirmAction,
                                    enabled = confirmEnabled,
                                    modifier = Modifier.heightIn(min = 48.dp),
                                    minHeight = 48.dp
                                )
                            } else {
                                AppPrimaryButton(
                                    text = confirmLabel,
                                    onClick = confirmAction,
                                    enabled = confirmEnabled,
                                    modifier = Modifier.heightIn(min = 48.dp),
                                    minHeight = 48.dp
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
