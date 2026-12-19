package com.example.royalvncandroidtest

import org.junit.Assert.*
import org.junit.Test

class VpnHostTest {
    @Test fun acceptsIndividualHostsAndDeduplicates() {
        val hosts = VpnHost.parse("10.1.2.3/32, 10.1.2.3\nFd10::5/128, OFFICE.lan", VpnSource.WireGuard)
        assertEquals(listOf("10.1.2.3", "fd10::5", "office.lan"), hosts.map { it.address })
        assertEquals(5900, hosts.first().profile(emptyList()).port)
        assertTrue(hosts.all { it.source == VpnSource.WireGuard })
    }

    @Test fun rejectsSubnetsConfigurationsAndPasswordsAsABatch() {
        for (invalid in listOf("10.1.2.3,0.0.0.0/0", "10.0.0.0/24", "fd00::/64", "0.0.0.0", "::",
            "10.1.2.500", "host:5900", "https://example.com", "user@host", "tskey-client-example",
            "[Interface]\nPrivateKey = abc=", "AllowedIPs = 10.0.0.4/32", "224.0.0.251", "host,".repeat(101))) {
            assertThrows(invalid, IllegalArgumentException::class.java) {
                VpnHost.parse(invalid, VpnSource.WireGuard)
            }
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
