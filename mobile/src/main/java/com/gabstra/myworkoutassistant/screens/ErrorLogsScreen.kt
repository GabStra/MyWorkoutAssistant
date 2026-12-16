package com.gabstra.myworkoutassistant.screens

import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.AppTextButton
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.ErrorLog
import com.gabstra.myworkoutassistant.shared.ErrorLogDao
import com.google.android.gms.wearable.DataClient
import com.google.android.gms.wearable.PutDataMapRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.format.DateTimeFormatter
import java.time.LocalDateTime

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ErrorLogsScreen(
    errorLogDao: ErrorLogDao,
    dataClient: DataClient,
    onBack: () -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val scope = rememberCoroutineScope()
    
    val errorLogs by errorLogDao.getAllErrorLogs().collectAsState(initial = emptyList())
    ErrorLogsScreenContent(
        errorLogs = errorLogs,
        onBack = onBack,
        onClearAll = {
            scope.launch {
                try {
                    withContext(Dispatchers.IO) {
                        errorLogDao.deleteAll()

                        // Send clear command to Wear OS
                        val request = PutDataMapRequest.create("/clearErrorLogs").apply {
                            dataMap.putString("timestamp", System.currentTimeMillis().toString())
                        }.asPutDataRequest().setUrgent()

                        dataClient.putDataItem(request)
                    }
                    Toast.makeText(context, resources.getString(R.string.logs_cleared), Toast.LENGTH_SHORT).show()
                } catch (e: Exception) {
                    Toast.makeText(context, resources.getString(R.string.logs_clear_failed), Toast.LENGTH_SHORT).show()
                }
            }
        }
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ErrorLogsScreenContent(
    errorLogs: List<ErrorLog>,
    onBack: () -> Unit,
    onClearAll: () -> Unit
) {
    val outlineVariant = MaterialTheme.colorScheme.outlineVariant

    BreadcrumbScaffold(
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = Color.Transparent,
                    navigationIconContentColor = MaterialTheme.colorScheme.onBackground,
                    actionIconContentColor = MaterialTheme.colorScheme.onBackground
                ),
                title = {
                    Text(
                        modifier = Modifier
                            .fillMaxWidth()
                            .basicMarquee(iterations = Int.MAX_VALUE),
                        textAlign = TextAlign.Center,
                        text = stringResource(R.string.logs_title, errorLogs.size),
                    )
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = stringResource(R.string.common_back)
                        )
                    }
                },
                actions = {
                    IconButton(onClick = onClearAll) {
                        Icon(
                            imageVector = Icons.Default.Delete,
                            contentDescription = stringResource(R.string.logs_clear_all)
                        )
                    }
                }
            )
        }
    ) { paddingValues ->
        if (errorLogs.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
                    .padding(top = 12.dp),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    text = stringResource(R.string.logs_empty),
                    style = MaterialTheme.typography.bodyLarge,
                    color = MaterialTheme.colorScheme.tertiaryContent
                )
            }
        } else {
            LazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
                    .padding(top = 12.dp)
                    .padding(horizontal = Spacing.md),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                items(errorLogs) { errorLog ->
                    ErrorLogCard(errorLog)
                }
            }
        }
    }
}

private val previewErrorLogs = listOf(
    ErrorLog(
        id = "preview-network-timeout",
        timestamp = LocalDateTime.of(2025, 2, 14, 9, 42, 18),
        threadName = "DefaultDispatcher-worker-2",
        exceptionType = "java.net.SocketTimeoutException",
        message = "Timed out while syncing the latest workout session with the phone.",
        stackTrace = """java.net.SocketTimeoutException: timeout
    at okhttp3.internal.http2.Http2Stream.takeHeaders(Http2Stream.kt:148)
    at com.gabstra.myworkoutassistant.sync.WorkoutSyncRepository.uploadSession(WorkoutSyncRepository.kt:214)
    at kotlinx.coroutines.DispatchedTask.run(DispatchedTask.kt:106)"""
    ),
    ErrorLog(
        id = "preview-null-state",
        timestamp = LocalDateTime.of(2025, 2, 13, 18, 7, 3),
        threadName = "main",
        exceptionType = "java.lang.IllegalStateException",
        message = "Workout timer received an invalid state transition while restoring the active session.",
        stackTrace = """java.lang.IllegalStateException: Invalid timer state transition
    at com.gabstra.myworkoutassistant.workout.TimerController.restore(TimerController.kt:87)
    at com.gabstra.myworkoutassistant.workout.WorkoutViewModel.onResume(WorkoutViewModel.kt:132)
    at androidx.lifecycle.ViewModelKt.launch${'$'}default(ViewModel.kt:45)"""
    ),
    ErrorLog(
        id = "preview-database",
        timestamp = LocalDateTime.of(2025, 2, 12, 6, 31, 55),
        threadName = "RoomDatabase",
        exceptionType = "android.database.sqlite.SQLiteConstraintException",
        message = "A duplicate exercise record was ignored while importing a backup.",
        stackTrace = """android.database.sqlite.SQLiteConstraintException: UNIQUE constraint failed: exercise.id
    at android.database.sqlite.SQLiteConnection.nativeExecuteForLastInsertedRowId(Native Method)
    at androidx.room.EntityInsertionAdapter.insert(EntityInsertionAdapter.kt:98)
    at com.gabstra.myworkoutassistant.data.ExerciseDao_Impl.insert(ExerciseDao_Impl.kt:71)"""
    )
)

@Preview(name = "Error logs - populated - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Error logs - populated - Italian", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ErrorLogsScreenPopulatedPreview() {
    MyWorkoutAssistantTheme {
        ErrorLogsScreenContent(errorLogs = previewErrorLogs, onBack = {}, onClearAll = {})
    }
}

@Preview(name = "Error logs - empty - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Error logs - empty - Italian", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun ErrorLogsScreenEmptyPreview() {
    MyWorkoutAssistantTheme {
        ErrorLogsScreenContent(errorLogs = emptyList(), onBack = {}, onClearAll = {})
    }
}

@Composable
fun ErrorLogCard(errorLog: ErrorLog) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val dateFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")
    var expanded by remember { mutableStateOf(false) }
    
    val copyToClipboard = {
        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val fullStackTrace = buildString {
            appendLine(resources.getString(R.string.loc_scr_error_exception, errorLog.exceptionType))
            appendLine(resources.getString(R.string.loc_scr_error_message, errorLog.message.orEmpty()))
            appendLine(resources.getString(R.string.loc_scr_error_thread, errorLog.threadName))
            appendLine(resources.getString(R.string.loc_scr_error_timestamp, errorLog.timestamp.format(dateFormatter)))
            appendLine()
            appendLine(resources.getString(R.string.loc_scr_error_stack_trace))
            append(errorLog.stackTrace)
        }
        val clip = ClipData.newPlainText(resources.getString(R.string.loc_scr_error_stack_trace_clip), fullStackTrace)
        clipboard.setPrimaryClip(clip)
        Toast.makeText(context, resources.getString(R.string.logs_copied), Toast.LENGTH_SHORT).show()
    }
    
    StyledCard(modifier = Modifier.fillMaxWidth()) {
        Column(
            modifier = Modifier.padding(12.dp)
        ) {
            Text(
                text = errorLog.timestamp.format(dateFormatter),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            
            Spacer(modifier = Modifier.height(4.dp))
            
            Text(
                text = errorLog.exceptionType,
                style = MaterialTheme.typography.titleSmall,
                color = MaterialTheme.colorScheme.onSurface
            )
            
            Spacer(modifier = Modifier.height(4.dp))
            
            Text(
                text = stringResource(R.string.logs_thread_line, errorLog.threadName),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.tertiaryContent
            )
            
            Spacer(modifier = Modifier.height(4.dp))
            
            Text(
                text = errorLog.message,
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurface
            )
            
            Spacer(modifier = Modifier.height(8.dp))
            
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                AppTextButton(
                    text = if (expanded) stringResource(R.string.logs_hide_stack_trace) else stringResource(R.string.logs_show_stack_trace),
                    onClick = { expanded = !expanded },
                    modifier = Modifier.weight(1f)
                )
                
                IconButton(
                    onClick = copyToClipboard,
                    modifier = Modifier.size(48.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.ContentCopy,
                        contentDescription = stringResource(R.string.logs_copy_stack_trace)
                    )
                }
            }
            
            if (expanded) {
                Text(
                    text = errorLog.stackTrace,
                    style = MaterialTheme.typography.bodySmall,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(8.dp)
                        .background(
                            MaterialTheme.colorScheme.surface,
                            MaterialTheme.shapes.small
                        )
                        .padding(8.dp)
                )
            }
        }
    }
}



