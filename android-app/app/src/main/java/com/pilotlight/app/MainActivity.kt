package com.pilotlight.app

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.pilotlight.app.data.TonePlayer
import com.pilotlight.app.ui.theme.PilotLightDarkTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            PilotLightDarkTheme {
                UnifiedHomeApp()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun UnifiedHomeApp(
    earShotVm: EarShotViewModel = viewModel(),
    pilotLightVm: PilotLightViewModel = viewModel()
) {
    var selectedDeviceTab by remember { mutableIntStateOf(0) } // 0 = EarShot, 1 = PilotLight
    val earUi by earShotVm.ui.collectAsState()

    Scaffold(
        topBar = {
            Column {
                TopAppBar(
                    title = { Text("Smart Home Companion", fontWeight = FontWeight.Bold) }
                )
                TabRow(selectedTabIndex = selectedDeviceTab) {
                    Tab(
                        selected = selectedDeviceTab == 0,
                        onClick = { selectedDeviceTab = 0 },
                        text = { Text("EarShot") }
                    )
                    Tab(
                        selected = selectedDeviceTab == 1,
                        onClick = { selectedDeviceTab = 1 },
                        text = { Text("PilotLight") }
                    )
                }
            }
        }
    ) { pad ->
        Column(
            modifier = Modifier
                .padding(pad)
                .padding(16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            if (earUi.discoveredDevices.isNotEmpty()) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    earUi.discoveredDevices.forEach { dev ->
                        AssistChip(
                            onClick = {
                                if (dev.deviceType == "pilotlight") {
                                    selectedDeviceTab = 1
                                    pilotLightVm.connectTo(dev.baseUrl)
                                } else {
                                    selectedDeviceTab = 0
                                    earShotVm.selectUrl(dev.baseUrl)
                                }
                            },
                            label = { Text("${dev.name} (${dev.deviceType})") }
                        )
                    }
                }
            }

            if (selectedDeviceTab == 0) {
                EarShotPanel(earShotVm)
            } else {
                PilotLightPanel(pilotLightVm)
            }
        }
    }
}

@Composable
private fun EarShotPanel(vm: EarShotViewModel) {
    val ui by vm.ui.collectAsState()
    var slotNameInput by remember { mutableStateOf("") }
    var learnSlot by remember { mutableIntStateOf(0) }

    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(
                if (ui.connected) "EarShot Connected (${ui.status.radioMode.uppercase()})" else "EarShot Disconnected",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold
            )
            Text("Mic: ${if (ui.status.micReady) "Ready" else "Not Detected (Sim Mode)"}")
            Text("Peak: ${ui.status.lastFreqHz} Hz  |  SNR: ${"%.1f".format(ui.status.lastSnrDb)} dB  |  Floor: ${"%.0f".format(ui.status.noiseFloorDbfs)} dBFS")
            Text("Doorbell: ${if (ui.status.doorbell) "RINGING" else "${ui.status.doorbellCount} hits"}  |  Water: ${if (ui.status.waterRunning) "RUNNING" else "Quiet"}  |  Bark: ${if (ui.status.barkAlert) "ACTIVE" else "${ui.status.barkCount}"}")
            if (ui.status.smokeAlarm || ui.status.coAlarm || ui.status.glassBreak || ui.status.waterRunning) {
                Text(
                    "ALERT: ${if (ui.status.smokeAlarm) "SMOKE " else ""}${if (ui.status.coAlarm) "CO " else ""}${if (ui.status.glassBreak) "GLASS " else ""}${if (ui.status.waterRunning) "WATER" else ""}",
                    color = MaterialTheme.colorScheme.error,
                    fontWeight = FontWeight.Bold
                )
                Button(onClick = { vm.clearAlarms() }) { Text("Clear Alerts") }
            }
        }
    }

    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Learn Appliance Beep", style = MaterialTheme.typography.titleMedium)
            OutlinedTextField(
                value = slotNameInput,
                onValueChange = { slotNameInput = it },
                label = { Text("Appliance Name (e.g., Dryer)") },
                modifier = Modifier.fillMaxWidth()
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (ui.status.learning) {
                    Button(onClick = { vm.cancelLearn() }) { Text("Cancel Learning") }
                } else {
                    Button(onClick = { vm.startLearn(learnSlot, slotNameInput) }) {
                        Text("Listen & Learn (Slot ${learnSlot + 1})")
                    }
                }
                OutlinedButton(onClick = { vm.simulate("slot", learnSlot) }) {
                    Text("Test Hit")
                }
            }
        }
    }

    Text("Learned Slots", style = MaterialTheme.typography.titleMedium)
    ui.status.slots.forEach { s ->
        Card(
            modifier = Modifier.fillMaxWidth(),
            onClick = { learnSlot = s.slot }
        ) {
            Row(
                modifier = Modifier.padding(14.dp).fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        "${s.name}${if (s.active) " • RINGING" else ""}",
                        fontWeight = FontWeight.SemiBold
                    )
                    Text(
                        if (s.enabled) "${s.targetHz} Hz • ${maxOf(1, s.noteCount)} note(s) • ${s.triggerCount} hits" else "Empty Slot",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
                if (s.enabled) {
                    Row {
                        TextButton(onClick = { TonePlayer.playSlot(s) }) { Text("▶ Preview") }
                        TextButton(onClick = { vm.deleteSlot(s.slot) }) { Text("Clear") }
                    }
                }
            }
        }
    }

    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("Sensitivity: ${ui.status.sensitivity}/10")
            Slider(
                value = ui.status.sensitivity.toFloat(),
                onValueChange = { vm.setSensitivity(it.toInt()) },
                valueRange = 1f..10f,
                steps = 8
            )
        }
    }
}

@Composable
private fun PilotLightPanel(vm: PilotLightViewModel) {
    val st = vm.status
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                if (vm.connected && st != null) "PilotLight Connected (${st.radioMode.uppercase()})" else "PilotLight Disconnected",
                style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold
            )
            Text("Power: ${if (st?.mainsOnline != false) "Mains" else "OUTAGE"}  |  Battery: ${st?.batteryPct?.let { "$it%" } ?: "N/A"}")
            Text("Lux: ${"%.1f".format(st?.lux ?: 0f)}  |  Motion: ${if (st?.motion == true) "Detected" else "Clear"}")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { vm.setFlashlight(on = !(st?.torchOn ?: false)) }) {
                    Text(if (st?.torchOn == true) "Torch OFF" else "Torch ON")
                }
                Button(onClick = { vm.setGlow(on = !(st?.glowOn ?: false)) }) {
                    Text(if (st?.glowOn == true) "RGB OFF" else "RGB ON")
                }
                OutlinedButton(onClick = { vm.refreshAll() }) {
                    Text("Refresh")
                }
            }
        }
    }
}
