package com.example.royalvncandroidtest

import android.view.KeyEvent
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class VpnDirectoryInstrumentedTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    @Test fun findServersAndReturnWithRemote() {
        val list = ui.onNode(hasScrollToIndexAction())
        list.performScrollToNode(hasText("Find VNC Servers"))
        val find = ui.onNodeWithText("Find VNC Servers")
        find.assertIsEnabled().performSemanticsAction(SemanticsActions.RequestFocus)
        val remote = InstrumentationRegistry.getInstrumentation()
        remote.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_CENTER)
        ui.waitUntil(20_000) { ui.onAllNodesWithText("Tailscale Directory").fetchSemanticsNodes().isNotEmpty() }
        val back = ui.onNodeWithText("Tailscale Directory")
        back.assertIsDisplayed().performSemanticsAction(SemanticsActions.RequestFocus)
        remote.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_CENTER)
        ui.onNodeWithText("Tailscale Directory").assertIsDisplayed()
    }

    @Test fun onlineListRequiresPositiveStatusAndApproval() {
        val input = """{"devices":[
            {"authorized":true, "connectedToControl":true, "addresses":["100.64.1.1"]},
            {"authorized":false,"connectedToControl":true, "addresses":["100.64.1.2"]},
            {"authorized":true, "connectedToControl":false,"addresses":["100.64.1.3"]},
            {"authorized":true, "addresses":["100.64.1.4"]}]}"""
        assertEquals(listOf("100.64.1.1"), VpnHost.devices(input, onlineOnly = true).map { it.address })
        assertEquals(3, VpnHost.devices(input).size)
    }

    @Test fun directoryRequestsReadAccessAndFiltersUnapprovedDevices() {
        var calls = 0
        val hosts = TailscaleDirectory.fetch("a+b", "s&=t") { path, body, token ->
            if (++calls == 1) {
                assertEquals("oauth/token", path)
                assertNull(token)
                assertEquals("grant_type=client_credentials&scope=devices%3Acore%3Aread" +
                    "&client_id=a%2Bb&client_secret=s%26%3Dt", body)
                """{"access_token":"test-token"}"""
            } else {
                assertEquals("tailnet/-/devices", path)
                assertEquals("test-token", token)
                assertNull(body)
                """{"devices":[
                  {"authorized":true,"name":"mac.home.ts.net","addresses":["fd7a:115c:a1e0::2","100.64.1.1"]},
                  {"authorized":true,"name":"duplicate","addresses":["100.64.1.1"]},
                  {"authorized":true,"name":"bad name","addresses":["fd7a:115c:a1e0::3"]},
                  {"authorized":false,"name":"pending","addresses":["100.100.2.3"]},
                  {"authorized":true,"name":"outside","addresses":["203.0.113.1","100.128.0.1","100.63.255.1"]}]}"""
            }
        }
        assertEquals(2, calls)
        assertEquals(setOf("100.64.1.1", "fd7a:115c:a1e0::3"), hosts.map { it.address }.toSet())
        assertEquals("mac.home.ts.net", hosts.single { it.address == "100.64.1.1" }.name)
    }

    @Test fun directoryExcludesSelfBeforeChoosingPreferredAddress() {
        val devices = """{"devices":[
            {"authorized":true,"connectedToControl":true,"addresses":["100.64.1.2","fd7a:115c:a1e0::2"]},
            {"authorized":true,"connectedToControl":true,"addresses":["100.64.1.3"]},
            {"authorized":true,"connectedToControl":true,"addresses":["100.100.100.100"]}]}"""
        val local = setOf(java.net.InetAddress.getByName("fd7a:115c:a1e0::2"))
        assertEquals(listOf("100.64.1.3"), VpnHost.devices(devices, local = local).map { it.address })
    }

    @Test fun reviewPreviousAddressWithRemote() {
        val store = VpnHosts(ui.activity)
        val original = store.load()
        val ip = "10.47.12.9"
        try {
            store.save(listOf(VpnHost(VpnSource.WireGuard, ip)))
            val list = ui.onNode(hasScrollToIndexAction())
            list.performScrollToNode(hasText("Tailscale Directory"))
            ui.onNodeWithText("Tailscale Directory").performClick()
            list.performScrollToNode(hasText(ip))
            ui.onNodeWithText(ip).performSemanticsAction(SemanticsActions.RequestFocus)
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_CENTER)
            ui.onNodeWithText("Quick Connect").assertIsDisplayed()
            ui.onNodeWithText(ip).assertIsDisplayed()
        } finally {
            store.save(original)
        }
    }
}
