package com.gabstra.myworkoutassistant.screens

import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.R
import com.gabstra.myworkoutassistant.Spacing
import com.gabstra.myworkoutassistant.composables.AppPrimaryButton
import com.gabstra.myworkoutassistant.composables.AppPrimaryOutlinedButton
import com.gabstra.myworkoutassistant.composables.AppSecondaryButton
import com.gabstra.myworkoutassistant.composables.CollapsibleSection
import com.gabstra.myworkoutassistant.composables.ContentSubtitle
import com.gabstra.myworkoutassistant.composables.FormSectionTitle
import com.gabstra.myworkoutassistant.composables.StandardFilterDropdown
import com.gabstra.myworkoutassistant.composables.StandardFilterDropdownItem
import com.gabstra.myworkoutassistant.composables.StyledCard
import com.gabstra.myworkoutassistant.composables.ZoomableMuscleHeatMap
import com.gabstra.myworkoutassistant.shared.ExerciseCategory
import com.gabstra.myworkoutassistant.shared.ExerciseDefinition
import com.gabstra.myworkoutassistant.shared.ExerciseType
import com.gabstra.myworkoutassistant.shared.MuscleGroup
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import com.gabstra.myworkoutassistant.shared.equipments.WeightLoadedEquipment
import com.gabstra.myworkoutassistant.shared.equipments.isCompatibleWith
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import java.util.UUID

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ExerciseDefinitionForm(
    definition: ExerciseDefinition?,
    equipments: List<WeightLoadedEquipment>,
    accessories: List<AccessoryEquipment>,
    isReferenced: Boolean,
    onSave: (ExerciseDefinition) -> Unit,
    onCancel: () -> Unit,
    breadcrumbContent: (@Composable () -> Unit)? = null,
) {
    var name by rememberSaveable { mutableStateOf(definition?.name.orEmpty()) }
    var exerciseType by rememberSaveable {
        mutableStateOf(definition?.exerciseType ?: ExerciseType.WEIGHT)
    }
    var equipmentId by rememberSaveable { mutableStateOf(definition?.equipmentId) }
    var bodyWeightPercentage by rememberSaveable {
        mutableStateOf(definition?.bodyWeightPercentage?.toString().orEmpty())
    }
    var exerciseCategory by rememberSaveable { mutableStateOf(definition?.exerciseCategory) }
    var selectedAccessoryIds by rememberSaveable {
        mutableStateOf(definition?.requiredAccessoryEquipmentIds.orEmpty())
    }
    var selectedMuscles by rememberSaveable {
        mutableStateOf(definition?.muscleGroups.orEmpty())
    }
    var selectedSecondaryMuscles by rememberSaveable {
        mutableStateOf(definition?.secondaryMuscleGroups.orEmpty())
    }
    var isSelectingSecondary by rememberSaveable { mutableStateOf(false) }
    var resetMuscleMapTrigger by remember { mutableIntStateOf(0) }
    var equipmentExpanded by rememberSaveable { mutableStateOf(false) }
    var musclesExpanded by rememberSaveable { mutableStateOf(false) }
    var movementExpanded by rememberSaveable { mutableStateOf(false) }

    val context = LocalContext.current
    val currentLocales = LocalConfiguration.current.locales
    val capabilities = ExerciseFormCapabilities(
        exerciseType,
        hasEquipment = equipments.any { it.id == equipmentId && it.isCompatibleWith(exerciseType) },
    )
    val noneLabel = stringResource(R.string.common_none)
    val typeItems = remember(currentLocales, context) {
        ExerciseType.entries.map { type ->
            StandardFilterDropdownItem(type, type.localizedLabel(context))
        }
    }
    val equipmentItems = remember(equipments, exerciseType) {
        listOf(StandardFilterDropdownItem<UUID?>(null, noneLabel)) +
            equipments.filter { it.isCompatibleWith(exerciseType) }
                .map { StandardFilterDropdownItem<UUID?>(it.id, it.name) }
    }
    val notSetLabel = stringResource(R.string.common_not_set)
    val heavyCompoundLabel = stringResource(R.string.exercise_category_heavy_compound)
    val moderateCompoundLabel = stringResource(R.string.exercise_category_moderate_compound)
    val isolationLabel = stringResource(R.string.exercise_category_isolation)
    val categoryItems: List<StandardFilterDropdownItem<ExerciseCategory?>> = remember {
        listOf(
            StandardFilterDropdownItem<ExerciseCategory?>(null, notSetLabel),
            StandardFilterDropdownItem<ExerciseCategory?>(ExerciseCategory.HEAVY_COMPOUND, heavyCompoundLabel),
            StandardFilterDropdownItem<ExerciseCategory?>(ExerciseCategory.MODERATE_COMPOUND, moderateCompoundLabel),
            StandardFilterDropdownItem<ExerciseCategory?>(ExerciseCategory.ISOLATION, isolationLabel),
        )
    }
    Scaffold(
        topBar = {
            Column {
                TopAppBar(
                    colors = TopAppBarDefaults.topAppBarColors(containerColor = Color.Transparent),
                    title = {
                        Text(
                            text = if (definition == null) {
                                stringResource(R.string.exercise_form_create_title)
                            } else {
                                stringResource(R.string.exercise_form_edit_title)
                            },
                            modifier = Modifier.fillMaxWidth().basicMarquee(iterations = Int.MAX_VALUE),
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.titleLarge,
                        )
                    },
                    navigationIcon = {
                        IconButton(onClick = onCancel) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(R.string.common_back))
                        }
                    },
                    actions = {
                        IconButton(modifier = Modifier.alpha(0f), onClick = {}) {
                            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = null)
                        }
                    },
                )
                breadcrumbContent?.invoke()
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            }
        },
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(vertical = Spacing.sm)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = Spacing.md),
        ) {
            FormSectionTitle(stringResource(R.string.exercise_essentials))
            StyledCard(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(Spacing.md),
                    verticalArrangement = Arrangement.spacedBy(Spacing.md),
                ) {
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it },
                        label = { Text(stringResource(R.string.exercise_name_label)) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    StandardFilterDropdown<ExerciseType>(
                        label = stringResource(R.string.exercise_type_label),
                        selectedText = typeItems.first { it.value == exerciseType }.label,
                        items = typeItems,
                        onItemSelected = { type ->
                            exerciseType = type
                            equipmentId = equipmentId?.takeIf { id ->
                                equipments.any { equipment -> equipment.id == id && equipment.isCompatibleWith(type) }
                            }
                        },
                        selectedValue = exerciseType,
                        isItemSelected = { it == exerciseType },
                        enabled = !isReferenced,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (capabilities.editCategory) {
                        StandardFilterDropdown<ExerciseCategory?>(
                            label = stringResource(R.string.exercise_exercise_category),
                            selectedText = categoryItems.first { it.value == exerciseCategory }.label,
                            items = categoryItems,
                            onItemSelected = { exerciseCategory = it },
                            selectedValue = exerciseCategory,
                            isItemSelected = { it == exerciseCategory },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    if (capabilities.editBodyWeight) {
                        OutlinedTextField(
                            value = bodyWeightPercentage,
                            onValueChange = { input ->
                                if (input.isEmpty() || input.toDoubleOrNull() != null) {
                                    bodyWeightPercentage = input
                                }
                            },
                            label = { Text(stringResource(R.string.exercise_bodyweight_load_label)) },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    if (isReferenced) {
                        ContentSubtitle(
                            stringResource(R.string.exercise_referenced_hint),
                        )
                    }
                }
            }

            if (capabilities.editEquipment) {
                Spacer(Modifier.height(Spacing.md))
                val selectedEquipmentName = equipmentItems
                    .firstOrNull { it.value == equipmentId }?.label ?: noneLabel
                CollapsibleSection(
                    title = stringResource(R.string.exercise_equipment),
                    summary = stringResource(
                        R.string.exercise_equipment_summary,
                        selectedEquipmentName,
                        selectedAccessoryIds.size
                    ),
                    expanded = equipmentExpanded,
                    onToggle = { equipmentExpanded = !equipmentExpanded },
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                        StandardFilterDropdown(
                            label = stringResource(R.string.exercise_default_equipment),
                            selectedText = selectedEquipmentName,
                            items = equipmentItems,
                            onItemSelected = { equipmentId = it },
                            selectedValue = equipmentId,
                            isItemSelected = { it == equipmentId },
                            enabled = !isReferenced,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        if (accessories.isNotEmpty()) {
                            Text(stringResource(R.string.exercise_required_accessories), style = MaterialTheme.typography.titleMedium)
                            accessories.forEach { accessory ->
                                val checked = accessory.id in selectedAccessoryIds
                                AccessorySelectionRow(accessory.name, checked) { selected ->
                                    selectedAccessoryIds = if (selected) {
                                        selectedAccessoryIds + accessory.id
                                    } else {
                                        selectedAccessoryIds - accessory.id
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(Spacing.md))
            CollapsibleSection(
                title = stringResource(R.string.exercise_target_muscles),
                summary = stringResource(
                    R.string.exercise_muscles_summary_short,
                    selectedMuscles.size,
                    selectedSecondaryMuscles.size
                ),
                expanded = musclesExpanded,
                onToggle = { musclesExpanded = !musclesExpanded },
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(Spacing.md)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        AppPrimaryOutlinedButton(
                            text = stringResource(R.string.exercise_reset_zoom),
                            onClick = { resetMuscleMapTrigger++ },
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                    }
                    ZoomableMuscleHeatMap(
                        selectedMuscles = selectedMuscles,
                        selectedSecondaryMuscles = selectedSecondaryMuscles,
                        onMuscleToggled = { muscle ->
                            if (isSelectingSecondary) {
                                selectedMuscles -= muscle
                                selectedSecondaryMuscles = selectedSecondaryMuscles.toggle(muscle)
                            } else {
                                selectedSecondaryMuscles -= muscle
                                selectedMuscles = selectedMuscles.toggle(muscle)
                            }
                        },
                        resetTrigger = resetMuscleMapTrigger,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(Spacing.md),
                    ) {
                        if (!isSelectingSecondary) AppPrimaryButton(
                            text = stringResource(R.string.exercise_primary),
                            onClick = { isSelectingSecondary = false },
                            modifier = Modifier.weight(1f),
                            textAlign = TextAlign.Center,
                        ) else AppSecondaryButton(
                            text = stringResource(R.string.exercise_primary),
                            onClick = { isSelectingSecondary = false },
                            modifier = Modifier.weight(1f),
                            textAlign = TextAlign.Center,
                        )
                        if (isSelectingSecondary) AppPrimaryButton(
                            text = stringResource(R.string.exercise_secondary),
                            onClick = { isSelectingSecondary = true },
                            modifier = Modifier.weight(1f),
                            textAlign = TextAlign.Center,
                        ) else AppSecondaryButton(
                            text = stringResource(R.string.exercise_secondary),
                            onClick = { isSelectingSecondary = true },
                            modifier = Modifier.weight(1f),
                            textAlign = TextAlign.Center,
                        )
                    }
                }
            }

            definition?.movementRef?.let { movement ->
                Spacer(Modifier.height(Spacing.md))
                CollapsibleSection(
                    title = stringResource(R.string.exercise_movement),
                    summary = stringResource(R.string.exercise_movement_summary_with_id, movement.movementId),
                    expanded = movementExpanded,
                    onToggle = { movementExpanded = !movementExpanded },
                ) {
                    ExerciseMovementPreviewPage(
                        movementRef = movement,
                        modifier = Modifier.fillMaxWidth().height(240.dp),
                    )
                }
            }

            Spacer(Modifier.height(Spacing.xl))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(Spacing.md),
            ) {
                AppSecondaryButton(
                    text = stringResource(R.string.common_cancel),
                    onClick = onCancel,
                    modifier = Modifier.weight(1f),
                )
                AppPrimaryButton(
                    text = stringResource(R.string.common_save),
                    enabled = name.isNotBlank(),
                    modifier = Modifier.weight(1f),
                    onClick = {
                        onSave(
                            (definition ?: ExerciseDefinition(
                                id = UUID.randomUUID(),
                                name = "",
                                exerciseType = exerciseType,
                            )).copy(
                                name = name.trim(),
                                exerciseType = exerciseType,
                                equipmentId = equipmentId?.takeIf { selectedId ->
                                    equipments.any {
                                        it.id == selectedId && it.isCompatibleWith(exerciseType)
                                    }
                                },
                                bodyWeightPercentage = bodyWeightPercentage.toDoubleOrNull().takeIf { capabilities.bodyWeight },
                                muscleGroups = selectedMuscles,
                                secondaryMuscleGroups = selectedSecondaryMuscles,
                                requiredAccessoryEquipmentIds = if (capabilities.equipment) selectedAccessoryIds else emptyList(),
                                exerciseCategory = if (capabilities.editCategory) exerciseCategory else definition?.exerciseCategory?.takeIf { capabilities.reps },
                            )
                        )
                    },
                )
            }
            Spacer(Modifier.height(Spacing.md))
        }
    }
}

private fun Set<MuscleGroup>.toggle(muscle: MuscleGroup): Set<MuscleGroup> =
    if (muscle in this) this - muscle else this + muscle

@Preview(
    name = "Exercise library editor",
    showBackground = true,
    widthDp = 412,
    heightDp = 892,
)
@Composable
private fun ExerciseDefinitionFormPreview() {
    MyWorkoutAssistantTheme {
        ExerciseDefinitionForm(
            definition = ExerciseDefinition(
                id = UUID.fromString("11111111-1111-1111-1111-111111111111"),
                name = "Barbell bench press",
                exerciseType = ExerciseType.WEIGHT,
                exerciseCategory = ExerciseCategory.HEAVY_COMPOUND,
            ),
            equipments = emptyList(),
            accessories = emptyList(),
            isReferenced = false,
            onSave = {},
            onCancel = {},
            breadcrumbContent = {
                Text(
                    text = "Library  â€º  Barbell bench press",
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 7.dp),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onBackground,
                )
            },
        )
    }
}
