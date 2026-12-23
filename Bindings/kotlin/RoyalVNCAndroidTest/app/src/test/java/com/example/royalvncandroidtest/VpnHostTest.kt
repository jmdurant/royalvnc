package com.example.royalvncandroidtest

import org.junit.Assert.*
import org.junit.Test

class VpnHostTest {
    @Test fun retainsPreviouslyAddedAddressesWithoutAcceptingConfigs() {
        for (value in listOf("10.1.2.3", "fd10::5", "office.lan")) {
            val host = VpnHost.previousAddress(VpnSource.WireGuard, value)
            assertEquals(value, host?.address)
            assertEquals(5900, host?.profile(emptyList())?.port)
        }
        for (value in listOf("10.1.2.0/24", "10.2.0.1,10.2.0.2", "host:5900", "tskey-client-example",
            "https://example.com", "[Interface]\nPrivateKey = abc=", "AllowedIPs = 10.0.0.4/32")) {
            assertNull(VpnHost.previousAddress(VpnSource.Tailscale, value))
        }
    }

    @Test fun keepsSavedOptionsWhenMatchingAddressOrMagicDnsName() {
        val host = VpnHost(VpnSource.Tailscale, "100.64.1.1", "mac.home.ts.net")
        val saved = ServerProfile(name = "Work", hostname = "Mac.home.ts.net", port = 5912,
            transport = Transport.TLS, viewOnly = true)
        assertEquals(saved, host.profile(listOf(saved)))
        val ip = saved.copy(hostname = host.address, port = 5900)
        assertEquals(ip, host.profile(listOf(ip, saved)))
    }
}
