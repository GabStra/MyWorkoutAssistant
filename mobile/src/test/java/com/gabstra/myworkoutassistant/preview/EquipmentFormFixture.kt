package com.gabstra.myworkoutassistant.preview

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.tooling.preview.Preview
import com.gabstra.myworkoutassistant.screens.equipments.*
import com.gabstra.myworkoutassistant.ui.theme.MyWorkoutAssistantTheme
import com.gabstra.myworkoutassistant.shared.equipments.Barbell
import com.gabstra.myworkoutassistant.shared.equipments.BaseWeight
import com.gabstra.myworkoutassistant.shared.equipments.Machine
import com.gabstra.myworkoutassistant.shared.equipments.Plate
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbell
import com.gabstra.myworkoutassistant.shared.equipments.Dumbbells
import com.gabstra.myworkoutassistant.shared.equipments.WeightVest
import com.gabstra.myworkoutassistant.shared.equipments.PlateLoadedCable
import com.gabstra.myworkoutassistant.shared.equipments.CardioMachine
import com.gabstra.myworkoutassistant.shared.equipments.AccessoryEquipment
import java.util.UUID

@Preview(name = "Barbell English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Barbell Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun BarbellEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { BarbellForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Dumbbells English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Dumbbells Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun DumbbellsEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { DumbbellsForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Dumbbell English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Dumbbell Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun DumbbellEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { DumbbellForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "PlateLoadedCable English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "PlateLoadedCable Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun PlateLoadedCableEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { PlateLoadedCableForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "WeightVest English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "WeightVest Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun WeightVestEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { WeightVestForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Machine English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Machine Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun MachineEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { MachineForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "CardioMachine English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "CardioMachine Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun CardioMachineEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { CardioMachineForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Accessory English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Accessory Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun AccessoryEquipmentFormFixturePreview() {
    MyWorkoutAssistantTheme { AccessoryForm(onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit barbell English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit barbell Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditBarbellEquipmentFixturePreview() {
    val barbell = remember {
        Barbell(UUID.fromString("a1000000-0000-0000-0000-000000000031"), "Olympic barbell", listOf(Plate(20.0, 40.0), Plate(10.0, 30.0), Plate(5.0, 20.0)), 400, 20.0)
    }
    MyWorkoutAssistantTheme { BarbellForm(barbell = barbell, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit machine English", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit machine Italian", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditMachineEquipmentFixturePreview() {
    val machine = remember {
        Machine(UUID.fromString("a1000000-0000-0000-0000-000000000032"), "Cable machine",
            listOf(BaseWeight(5.0), BaseWeight(10.0), BaseWeight(15.0)),
            listOf(BaseWeight(1.25), BaseWeight(2.5)), 2)
    }
    MyWorkoutAssistantTheme { MachineForm(machine = machine, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit dumbbell EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit dumbbell IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditDumbbellEquipmentFixturePreview() {
    val equipment = remember { Dumbbell(UUID.fromString("a1000000-0000-0000-0000-000000000033"), "Adjustable dumbbell", listOf(BaseWeight(5.0), BaseWeight(10.0)), listOf(BaseWeight(1.25)), 2) }
    MyWorkoutAssistantTheme { DumbbellForm(dumbbell = equipment, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit dumbbells EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit dumbbells IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditDumbbellsEquipmentFixturePreview() {
    val equipment = remember { Dumbbells(UUID.fromString("a1000000-0000-0000-0000-000000000034"), "Dumbbell pair", listOf(BaseWeight(5.0), BaseWeight(10.0)), listOf(BaseWeight(1.25)), 2) }
    MyWorkoutAssistantTheme { DumbbellsForm(dumbbells = equipment, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit vest EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit vest IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditVestEquipmentFixturePreview() {
    val equipment = remember { WeightVest(UUID.fromString("a1000000-0000-0000-0000-000000000035"), "Weighted vest", listOf(BaseWeight(5.0), BaseWeight(10.0))) }
    MyWorkoutAssistantTheme { WeightVestForm(weightVest = equipment, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit plate cable EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit plate cable IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditPlateCableEquipmentFixturePreview() {
    val equipment = remember { PlateLoadedCable(UUID.fromString("a1000000-0000-0000-0000-000000000036"), "Plate-loaded cable", listOf(Plate(10.0, 30.0), Plate(5.0, 20.0)), 300) }
    MyWorkoutAssistantTheme { PlateLoadedCableForm(plateLoadedCable = equipment, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit cardio machine EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit cardio machine IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditCardioEquipmentFixturePreview() {
    val equipment = remember { CardioMachine(UUID.fromString("a1000000-0000-0000-0000-000000000037"), "Treadmill") }
    MyWorkoutAssistantTheme { CardioMachineForm(cardioMachine = equipment, onUpsert = {}, onCancel = {}) }
}

@Preview(name = "Edit accessory EN", device = "spec:width=1080px,height=2340px,dpi=480", locale = "en")
@Preview(name = "Edit accessory IT", device = "spec:width=1080px,height=2340px,dpi=480", locale = "it")
@Composable
private fun EditAccessoryEquipmentFixturePreview() {
    val accessory = remember { AccessoryEquipment(UUID.fromString("a1000000-0000-0000-0000-000000000038"), "Lifting straps") }
    MyWorkoutAssistantTheme { AccessoryForm(accessory = accessory, onUpsert = {}, onCancel = {}) }
}
