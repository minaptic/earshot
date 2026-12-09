package com.pilotlight.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val PilotLightBg = Color(0xFF0F1419)
val PilotLightSurface = Color(0xFF182028)
val PilotLightSurfaceVariant = Color(0xFF222D38)
val PilotLightAmber = Color(0xFFF59E0B)
val PilotLightCyan = Color(0xFF2DD4BF)
val PilotLightGreen = Color(0xFF22C55E)
val PilotLightRed = Color(0xFFEF4444)
val PilotLightTextPrimary = Color(0xFFF1F5F9)
val PilotLightTextSecondary = Color(0xFF94A3B8)

private val PilotLightDarkColorScheme = darkColorScheme(
    primary = PilotLightAmber,
    onPrimary = Color(0xFF1A1200),
    secondary = PilotLightCyan,
    onSecondary = Color(0xFF00201C),
    tertiary = PilotLightGreen,
    background = PilotLightBg,
    onBackground = PilotLightTextPrimary,
    surface = PilotLightSurface,
    onSurface = PilotLightTextPrimary,
    surfaceVariant = PilotLightSurfaceVariant,
    onSurfaceVariant = PilotLightTextSecondary,
    error = PilotLightRed,
    onError = Color.White,
)

@Composable
fun PilotLightDarkTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = PilotLightDarkColorScheme,
        content = content
    )
}
