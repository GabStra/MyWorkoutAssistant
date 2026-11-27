package com.gabstra.myworkoutassistant.composables

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R

private const val GRANT_PROMPT_PREFS = "system_settings_grant"
private const val GRANT_PROMPTED_KEY = "write_settings_grant_prompted"

/**
 * The display-rotation suppression needs the WRITE_SETTINGS appop, which has no runtime
 * dialog: the only in-app path is the system "Modify system settings" screen. Prompt once on
 * first start; without the grant the suppression silently does nothing.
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

fun markWriteSettingsGrantPrompted(context: Context) {
    context.getSharedPreferences(GRANT_PROMPT_PREFS, Context.MODE_PRIVATE)
        .edit()
        .putBoolean(GRANT_PROMPTED_KEY, true)
        .apply()
}

@Composable
fun WriteSettingsGrantPrompt(
    onDismiss: () -> Unit
) {
    val context = LocalContext.current
    StandardDialog(
        onDismissRequest = {
            markWriteSettingsGrantPrompted(context)
            onDismiss()
        },
        title = stringResource(R.string.main_write_settings_title),
        body = {
            Text(text = stringResource(R.string.main_write_settings_body))
        },
        confirmText = stringResource(R.string.main_write_settings_allow),
        onConfirm = {
            markWriteSettingsGrantPrompted(context)
            launchWriteSettingsGrantScreen(context)
            onDismiss()
        },
        dismissText = stringResource(R.string.main_write_settings_not_now),
        onDismissButton = {
            markWriteSettingsGrantPrompted(context)
            onDismiss()
        },
    )
}
