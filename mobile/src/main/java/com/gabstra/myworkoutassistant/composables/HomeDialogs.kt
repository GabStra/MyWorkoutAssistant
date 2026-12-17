package com.gabstra.myworkoutassistant.composables

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Watch
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.shared.profile.UserProfile

private val homeDialogModifier = Modifier.padding(horizontal = 20.dp).widthIn(max = 420.dp)

@Composable
internal fun ProfilePickerDialog(
    profiles: List<UserProfile>,
    activeProfileId: String,
    onDismiss: () -> Unit,
    onSelect: (UserProfile) -> Unit,
) {
    StandardDialog(
        modifier = homeDialogModifier,
        usePlatformDefaultWidth = false,
        title = stringResource(R.string.settings_user_profiles),
        onDismissRequest = onDismiss,
        dismissText = stringResource(R.string.common_close),
        body = {
            Column(Modifier.selectableGroup()) {
                profiles.forEachIndexed { index, profile ->
                    if (index > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    val selected = profile.id == activeProfileId
                    HomeDialogRow(
                        name = profile.name,
                        icon = Icons.Default.Person,
                        selected = selected,
                        modifier = Modifier.selectable(
                            selected = selected,
                            role = Role.RadioButton,
                            onClick = { onSelect(profile) },
                        ),
                    )
                }
            }
        },
    )
}

@Composable
internal fun ConnectedWatchesDialog(
    watchNames: List<String>,
    onDismiss: () -> Unit,
    onSync: () -> Unit,
) {
    StandardDialog(
        modifier = homeDialogModifier,
        usePlatformDefaultWidth = false,
        title = stringResource(R.string.connected_watches),
        onDismissRequest = onDismiss,
        dismissText = stringResource(R.string.common_close),
        confirmText = stringResource(R.string.watch_sync_action),
        onConfirm = onSync,
        body = {
            watchNames.forEachIndexed { index, name ->
                if (index > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                HomeDialogRow(name = name, icon = Icons.Default.Watch)
            }
        },
    )
}

@Composable
private fun HomeDialogRow(
    name: String,
    icon: ImageVector,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
) {
    val accent = MaterialTheme.colorScheme.primary
    Row(
        modifier = modifier.fillMaxWidth().heightIn(min = 52.dp).padding(vertical = Spacing.sm),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
    ) {
        Icon(icon, contentDescription = null, tint = if (selected) accent else MaterialTheme.colorScheme.onSurfaceVariant)
        Text(
            text = name,
            modifier = Modifier.weight(1f),
            style = MaterialTheme.typography.bodyLarge,
            color = if (selected) accent else MaterialTheme.colorScheme.onSurface,
        )
        if (selected) Icon(Icons.Default.Check, contentDescription = null, tint = accent)
    }
}
