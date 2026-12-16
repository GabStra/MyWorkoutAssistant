package com.gabstra.myworkoutassistant.workout

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton

/** Offers an explicit, recorded skip until phone run tracking is available. */
@Composable
internal fun RunningUnavailableScreen(
    modifier: Modifier,
    exerciseTitle: @Composable () -> Unit,
    onSkip: () -> Unit,
) {
    var showSkipDialog by remember { mutableStateOf(false) }
    Column(
        modifier = modifier.fillMaxSize().padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(24.dp, Alignment.CenterVertically),
    ) {
        exerciseTitle()
        Text(
            text = stringResource(R.string.phone_running_unavailable),
            style = MaterialTheme.typography.bodyLarge,
            color = MaterialTheme.colorScheme.onBackground,
            textAlign = TextAlign.Center,
        )
        AppPrimaryButton(text = stringResource(R.string.phone_running_skip), onClick = { showSkipDialog = true })
    }
    CustomDialogYesOnLongPress(
        show = showSkipDialog,
        title = stringResource(R.string.workout_skip_exercise),
        message = stringResource(R.string.workout_skip_exercise_message),
        handleYesClick = { showSkipDialog = false; onSkip() },
        handleNoClick = { showSkipDialog = false },
        closeTimerInMillis = 5000,
        handleOnAutomaticClose = { showSkipDialog = false },
        holdTimeInMillis = 1000,
    )
}
