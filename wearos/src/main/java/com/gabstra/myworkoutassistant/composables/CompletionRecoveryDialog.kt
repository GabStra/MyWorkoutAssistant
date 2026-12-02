package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R

@Composable
internal fun CompletionRecoveryDialog(
    confirmKeep: Boolean,
    explicitApply: Boolean,
    onRetry: () -> Unit,
    onApplyRecorded: () -> Unit,
    onKeep: () -> Unit,
    onBack: () -> Unit,
) {
    val titleRes = when {
        confirmKeep -> R.string.completion_recovery_keep_title
        explicitApply -> R.string.completion_recovery_apply_title
        else -> R.string.completion_recovery_title
    }
    val messageRes = when {
        confirmKeep -> R.string.completion_recovery_keep_message
        explicitApply -> R.string.completion_recovery_apply_message
        else -> R.string.completion_recovery_message
    }
    val primaryLabelRes = when {
        confirmKeep -> R.string.completion_recovery_keep
        explicitApply -> R.string.completion_recovery_apply
        else -> R.string.completion_recovery_retry
    }
    val onPrimary = when {
        confirmKeep -> onKeep
        explicitApply -> onApplyRecorded
        else -> onRetry
    }
    Dialog(onDismissRequest = {}, properties = DialogProperties(dismissOnBackPress = false, usePlatformDefaultWidth = false)) {
        Column(
            modifier = Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
                .verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 30.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text(stringResource(titleRes),
                style = MaterialTheme.typography.titleMedium, textAlign = TextAlign.Center)
            Text(stringResource(messageRes),
                style = MaterialTheme.typography.bodyMedium, textAlign = TextAlign.Center)
            WearPrimaryButton(text = stringResource(primaryLabelRes), onClick = onPrimary)
            ButtonWithText(text = stringResource(if (confirmKeep) R.string.components_action_not_now else R.string.completion_recovery_keep),
                onClick = onBack)
        }
    }
}
