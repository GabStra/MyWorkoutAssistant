package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.BorderStroke
import com.gabstra.myworkoutassistant.Spacing

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.widget.Toast
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.labelRes
import com.gabstra.myworkoutassistant.localizedSensorStateName
import com.gabstra.myworkoutassistant.localizedSessionStatus
import com.gabstra.myworkoutassistant.composables.BreadcrumbScaffold
import com.gabstra.myworkoutassistant.composables.DialogOutlinedButton
import com.gabstra.myworkoutassistant.composables.StandardDialog
import com.gabstra.myworkoutassistant.shared.datalayer.MotionCaptureSyncDao
import com.gabstra.myworkoutassistant.shared.datalayer.MotionCaptureSyncMappings
import com.gabstra.myworkoutassistant.shared.datalayer.SensorSessionPayloadCodec
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionDao
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSessionEntity
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSegmentEntity
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabel
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureLabelKind
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureJson
import com.gabstra.myworkoutassistant.shared.motion.MotionCaptureSensorConfig
import com.gabstra.myworkoutassistant.shared.motion.formatStopwatchRecord
import com.gabstra.myworkoutassistant.shared.motion.isFreeformSession
import com.gabstra.myworkoutassistant.sync.SensorSessionCatalog
import com.gabstra.myworkoutassistant.sync.SensorSessionCatalogItem
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.ui.theme.errorContent
import com.gabstra.myworkoutassistant.ui.theme.tertiaryContent
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID

private val SessionTimestampFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")

private fun formatEpochMs(epochMs: Long): String =
    SessionTimestampFormatter.format(Instant.ofEpochMilli(epochMs).atZone(ZoneId.systemDefault()))

private fun formatSessionDuration(context: Context, startedAtEpochMs: Long, endedAtEpochMs: Long?): String {
    if (endedAtEpochMs == null || endedAtEpochMs < startedAtEpochMs) return context.getString(R.string.sensor_unfinished)
    val totalSeconds = (endedAtEpochMs - startedAtEpochMs) / 1000
    return context.getString(R.string.sensor_duration_format, totalSeconds / 60, totalSeconds % 60)
}

/**
 * Zips the captured session directory into the app's external files directory so the user can
 * pull it off the device. Returns the written file, or null when the session directory is absent.
 * The project has no FileProvider configured, so the zip path is surfaced to the user instead of
 * being handed to the system share sheet.
 */
internal suspend fun zipSessionDirectoryForExport(
    context: Context,
    sessionDirectoryName: String,
    metadataJson: String? = null
): File? = withContext(Dispatchers.IO) {
    val sessionDirectory = File(File(context.filesDir, "motion_capture/sessions"), sessionDirectoryName)
    if (!sessionDirectory.isDirectory) return@withContext null
    val exportRoot = File(context.getExternalFilesDir(null), "sensor_session_exports")
    exportRoot.mkdirs()
    val target = File(exportRoot, "$sessionDirectoryName.zip")
    val tempFile = File(exportRoot, "${target.name}.tmp")
    try {
        tempFile.outputStream().use { output ->
            val payload = SensorSessionPayloadCodec.zipDirectory(sessionDirectory)
            output.write(if (metadataJson == null) payload else withSessionMetadata(payload, metadataJson))
        }
        if (!tempFile.renameTo(target)) {
            null
        } else {
            target
        }
    } catch (exception: Exception) {
        tempFile.delete()
        null
    }
}

internal const val SESSION_METADATA_ENTRY = "session.json"

/**
 * What the database knows about a session and the zip would otherwise lose: who recorded it,
 * on which watch, whether it was freeform, and when the user started and stopped it.
 */
internal fun sessionMetadataJson(
    session: MotionCaptureSessionEntity,
    profileId: String?,
    profileName: String?,
    segmentCount: Int?
): String = org.json.JSONObject().apply {
    put("sessionId", session.id.toString())
    put("workoutId", session.workoutId.toString())
    put("profileId", profileId ?: org.json.JSONObject.NULL)
    put("profileName", profileName ?: org.json.JSONObject.NULL)
    put("kind", if (session.isFreeformSession()) "freeform" else "workout")
    put("status", session.status)
    put("startedAtEpochMs", session.startedAtEpochMs)
    put("endedAtEpochMs", session.endedAtEpochMs ?: org.json.JSONObject.NULL)
    put("deviceManufacturer", session.deviceManufacturer)
    put("deviceModel", session.deviceModel)
    put("deviceName", session.deviceName)
    put("appVersion", session.appVersion)
    put("segmentCount", segmentCount ?: org.json.JSONObject.NULL)
    put("sessionDirectoryName", session.sessionDirectoryName)
    MotionCaptureJson.sensorConfigFromJson(session.sensorConfigJson).stopwatchRecordsMillis
        ?.let { put("stopwatchRecordsMillis", org.json.JSONArray(it)) }
}.toString(2)

/** Returns [zipBytes] with [SESSION_METADATA_ENTRY] added, unless the zip already has one. */
internal fun withSessionMetadata(zipBytes: ByteArray, metadataJson: String): ByteArray {
    val output = java.io.ByteArrayOutputStream()
    java.util.zip.ZipOutputStream(output).use { out ->
        out.putNextEntry(java.util.zip.ZipEntry(SESSION_METADATA_ENTRY))
        out.write(metadataJson.toByteArray(Charsets.UTF_8))
        out.closeEntry()
        java.util.zip.ZipInputStream(java.io.ByteArrayInputStream(zipBytes)).use { input ->
            var entry = input.nextEntry
            while (entry != null) {
                if (entry.name != SESSION_METADATA_ENTRY && !entry.isDirectory) {
                    out.putNextEntry(java.util.zip.ZipEntry(entry.name))
                    input.copyTo(out)
                    out.closeEntry()
                }
                entry = input.nextEntry
            }
        }
    }
    return output.toByteArray()
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SensorSessionsScreen(
    sessionsFlow: Flow<List<SensorSessionCatalogItem>>,
    onBack: () -> Unit,
    onOpenSession: (UUID, String) -> Unit
) {
    val sessions by sessionsFlow.collectAsState(initial = emptyList())
    val context = LocalContext.current
    val resources = LocalResources.current
    val scope = rememberCoroutineScope()
    var isExportingAll by remember { mutableStateOf(false) }

    SensorSessionsScreenContent(
        sessions = sessions,
        isExportingAll = isExportingAll,
        onBack = onBack,
        onOpenSession = onOpenSession,
        onExportAll = {
            isExportingAll = true
            scope.launch {
                var exported = 0
                sessions.forEach { item ->
                    // Sessions whose files never reached this phone are skipped, not failed.
                    val metadata = sessionMetadataJson(
                        item.session, item.profileId, item.profileName, item.segmentCount
                    )
                    if (zipSessionDirectoryForExport(context, item.session.sessionDirectoryName, metadata) != null) {
                        exported++
                    }
                }
                isExportingAll = false
                Toast.makeText(
                    context,
                    resources.getString(R.string.sensor_export_all_done, exported, sessions.size),
                    Toast.LENGTH_LONG
                ).show()
            }
        }
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SensorSessionsScreenContent(
    sessions: List<SensorSessionCatalogItem>,
    isExportingAll: Boolean,
    onBack: () -> Unit,
    onOpenSession: (UUID, String) -> Unit,
    onExportAll: () -> Unit
) {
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
                        text = stringResource(R.string.sensor_sessions_title, sessions.size)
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
                    IconButton(
                        enabled = sessions.isNotEmpty() && !isExportingAll,
                        onClick = onExportAll
                    ) {
                        Icon(
                            imageVector = Icons.Default.Share,
                            contentDescription = stringResource(R.string.sensor_export_all_cd)
                        )
                    }
                }
            )
        }
    ) { paddingValues ->
        if (sessions.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
                    .padding(top = 12.dp),
                contentAlignment = Alignment.Center
            ) {
                Text(
                    text = stringResource(R.string.sensor_no_sessions),
                    modifier = Modifier.padding(horizontal = 24.dp),
                    textAlign = TextAlign.Center,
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
                items(sessions, key = { "${it.profileId}:${it.session.id}" }) { item ->
                    SensorSessionCard(
                        item = item,
                        onClick = { onOpenSession(item.session.id, item.profileId) }
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SensorSessionCard(
    item: SensorSessionCatalogItem,
    onClick: () -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val session = item.session
    Card(
        modifier = Modifier.fillMaxWidth(),
        onClick = onClick,
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.background
        ),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(
                text = formatEpochMs(session.startedAtEpochMs),
                style = MaterialTheme.typography.titleSmall,
                color = MaterialTheme.colorScheme.onSurface
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = stringResource(
                    if (item.isFreeform) {
                        R.string.sensor_freeform_type
                    } else {
                        R.string.sensor_workout_type
                    }
                ),
                style = MaterialTheme.typography.bodySmall,
                color = if (item.isFreeform) {
                    MaterialTheme.colorScheme.primary
                } else {
                    MaterialTheme.colorScheme.onSurfaceVariant
                }
            )
            Text(
                text = "${session.deviceManufacturer} ${session.deviceModel}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.tertiaryContent
            )
            // Always label the owning profile: a list may contain another profile's recordings
            // even when only one profile currently has sessions.
            Text(
                text = stringResource(R.string.sensor_profile_line, item.profileName),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.tertiaryContent
            )
            Spacer(modifier = Modifier.height(4.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    text = formatSessionDuration(context, session.startedAtEpochMs, session.endedAtEpochMs),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    text = pluralStringResource(R.plurals.sensor_segments_count, item.segmentCount, item.segmentCount),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Text(
                    text = localizedSessionStatus(context, session.status),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.tertiaryContent
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SensorSessionDetailScreen(
    sessionId: UUID,
    sessionDao: MotionCaptureSessionDao,
    syncDao: MotionCaptureSyncDao,
    profileName: String? = null,
    onBack: () -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val scope = rememberCoroutineScope()
    val session by produceState<MotionCaptureSessionEntity?>(
        initialValue = null,
        key1 = sessionId
    ) {
        value = sessionDao.getById(sessionId)
    }
    val segments by syncDao.observeSegmentsBySessionId(sessionId).collectAsState(initial = emptyList())
    var exportedZipPath by remember { mutableStateOf<String?>(null) }
    var isExporting by remember { mutableStateOf(false) }

    SensorSessionDetailScreenContent(
        session = session,
        segments = segments,
        profileName = profileName,
        isExporting = isExporting,
        exportedZipPath = exportedZipPath,
        onBack = onBack,
        onExportClick = {
            val currentSession = session ?: return@SensorSessionDetailScreenContent
            isExporting = true
            scope.launch {
                val exportedFile = zipSessionDirectoryForExport(
                    context = context,
                    sessionDirectoryName = currentSession.sessionDirectoryName,
                    metadataJson = sessionMetadataJson(
                        currentSession, null, profileName, segments.size
                    )
                )
                isExporting = false
                if (exportedFile == null) {
                    Toast.makeText(
                        context,
                        resources.getString(R.string.sensor_not_on_phone),
                        Toast.LENGTH_SHORT
                    ).show()
                } else {
                    exportedZipPath = exportedFile.absolutePath
                }
            }
        },
        onDismissExportDialog = { exportedZipPath = null },
        onCopyExportPath = {
            val clipboard =
                context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(
                ClipData.newPlainText(
                    resources.getString(R.string.loc_scr_sensor_session_zip_clip),
                    exportedZipPath,
                )
            )
            Toast.makeText(context, resources.getString(R.string.sensor_path_copied), Toast.LENGTH_SHORT).show()
        },
        onShareExportPath = { path ->
            val zipFile = java.io.File(path)
            val uri = FileProvider.getUriForFile(
                context,
                "${context.packageName}.fileprovider",
                zipFile
            )
            val share = Intent(Intent.ACTION_SEND).apply {
                type = "application/zip"
                putExtra(Intent.EXTRA_STREAM, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            context.startActivity(Intent.createChooser(share, resources.getString(R.string.sensor_share_chooser)))
        }
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SensorSessionDetailScreenContent(
    session: MotionCaptureSessionEntity?,
    segments: List<MotionCaptureSegmentEntity>,
    profileName: String?,
    isExporting: Boolean,
    exportedZipPath: String?,
    onBack: () -> Unit,
    onExportClick: () -> Unit,
    onDismissExportDialog: () -> Unit,
    onCopyExportPath: () -> Unit,
    onShareExportPath: (String) -> Unit
) {
    val context = LocalContext.current
    val resources = LocalResources.current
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
                        text = stringResource(R.string.sensor_session_title)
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
                    IconButton(
                        enabled = session != null && !isExporting,
                        onClick = onExportClick
                    ) {
                        Icon(
                            imageVector = Icons.Default.Share,
                            contentDescription = stringResource(R.string.sensor_export_cd)
                        )
                    }
                }
            )
        }
    ) { paddingValues ->
        val currentSession = session
        if (currentSession == null) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues),
                contentAlignment = Alignment.Center
            ) {
                CircularProgressIndicator()
            }
        } else {
            LazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(paddingValues)
                    .padding(horizontal = Spacing.md),
                contentPadding = PaddingValues(vertical = Spacing.md),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                item {
                    Card(
                        modifier = Modifier.fillMaxWidth(),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.background
                        ),
                        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
                    ) {
                        Column(modifier = Modifier.padding(12.dp)) {
                            val isFreeform = currentSession.isFreeformSession()
                            val endedAtText = currentSession.endedAtEpochMs
                                ?.let(::formatEpochMs)
                                ?: stringResource(R.string.sensor_unfinished)
                            Text(
                                text = formatEpochMs(currentSession.startedAtEpochMs),
                                style = MaterialTheme.typography.titleMedium,
                                color = MaterialTheme.colorScheme.onSurface
                            )
                            Spacer(modifier = Modifier.height(4.dp))
                            Text(
                                text = stringResource(
                                    if (isFreeform) {
                                        R.string.sensor_freeform_type
                                    } else {
                                        R.string.sensor_workout_type
                                    }
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = if (isFreeform) {
                                    MaterialTheme.colorScheme.primary
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                }
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_started_at,
                                    formatEpochMs(currentSession.startedAtEpochMs)
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_ended_at,
                                    endedAtText
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_device_line,
                                    currentSession.deviceManufacturer,
                                    currentSession.deviceModel,
                                    currentSession.deviceName
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(R.string.sensor_app_version, currentSession.appVersion),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_duration_label,
                                    formatSessionDuration(
                                        context,
                                        currentSession.startedAtEpochMs,
                                        currentSession.endedAtEpochMs
                                    )
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_status_line,
                                    localizedSessionStatus(context, currentSession.status)
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Text(
                                text = stringResource(R.string.sensor_session_dir_line, currentSession.sessionDirectoryName),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                            Text(
                                text = stringResource(
                                    R.string.sensor_profile_line,
                                    profileName
                                        ?: stringResource(R.string.sensor_profile_unknown)
                                ),
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.tertiaryContent
                            )
                        }
                    }
                }
                val stopwatchRecords = MotionCaptureJson
                    .sensorConfigFromJson(currentSession.sensorConfigJson)
                    .stopwatchRecordsMillis.orEmpty()
                if (stopwatchRecords.isNotEmpty()) {
                    item {
                        Text(
                            text = stringResource(R.string.sensor_stopwatch_title, stopwatchRecords.size),
                            style = MaterialTheme.typography.titleSmall,
                            color = MaterialTheme.colorScheme.onBackground
                        )
                    }
                    itemsIndexed(stopwatchRecords) { index, millis ->
                        Text(
                            text = "#${index + 1}   ${formatStopwatchRecord(millis)}",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurface
                        )
                    }
                }
                item {
                    Text(
                        text = stringResource(R.string.sensor_segments_title, segments.size),
                        style = MaterialTheme.typography.titleSmall,
                        color = MaterialTheme.colorScheme.onBackground
                    )
                }
                items(segments, key = { it.id }) { segment ->
                    SensorSegmentCard(segment)
                }
            }
        }
    }

    exportedZipPath?.let { path ->
        StandardDialog(
            onDismissRequest = onDismissExportDialog,
            title = stringResource(R.string.sensor_exported_title),
            body = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(path)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End
                    ) {
                        DialogOutlinedButton(text = stringResource(R.string.sensor_copy_path), onClick = onCopyExportPath)
                    }
                }
            },
            confirmText = stringResource(R.string.sensor_share),
            onConfirm = { onShareExportPath(path) },
            dismissText = stringResource(R.string.common_close),
            onDismissButton = onDismissExportDialog
        )
    }
}

@Composable
private fun SensorSegmentCard(
    segment: MotionCaptureSegmentEntity
) {
    val context = LocalContext.current
    val resources = LocalResources.current
    val record = remember(segment.id) { MotionCaptureSyncMappings.segmentEntityToRecord(segment) }
    val label = record.correctedLabel ?: record.autoLabel
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.background
        ),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(
                    text = "#${record.sequenceIndex} ${localizedSensorStateName(context, record.stateName)}",
                    style = MaterialTheme.typography.titleSmall,
                    color = MaterialTheme.colorScheme.onSurface
                )
                Text(
                    text = stringResource(record.reviewStatus.labelRes()),
                    style = MaterialTheme.typography.bodySmall,
                    color = when (record.reviewStatus) {
                        com.gabstra.myworkoutassistant.shared.motion.MotionCaptureReviewStatus.CONFIRMED,
                        com.gabstra.myworkoutassistant.shared.motion.MotionCaptureReviewStatus.RELABELED ->
                            MaterialTheme.colorScheme.primary
                        com.gabstra.myworkoutassistant.shared.motion.MotionCaptureReviewStatus.DROPPED ->
                            MaterialTheme.colorScheme.errorContent
                        else -> MaterialTheme.colorScheme.tertiaryContent
                    }
                )
            }
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = stringResource(R.string.sensor_kind_line, stringResource(label.kind.labelRes())) +
                    (label.exerciseName?.let { " | $it" } ?: ""),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                text = stringResource(
                    R.string.sensor_duration_label,
                    formatSessionDuration(context, record.startedAtEpochMs, record.endedAtEpochMs)
                ),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
    }
}

private fun previewSession(
    id: UUID,
    startedAtEpochMs: Long,
    status: String,
    durationMs: Long,
    freeform: Boolean = false,
    stopwatchRecordsMillis: List<Long>? = null,
) = MotionCaptureSessionEntity(
    id = id,
    workoutId = UUID.fromString("11111111-1111-1111-1111-111111111111"),
    workoutHistoryId = UUID.fromString("22222222-2222-2222-2222-222222222222"),
    status = status,
    startedAtEpochMs = startedAtEpochMs,
    endedAtEpochMs = startedAtEpochMs + durationMs,
    deviceManufacturer = "Google",
    deviceModel = "Pixel Watch 3",
    deviceName = "pixel_watch3",
    appVersion = "1.0",
    sessionDirectoryName = id.toString(),
    sensorConfigJson = MotionCaptureJson.sensorConfigToJson(
        MotionCaptureSensorConfig(freeform = freeform, stopwatchRecordsMillis = stopwatchRecordsMillis)
    ),
    exerciseCandidatesJson = "[]"
)

private fun previewItem(
    session: MotionCaptureSessionEntity,
    segmentCount: Int,
    profileId: String = "default",
    profileName: String = "Profile 1",
    isActiveProfile: Boolean = profileId == "default",
) = SensorSessionCatalogItem(
    profileId = profileId,
    profileName = profileName,
    isActiveProfile = isActiveProfile,
    session = session,
    segmentCount = segmentCount,
)

private fun previewSegment(
    id: UUID,
    sessionId: UUID,
    sequenceIndex: Int,
    startedAtEpochMs: Long,
    durationMs: Long,
    stateName: String,
    labelKind: String,
    exerciseName: String,
    reviewStatus: String
) = MotionCaptureSegmentEntity(
    id = id,
    sessionId = sessionId,
    sequenceIndex = sequenceIndex,
    startedAtEpochMs = startedAtEpochMs,
    endedAtEpochMs = startedAtEpochMs + durationMs,
    startedAtElapsedRealtimeNanos = 0L,
    endedAtElapsedRealtimeNanos = durationMs * 1_000_000,
    stateName = stateName,
    autoLabelJson = MotionCaptureJson.labelToJson(
        MotionCaptureLabel(
            kind = MotionCaptureLabelKind.valueOf(labelKind),
            stateName = stateName,
            exerciseId = UUID.fromString("33333333-3333-3333-3333-333333333333"),
            exerciseName = exerciseName,
            setId = UUID.fromString("44444444-4444-4444-4444-444444444444"),
            setIndex = sequenceIndex.toUInt(),
            exerciseType = ExerciseType.WEIGHT,
        )
    ),
    correctedLabelJson = null,
    reviewStatus = reviewStatus,
    chunkFileNamesJson = "[\"chunk_00001.csv.gz\"]"
)

@Preview(name = "Sensor sessions - populated - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Sensor sessions - populated - Italian", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SensorSessionsScreenPopulatedPreview() {
    MyWorkoutAssistantTheme {
        val firstId = UUID.fromString("55555555-5555-5555-5555-555555555555")
        val secondId = UUID.fromString("66666666-6666-6666-6666-666666666666")
        val sessions = listOf(
            previewItem(
                previewSession(
                    firstId,
                    startedAtEpochMs = 1_760_000_000_000,
                    status = "COMPLETED",
                    durationMs = 3_725_000,
                    freeform = true
                ),
                segmentCount = 1
            ),
            previewItem(
                previewSession(
                    secondId,
                    startedAtEpochMs = 1_759_900_000_000,
                    status = "COMPLETED",
                    durationMs = 2_115_000
                ),
                segmentCount = 5,
                profileId = "second-profile",
                profileName = "Profile 2"
            )
        )
        SensorSessionsScreenContent(
            sessions = sessions,
            isExportingAll = false,
            onBack = {},
            onOpenSession = { _, _ -> },
            onExportAll = {}
        )
    }
}

@Preview(name = "Sensor sessions - empty - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Sensor sessions - empty - Italian", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SensorSessionsScreenEmptyPreview() {
    MyWorkoutAssistantTheme {
        SensorSessionsScreenContent(
            sessions = emptyList(),
            isExportingAll = false,
            onBack = {},
            onOpenSession = { _, _ -> },
            onExportAll = {}
        )
    }
}

@Preview(name = "Sensor session detail - English", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Sensor session detail - Italian", showBackground = true, device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun SensorSessionDetailScreenPreview() {
    MyWorkoutAssistantTheme {
        val sessionId = UUID.fromString("55555555-5555-5555-5555-555555555555")
        SensorSessionDetailScreenContent(
            session = previewSession(
                id = sessionId,
                startedAtEpochMs = 1_760_000_000_000,
                status = "COMPLETED",
                durationMs = 3_725_000,
                freeform = true,
                stopwatchRecordsMillis = listOf(65_200L, 71_900L, 83_400L)
            ),
            segments = listOf(
                previewSegment(
                    id = UUID.fromString("77777777-7777-7777-7777-777777777777"),
                    sessionId = sessionId,
                    sequenceIndex = 0,
                    startedAtEpochMs = 1_760_000_100_000,
                    durationMs = 42_500,
                    stateName = "Set",
                    labelKind = "EXERCISE",
                    exerciseName = "Bench Press",
                    reviewStatus = "CONFIRMED"
                ),
                previewSegment(
                    id = UUID.fromString("88888888-8888-8888-8888-888888888888"),
                    sessionId = sessionId,
                    sequenceIndex = 1,
                    startedAtEpochMs = 1_760_000_150_000,
                    durationMs = 91_000,
                    stateName = "Rest",
                    labelKind = "REST",
                    exerciseName = "Bench Press",
                    reviewStatus = "PENDING"
                ),
                previewSegment(
                    id = UUID.fromString("99999999-9999-9999-9999-999999999999"),
                    sessionId = sessionId,
                    sequenceIndex = 2,
                    startedAtEpochMs = 1_760_000_250_000,
                    durationMs = 42_500,
                    stateName = "Set",
                    labelKind = "EXERCISE",
                    exerciseName = "Bench Press",
                    reviewStatus = "DROPPED"
                )
            ),
            profileName = "Profile 1",
            isExporting = false,
            exportedZipPath = null,
            onBack = {},
            onExportClick = {},
            onDismissExportDialog = {},
            onCopyExportPath = {},
            onShareExportPath = {}
        )
    }
}
