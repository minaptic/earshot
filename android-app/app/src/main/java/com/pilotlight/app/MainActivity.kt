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
import com.pilotlight.app.ui.theme.PilotLightDarkTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            PilotLightDarkTheme {
                EarShotApp()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun EarShotApp(vm: EarShotViewModel = viewModel()) {
    val ui by vm.ui.collectAsState()
    var slotNameInput by remember { mutableStateOf("") }
    var learnSlot by remember { mutableIntStateOf(0) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("EarShot", fontWeight = FontWeight.Bold) }
            )
        }
    ) { pad ->
        Column(
            modifier = Modifier
                .padding(pad)
                .padding(16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(
                        if (ui.connected) "Connected (${ui.status.radioMode.uppercase()})" else "Disconnected",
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
                        Column {
                            Text(
                                "${s.name}${if (s.active) " • RINGING" else ""}",
                                fontWeight = FontWeight.SemiBold
                            )
                            Text(
                                if (s.enabled) "${s.targetHz} Hz • ${s.triggerCount} hits" else "Empty Slot",
                                style = MaterialTheme.typography.bodySmall
                            )
                        }
                        if (s.enabled) {
                            TextButton(onClick = { vm.deleteSlot(s.slot) }) { Text("Clear") }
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
    }
}
