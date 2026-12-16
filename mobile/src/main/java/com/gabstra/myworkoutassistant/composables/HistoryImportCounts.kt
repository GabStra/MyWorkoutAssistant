package com.gabstra.myworkoutassistant.composables

import androidx.compose.runtime.Composable
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import com.gabstra.myworkoutassistant.R

@Composable
internal fun HistoryImportCounts(sessionCount: Int, setCount: Int) {
    val sessions = pluralStringResource(R.plurals.main_import_history_sessions, sessionCount, sessionCount)
    val sets = pluralStringResource(R.plurals.main_import_history_sets, setCount, setCount)
    SeparatedText(stringResource(R.string.main_import_history_sessions_sets, sessions, sets))
}
