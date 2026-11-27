package com.gabstra.myworkoutassistant.composables

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.wear.compose.material3.MaterialTheme
import androidx.wear.compose.material3.Text
import com.gabstra.myworkoutassistant.R

private const val GRANT_PROMPT_PREFS = "system_settings_grant"
private const val GRANT_PROMPTED_KEY = "write_settings_grant_prompted"

/**
 * The wrist-rotation suppression needs the WRITE_SETTINGS appop, which has no runtime dialog:
 * the only in-app path is the system "Modify system settings" screen. Prompt once on first
 * start; without the grant the suppression silently does nothing, so the screen would keep
 * rotating mid-workout.
 */
fun shouldPromptWriteSettingsGrant(context: Context): Boolean =
    !Settings.System.canWrite(context) &&
        !context.getSharedPreferences(GRANT_PROMPT_PREFS, Context.MODE_PRIVATE)
            .getBoolean(GRANT_PROMPTED_KEY, false)

fun launchWriteSettingsGrantScreen(context: Context): Boolean {
    val intent = Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS)
        .setData(Uri.parse("package:${context.packageName}"))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    return try {
        if (intent.resolveActivity(context.packageManager) != null) {
            context.startActivity(intent)
            true
        } else {
            false
        }
    } catch (_: Exception) {
        false
    }
}

@Composable
fun WriteSettingsGrantPrompt(onDismiss: () -> Unit) {
    val context = LocalContext.current
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(
            dismissOnClickOutside = false,
            usePlatformDefaultWidth = false,
        )
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background),
            contentAlignment = Alignment.Center
        ) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Text(
                    text = stringResource(R.string.wear_write_settings_prompt),
                    textAlign = TextAlign.Center,
                    style = MaterialTheme.typography.bodyLarge,
                    // Long translations must scroll instead of pushing the buttons off the
                    // round screen.
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f, fill = false)
                        .verticalScroll(rememberScrollState())
                )
                Spacer(modifier = Modifier.height(10.dp))
                ButtonWithText(
                    modifier = Modifier.fillMaxWidth(),
                    text = stringResource(R.string.wear_write_settings_allow),
                    colors = androidx.wear.compose.material3.ButtonDefaults.buttonColors(),
                    onClick = {
                        context.getSharedPreferences(GRANT_PROMPT_PREFS, Context.MODE_PRIVATE)
                            .edit()
                            .putBoolean(GRANT_PROMPTED_KEY, true)
                            .apply()
                        launchWriteSettingsGrantScreen(context)
                        onDismiss()
                    }
                )
                Spacer(modifier = Modifier.height(6.dp))
                ButtonWithText(
                    modifier = Modifier.fillMaxWidth(),
                    text = stringResource(R.string.wear_write_settings_not_now),
                    onClick = {
                        context.getSharedPreferences(GRANT_PROMPT_PREFS, Context.MODE_PRIVATE)
                            .edit()
                            .putBoolean(GRANT_PROMPTED_KEY, true)
                            .apply()
                        onDismiss()
                    }
                )
            }
        }
    }
}
