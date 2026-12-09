package com.pilotlight.app

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PilotLightUiTest {

    @get:Rule
    val composeRule = createAndroidComposeRule<MainActivity>()

    @Test
    fun navigateAllTabsAndVerifyParityControls() {
        composeRule.waitUntil(5000) {
            composeRule.onAllNodesWithText("Sensors & Power").fetchSemanticsNodes().isNotEmpty()
        }

        // Dashboard Tab
        composeRule.onNodeWithText("Bluetooth Setup & Mode Switch").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Scan via Bluetooth").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Sensors & Power").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("RGB").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Torch").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Connection & Discovery").performScrollTo().assertIsDisplayed()

        // Automation Tab
        composeRule.onNodeWithText("Automation").performClick()
        composeRule.onNodeWithText("Automation Mode & Override").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Nightlight + Motion").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Motion RGB Color: Warm White").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Outage").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Nightlight Idle RGB Color: Warm White").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Save Automation Rules").performScrollTo().assertIsDisplayed()

        // Device Tab
        composeRule.onNodeWithText("Device").performClick()
        composeRule.onNodeWithText("Bluetooth Setup & Mode Switch").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Wi-Fi Provisioning (HTTP)").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithText("Radio Mode & Recovery").performScrollTo().assertIsDisplayed()
    }
}
